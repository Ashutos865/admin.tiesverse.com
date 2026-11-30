from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied
from django.db.models import Q
from rest_framework.permissions import DjangoModelPermissions, IsAuthenticated
from .models import (
    Department, Event, EventSpeaker, EventRegistration,
    TeamMember, TeamMemberSocial, WebinarListing, TechProduct, Brand, MediaPost,
)
from .serializers import (
    DepartmentSerializer, EventSerializer, EventSpeakerSerializer,
    EventRegistrationSerializer, TeamMemberSerializer, TeamMemberSocialSerializer,
    WebinarListingSerializer, TechProductSerializer, BrandSerializer, MediaPostSerializer,
)
from . import supabase_sync
from webinar_app.webinar_access import (
    EventSpeakerPermission, EventRegistrationPermission, EventPermission, allowed_portal_kinds,
)


class StaffModelPermissions(DjangoModelPermissions):
    perms_map = {
        'GET':    ['%(app_label)s.view_%(model_name)s'],
        'OPTIONS': [], 'HEAD': [],
        'POST':   ['%(app_label)s.add_%(model_name)s'],
        'PUT':    ['%(app_label)s.change_%(model_name)s'],
        'PATCH':  ['%(app_label)s.change_%(model_name)s'],
        'DELETE': ['%(app_label)s.delete_%(model_name)s'],
    }


class SupabaseSyncMixin:
    """After every write, mirror the change to Supabase."""
    def perform_create(self, serializer):
        instance = serializer.save()
        supabase_sync.upsert(instance)

    def perform_update(self, serializer):
        instance = serializer.save()
        supabase_sync.upsert(instance)

    def perform_destroy(self, instance):
        supabase_sync.delete(instance)
        instance.delete()


class DepartmentViewSet(SupabaseSyncMixin, viewsets.ModelViewSet):
    queryset = Department.objects.all().order_by('-created_at')
    serializer_class = DepartmentSerializer
    permission_classes = [IsAuthenticated, StaffModelPermissions]


class EventViewSet(SupabaseSyncMixin, viewsets.ModelViewSet):
    queryset = Event.objects.all().order_by('date')
    serializer_class = EventSerializer
    # Webinar capability OR model permission: the Coupons screen and the
    # webinar dashboard both read this, and gated on model permissions alone
    # they 403'd for every member granted portal access.
    permission_classes = [IsAuthenticated, EventPermission]

    def perform_create(self, serializer):
        instance = serializer.save(created_by_email=(self.request.user.email or '').strip())
        supabase_sync.upsert(instance)


def _sync_listing_speakers(ev):
    """Keep the listing's speaker line in step with the event's speakers.

    Every speaker has the same standing — the listing shows them all,
    joined ("A, B & C"). The image slot is single, so the first speaker
    with a photo fills it; that is a display constraint, not a rank.
    """
    names = list(ev.guests.order_by('created_at').values_list('name', flat=True))
    ev.host = (', '.join(names[:-1]) + ' & ' + names[-1]) if len(names) > 1 else (names[0] if names else '')
    ev.host_image_url = ev.guests.exclude(photo_url='').order_by('created_at') \
                          .values_list('photo_url', flat=True).first() or ''
    ev.save(update_fields=['host', 'host_image_url'])
    supabase_sync.upsert(ev)


class EventSpeakerViewSet(SupabaseSyncMixin, viewsets.ModelViewSet):
    queryset = EventSpeaker.objects.all().order_by('-created_at')
    serializer_class = EventSpeakerSerializer
    # Accepts the webinar 'manage_speakers' capability as well as the Django
    # model permission: this is the endpoint behind the webinar screen's Guest
    # Speaker tab, so a grant made there has to actually work here.
    permission_classes = [EventSpeakerPermission]

    def _legacy_editor(self, action):
        user = self.request.user
        # A superuser has portal access by definition, but can also manage
        # legacy/global speakers that are not attached to a hosted session.
        return bool(user.is_active and user.is_superuser) or (
            not allowed_portal_kinds(user, 'view')
            and user.has_perm(f'tiesverse_app.{action}_eventspeaker'))

    def get_queryset(self):
        qs = super().get_queryset()
        cap = 'view' if self.request.method in ('GET', 'HEAD') else 'manage_speakers'
        kinds = allowed_portal_kinds(self.request.user, cap)
        if kinds and not self.request.user.is_superuser:
            qs = qs.filter(event__kind__in=kinds)
        elif not self._legacy_editor('view' if self.request.method in ('GET', 'HEAD') else
                                     'delete' if self.request.method == 'DELETE' else 'change'):
            qs = qs.none()
        event_id = self.request.query_params.get('event')
        if event_id:
            # Oldest first: the first speaker added is the host.
            qs = qs.filter(event_id=event_id).order_by('created_at')
        return qs

    def perform_create(self, serializer):
        event = serializer.validated_data.get('event')
        if event and event.kind not in allowed_portal_kinds(self.request.user, 'manage_speakers') and not self._legacy_editor('add'):
            raise PermissionDenied('You cannot add a speaker to another portal.')
        if not event and not self._legacy_editor('add'):
            raise PermissionDenied('A hosted session is required.')
        # A guest of an upcoming webinar stays off the website until it ends;
        # a global guest (no event) or one added to a past event goes live now.
        instance = serializer.save()
        if instance.event and instance.event.status == 'upcoming':
            if instance.published:
                instance.published = False
                instance.save(update_fields=['published'])
        supabase_sync.upsert(instance)
        if instance.event:
            _sync_listing_speakers(instance.event)

    def perform_update(self, serializer):
        current = serializer.instance.event
        target = serializer.validated_data.get('event', current)
        permitted = allowed_portal_kinds(self.request.user, 'manage_speakers')
        if not self._legacy_editor('change') and any(event and event.kind not in permitted for event in (current, target)):
            raise PermissionDenied('You cannot edit a speaker in another portal.')
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        if instance.event and instance.event.kind not in allowed_portal_kinds(self.request.user, 'manage_speakers') and not self._legacy_editor('delete'):
            raise PermissionDenied('You cannot remove a speaker in another portal.')
        ev = instance.event
        supabase_sync.delete(instance)
        instance.delete()
        if ev:
            _sync_listing_speakers(ev)


