"""Count what a broadcast actually achieved: opens and clicks, on our own domain.

Analytics is a separate product somebody has to remember to open, and SES's own
click tracking rewrites every link through awstrack.me, which costs inbox
placement. This does the counting here instead: a link in the email points at
/api/mail/c/, which records the click and forwards immediately. The reader sees
a tiesverse.com address in the status bar, and the number appears on the item's
own row in the admin, next to the thing it is about.

What is stored is a count per item and per placement, never a profile: which
piece, which button, how many. The recipient's address is hashed so a curious
admin cannot read who clicked from the database, but a repeat click by the same
person is still only counted once.
"""
import hashlib
import logging
from urllib.parse import unquote

from django.core.signing import BadSignature, Signer
from django.db import models
from django.http import HttpResponse, HttpResponseRedirect
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

logger = logging.getLogger(__name__)

SIGNER_SALT = 'accounts_app.clicks'
# A 1x1 transparent GIF: the smallest thing that can be fetched when an email
# is displayed, used to notice that a message was opened at all.
PIXEL = (b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\x00\x00\x00!\xf9\x04'
         b'\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;')


class EmailEngagement(models.Model):
    """One row per person per item per action, so a count is honest.

    A person who opens the same email four times is one open, and clicking a
    button twice is one click: the question being asked is how many people
    acted, not how many times a mail client fetched something.
    """
    OPEN = 'open'
    CLICK = 'click'

    kind = models.CharField(max_length=16)              # blog | research | media | tech | article
    ref = models.CharField(max_length=200)              # slug or id
    action = models.CharField(max_length=10)            # open | click
    placement = models.CharField(max_length=32, blank=True)   # site-button | direct-button
    url = models.URLField(max_length=500, blank=True)
    recipient_hash = models.CharField(max_length=64, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'email_engagement'
        unique_together = [('kind', 'ref', 'action', 'placement', 'recipient_hash')]
        indexes = [models.Index(fields=['kind', 'ref', 'action'])]

    def __str__(self):
        return f'{self.action} {self.kind}:{self.ref} ({self.placement})'


def _hash(email):
    return hashlib.sha256(f'ties-engagement:{(email or "").strip().lower()}'.encode()).hexdigest()[:32]


def _is_token(value):
    """A {{token}} the bulk worker will replace, left exactly as it is."""
    v = str(value or '')
    return v.startswith('{{') and v.endswith('}}')


def track_url(base, url, kind, ref, placement, email=''):
    """The address to put in the email in place of `url`.

    The signed part carries the destination, so this cannot be turned into
    an open redirect. The recipient rides alongside as `e`, unsigned,
    because the bulk worker fills it per person after this string is
    built, and a hashed address is not worth forging.
    """
    from urllib.parse import quote
    payload = Signer(salt=SIGNER_SALT).sign_object(
        {'u': url, 'k': kind, 'r': str(ref), 'p': placement})
    who = email if _is_token(email) else _hash(email)
    return f'{base.rstrip("/")}/api/mail/c/?t={payload}&e=' + quote(who, safe='{}')


def pixel_url(base, kind, ref, email=''):
    from urllib.parse import quote
    payload = Signer(salt=SIGNER_SALT).sign_object({'k': kind, 'r': str(ref)})
    who = email if _is_token(email) else _hash(email)
    return f'{base.rstrip("/")}/api/mail/o.gif?t={payload}&e=' + quote(who, safe='{}')


def _record(data, action, placement='', url=''):
    try:
        EmailEngagement.objects.get_or_create(
            kind=str(data.get('k') or '')[:16], ref=str(data.get('r') or '')[:200],
            action=action, placement=placement[:32], recipient_hash=str(data.get('e') or '')[:64],
            defaults={'url': url[:500]})
    except Exception as exc:  # noqa: BLE001 — counting must never break the journey
        logger.warning('engagement not recorded: %s', exc)


@api_view(['GET'])
# Public: read no credential at all. DRF authenticates before it checks
# permissions, so with the default JWTAuthentication an expired token in
# somebody's browser made this answer 401 even though AllowAny was set.
@authentication_classes([])
@permission_classes([AllowAny])
def click(request):
    """Record the click, then get out of the way."""
    token = request.GET.get('t') or ''
    try:
        data = Signer(salt=SIGNER_SALT).unsign_object(token)
    except BadSignature:
        # A tampered or truncated link should still take somebody somewhere
        # sensible rather than showing them an error.
        return HttpResponseRedirect('https://www.tiesverse.com/')
    url = unquote(str(data.get('u') or 'https://www.tiesverse.com/'))
    # The address arrives hashed already; anything unexpected counts as one
    # anonymous reader rather than being dropped, so the total stays honest.
    who = str(request.GET.get('e') or '')[:64]
    data = {**data, 'e': who if len(who) == 32 else _hash(who or 'anonymous')}
    _record(data, EmailEngagement.CLICK, str(data.get('p') or ''), url)
    return HttpResponseRedirect(url)


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def open_pixel(request):
    try:
        data = Signer(salt=SIGNER_SALT).unsign_object(request.GET.get('t') or '')
        who = str(request.GET.get('e') or '')[:64]
        _record({**data, 'e': who if len(who) == 32 else _hash(who or 'anonymous')},
                EmailEngagement.OPEN)
    except BadSignature:
        pass
    res = HttpResponse(PIXEL, content_type='image/gif')
    res['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    return res


def stats_for(kind, ref):
    """Opens and clicks for one item, with the send it belongs to."""
    from .models import EmailCampaign, EmailSendLog
    rows = EmailEngagement.objects.filter(kind=kind, ref=str(ref))
    opens = rows.filter(action=EmailEngagement.OPEN).count()
    clicks = rows.filter(action=EmailEngagement.CLICK)
    by_placement = {}
    for p, n in clicks.values_list('placement').annotate(n=models.Count('id')):
        by_placement[p or 'link'] = n
    delivered = EmailSendLog.objects.filter(event_key=f'{kind}:{ref}', status='sent').count()
    camp = EmailCampaign.objects.filter(job_config__event_key=f'{kind}:{ref}').order_by('-id').first()
    sent = (camp.sent_count if camp else 0) or delivered
    unique_clicks = clicks.values('recipient_hash').distinct().count()
    return {
        'sent': sent,
        'delivered': delivered,
        'opens': opens,
        'clicks': unique_clicks,
        'clicks_by_placement': by_placement,
        'open_rate': round(opens * 100.0 / sent, 1) if sent else 0.0,
        'click_rate': round(unique_clicks * 100.0 / sent, 1) if sent else 0.0,
        'status': camp.status if camp else '',
        'campaign_id': camp.id if camp else None,
        'last_at': rows.order_by('-created_at').values_list('created_at', flat=True).first(),
    }


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def engagement(request):
    """GET /api/mail/engagement/?kind=media&ref=15"""
    kind = str(request.GET.get('kind') or '').strip().lower()
    ref = str(request.GET.get('ref') or '').strip()
    if not kind or not ref:
        return Response({'error': 'Give a kind and a ref.'}, status=400)
    s = stats_for(kind, ref)
    s['last_at'] = s['last_at'].isoformat() if s['last_at'] else ''
    return Response(s)
