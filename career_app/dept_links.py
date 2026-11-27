"""Keep department leadership LINKS in sync with the names editors type.

The editor writes `lead_name` / `co_lead_name` as plain text — that stays.
This module derives the real links from those names on every department save,
and keeps the display names fresh when a linked member is renamed. Access
resolution (access.led_department_names) reads the links first, so a rename
can no longer silently strip someone's lead powers (audit gap R1).

Matching rule, deliberately conservative:
  * exact case-insensitive match on the trimmed name;
  * if several members share the name, prefer the single VERIFIED one;
  * still ambiguous (or no match) → link stays empty and the old name-string
    fallback keeps working exactly as before. Nothing gets narrower.

Receivers are module-level: Django holds signal receivers weakly, and inner
functions get garbage-collected (that bug already shipped once in
accounts_app/cached_perms.py).
"""
from django.db.models.signals import post_save


def _match(name):
    from .models import OnboardingSubmission
    name = (name or '').strip()
    if not name:
        return None
    qs = OnboardingSubmission.objects.filter(candidate_name__iexact=name)
    subs = list(qs[:3])
    if len(subs) == 1:
        return subs[0]
    verified = [s for s in subs if s.status == 'verified']
    return verified[0] if len(verified) == 1 else None


def resolve_links(dep, save=True):
    """Derive lead/co_lead links from the typed names. Returns True if changed."""
    want_lead = _match(dep.lead_name)
    want_co = _match(dep.co_lead_name)
    changed = (dep.lead_id != (want_lead.id if want_lead else None)
               or dep.co_lead_id != (want_co.id if want_co else None))
    dep.lead = want_lead
    dep.co_lead = want_co
    if changed and save:
        dep._ties_resolving = True         # guard: our own save must not loop
        try:
            dep.save(update_fields=['lead', 'co_lead'])
        finally:
            dep._ties_resolving = False
    return changed


def _dept_saved(sender, instance, **kw):
    if getattr(instance, '_ties_resolving', False):
        return
    kwf = kw.get('update_fields')
    if kwf and not ({'lead_name', 'co_lead_name'} & set(kwf)):
        return                              # a save that cannot change names
    try:
        resolve_links(instance)
    except Exception:  # noqa: BLE001 — linking must never break a dept save
        pass


def _member_saved(sender, instance, **kw):
    """A renamed member keeps their powers via the link — and the displayed
    name follows them, so the text fallback stays aligned too."""
    from .models import HRDepartment
    try:
        name = (instance.candidate_name or '').strip()
        if not name:
            return
        for dep in HRDepartment.objects.filter(lead_id=instance.id).exclude(lead_name=name):
            dep._ties_resolving = True
            dep.lead_name = name
            dep.save(update_fields=['lead_name'])
            dep._ties_resolving = False
        for dep in HRDepartment.objects.filter(co_lead_id=instance.id).exclude(co_lead_name=name):
            dep._ties_resolving = True
            dep.co_lead_name = name
            dep.save(update_fields=['co_lead_name'])
            dep._ties_resolving = False
    except Exception:  # noqa: BLE001
        pass


def connect_signals():
    from .models import HRDepartment, OnboardingSubmission
    post_save.connect(_dept_saved, sender=HRDepartment,
                      dispatch_uid='ties_dept_links_dept')
    post_save.connect(_member_saved, sender=OnboardingSubmission,
                      dispatch_uid='ties_dept_links_member')
