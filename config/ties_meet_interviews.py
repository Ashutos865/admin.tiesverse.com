"""Server-only Ties Meet integration for Calendar-backed interviews."""

from datetime import datetime, timedelta
from urllib.parse import quote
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
    response = requests.request(method, f'{base}/api/integrations/v1/sessions{suffix}',
                                headers=headers, json=payload, timeout=15)
    if not response.ok:
        detail = response.json().get('error', '') if response.headers.get('content-type', '').startswith('application/json') else ''
        raise TiesMeetError(response.status_code, detail or 'interview request failed')
    return response.json()


def external_ref(kind, row_id):
    return f'admin-interview-{kind}-{row_id}'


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


def create_interview(kind, row_id, title, starts_at, minutes, description, interviewer_emails):
    emails = list(dict.fromkeys(e.strip().lower() for e in interviewer_emails if e.strip()))
    if not emails:
        raise ValueError('Add at least one interviewer email to host the meeting.')
    try:
        for email in emails:
            validate_email(email)
    except ValidationError as exc:
        raise ValueError('Enter a valid email address for every interviewer.') from exc
    ref = external_ref(kind, row_id)
    payload = {'externalRef': ref, 'sessionKind': 'interview', 'allowGuestLink': True,
               'owner': {'userId': emails[0], 'name': (emails[0].split('@')[0].replace('.', ' ').title() + ' Interviewer')[:60]},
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
                          {key: payload[key] for key in ('title', 'startsAt', 'endsAt', 'timezone', 'description')})
    return f'{settings.TIES_MEET_BASE_URL.rstrip("/")}/interview/{result["code"]}'


def reschedule_interview(kind, row_id, title, starts_at, minutes, description):
    ref = quote(external_ref(kind, row_id), safe='')
    return _request('PATCH', ref, _schedule(title, starts_at, minutes, description))


def revoke_removed_hosts(kind, row_id, previous_emails, current_emails):
    current = {e.strip().lower() for e in current_emails if e.strip()}
    ref = quote(external_ref(kind, row_id), safe='')
    for email in {e.strip().lower() for e in previous_emails if e.strip()} - current:
        _request('POST', f'{ref}/revoke', {'userId': email})


def host_launch(kind, row_id, user_email, user_name, interviewer_emails):
    emails = list(dict.fromkeys(e.strip().lower() for e in interviewer_emails if e.strip()))
    email = (user_email or '').strip().lower()
    if not email or email not in emails:
        raise PermissionError('Only listed interviewers can host this interview.')
    ref = quote(external_ref(kind, row_id), safe='')
    session = _request('GET', ref)
    role = 'owner' if email == session['owner']['userId'].lower() else 'host'
    result = _request('POST', f'{ref}/tickets',
                      {'userId': email, 'name': (user_name or email)[:60], 'role': role})
    return result['launchUrl']