class EventRegistrationViewSet(SupabaseSyncMixin, viewsets.ModelViewSet):
    queryset = EventRegistration.objects.all().order_by('-start_date', '-created_at')
    serializer_class = EventRegistrationSerializer
    # Webinar capability OR model permission — see EventRegistrationPermission.
    # Gated purely on model permissions, this endpoint 403'd every member who
    # had been granted portal access, so the Webinars & Workshops screen showed
    # "No webinars yet" instead of the listings.
    permission_classes = [IsAuthenticated, EventRegistrationPermission]

    def _legacy_editor(self, codename):
        # Site editors without an event-portal grant still maintain public
        # landing-page listings through their existing model permission.
        user = self.request.user
        return (not allowed_portal_kinds(user, 'view')
                and user.has_perm(f'tiesverse_app.{codename}_eventregistration'))

    def get_queryset(self):
        kinds = allowed_portal_kinds(self.request.user, 'view' if self.request.method in ('GET', 'HEAD') else 'edit_event')
        if not kinds:
            # Landing-page editors may have legacy model permissions without a
            # portal membership. Keep their existing editorial workflow.
            action = ('view' if self.request.method in ('GET', 'HEAD') else
                      'delete' if self.request.method == 'DELETE' else 'change')
            if self._legacy_editor(action):
                return super().get_queryset()
        return super().get_queryset().filter(kind__in=kinds)

    def perform_create(self, serializer):
        kind = str(serializer.validated_data.get('kind') or '').lower()
        if kind not in allowed_portal_kinds(self.request.user, 'edit_event') and not self._legacy_editor('add'):
            raise PermissionDenied('You cannot create a listing in this portal.')
        instance = serializer.save(created_by_email=(self.request.user.email or '').strip())
        supabase_sync.upsert(instance)

    def perform_update(self, serializer):
        original_kind = serializer.instance.kind
        new_kind = serializer.validated_data.get('kind', original_kind)
        if not self._legacy_editor('change') and (
                original_kind not in allowed_portal_kinds(self.request.user, 'edit_event')
                or new_kind not in allowed_portal_kinds(self.request.user, 'edit_event')):
            raise PermissionDenied('You cannot move or edit a listing in another portal.')
        was_upcoming = serializer.instance.status == 'upcoming'
        before = {'date': serializer.instance.date, 'time_tz': serializer.instance.time_tz,
                  'start_date': serializer.instance.start_date, 'end_date': serializer.instance.end_date}
        instance = serializer.save()
        supabase_sync.upsert(instance)
        # Marking an event past by hand publishes its guests, same as the cron.
        if was_upcoming and instance.status == 'past':
            from .guests import publish_event_guests
            publish_event_guests(instance)
        # A moved session has to move everywhere: the Google Calendar event (same
        # Meet link), the stored start the site reads, and the inboxes of people
        # who already registered. Failures here are logged, never fatal — the
        # edit itself is already saved.
        after = {'date': instance.date, 'time_tz': instance.time_tz,
                 'start_date': instance.start_date, 'end_date': instance.end_date}
        from webinar_app.reschedule import handle_schedule_change, schedule_fields_changed
        if schedule_fields_changed(before, after):
            try:
                self._reschedule_result = handle_schedule_change(instance, request=self.request)
            except Exception:  # noqa: BLE001
                import logging
                logging.getLogger(__name__).exception('Webinar reschedule follow-up failed')

    def perform_destroy(self, instance):
        if instance.kind not in allowed_portal_kinds(self.request.user, 'edit_event') and not self._legacy_editor('delete'):
            raise PermissionDenied('You cannot delete a listing in another portal.')
        super().perform_destroy(instance)


class TeamMemberViewSet(SupabaseSyncMixin, viewsets.ModelViewSet):
    queryset = TeamMember.objects.all().order_by('display_order')
    serializer_class = TeamMemberSerializer
    permission_classes = [IsAuthenticated, StaffModelPermissions]


