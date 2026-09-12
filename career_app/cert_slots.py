"""Which certificate design each automated document uses, and whether it works.

Every automation that issues a certificate asks this module for its design
rather than carrying a template id in code. Before this, the internship
certificate's design lived in a server environment variable — changing it meant
a developer and a deploy — the offer letter had no design at all, and there was
nowhere to see the set of them together.

Two things live here:

  * the registry: a slot per automated document, created on demand, so a future
    automation registers a key and appears on the Super Admin page by itself;

  * the check: the same preflight a real send runs, so a design can be proved
    before anybody receives it. A template that would print a blank field, or
    that carries no verifiable id, is refused here rather than discovered in
    somebody's permanent record.

Nothing in this module sends anything. It answers "which design, and is it
sound?" — the callers do the sending.
"""
import logging

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

# Every automated certificate in the system, and what it is for.
#
# Adding one here is all a new automation needs: the row appears on the Super
# Admin page, with its design choosable, on the next request.
#
# `env_fallback` names a server environment variable that used to carry the
# design. It is read only while a slot has no template of its own, so filling
# in the registry can happen calmly rather than during a deploy.
SLOTS = [
    {
        'key': 'hr.offer_letter',
        'label': 'Offer Letter',
        'area': 'hr',
        'description': 'Sent the moment HR verifies a new member’s documents.',
    },
    # The completion certificate comes in two designs, worded he and she. Which
    # one a person gets is decided by the gender recorded on them, never by
    # their name. `hr.internship_cert` is the design for somebody whose gender
    # was never recorded, and is also what the old environment variable held.
    {
        'key': 'hr.internship_cert',
        'label': 'Completion Certificate (neutral)',
        'area': 'hr',
        'description': 'Issued when an internship term ends, for anybody whose '
                       'gender is not recorded.',
        'env_fallback': 'INTERNSHIP_CERT_TEMPLATE_ID',
    },
    {
        'key': 'hr.internship_cert_male',
        'label': 'Completion Certificate (he)',
        'area': 'hr',
        'description': 'The same certificate, worded for a man.',
    },
    {
        'key': 'hr.internship_cert_female',
        'label': 'Completion Certificate (she)',
        'area': 'hr',
        'description': 'The same certificate, worded for a woman.',
    },
    {
        'key': 'hr.lor',
        'label': 'Letter of Recommendation',
        'area': 'hr',
        'description': 'Only ever sent because somebody chose to send one at release.',
    },
    {
        'key': 'webinar.default',
        'label': 'Webinar Certificate (default)',
        'area': 'webinar',
        'description': 'Used only for an event that names no design of its own. '
                       'An event’s own choice always wins.',
        # Webinar certificates mint their number in code rather than from a
        # field in the design, so a design without one is still perfectly
        # sendable here. Applying HR's rule would condemn the template two live
        # events already use.
        'id_from_code': True,
    },
]

SLOT_BY_KEY = {s['key']: s for s in SLOTS}


def ensure_slots():
    """Create any slot row that does not exist yet. Safe to call repeatedly."""
    from .models import CertificateSlot
    try:
        CertificateSlot.objects.exists()       # is the table there at all?
    except Exception as exc:  # noqa: BLE001
        logger.warning('certificate slot table unavailable: %s', exc)
        return CertificateSlot.objects.none()
    for spec in SLOTS:
        obj, created = CertificateSlot.objects.get_or_create(
            key=spec['key'],
            defaults={
                'label': spec['label'],
                'area': spec.get('area', 'hr'),
                'description': spec.get('description', ''),
            },
        )
        # Keep the wording in step with the code without touching the choice.
        changed = []
        for field in ('label', 'area', 'description'):
            want = spec.get(field, '') if field != 'area' else spec.get('area', 'hr')
            if getattr(obj, field) != want:
                setattr(obj, field, want)
                changed.append(field)
        if changed and not created:
            obj.save(update_fields=changed)
    return CertificateSlot.objects.all()


def get_slot(key):
    """The slot row for a key, created if this is its first use.

    Returns None when the registry table is not there yet — during a deploy,
    between the code landing and the migration running. The callers treat that
    as "no design chosen", so an automation says so plainly instead of raising
    a database error into whatever triggered it.
    """
    from .models import CertificateSlot
    spec = SLOT_BY_KEY.get(key)
    try:
        obj = CertificateSlot.objects.filter(key=key).first()
        if obj:
            return obj
        if not spec:
            return None
        ensure_slots()
        return CertificateSlot.objects.filter(key=key).first()
    except Exception as exc:  # noqa: BLE001 — table missing, or the db is unhappy
        logger.warning('certificate slot %s unavailable: %s', key, exc)
        return None


