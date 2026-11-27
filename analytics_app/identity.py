import re
import uuid
from datetime import timedelta

from django.utils import timezone

from .models import AnalyticsIdentity, VisitorEvent


def link_verified_registration(visitor_id, registration_id, *, email_verified=False,
                               namespace=None):
    """Call only after a server-side registration succeeds and its ID is verified.

    Returns False for absent consent identity. Never pass email or a user-supplied ID.
    """
    if not visitor_id or email_verified is not True:
        return False
    try:
        visitor = uuid.UUID(str(visitor_id))
    except (ValueError, AttributeError, TypeError):
        return False
    if visitor.version != 4 or str(visitor) != str(visitor_id).lower():
        return False
    registration = str(registration_id)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,56}', registration):
        raise ValueError('Expected an opaque server-verified registration ID')
    if namespace not in (None, 'local', 'turso'):
        raise ValueError('Unsupported registration namespace')
    if not VisitorEvent.objects.filter(
            visitor_id=visitor,
            occurred_at__gte=timezone.now() - timedelta(days=30)).exists():
        return False
    if namespace:
        registration = f'{namespace}:{registration}'
    link, _ = AnalyticsIdentity.objects.get_or_create(
        registration_id=registration, defaults={'visitor_id': visitor},
    )
    return link.visitor_id == visitor