class TeamMemberSocialViewSet(SupabaseSyncMixin, viewsets.ModelViewSet):
    queryset = TeamMemberSocial.objects.all().order_by('-created_at')
    serializer_class = TeamMemberSocialSerializer
    permission_classes = [IsAuthenticated, StaffModelPermissions]


class WebinarListingViewSet(SupabaseSyncMixin, viewsets.ModelViewSet):
    queryset = WebinarListing.objects.all().order_by('-date')
    serializer_class = WebinarListingSerializer
    permission_classes = [IsAuthenticated, StaffModelPermissions]


class TechProductViewSet(viewsets.ModelViewSet):
    """Admin CRUD for the website's Technology-section products."""
    queryset = TechProduct.objects.all().order_by('order', 'id')
    serializer_class = TechProductSerializer
    permission_classes = [IsAuthenticated]


class BrandViewSet(viewsets.ModelViewSet):
    """Admin CRUD for the website's 'mastheads' brands."""
    queryset = Brand.objects.all().order_by('order', 'id')
    serializer_class = BrandSerializer
    permission_classes = [IsAuthenticated]


# ── Website image slots (per-slot manual override / auto toggle) ───────────────
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from django.core.cache import cache
from .models import SiteImage
from .site_image_slots import SLOTS, SLOT_KEYS


def _can_manage_site(user):
    """Org-wide staff (superuser / HR / admin / advisory) may edit site content."""
    if getattr(user, 'is_superuser', False):
        return True
    from career_app.access import get_access_scope
    return get_access_scope(user)[0] == 'all'


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def site_images_admin(request):
    """GET: the full slot catalog merged with any stored overrides.
    POST {key, image_url?, mode?}: set a slot's image / mode."""
    if request.method == 'GET':
        stored = {s.key: s for s in SiteImage.objects.all()}
        rows = [{
            **slot,
            'image_url': (stored[slot['key']].image_url if slot['key'] in stored else ''),
            'mode': (stored[slot['key']].mode if slot['key'] in stored else 'manual'),
        } for slot in SLOTS]
        return Response({'slots': rows})

    if not _can_manage_site(request.user):   # writes = org-wide staff only
        return Response({'error': 'Only staff can manage website images.'}, status=403)
    key = str(request.data.get('key') or '').strip()
    if key not in SLOT_KEYS:
        return Response({'error': 'Unknown slot.'}, status=400)
    defaults = {}
    if 'image_url' in request.data:
        defaults['image_url'] = str(request.data.get('image_url') or '')
    if 'mode' in request.data:
        defaults['mode'] = 'auto' if request.data.get('mode') == 'auto' else 'manual'
    si, _ = SiteImage.objects.update_or_create(key=key, defaults=defaults)
    cache.delete('public_site_images')   # push the change to the website promptly
    return Response({'key': si.key, 'image_url': si.image_url, 'mode': si.mode})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def site_image_upload(request):
    """Upload a website image → WebP → Cloudflare R2 → return the public proxy URL."""
    if not _can_manage_site(request.user):   # writes = org-wide staff only
        return Response({'error': 'Only staff can manage website images.'}, status=403)
    key = str(request.data.get('key') or '').strip()
    if key not in SLOT_KEYS:
        return Response({'error': 'Unknown slot.'}, status=400)
    f = request.FILES.get('file')
    if not f:
        return Response({'error': 'No file provided.'}, status=400)
    from .media_views import to_webp
    from career_app.providers import R2Storage
    from django.utils import timezone
    try:
        webp = to_webp(f).read()
    except Exception:  # noqa: BLE001 — fall back to the original bytes
        f.seek(0)
        webp = f.read()
    try:
        R2Storage().put_object(f'site-images/{key}.webp', webp, 'image/webp')
    except Exception as e:  # noqa: BLE001
        return Response({'error': f'R2 upload failed: {e}'}, status=502)
    # Cache-busting version so the browser picks up the new image immediately.
    ts = int(timezone.now().timestamp())
    # `.webp` rather than a trailing slash: Cloudflare caches by file
    # extension, and the extensionless form was never edge-cached
    # (cf-cache-status: DYNAMIC), so every visitor reached this server.
    url = request.build_absolute_uri(f'/api/public/site-image/{key}.webp') + f'?v={ts}'
    SiteImage.objects.update_or_create(key=key, defaults={'image_url': url, 'mode': 'manual'})
    cache.delete('public_site_images')
    return Response({'image_url': url})


class MediaPostViewSet(viewsets.ModelViewSet):
    """Image posts for the website's Media showcase. No Supabase mirror: the
    site reads these straight from the public feed."""
    queryset = MediaPost.objects.all()
    serializer_class = MediaPostSerializer
    permission_classes = [IsAuthenticated, StaffModelPermissions]

    def perform_create(self, serializer):
        serializer.save()
        self._bust()

    def perform_update(self, serializer):
        serializer.save()
        self._bust()

    def perform_destroy(self, instance):
        instance.delete()
        self._bust()

    @staticmethod
    def _bust():
        # The public feed caches for 2 minutes; edits should show now.
        from django.core.cache import cache
        cache.delete('public_media_feed')
