"""Probation and internship terms — the clock that starts when someone joins.

Every new member starts a probation (15 days unless HR types another number
at approval). An intern also gets a term (1 / 3 / 6 months or a custom number
of days). One nightly job then does the chasing:

  * day 10 of the probation  → the department lead(s) get one mail:
                               "confirm or release", with links into the admin
  * probation end, no answer → the founders get it, and again every 3 days
  * 7 days before an internship ends → the lead(s): "extend or release"
  * internship end, no answer → status "term ended, awaiting decision", the
                               founders are mailed, and again every 3 days

A release is the organisation's decision to end the engagement today: the
same one-transaction path the Offboarding page's "Remove a member" uses —
approved request with no notice, access cut at once, record and Crew ID kept.
Leads act on their own team; HR and superusers on everyone.
"""
import logging
from datetime import date, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import DocumentAuditLog, HRDepartment, OffboardingRequest, OnboardingSubmission

logger = logging.getLogger(__name__)

PROBATION_DEFAULT_DAYS = 15
PROBATION_LEAD_NOTICE_DAYS_BEFORE_END = 5     # day 10 of a 15-day probation
INTERNSHIP_LEAD_NOTICE_DAYS_BEFORE_END = 7
ESCALATION_REPEAT_DAYS = 3

INTERNSHIP_TERMS = {'1m': 30, '3m': 90, '6m': 180}

PROB_ON = 'on_probation'
PROB_CONFIRMED = 'confirmed'
PROB_RELEASED = 'released'
INT_ACTIVE = 'active'
INT_AWAITING = 'ended_awaiting'
INT_ENDED = 'ended'
INT_RELEASED = 'released'


def _today():
    """Today in India, not UTC.

    TIME_ZONE is UTC on this server, so timezone.localdate() rolls over at
    05:30 IST. Between midnight and 05:30 that made every term start and end a
    day early — a probation set at 1am IST was dated to yesterday, and the
    nightly job at 08:30 judged 'ends today' against the wrong day."""
    from zoneinfo import ZoneInfo
    return timezone.now().astimezone(ZoneInfo('Asia/Kolkata')).date()


def founder_emails():
    raw = getattr(settings, 'FOUNDER_EMAILS', None) or ['ashutosp865@gmail.com', 'hello@tiesverse.com']
    if isinstance(raw, str):
        raw = [x.strip() for x in raw.split(',')]
    return [e for e in raw if e]


def portal_link(sub):
    base = (getattr(settings, 'ADMIN_PORTAL_URL', '') or 'https://admin.tiesverse.com').rstrip('/')
    return f'{base}/hr/tenure?member={sub.id}'


def leads_for(sub):
    """[(name, email)] of the lead and co-lead of every department the member
    belongs to — never the member themselves, never an empty address."""
    names = {str(d).strip().lower() for d in (sub.assigned_departments or []) if str(d).strip()}
    out, seen = [], set()
    if not names:
        return out
    for dep in HRDepartment.objects.filter(is_active=True):
        if (dep.name or '').strip().lower() not in names:
            continue
        for person in (dep.lead, dep.co_lead):
            if person is None or person.id == sub.id:
                continue
            if person.status != OnboardingSubmission.STATUS_VERIFIED:
                continue
            email = (person.candidate_email or '').strip().lower()
            if email and email not in seen:
                seen.add(email)
                out.append((person.candidate_name or email, email))
    return out


def _audit(sub, note, actor='system'):
    try:
        DocumentAuditLog.objects.create(
            submission=sub, doc_type=DocumentAuditLog.DOC_TENURE,
            action=DocumentAuditLog.ACTION_CHANGED, performed_by_name=actor or 'system', note=note[:500])
    except Exception as exc:  # noqa: BLE001 — the audit row must never block the action
        logger.warning('tenure audit failed for %s: %s', sub.id, exc)


