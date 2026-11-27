"""Resolve operational mail recipients for a particular event.

Creator provenance is stored when the listing is first created. Older rows have
no reliable creator, so their department lead receives the notice instead.
"""
from career_app.models import HRDepartment, OnboardingSubmission


def organizer_alert_recipients(event):
    kind = (getattr(event, 'kind', '') or '').lower()
    departments = {'workshop', 'workshops'} if kind == 'workshop' else {'webinar', 'webinars'}
    if not kind:  # City events can be owned by the Events team.
        departments = {'event', 'events'}
    emails = set()
    creator = (getattr(event, 'created_by_email', '') or '').strip().lower()
    if creator:
        emails.add(creator)
    for department in HRDepartment.objects.filter(is_active=True):
        if department.name.strip().lower() not in departments:
            continue
        for member_id, name in ((department.lead_id, department.lead_name),
                                (department.co_lead_id, department.co_lead_name)):
            if member_id:
                email = OnboardingSubmission.objects.filter(pk=member_id).values_list('candidate_email', flat=True).first()
            elif name:  # Historical department without a resolved link.
                email = OnboardingSubmission.objects.filter(candidate_name__iexact=name.strip()).values_list('candidate_email', flat=True).first()
            else:
                email = ''
            if email and '@' in email:
                emails.add(email.strip().lower())
    return sorted(emails)
