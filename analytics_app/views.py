import hashlib
import hmac
import ipaddress
import json
import re
import uuid
from datetime import datetime, time, timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission

from .models import AnalyticsIdentity, VisitorEvent


class IsAnalyticsSuperUser(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active and user.is_superuser)


EVENTS = (
    'page_view', 'event_view', 'registration_start', 'checkout_start',
    'checkout_failure', 'registration_complete', 'payment_complete',
)
FIELDS = {
    'consent', 'visitor_id', 'session_id', 'event', 'path', 'source',
    'medium', 'campaign', 'referrer_domain', 'device',
}
PATH = re.compile(r'/[a-z0-9_-]+(?:/[a-z0-9_-]+)*/?\Z|/\Z')
TAG = re.compile(r'[a-z0-9_-]{1,40}\Z')
SOURCE = re.compile(r'[a-z0-9_-]{1,40}\Z|(?=.{1,40}\Z)[a-z0-9-]+(?:\.[a-z0-9-]+)+\Z')
DOMAIN = re.compile(r'(?=.{1,120}\Z)[a-z0-9-]+(?:\.[a-z0-9-]+)+\Z')
MAX_BODY = 1024
STATIC_PATHS = {
    '/', '/about', '/research', '/blog', '/media', '/technology', '/brands',
    '/brand', '/newsroom', '/maps', '/podcasts', '/webinars', '/workshops',
    '/careers', '/events', '/guests', '/contact', '/verify', '/privacy',
    '/terms', '/disclaimer',
}
DYNAMIC_PREFIXES = {'research', 'blog', 'webinars', 'workshops', 'events'}
PUBLIC_EVENT_PREFIXES = {'webinars', 'workshops', 'events'}


def _bad(status=400):
    return JsonResponse({'error': 'invalid analytics request'}, status=status)


def _uuid(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError):
        return None
    return parsed if parsed.version == 4 and str(parsed) == value.lower() else None


def _safe_tag(value, pattern):
    if not isinstance(value, str):
        return ''
    value = value.strip().lower()
    return value if pattern.fullmatch(value) else ''


def _rate_limited(request):
    # Gunicorn is bound to loopback behind nginx. nginx replaces X-Real-IP with
    # its validated $remote_addr (Cloudflare ranges are trusted in nginx).
    # Never trust this header when the request did not come from loopback.
    peer = request.META.get('REMOTE_ADDR', '')
    address = request.META.get('HTTP_X_REAL_IP', '') if peer in ('127.0.0.1', '::1') else peer
    try:
        address = str(ipaddress.ip_address(address))
    except ValueError:
        return True
    digest = hmac.new(settings.SECRET_KEY.encode(), address.encode(), hashlib.sha256).hexdigest()
    now = int(timezone.now().timestamp())
    try:
        for period, limit in ((60, 60), (86400, 1000)):
            key = f'analytics:{period}:{now // period}:{digest}'
            cache.add(key, 0, timeout=period + 2)
            if cache.incr(key) > limit:
                return True
    except Exception:
        return True
    return False


@csrf_exempt
def collect_event(request):
    # Origin and preflight are handled before the broad project CORS middleware.
    if request.method != 'POST':
        return _bad(405)
    if request.GET or request.content_type != 'application/json':
        return _bad()
    try:
        length = int(request.META.get('CONTENT_LENGTH', '-1'))
    except ValueError:
        return _bad()
    if length < 1 or length > MAX_BODY:
        return _bad(413)
    try:
        body = request.body
        if len(body) != length or len(body) > MAX_BODY:
            return _bad(413)
        data = json.loads(body)
    except (ValueError, UnicodeError):
        return _bad()
    if not isinstance(data, dict) or set(data) - FIELDS or data.get('consent') is not True:
        return _bad()
    visitor = _uuid(data.get('visitor_id'))
    session = _uuid(data.get('session_id'))
    event = data.get('event')
    path = data.get('path')
    device = data.get('device')
    if not visitor or not session or event not in EVENTS or device not in (
            'desktop', 'mobile', 'tablet', 'other'):
        return _bad()
    if not isinstance(path, str) or len(path) > 160 or not PATH.fullmatch(path):
        return _bad()
    path = path.rstrip('/') or '/'
    if path not in STATIC_PATHS:
        segments = path.strip('/').split('/')
        if len(segments) != 2 or segments[0] not in DYNAMIC_PREFIXES or len(segments[1]) > 60:
            return _bad()
        # Public event slugs are needed for per-event reports. Other dynamic
        # routes may carry identifiers, so only retain their route shape.
        if segments[0] not in PUBLIC_EVENT_PREFIXES:
            path = f'/{segments[0]}/:slug'
    metadata = {}
    for field in ('source', 'medium', 'campaign'):
        metadata[field] = _safe_tag(data.get(field, ''), SOURCE if field == 'source' else TAG)
    domain = _safe_tag(data.get('referrer_domain', ''), DOMAIN)
    if _rate_limited(request):
        return _bad(429)
    VisitorEvent.objects.create(
        visitor_id=visitor, session_id=session, event=event, path=path,
        site=request.headers['Origin'].split('://', 1)[1],
        device=device, referrer_domain=domain, **metadata,
    )
    return JsonResponse({'accepted': True}, status=202)