def internship_days_from(value):
    """'1m' / '3m' / '6m' / a number of days / '' → int days or None."""
    if value in (None, '', 0, '0'):
        return None
    v = str(value).strip().lower()
    if v in INTERNSHIP_TERMS:
        return INTERNSHIP_TERMS[v]
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return None
    return n if 0 < n <= 730 else None


def start_tenure(sub, *, probation_days=None, internship_days=None, actor='system', today=None):
    """Start the clock for a member who has just been approved. Safe to call
    once per member; a second call changes nothing."""
    if sub.probation_status or sub.internship_status:
        return sub
    today = today or _today()
    try:
        days = int(probation_days) if probation_days not in (None, '') else PROBATION_DEFAULT_DAYS
    except (TypeError, ValueError):
        days = PROBATION_DEFAULT_DAYS
    days = max(0, min(365, days))
    if not sub.joining_date:
        sub.joining_date = today
    fields = ['joining_date']
    if days > 0:
        sub.probation_days = days
        sub.probation_ends_on = today + timedelta(days=days)
        sub.probation_status = PROB_ON
        fields += ['probation_days', 'probation_ends_on', 'probation_status']
    term = internship_days_from(internship_days)
    if (sub.portal_role or '') == 'intern' and term:
        sub.internship_term_days = term
        sub.internship_ends_on = today + timedelta(days=term)
        sub.internship_status = INT_ACTIVE
        fields += ['internship_term_days', 'internship_ends_on', 'internship_status']
    sub.save(update_fields=fields)
    bits = []
    if days > 0:
        bits.append(f'probation {days} days, ends {sub.probation_ends_on:%d %b %Y}')
    if term:
        bits.append(f'internship {term} days, ends {sub.internship_ends_on:%d %b %Y}')
    if bits:
        _audit(sub, 'Started: ' + '; '.join(bits), actor)
    return sub


def confirm_probation(sub, actor='system'):
    if sub.probation_status != PROB_ON:
        raise ValueError('This member is not on probation.')
    sub.probation_status = PROB_CONFIRMED
    sub.save(update_fields=['probation_status'])
    _audit(sub, 'Probation confirmed', actor)
    return sub


def extend_internship(sub, days, actor='system', today=None):
    term = internship_days_from(days)
    if not term:
        raise ValueError('Choose 1, 3 or 6 months or a number of days.')
    today = today or _today()
    base = sub.internship_ends_on if (sub.internship_ends_on and sub.internship_ends_on > today) else today
    sub.internship_ends_on = base + timedelta(days=term)
    sub.internship_term_days = (sub.internship_term_days or 0) + term
    sub.internship_status = INT_ACTIVE
    sub.internship_lead_notified_at = None
    sub.internship_escalated_at = None
    sub.save(update_fields=['internship_ends_on', 'internship_term_days', 'internship_status',
                            'internship_lead_notified_at', 'internship_escalated_at'])
    _audit(sub, f'Internship extended by {term} days, now ends {sub.internship_ends_on:%d %b %Y}', actor)
    return sub


def convert_to_member(sub, actor='system', role='member'):
    """An intern becomes a member: the term stops, the engagement continues.

    No completion certificate by default — they have not finished, they are
    staying. The caller may still issue one for somebody who genuinely served a
    full term and deserves it.

    The Crew ID, the record and the departments are untouched: this is the same
    person, in a different relationship to us.
    """
    sub.internship_status = INT_RELEASED      # the term is over, the person is not
    sub.internship_ends_on = None
    sub.internship_lead_notified_at = None
    sub.internship_escalated_at = None
    sub.internship_final_notice_at = None
    fields = ['internship_status', 'internship_ends_on', 'internship_lead_notified_at',
              'internship_escalated_at', 'internship_final_notice_at']
    if role and (sub.portal_role or '') != role:
        sub.portal_role = role
        fields.append('portal_role')
    # Probation, if they were still on it, is settled by the same decision.
    if sub.probation_status == PROB_ON:
        sub.probation_status = PROB_CONFIRMED
        fields.append('probation_status')
    sub.save(update_fields=fields)
    _audit(sub, f'Converted from intern to {role}', actor)
    return sub


