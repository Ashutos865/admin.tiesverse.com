import datetime
import re

from django.utils import timezone


def parse_birth_date(value):
    if value in (None, ''):
        return None
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('Enter a valid date of birth in YYYY-MM-DD format.')
    try:
        date = datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError('Enter a valid date of birth in YYYY-MM-DD format.') from exc
    if date > timezone.localdate():
        raise ValueError('Date of birth cannot be in the future.')
    return date
