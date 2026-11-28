"""Server-only Ties Meet integration for Calendar-backed interviews."""

from datetime import datetime, timedelta
from hashlib import sha256
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email


class TiesMeetError(RuntimeError):
    def __init__(self, status_code, message):
        self.status_code = status_code
        super().__init__(f'Ties Meet returned {status_code}: {message}')


def _config():
    base = settings.TIES_MEET_BASE_URL.rstrip('/')
    key = settings.TIES_MEET_INTEGRATION_KEY
    if not base.startswith('https://') or not key:
        raise RuntimeError('Ties Meet interview integration is not configured.')
    return base, {'Authorization': f'Bearer {key}', 'Accept': 'application/json'}


def _request(method, path, payload=None):
    base, headers = _config()
    suffix = f'/{path}' if path else ''
    try:
        response = requests.request(method, f'{base}/api/integrations/v1/sessions{suffix}',
                                    headers=headers, json=payload, timeout=15)
    except requests.RequestException as exc:
        raise TiesMeetError(502, 'Could not reach Ties Meet. Please try again.') from exc
    if not response.ok:
        try:
            detail = response.json().get('error', '') if response.headers.get('content-type', '').startswith('application/json') else ''
        except (ValueError, AttributeError):
            detail = ''
        raise TiesMeetError(response.status_code, detail or 'interview request failed')
    try:
        return response.json()
    except ValueError as exc:
        raise TiesMeetError(502, 'Ties Meet returned an unreadable response. Please try again.') from exc


def external_ref(kind, row_id):
    return f'admin-interview-{kind}-{row_id}'


def interviewer_display_name(email):
    """Use the interviewer's portal identity for the Meet host label."""
    from django.contrib.auth import get_user_model
    from accounts_app.meet_creation import account_display_name
    from career_app.models import OnboardingSubmission

    user = get_user_model().objects.filter(email__iexact=email).first()
    if user:
        return account_display_name(user)
    member = OnboardingSubmission.objects.filter(candidate_email__iexact=email).first()
    if member and member.candidate_name:
        return ' '.join(member.candidate_name.split())[:60]
    return email.split('@', 1)[0].replace('.', ' ').replace('_', ' ').title()[:60]


def ref_for_link(kind, row_id, meeting_link=None):
    """An ended room's replacement ref travels with its public guest URL."""
    base = external_ref(kind, row_id)
    if meeting_link:
        url = urlsplit(meeting_link)
        expected = urlsplit(settings.TIES_MEET_BASE_URL)
        value = parse_qs(url.query).get('ref', [''])[0]
        if (url.scheme == expected.scheme and url.netloc == expected.netloc
                and url.path.startswith('/interview/')
                and value.startswith(base + '-r') and len(value) <= 100
                and value[len(base) + 2:].isalnum()):
            return value
    return base


def _schedule(title, starts_at, minutes, description):
    tz_name = settings.GOOGLE_CAL_TIMEZONE
    start = datetime.fromisoformat(str(starts_at))
    if start.tzinfo is None:
        start = start.replace(tzinfo=ZoneInfo(tz_name))
    if start <= datetime.now(tz=start.tzinfo):
        raise ValueError('Choose a future interview time.')
    if not 5 <= int(minutes) <= 720:
        raise ValueError('Interview length must be between 5 minutes and 12 hours.')
    return {'title': title[:120], 'startsAt': start.isoformat(),
            'endsAt': (start + timedelta(minutes=int(minutes))).isoformat(),
            'timezone': tz_name, 'description': description[:500]}