def notify_extended(sub, actor='system'):
    """Tell somebody their internship has been extended.

    Extending used to be silent: the date moved and the person was never told.
    No certificate — nothing has ended.
    """
    try:
        from config.email_utils import send_email
        from config.ties_mail_shell import build
        html = build(
            kicker='INTERNSHIP',
            title='Your internship has been extended',
            greeting=f'Hi {sub.candidate_name or "there"},',
            paragraphs=[
                'Your internship with Tiesverse has been extended. There is nothing '
                'you need to do — your access and your work carry on as they are.',
                'Your lead will talk to you about what the next stretch looks like.',
            ],
            rows=[('New end date', sub.internship_ends_on.strftime('%d %B %Y')
                   if sub.internship_ends_on else 'to be confirmed')],
        )
        return bool(send_email(sub.candidate_email,
                               'Your internship has been extended — Tiesverse',
                               html))
    except Exception as exc:  # noqa: BLE001 — never fail an extension over its email
        import logging
        logging.getLogger(__name__).warning('extension email failed for %s: %s', sub.id, exc)
        return False


def release(sub, actor='system', reason='', actor_user=None, offboard_type=None):
    """End the engagement today: approved offboarding with no notice, access
    cut at once (the Offboarding page's own path). Record and Crew ID kept."""
    from . import offboarding as offboarding_lib
    today = _today()
    kind = offboard_type or (getattr(OffboardingRequest, 'TYPE_END_OF_INTERNSHIP', 'end_of_internship')
                             if (sub.portal_role or '') == 'intern' else OffboardingRequest.TYPE_TERMINATION)
    with transaction.atomic():
        off = (OffboardingRequest.objects
               .filter(member=sub, status__in=['pending', 'approved', 'completed'])
               .order_by('-applied_at').first()) or OffboardingRequest(member=sub)
        off.offboard_type = kind
        off.reason = reason or 'Released at the end of probation / internship'
        off.desired_last_day = today
        off.status = OffboardingRequest.STATUS_APPROVED
        off.notice_period_days = 0
        off.last_working_day = today
        off.reviewed_by_name = actor
        off.reviewed_by_user = actor_user
        off.reviewed_at = timezone.now()
        off.review_note = reason
        off.save()
        offboarding_lib.revoke_member_access(off, actor_name=actor)
        fields = []
        if sub.probation_status == PROB_ON:
            sub.probation_status = PROB_RELEASED
            fields.append('probation_status')
        if sub.internship_status in (INT_ACTIVE, INT_AWAITING):
            sub.internship_status = INT_RELEASED
            fields.append('internship_status')
        if fields:
            sub.save(update_fields=fields)
    _audit(sub, f'Released ({kind}): {reason or "no reason given"}', actor)
    return off


def summary(sub, today=None):
    today = today or _today()
    def left(d):
        return (d - today).days if d else None
    return {
        'id': sub.id, 'name': sub.candidate_name, 'email': sub.candidate_email,
        'role': sub.portal_role or '', 'role_offered': sub.role_offered or '',
        'departments': list(sub.assigned_departments or []),
        'leads': [{'name': n, 'email': e} for n, e in leads_for(sub)],
        'joining_date': sub.joining_date.isoformat() if sub.joining_date else '',
        'probation': {
            'status': sub.probation_status or '', 'days': sub.probation_days,
            'ends_on': sub.probation_ends_on.isoformat() if sub.probation_ends_on else '',
            'days_left': left(sub.probation_ends_on),
            'lead_notified_at': sub.probation_lead_notified_at.isoformat() if sub.probation_lead_notified_at else '',
            'escalated_at': sub.probation_escalated_at.isoformat() if sub.probation_escalated_at else '',
        },
        'internship': {
            'status': sub.internship_status or '', 'term_days': sub.internship_term_days,
            'ends_on': sub.internship_ends_on.isoformat() if sub.internship_ends_on else '',
            'days_left': left(sub.internship_ends_on),
            'lead_notified_at': sub.internship_lead_notified_at.isoformat() if sub.internship_lead_notified_at else '',
            'escalated_at': sub.internship_escalated_at.isoformat() if sub.internship_escalated_at else '',
        },
        'member_status': sub.status, 'account_status': sub.account_status,
    }