@api_view(['GET'])
@permission_classes([IsAnalyticsSuperUser])
def analytics_summary(request):
    if request.query_params:
        return _bad()
    today = timezone.localdate()
    start_day = today - timedelta(days=29)
    cutoff = timezone.make_aware(datetime.combine(start_day, time.min))
    end = timezone.make_aware(datetime.combine(today + timedelta(days=1), time.min))
    # SQLite groups and deduplicates the 30-day window. Python only receives
    # bounded aggregate rows, never the raw event stream.
    base = '''WITH filtered AS (
        SELECT visitor_id, session_id, event, site, path, date(occurred_at) AS day
        FROM analytics_app_visitorevent
        WHERE occurred_at >= %s AND occurred_at < %s
    ), firsts AS (
        SELECT visitor_id, MIN(day) AS first_day FROM filtered GROUP BY visitor_id
    ), linked AS (
        SELECT DISTINCT visitor_id FROM analytics_app_analyticsidentity
        WHERE linked_at >= %s
    ) '''
    params = (cutoff, end, cutoff)
    joined = ''' FROM filtered f JOIN firsts x ON x.visitor_id = f.visitor_id
        LEFT JOIN linked l ON l.visitor_id = f.visitor_id '''
    counts = '''COUNT(*) AS events,
        COALESCE(SUM(CASE WHEN f.event = 'page_view' THEN 1 ELSE 0 END), 0) AS page_views,
        COUNT(DISTINCT f.session_id) AS sessions,
        COUNT(DISTINCT f.visitor_id) AS unique_visitors,
        COUNT(DISTINCT CASE WHEN f.day > x.first_day THEN f.visitor_id END) AS returning_visitors,
        COUNT(DISTINCT CASE WHEN l.visitor_id IS NOT NULL THEN f.visitor_id END) AS named_visitors'''
    with connection.cursor() as cursor:
        cursor.execute(base + 'SELECT ' + counts + joined, params)
        total = cursor.fetchone()
        cursor.execute(base + 'SELECT f.day, f.site, f.path, f.event, ' + counts +
                       joined + ' GROUP BY f.day, f.site, f.path, f.event '
                       'ORDER BY f.day, f.site, f.path, f.event LIMIT 5001', params)
        breakdown_rows = cursor.fetchall()
        if len(breakdown_rows) > 5000:
            return JsonResponse({'error': 'analytics summary exceeds group limit'}, status=503)
        cursor.execute(base + 'SELECT f.day, f.site, ' + counts + joined +
                       ' GROUP BY f.day, f.site ORDER BY f.day, f.site', params)
        daily_rows = cursor.fetchall()
        cursor.execute(base + 'SELECT f.day, ' + counts + joined +
                       ' GROUP BY f.day ORDER BY f.day', params)
        daily_totals = cursor.fetchall()
        cursor.execute(base + 'SELECT event, COUNT(DISTINCT visitor_id) '
                       'FROM filtered GROUP BY event', params)
        funnel_counts = dict(cursor.fetchall())
    return JsonResponse({
        'from': start_day.isoformat(), 'through': today.isoformat(),
        'total_events': total[0], 'page_views': total[1],
        'sessions': total[2], 'unique_visitors': total[3],
        'returning_visitors': total[4], 'named_visitors': total[5],
        'funnel': {name: funnel_counts.get(name, 0) for name in EVENTS},
        'breakdown': [
            dict(zip(('day', 'site', 'path', 'event', 'events', 'page_views',
                      'sessions', 'unique_visitors',
                      'returning_visitors', 'named_visitors'), row))
            for row in breakdown_rows
        ],
        'daily_sites': [
            dict(zip(('day', 'site', 'events', 'page_views', 'sessions',
                      'unique_visitors',
                      'returning_visitors', 'named_visitors'), row))
            for row in daily_rows
        ],
        'daily': [
            dict(zip(('day', 'events', 'page_views', 'sessions',
                      'unique_visitors', 'returning_visitors', 'named_visitors'), row))
            for row in daily_totals
        ],
    })


@api_view(['GET'])
@permission_classes([IsAnalyticsSuperUser])
def analytics_people(request):
    if request.query_params:
        return _bad()
    cutoff = timezone.now() - timedelta(days=30)
    links = AnalyticsIdentity.objects.filter(linked_at__gte=cutoff).order_by(
        '-linked_at', '-pk',
    ).values('registration_id', 'linked_at')[:100]
    return JsonResponse({
        'identity_basis': 'server_confirmed_email_verified_registration; not authenticated account identity',
        'people': [
            {'registration_id': link['registration_id'],
             'linked_at': link['linked_at'].isoformat()}
            for link in links
        ],
    })