def create_interview(kind, row_id, title, starts_at, minutes, description, interviewer_emails, ref_override=None):
    emails = list(dict.fromkeys(e.strip().lower() for e in interviewer_emails if e.strip()))
    if not emails:
        raise ValueError('Add at least one interviewer email to host the meeting.')
    try:
        for email in emails:
            validate_email(email)
    except ValidationError as exc:
        raise ValueError('Enter a valid email address for every interviewer.') from exc
    ref = ref_override or external_ref(kind, row_id)
    payload = {'externalRef': ref, 'sessionKind': 'interview', 'allowGuestLink': True,
               'interviewerEmails': emails,
               'owner': {'userId': emails[0], 'name': interviewer_display_name(emails[0])},
               **_schedule(title, starts_at, minutes, description)}
    try:
        result = _request('POST', '', payload)
    except TiesMeetError as exc:
        if exc.status_code != 409:
            raise
        # An earlier attempt may have created the room before Calendar failed.
        # Reuse that stable code and bring its schedule up to date on retry.
        existing = _request('GET', quote(ref, safe=''))
        if (existing.get('sessionKind') != 'interview' or not existing.get('allowGuestLink')
                or existing.get('owner', {}).get('userId') != emails[0]):
            raise
        result = _request('PATCH', quote(ref, safe=''),
                          {key: payload[key] for key in ('title', 'startsAt', 'endsAt', 'timezone', 'description', 'interviewerEmails')})
    link = f'{settings.TIES_MEET_BASE_URL.rstrip("/")}/interview/{result["code"]}'
    return f'{link}?{urlencode({"ref": ref})}' if ref_override else link


def reschedule_interview(kind, row_id, title, starts_at, minutes, description,
                         interviewer_emails=None, meeting_link=None):
    ref = ref_for_link(kind, row_id, meeting_link)
    schedule = _schedule(title, starts_at, minutes, description)
    if interviewer_emails is not None:
        schedule['interviewerEmails'] = list(dict.fromkeys(email.strip().lower() for email in interviewer_emails if email.strip()))
    try:
        result = _request('PATCH', quote(ref, safe=''), schedule)
        return {'link': meeting_link or f'{settings.TIES_MEET_BASE_URL.rstrip("/")}/interview/{result["code"]}',
                'link_unchanged': True}
    except TiesMeetError as exc:
        if exc.status_code != 409:
            raise
    session = _request('GET', quote(ref, safe=''))
    if session.get('status') != 'ended':
        raise TiesMeetError(409, 'The interview cannot be moved in its current state.')
    if not interviewer_emails:
        raise ValueError('Add an interviewer email before rescheduling an ended interview.')
    # A finished call keeps its attendance, recording and feedback. The new
    # occurrence gets a fresh room while Calendar updates the existing event.
    digest = sha256(f'{ref}|{starts_at}|{",".join(interviewer_emails)}'.encode()).hexdigest()[:12]
    replacement_ref = f'{external_ref(kind, row_id)}-r{digest}'
    new_link = create_interview(kind, row_id, title, starts_at, minutes, description,
                                interviewer_emails, ref_override=replacement_ref)
    return {'link': new_link, 'link_unchanged': False}


def revoke_removed_hosts(kind, row_id, previous_emails, current_emails, meeting_link=None):
    current = {e.strip().lower() for e in current_emails if e.strip()}
    ref = quote(ref_for_link(kind, row_id, meeting_link), safe='')
    for email in {e.strip().lower() for e in previous_emails if e.strip()} - current:
        _request('POST', f'{ref}/revoke', {'userId': email})


def host_launch(kind, row_id, user_email, user_name, interviewer_emails, meeting_link=None):
    emails = list(dict.fromkeys(e.strip().lower() for e in interviewer_emails if e.strip()))
    email = (user_email or '').strip().lower()
    if not email or email not in emails:
        raise PermissionError('Only listed interviewers can host this interview.')
    ref = quote(ref_for_link(kind, row_id, meeting_link), safe='')
    session = _request('GET', ref)
    role = 'owner' if email == session['owner']['userId'].lower() else 'host'
    result = _request('POST', f'{ref}/tickets',
                      {'userId': email, 'name': (user_name or email)[:60], 'role': role})
    return result['launchUrl']