def template_for(key):
    """(template_id, id_var, error) for an automation about to send.

    The error is a sentence meant for the person who has to fix it, naming the
    document rather than the slot key — somebody reading it in an alert has no
    reason to know what 'hr.offer_letter' means.
    """
    spec = SLOT_BY_KEY.get(key)
    label = (spec or {}).get('label', key)
    slot = get_slot(key)
    if slot is None:
        # No registry available. An automation that had an environment variable
        # before this existed must keep working exactly as it did.
        if spec and spec.get('env_fallback'):
            tid = (getattr(settings, spec['env_fallback'], '') or '').strip()
            if tid:
                return tid, '', ''
        return '', '', (f'{label}: no certificate design has been chosen yet. '
                        f'A superadmin can set it in Certificate Automation.')

    tid = (slot.template_id or '').strip()
    if not tid and spec and spec.get('env_fallback'):
        # The old environment variable, while the registry is being filled in.
        tid = (getattr(settings, spec['env_fallback'], '') or '').strip()
    if not tid:
        return '', '', (f'{label}: no certificate design has been chosen yet. '
                        f'A superadmin can set it in Certificate Automation.')
    # A design that failed its last check is refused rather than sent blind.
    if slot.last_check_ok is False:
        return '', '', (f'{label}: its certificate design last failed its check — '
                        f'{(slot.last_check_note or "reason not recorded").strip()[:200]}')
    return tid, (slot.id_var or '').strip(), ''


def completion_slot(gender):
    """Which completion-certificate design fits this person.

    The certificate is worded he or she, so the design follows the gender
    recorded on the member. Nothing recorded falls back to the neutral design
    rather than guessing: a name is never used to decide this, because Indian
    names are frequently ambiguous and the wrong pronoun would be printed into
    somebody's permanent record.
    """
    g = (gender or '').strip().lower()
    if g == 'male':
        return 'hr.internship_cert_male'
    if g == 'female':
        return 'hr.internship_cert_female'
    return 'hr.internship_cert'


def check_template(template_id, id_var='', sample=None, id_from_code=False):
    """Would this design actually produce a sendable certificate?

    Runs the same preflight a real send runs, then reports in plain words.
    Returns (ok, note, detail) where detail carries the variable names for the
    page to show.

    This is the whole point of the Check button: a design is proved here, with
    a sample, rather than discovered to be wrong inside somebody's permanent
    professional record.
    """
    tid = (template_id or '').strip()
    if not tid:
        return False, 'No certificate design is chosen.', {}

    try:
        from accounts_app.campaign_jobs import (preflight_certificate_values,
                                                generator_get_template)
    except Exception as exc:  # noqa: BLE001
        return False, f'The certificate service could not be reached: {exc}', {}

    try:
        tpl = generator_get_template(tid) or {}
    except Exception as exc:  # noqa: BLE001
        return False, f'That design could not be read: {str(exc)[:160]}', {}

    name = tpl.get('name') or ''
    cert_vars = tpl.get('variables') or []
    # What the design actually prints, as opposed to what it merely declares:
    # a template can carry a variable it never places on the page.
    placed = ' '.join(str(e.get('content') or '')
                      for e in (tpl.get('text_elements') or [])).lower()

    auto_vars, text_vars = [], []
    for v in cert_vars:
        vname = str(v.get('name') or '').strip()
        if not vname:
            continue
        if v.get('generator_enabled'):
            auto_vars.append(vname)
        elif ('{{' + vname.lower() + '}}') in placed:
            text_vars.append(vname)

    detail = {'name': name, 'variables': text_vars, 'auto_variables': auto_vars}

    if not auto_vars and not id_from_code:
        return False, ('This design has no auto-generated field, so it cannot carry a '
                       'certificate number and could never be verified. Add one in the '
                       'Certificate Studio, or choose another design.'), detail

    # A realistic person, so a blank found here is a real blank rather than a
    # missing test value.
    sample = sample or {}
    # The names real sends use, plus the common synonyms designs are written
    # with ('position' for a role, 'reporting_to' for a lead). A design that
    # asks for something none of these cover still shows up as a blank, which
    # is the honest answer: nothing would fill it at send time either.
    default = {
        'name': 'Test Person',
        'department': 'Research',
        'role': 'Intern',
        'position': 'Intern',
        'date': timezone.now().strftime('%d %B %Y'),
        'joining_date': timezone.now().strftime('%d %B %Y'),
        'r_name': 'Reporting Lead',
        'reporting_to': 'Reporting Lead',
        'email': 'person@example.com',
        # A webinar design asks about the event rather than the person. The
        # real send fills these from the event; the check has to supply them
        # too, or a perfectly good design would be condemned for fields that
        # are never actually blank.
        'title': 'Sample Webinar Title',
        'event_title': 'Sample Webinar Title',
        'event_type': 'Webinar',
        'speakers': 'Sample Speaker',
        'speaker': 'Sample Speaker',
        'host': 'Tiesverse',
        'duration': '90 minutes',
    }
    values = {k: (sample.get(k) or v) for k, v in default.items()}
    for key in text_vars:
        values.setdefault(key, sample.get(key) or sample.get(key.lower()) or '')

    blank = preflight_certificate_values(tid, values, id_var=id_var or None)
    if blank:
        return False, blank, detail

    fills = ', '.join(text_vars) or 'no text fields'
    if auto_vars:
        how = f'carries a certificate number ({", ".join(auto_vars)})'
    else:
        how = 'is given its certificate number by the portal itself'
    return True, f'Renders {fills}, and {how}, so it can be verified.', detail


def record_check(slot, ok, note):
    """Remember what a check said, so the page can show it without re-running."""
    slot.last_check_ok = bool(ok)
    slot.last_check_note = (note or '')[:2000]
    slot.last_checked_at = timezone.now()
    slot.save(update_fields=['last_check_ok', 'last_check_note', 'last_checked_at'])
    return slot