# ── the nightly job ──────────────────────────────────────────────────────────

def _send(recipients, subject, heading, paragraphs, rows, link, button, dry_run=False):
    from config.email_utils import render_email, send_email
    if dry_run:
        return f'would mail {[e for _, e in recipients]}'
    html, text = render_email(heading=heading, paragraphs=paragraphs, button_label=button, button_url=link,
                              info_rows=rows, footer_note='Automated notice from the Tiesverse HR portal.')
    sent = 0
    for _name, email in recipients:
        try:
            if send_email(email, subject, html, text_body=text):
                sent += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning('tenure mail to %s failed: %s', email, exc)
    return sent


def _rows(sub):
    rows = [('Member', f'{sub.candidate_name} ({sub.candidate_email})'),
            ('Role', f'{sub.role_offered or sub.portal_role or "—"}'),
            ('Departments', ', '.join(sub.assigned_departments or []) or '—'),
            ('Joined', sub.joining_date.strftime('%d %b %Y') if sub.joining_date else '—')]
    return rows


def _due_again(stamp, today):
    return stamp is None or (today - stamp.date()).days >= ESCALATION_REPEAT_DAYS


def run_daily(today=None, out=None, dry_run=False):
    """Mail leads and founders for every probation / internship that needs a
    decision. Idempotent: each notice is stamped so it goes once (escalations
    repeat every ESCALATION_REPEAT_DAYS)."""
    today = today or _today()
    say = out or (lambda *_: None)
    if dry_run:
        say('DRY RUN: nothing is sent or stamped')
    counts = {'probation_lead': 0, 'probation_escalated': 0, 'internship_lead': 0,
              'internship_final_notice': 0, 'internship_escalated': 0}
    founders = [(e, e) for e in founder_emails()]
    now = timezone.now()

    for sub in OnboardingSubmission.objects.filter(status=OnboardingSubmission.STATUS_VERIFIED,
                                                   probation_status=PROB_ON, probation_ends_on__isnull=False):
        link = portal_link(sub)
        leads = leads_for(sub) or founders
        if (sub.probation_ends_on - timedelta(days=PROBATION_LEAD_NOTICE_DAYS_BEFORE_END) <= today
                and sub.probation_lead_notified_at is None):
            n = _send(leads, f'Probation review: {sub.candidate_name}',
                      f'{sub.candidate_name}’s probation ends on {sub.probation_ends_on:%d %B %Y}',
                      ['Their 15-day probation is almost over. Please decide: confirm them as a member, '
                       'or release them (access ends the same day).',
                       'If nobody decides by the end date, this goes to the founders.'],
                      _rows(sub) + [('Probation ends', sub.probation_ends_on.strftime('%d %b %Y'))], link, 'Confirm or release', dry_run)
            if not dry_run:
                sub.probation_lead_notified_at = now
                sub.save(update_fields=['probation_lead_notified_at'])
            counts['probation_lead'] += 1
            say(f'  probation lead notice → {sub.candidate_name} ({n} mail)')
        elif sub.probation_ends_on <= today and _due_again(sub.probation_escalated_at, today):
            n = _send(founders, f'[Founders] No decision on {sub.candidate_name}’s probation',
                      f'{sub.candidate_name}’s probation ended on {sub.probation_ends_on:%d %B %Y} — no decision yet',
                      [f'The lead(s) — {", ".join(n for n, _ in leads) if leads_for(sub) else "none assigned"} — '
                       'were asked and have not decided. The member keeps access until someone does.',
                       'Confirm them, or release them (access ends the same day). This reminder repeats every 3 days.'],
                      _rows(sub) + [('Probation ended', sub.probation_ends_on.strftime('%d %b %Y'))], link, 'Decide now', dry_run)
            if not dry_run:
                sub.probation_escalated_at = now
                sub.save(update_fields=['probation_escalated_at'])
            counts['probation_escalated'] += 1
            say(f'  probation ESCALATED → {sub.candidate_name} ({n} mail)')

    for sub in OnboardingSubmission.objects.filter(status=OnboardingSubmission.STATUS_VERIFIED,
                                                   internship_status__in=[INT_ACTIVE, INT_AWAITING],
                                                   internship_ends_on__isnull=False):
        link = portal_link(sub)
        leads = leads_for(sub) or founders
        if sub.internship_status == INT_ACTIVE and sub.internship_ends_on > today:
            if (sub.internship_ends_on - timedelta(days=INTERNSHIP_LEAD_NOTICE_DAYS_BEFORE_END) <= today
                    and sub.internship_lead_notified_at is None):
                n = _send(leads, f'Internship ending: {sub.candidate_name}',
                          f'{sub.candidate_name}’s internship ends on {sub.internship_ends_on:%d %B %Y}',
                          ['Please decide before then: extend the internship (1, 3 or 6 months, or a number of days), '
                           'or release them on the end date.',
                           'If nobody decides by the end date, the intern keeps access and the founders are asked.'],
                          _rows(sub) + [('Internship ends', sub.internship_ends_on.strftime('%d %b %Y'))], link, 'Extend or release', dry_run)
                if not dry_run:
                    sub.internship_lead_notified_at = now
                    sub.save(update_fields=['internship_lead_notified_at'])
                counts['internship_lead'] += 1
                say(f'  internship lead notice → {sub.candidate_name} ({n} mail)')

            # The evening before the last day: one clear warning naming the
            # three choices. Sent once (its own field), and it is what the
            # automatic ending checks before cutting anybody's access.
            if (sub.internship_ends_on - today).days <= 1 and sub.internship_final_notice_at is None:
                n = _send(leads + [e for e in founders if e not in leads],
                          f'Tomorrow is {sub.candidate_name}\u2019s last day',
                          f'{sub.candidate_name}\u2019s internship ends on {sub.internship_ends_on:%d %B %Y}',
                          ['This is the final reminder before their term ends.',
                           'You can extend the internship, make them a member, or let it end. '
                           'If nobody decides, their access ends on the last day and their '
                           'internship certificate is issued automatically.'],
                          _rows(sub) + [('Last day', sub.internship_ends_on.strftime('%d %b %Y'))],
                          link, 'Extend, keep, or end', dry_run)
                if not dry_run:
                    sub.internship_final_notice_at = now
                    sub.save(update_fields=['internship_final_notice_at'])
                counts['internship_final_notice'] = counts.get('internship_final_notice', 0) + 1
                say(f'  internship FINAL notice → {sub.candidate_name} ({n} mail)')
            continue
        # End date reached with no decision.
        if sub.internship_status == INT_ACTIVE:
            if not dry_run:
                sub.internship_status = INT_AWAITING
                sub.save(update_fields=['internship_status'])
                _audit(sub, 'Internship term ended — awaiting a decision', 'system')
        if _due_again(sub.internship_escalated_at, today):
            n = _send(founders, f'[Founders] {sub.candidate_name}’s internship ended — no decision',
                      f'{sub.candidate_name}’s internship ended on {sub.internship_ends_on:%d %B %Y}',
                      [f'The lead(s) — {", ".join(n for n, _ in leads) if leads_for(sub) else "none assigned"} — '
                       'have not extended or released. The intern keeps access until someone decides.',
                       'Extend, or release (access ends the same day). This reminder repeats every 3 days.'],
                      _rows(sub) + [('Internship ended', sub.internship_ends_on.strftime('%d %b %Y'))], link, 'Decide now', dry_run)
            if not dry_run:
                sub.internship_escalated_at = now
                sub.save(update_fields=['internship_escalated_at'])
            counts['internship_escalated'] += 1
            say(f'  internship ESCALATED → {sub.candidate_name} ({n} mail)')
    return counts
