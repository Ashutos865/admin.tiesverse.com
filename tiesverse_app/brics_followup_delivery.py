"""Turn the BRICS RSVP ledger into one follow-up per identifiable person."""

from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.core.validators import validate_email


@dataclass(frozen=True)
class Recipient:
    email: str
    name: str
    kind: str
    role: str
    record_id: int


def audience(records):
    """Fail closed on ambiguous identities, rather than issue a wrong certificate."""
    people = {}
    problems = []
    for record in records:
        data = record.data or {}
        for role in ('main', 'guest'):
            if role == 'guest' and not str(data.get('guest_name') or '').strip():
                continue
            name = str(data.get('guest_name' if role == 'guest' else 'full_name') or '').strip()
            email = str(data.get('guest_email' if role == 'guest' else 'email') or '').strip().lower()
            if not name or not email:
                problems.append(f'RSVP {record.id} {role}: missing name or email')
                continue
            try:
                validate_email(email)
            except ValidationError:
                problems.append(f'RSVP {record.id} {role}: invalid email')
                continue
            if data.get('waitlisted') or data.get('waitlist_rejected'):
                kind = 'waitlisted'
            elif data.get('guest_arrived_at' if role == 'guest' else 'arrived_at'):
                kind = 'attended'
            else:
                kind = 'no_show'
            if email in people:
                problems.append(f'RSVP {record.id} {role}: duplicate address {email}')
                continue
            people[email] = Recipient(email, name, kind, role, record.id)
    return list(people.values()), problems
