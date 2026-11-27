"""Content Calendar API.

Three views of one dataset — table, Kanban board and month calendar — so the
board endpoint returns everything a page needs in a single round trip
(items + choice lists + the Content-department member list for the pickers),
mirroring nimble_app's /state/ endpoint.

Access follows career_app.access.get_content_calendar_access:
  full   -> anything
  member -> create, and edit items they are assigned to
  none   -> 403
"""
import re

from django.conf import settings
from django.db.models import Prefetch, Q
from rest_framework import permissions, status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .assignment_teams import assignment_teams
from .models import (
    BOARD_ORDER, CONTENT_TYPE_CHOICES, EFFORT_CHOICES, PLATFORM_OPTIONS,
    PRIORITY_CHOICES, STATUS_CHOICES, ContentItem, ContentCategory,
)
from .serializers import ContentActivitySerializer, ContentItemSerializer, ContentCategorySerializer


def _tier(user):
    """(tier, member). Isolated import so a career_app import cycle can never
    break this module at load time."""
    from career_app import access
    return access.get_content_calendar_access(user)


def _caps(user):
    """Granted Content capabilities. Isolated import and never fatal: a problem
    here must not lock out people whose access does not depend on a grant."""
    try:
        from .content_access import member_capabilities
        return member_capabilities(user)
    except Exception:  # noqa: BLE001
        return set()


class ContentPermission(permissions.BasePermission):
    message = 'You do not have access to the Content Calendar.'

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        tier, _ = _tier(request.user)
        caps = _caps(request.user)
        # 'assignee' (a Social Media / Graphic person on >=1 item) may enter,
        # scoped to their own items by the views - but may not CREATE items:
        # planning the board stays with the Content team. An explicitly
        # granted 'create' capability is the deliberate exception.
        if tier == 'assignee':
            if getattr(view, 'action', None) == 'create':
                return 'create' in caps
            return True
        if tier in ('full', 'member'):
            return True
        # Not in the department at all, but explicitly granted: let them in.
        return bool(caps)

    def has_object_permission(self, request, view, obj):
        tier, member = _tier(request.user)
        if tier == 'full':
            return True
        if request.method in permissions.SAFE_METHODS:
            return True
        caps = _caps(request.user)
        # An explicit grant is what lets somebody edit the whole board; without
        # one a Content member may still edit only the items they are on.
        if request.method == 'DELETE':
            if 'delete' in caps:
                return True
        elif 'edit_all' in caps:
            return True
        # A Content member may edit items they are actually on — not everyone's.
        if member is None:
            return False
        return (obj.content_assignees.filter(pk=member.pk).exists()
                or obj.editor_assignees.filter(pk=member.pk).exists()
                or obj.graphics_assignees.filter(pk=member.pk).exists())


def _member_for(user):
    """The member row behind a signed-in user, or None.

    Used to keep somebody from being emailed about a change they made
    themselves. Isolated import for the same reason _tier does it.
    """
    try:
        from career_app import access
        return access.get_member_for_user(user)
    except Exception:  # noqa: BLE001 — never break a save over this
        return None


def _actor_display(user):
    """How the person who made the change should be named in an email."""
    try:
        return (user.get_full_name() or user.username or user.email or '').strip()
    except Exception:  # noqa: BLE001
        return ''


def _norm_dept(name):
    """'Social Media' / 'social-media' / 'Graphics' → 'socialmedia' / 'graphics'."""
    return re.sub(r'[^a-z]', '', str(name or '').lower())


def picker_departments():
    """The departments the assignee pickers offer — from settings
    (CONTENT_PICKER_DEPARTMENTS, comma-separated), not a literal in code, so
    a renamed department is a one-line config change. Matching ignores
    case, spaces and punctuation, and a plural still matches ('Graphics'
    for 'graphic')."""
    raw = getattr(settings, 'CONTENT_PICKER_DEPARTMENTS', None) or 'Content,Graphic,Graphics,Social Media'
    if isinstance(raw, str):
        raw = raw.split(',')
    return {_norm_dept(x) for x in raw if _norm_dept(x)}


def in_picker_departments(departments):
    wanted = picker_departments()
    for d in (departments or []):
        n = _norm_dept(d)
        if not n:
            continue
        if n in wanted or n.rstrip('s') in wanted or any(w.rstrip('s') == n.rstrip('s') for w in wanted):
            return True
    return False


# Kept for anything that imported the old literal; the live rule is above.
PICKER_DEPARTMENTS = picker_departments()


def _members_qs():
    """Members offered by the assignee pickers.

    Content plus the two teams the editing/graphics/posting tracks were built
    for - before 29 Aug only Content was offered, so leads could not even
    SELECT the designer or the posting person the model expected.
    """
    from accounts_app.account_status import REVOKED_STATUSES
    from career_app.models import OnboardingSubmission
    rows = (OnboardingSubmission.objects
            .filter(status='verified')
            .exclude(account_status__in=REVOKED_STATUSES)
            .only('id', 'candidate_name', 'candidate_email', 'crew_id', 'assigned_departments')
            .order_by('candidate_name'))
    return [r for r in rows if assignment_teams(r.assigned_departments)]


def avatar_map(member_ids):
    """{member_id: avatar_url} for many members in TWO queries, not 2·N.

    Profile pictures live on accounts_app.UserProfile (default DB) while members
    live on turso_db, so the hop is member → MemberAccount.user_id → UserProfile.
    The per-object helper in career_app.serializers does this one member at a
    time, which is fine for a profile page but would be ~50 queries for a board
    of 26 people — hence this batched version.
    """
    ids = [i for i in member_ids if i]
    if not ids:
        return {}
    try:
        from accounts_app.models import UserProfile
        from career_app.models import MemberAccount

        acct = dict(MemberAccount.objects.filter(submission_id__in=ids)
                    .values_list('submission_id', 'user_id'))
        user_ids = [u for u in acct.values() if u]
        if not user_ids:
            return {}
        prof = dict(UserProfile.objects.filter(user_id__in=user_ids)
                    .exclude(avatar_url='')
                    .values_list('user_id', 'avatar_url'))
        return {mid: prof[uid] for mid, uid in acct.items()
                if uid and prof.get(uid)}
    except Exception:  # noqa: BLE001 — a missing picture must never break the board
        return {}


def _member_chip(m, avatars=None):
    return {'id': m.id, 'name': m.candidate_name,
            'email': m.candidate_email, 'crew_id': m.crew_id,
            'avatar_url': (avatars or {}).get(m.id, ''),
            'assignment_teams': assignment_teams(m.assigned_departments)}


class ContentItemViewSet(viewsets.ModelViewSet):
    serializer_class = ContentItemSerializer
    permission_classes = [ContentPermission]

    def get_queryset(self):
        qs = (ContentItem.objects
              .prefetch_related('content_assignees', 'editor_assignees', 'graphics_assignees', 'tasks', 'tasks__assigned_to')
              .select_related('category')
              .all())
        # An assignee-tier visitor sees ONLY the items they are on - not the
        # board, not other teams' work (user's ruling, 29 Aug). An explicit
        # 'edit_all' grant is the way to widen that without changing anyone's
        # department, so it lifts the scoping too: editing a board you cannot
        # see would be useless.
        tier, member = _tier(self.request.user)
        if tier == 'assignee' and member and 'edit_all' not in _caps(self.request.user):
            qs = qs.filter(Q(content_assignees__id=member.id)
                           | Q(editor_assignees__id=member.id)
                           | Q(graphics_assignees__id=member.id)).distinct()
        p = self.request.query_params
        # Archived work stays in the database but leaves the board; ?archived=true
        # is how the Archive view asks for it.
        if p.get('archived') in ('1', 'true', 'yes'):
            qs = qs.filter(archived_at__isnull=False)
        else:
            qs = qs.filter(archived_at__isnull=True)

        if p.get('status'):
            qs = qs.filter(status=p['status'])
        if p.get('brand'):
            qs = qs.filter(brand__iexact=p['brand'])
        if p.get('content_type'):
            qs = qs.filter(content_type=p['content_type'])
        if p.get('platform'):
            qs = qs.filter(platforms__icontains=p['platform'])
        if p.get('assignee'):
            qs = qs.filter(Q(content_assignees__id=p['assignee'])
                           | Q(editor_assignees__id=p['assignee'])
                           | Q(graphics_assignees__id=p['assignee'])).distinct()
        if p.get('mine') in ('1', 'true', 'yes'):
            _, member = _tier(self.request.user)
            if member is not None:
                qs = qs.filter(Q(content_assignees__id=member.id)
                               | Q(editor_assignees__id=member.id)
                               | Q(graphics_assignees__id=member.id)).distinct()
            else:
                qs = qs.none()
        # Calendar range
        if p.get('from'):
            qs = qs.filter(release_date__gte=p['from'])
        if p.get('to'):
            qs = qs.filter(release_date__lte=p['to'])
        if p.get('search'):
            s = p['search']
            qs = qs.filter(Q(title__icontains=s) | Q(brand__icontains=s)
                           | Q(notes__icontains=s))
        return qs

    def perform_create(self, serializer):
        item = serializer.save(
            created_by_admin=self.request.user if self.request.user.is_authenticated else None,
            order=services.next_order(serializer.validated_data.get('status', 'writing')),
        )
        services.log(item, 'created', f'Created “{item.title}”.', self.request.user)
        services.ensure_task(item, self.request.user)

        # Tell everybody put on it. This only fired on update before, so an
        # item created WITH people already assigned — which is the normal way
        # to start one — notified nobody at all. They found out by opening the
        # board, which is exactly what notifications exist to avoid.
        try:
            from . import push as _push
            people = _push.item_audience(item)
            if people:
                _push.notify_members(
                    people, 'assigned',
                    'New work assigned to you',
                    f'{item.title}'
                    + (f' · due {item.release_date:%d %b}' if item.release_date else ''),
                    item_id=item.id, exclude_user_id=self.request.user.id)
                # And by email, to everybody — of 75 members only 7 carry the
                # app, so a push alone told most of the team nothing at all.
                # Somebody with the app gets both: a push is easy to miss, the
                # mail is the record they can come back to.
                from . import assignment_mail
                me = _member_for(self.request.user)
                assignment_mail.notify_assigned(
                    item, people, is_new=True,
                    exclude_member_id=(me.id if me else None),
                    assigned_by=_actor_display(self.request.user))
        except Exception:  # noqa: BLE001 — a notification must never fail a save
            import logging
            logging.getLogger(__name__).warning(
                'assignment notification failed for new item %s', item.id, exc_info=True)

    # No field restriction on the content calendar.
    #
    # A field allow-list briefly lived here, so that somebody on a piece could
    # hand over their work without rewriting the brief. It was wrong for how
    # this team works: on the calendar anybody may be the editor, the writer or
    # the person assigning, often on the same piece, and the roles move around.
    # Deciding centrally which of those someone "is" only got in their way —
    # the whole Content team lost the ability to retitle or reschedule their own
    # work until it was reported.
    #
    # So everyone who can reach the calendar can do everything on it. Who may
    # reach it at all is still decided by ContentPermission and by
    # has_object_permission above, and archiving is still full-tier only.

    def perform_update(self, serializer):
        before = ContentItem.objects.filter(pk=serializer.instance.pk).values(
            'status', 'release_date', 'doc_url', 'posting_url', 'extra_links').first() or {}
        # Who was on it before, so only the people newly added are told. Saving
        # an item for an unrelated reason must not re-notify everybody.
        try:
            from . import push
            was_on = {m.id for m in push.item_audience(serializer.instance)}
        except Exception:  # noqa: BLE001
            was_on = None
        item = serializer.save()

        if was_on is not None:
            try:
                from . import push as _push
                added = [m for m in _push.item_audience(item) if m.id not in was_on]
                if added:
                    _push.notify_members(
                        added, 'assigned',
                        'New work assigned to you',
                        f'{item.title}'
                        + (f' · due {item.release_date:%d %b}' if item.release_date else ''),
                        item_id=item.id, exclude_user_id=self.request.user.id)
                    # Only the people newly put on it, for the same reason the
                    # push is: saving an item for an unrelated reason must not
                    # mail everybody again.
                    from . import assignment_mail
                    me = _member_for(self.request.user)
                    assignment_mail.notify_assigned(
                        item, added, is_new=False,
                        exclude_member_id=(me.id if me else None),
                        assigned_by=_actor_display(self.request.user))
            except Exception:  # noqa: BLE001
                import logging
                logging.getLogger(__name__).warning(
                    'assignment notification failed for item %s', item.id, exc_info=True)

        # A link arriving on the item is the handover: the draft is ready for
        # whoever edits it. Until this, nothing was said — the board looked
        # unchanged and the editor found out in a WhatsApp message, or not at
        # all. Assignment was notified; the work itself never was.
        try:
            from . import submission_mail
            what = submission_mail.describe_change(before, {
                'doc_url': item.doc_url,
                'posting_url': item.posting_url,
                'extra_links': item.extra_links,
            })
            if what:
                actor = _member_for(self.request.user)
                who = _actor_display(self.request.user) or 'Somebody'
                services.log(item, 'updated', f'{who} {what}.', self.request.user)
                submission_mail.notify_submission(item, actor, who, what)
        except Exception:  # noqa: BLE001 — the link is saved either way
            import logging
            logging.getLogger(__name__).warning(
                'submission notice failed for item %s', item.id, exc_info=True)

        if before.get('status') and before['status'] != item.status:
            services.log(item, 'status_changed',
                         f'{before["status"]} → {item.status}.', self.request.user)
        if before.get('release_date') != item.release_date:
            services.log(item, 'rescheduled',
                         f'Release date → {item.release_date or "cleared"}.', self.request.user)

        services.ensure_task(item, self.request.user)
        services.sync_task_status(item, self.request.user)

    def perform_destroy(self, instance):
        title = instance.title
        instance.delete()
        # The row is gone, so the activity trail goes with it (CASCADE); nothing
        # to log against. Task (if any) is left alone — it may have its own life.
        del title


class ContentMoveView(APIView):
    """POST {status, order?} — Kanban drop. Moves a card and reorders its column."""
    permission_classes = [IsAuthenticated, ContentPermission]

    def post(self, request, pk):
        item = ContentItem.objects.filter(pk=pk).first()
        if not item:
            return Response({'error': 'Not found.'}, status=404)
        self.check_object_permissions(request, item)

        new_status = (request.data.get('status') or '').strip()
        if new_status not in dict(STATUS_CHOICES):
            return Response({'error': 'Unknown status.'}, status=400)

        old = item.status
        item.status = new_status
        try:
            item.order = int(request.data.get('order'))
        except (TypeError, ValueError):
            item.order = services.next_order(new_status)
        item.save(update_fields=['status', 'order', 'updated_at'])

        if old != new_status:
            services.log(item, 'status_changed', f'{old} → {new_status}.', request.user)
            services.sync_task_status(item, request.user)
            # Published is the one move worth interrupting people for. Wrapped:
            # the move must stand whether or not a phone can be reached.
            if new_status == 'published':
                try:
                    from . import push
                    push.notify_members(
                        push.item_audience(item), 'published',
                        'Published',
                        f'{item.title} is now published.',
                        item_id=item.id, exclude_user_id=request.user.id)
                except Exception:  # noqa: BLE001
                    import logging
                    logging.getLogger(__name__).warning(
                        'published notification failed for item %s', item.id, exc_info=True)

        # Optional full ordering for the destination column.
        ids = request.data.get('column_ids')
        if isinstance(ids, list) and ids:
            services.reorder_column(new_status, ids)

        item.refresh_from_db()
        return Response(ContentItemSerializer(item).data)


class ContentRescheduleView(APIView):
    """POST {release_date} — calendar drop."""
    permission_classes = [IsAuthenticated, ContentPermission]

    def post(self, request, pk):
        item = ContentItem.objects.filter(pk=pk).first()
        if not item:
            return Response({'error': 'Not found.'}, status=404)
        self.check_object_permissions(request, item)

        new_date = request.data.get('release_date') or None
        old = item.release_date
        item.release_date = new_date
        try:
            item.save(update_fields=['release_date', 'updated_at'])
        except Exception as exc:  # noqa: BLE001 — bad date string
            return Response({'error': f'Invalid date: {exc}'}, status=400)

        services.log(item, 'rescheduled',
                     f'{old or "unscheduled"} → {item.release_date or "cleared"}.',
                     request.user)
        item.refresh_from_db()
        return Response(ContentItemSerializer(item).data)


class ContentActivityView(APIView):
    """GET — the history timeline for one item. POST {text} — a comment on it."""
    permission_classes = [IsAuthenticated, ContentPermission]

    def get(self, request, pk):
        item = ContentItem.objects.filter(pk=pk).first()
        if not item:
            return Response({'error': 'Not found.'}, status=404)
        rows = item.activity.all()[:100]
        return Response({'activity': ContentActivitySerializer(rows, many=True).data})

    def post(self, request, pk):
        """A comment: the 'commented' verb the model always had and nothing
        wrote. Anyone on the calendar may comment on an item they can see;
        an assignee-tier user only on items they are on."""
        item = ContentItem.objects.filter(pk=pk).first()
        if not item:
            return Response({'error': 'Not found.'}, status=404)
        tier, member = _tier(request.user)
        if tier == 'assignee':
            on_it = member is not None and (
                item.content_assignees.filter(pk=member.pk).exists()
                or item.editor_assignees.filter(pk=member.pk).exists()
                or item.graphics_assignees.filter(pk=member.pk).exists())
            if not on_it:
                return Response({'error': 'You can only comment on items you are assigned to.'}, status=403)
        elif tier not in ('full', 'member'):
            return Response({'error': 'You do not have access to the Content Calendar.'}, status=403)
        text = str((request.data or {}).get('text') or '').strip()
        if not text:
            return Response({'error': 'Write something first.'}, status=400)
        row = services.log(item, 'commented', text[:2000], actor=request.user)
        if row is None:
            return Response({'error': 'The comment could not be saved.'}, status=500)
        # Tell the people on this item, on their phones. Wrapped: a comment
        # must save whether or not anybody's phone can be reached.
        try:
            from . import push
            who = getattr(request.user, 'get_full_name', lambda: '')() or request.user.username
            push.notify_members(
                push.item_audience(item), 'comment',
                f'{who} commented',
                f'{item.title}: {text[:90]}',
                item_id=item.id, exclude_user_id=request.user.id)
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger(__name__).warning(
                'comment notification failed for item %s', item.id, exc_info=True)
        return Response({'activity': ContentActivitySerializer(row).data}, status=201)


class WhatsAppStatusView(APIView):
    """GET — is WhatsApp live, and what has it sent?  POST — send a test message.

    Superadmin only: this exposes configuration state and can spend money.
    """
    permission_classes = [IsAuthenticated]

    def _denied(self, request):
        if getattr(request.user, 'is_superuser', False):
            return None
        return Response({'error': 'Only a superadmin can manage WhatsApp.'}, status=403)

    def get(self, request):
        denied = self._denied(request)
        if denied:
            return denied
        from . import whatsapp
        from .models import WhatsAppLog

        rows = WhatsAppLog.objects.select_related('member')[:60]
        return Response({
            'config': whatsapp.config_status(),
            'sent_today': whatsapp.sent_today(),
            'counts': {
                s: WhatsAppLog.objects.filter(status=s).count()
                for s in ('sent', 'skipped', 'failed')
            },
            'log': [{
                'id': r.id,
                'member': getattr(r.member, 'candidate_name', '') if r.member_id else '',
                'to': r.to_number,
                'status': r.status,
                'error': r.error,
                'template': r.template,
                'created_at': r.created_at,
            } for r in rows],
            'members_opted_in': _opt_in_count(),
        })

    def post(self, request):
        denied = self._denied(request)
        if denied:
            return denied
        from . import whatsapp

        to = (request.data.get('to') or '').strip()
        if not to:
            return Response({'error': 'Give a number to test with.'}, status=400)
        row = whatsapp.send_template(
            to,
            getattr(settings, 'WHATSAPP_TEMPLATE_ASSIGNED', 'content_assigned'),
            ['there', 'Test message', 'Content', 'today', 'https://admin.tiesverse.com'],
            actor=request.user,
        )
        return Response({'status': row.status, 'error': row.error, 'wamid': row.wamid},
                        status=200 if row.status == 'sent' else 400)


def _opt_in_count():
    from career_app.models import OnboardingSubmission
    return (OnboardingSubmission.objects
            .filter(notify_whatsapp=True).exclude(whatsapp_number='').count())


class ContentBoardView(APIView):
    """Everything the page needs in one call: items, choices, and members."""
    permission_classes = [IsAuthenticated, ContentPermission]

    def get(self, request):
        tier, member = _tier(request.user)

        qs = (ContentItem.objects
              .prefetch_related('content_assignees', 'editor_assignees', 'graphics_assignees', 'tasks', 'tasks__assigned_to')
              .select_related('category')
              .all())
        # Archived work keeps its record but leaves the board; the Archive view
        # asks for it explicitly with ?archived=true.
        if request.query_params.get('archived') in ('1', 'true', 'yes'):
            qs = qs.filter(archived_at__isnull=False)
        else:
            qs = qs.filter(archived_at__isnull=True)
        caps = _caps(request.user)
        if (request.query_params.get('mine') in ('1', 'true', 'yes')
                or (tier == 'assignee' and 'edit_all' not in caps)) and member:
            qs = qs.filter(Q(content_assignees__id=member.id)
                           | Q(editor_assignees__id=member.id)
                           | Q(graphics_assignees__id=member.id)).distinct()

        # Resolve every avatar the page needs in one batch, then hand the map to
        # the serializer via context so assignee chips render real photos.
        members = _members_qs()
        needed = {m.id for m in members}
        for it in qs:
            needed.update(a.id for a in it.content_assignees.all())
            needed.update(a.id for a in it.editor_assignees.all())
            needed.update(a.id for a in it.graphics_assignees.all())
        avatars = avatar_map(needed)

        items = ContentItemSerializer(qs, many=True, context={'avatars': avatars}).data

        # Brands come from the website's Brand table so the two stay consistent.
        try:
            from tiesverse_app.models import Brand
            brands = list(Brand.objects.filter(is_active=True)
                          .order_by('order', 'name').values_list('name', flat=True))
        except Exception:  # noqa: BLE001
            brands = []

        categories = ContentCategorySerializer(
            ContentCategory.objects.filter(archived=False), many=True).data

        return Response({
            'items': items,
            'categories': categories,
            'archived_count': ContentItem.objects.filter(archived_at__isnull=False).count(),
            'tier': tier,
            # What this person may actually do, so the page can show the same
            # controls the server will accept instead of guessing from `tier`.
            'capabilities': sorted(caps),
            'me': _member_chip(member) if member else None,
            'choices': {
                'statuses': [{'value': v, 'label': l} for v, l in STATUS_CHOICES],
                'board_order': BOARD_ORDER,
                'content_types': [{'value': v, 'label': l} for v, l in CONTENT_TYPE_CHOICES],
                'priorities': [{'value': v, 'label': l} for v, l in PRIORITY_CHOICES],
                'efforts': [{'value': v, 'label': l} for v, l in EFFORT_CHOICES],
                'platforms': PLATFORM_OPTIONS,
                'brands': brands,
            },
            'members': [_member_chip(m, avatars) for m in members],
        })


# ── Categories (brands / projects) ───────────────────────────────────────────
class ContentCategoryViewSet(viewsets.ModelViewSet):
    """Brands and projects. Created inline from the content panel, so this is
    deliberately permissive about who may add one: anyone who can edit content
    can name a project. Deleting is separate and rarer."""
    serializer_class = ContentCategorySerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = ContentCategory.objects.all()
        if self.request.query_params.get('include_archived') != 'true':
            qs = qs.filter(archived=False)
        return qs


class ContentArchiveView(APIView):
    """Archive or restore an item. Archiving keeps the row and its history but
    takes it off the board, which is what "clear the board" should mean; real
    deletion stays a separate, explicit action."""
    permission_classes = [IsAuthenticated, ContentPermission]

    def post(self, request, pk):
        from django.utils import timezone
        # Archiving is board management: full tier, or an explicit 'delete'
        # grant. (Found during the 29 Aug content audit: this view accepted
        # ANY authenticated user.)
        tier, _member = _tier(request.user)
        if tier != 'full' and 'delete' not in _caps(request.user):
            return Response({'error': 'Only the Content team leads can archive items.'},
                            status=403)
        item = ContentItem.objects.filter(pk=pk).first()
        if not item:
            return Response({'error': 'Not found.'}, status=404)
        restore = bool(request.data.get('restore'))
        item.archived_at = None if restore else timezone.now()
        item.save(update_fields=['archived_at'])
        return Response(ContentItemSerializer(item).data)


class ContentPublishMediaView(APIView):
    """Push a finished item's assets to the public Media page.

    Deliberately manual: pressing this is how something reaches the public
    site, so a status change alone can never publish by accident.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        from django.core.cache import cache
        from tiesverse_app.models import MediaPost

        item = ContentItem.objects.filter(pk=pk).first()
        if not item:
            return Response({'error': 'Not found.'}, status=404)
        images = [str(u) for u in (item.assets or []) if u]
        if not images:
            return Response({'error': 'Add at least one image before publishing.'}, status=400)

        tags = []
        if item.category_id and item.category:
            tags.append(item.category.name.upper())
        if item.content_type:
            tags.append(str(item.content_type).upper())

        if item.media_post_id and MediaPost.objects.filter(id=item.media_post_id).exists():
            post = MediaPost.objects.get(id=item.media_post_id)
            post.title, post.tags, post.images = item.title, tags, images
            post.link = item.posting_url or ''
            post.save()
            created = False
        else:
            post = MediaPost.objects.create(
                title=item.title, tags=tags, images=images,
                link=item.posting_url or '', order=0,
            )
            item.media_post_id = post.id
            item.save(update_fields=['media_post_id'])
            created = True

        cache.delete('public_media_feed')
        return Response({'media_post_id': post.id, 'created': created})


# ── Phone notifications (content_app/push.py) ────────────────────────────
# Two small endpoints the phone app calls. Nothing on the website uses them,
# and nothing existing changes because of them.

class PushDeviceView(APIView):
    """The app registering, updating or removing one phone.

    POST   {token, platform?, device_name?, capabilities?}  → remember this phone
    PATCH  {token, prefs: {kind: bool}}      → what this person wants to hear
    DELETE {token}                           → forget it (sign-out)
    """
    permission_classes = [IsAuthenticated]

    def _member(self, request):
        from career_app import access
        return access.get_member_for_user(request.user)

    def get(self, request):
        """What this phone is set to, plus the list of things it can be told."""
        from .models import PushDevice
        from .push import KINDS, enabled
        token = str(request.query_params.get('token') or '').strip()
        device = PushDevice.objects.filter(token=token).first() if token else None
        return Response({
            'enabled': enabled(),
            'registered': bool(device and device.is_active),
            'prefs': (device.prefs if device else {}) or {},
            'kinds': [{'key': k, 'label': l} for k, l in KINDS],
        })

    def post(self, request):
        from django.utils import timezone
        from .models import PushDevice
        token = str(request.data.get('token') or '').strip()
        if not token:
            return Response({'error': 'No device token.'}, status=400)
        member = self._member(request)
        if member is None:
            return Response({'error': 'No member record for this account.'}, status=400)
        from .push import registration_prefs
        try:
            capabilities = registration_prefs(
                {}, request.data.get('capabilities', []),
            )
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)
        # One row per token: a reinstall or a handed-over phone updates the
        # owner rather than leaving the message going to the wrong person.
        device, created = PushDevice.objects.update_or_create(
            token=token,
            defaults={
                'member': member, 'user': request.user, 'is_active': True,
                'platform': str(request.data.get('platform') or 'android')[:20],
                'device_name': str(request.data.get('device_name') or '')[:120],
                'last_used_at': timezone.now(),
            },
        )
        # Capabilities are announced by the native build, never inferred from
        # a token or device name. Registrations from older apps omit this field
        # and therefore keep receiving Firebase's legacy notification payload.
        prefs = dict(device.prefs or {})
        prefs.update(capabilities)
        device.prefs = prefs
        device.save(update_fields=['prefs'])
        # Prove it end to end, once, on the phone that just registered.
        #
        # Registering only means the server has an address. Whether a message
        # actually arrives depends on Firebase and on the handset, and until
        # something is delivered nobody knows. So the first time a phone is
        # seen we send it one notification. If it appears, the whole chain
        # works; if it does not, we know registration succeeded and delivery
        # is what failed — two very different problems.
        #
        # Sent when the app asks for it, not merely when the row is new.
        #
        # Tying this to `created` was wrong twice over. A phone that registered
        # before this code existed could never be confirmed, however many times
        # it reopened the app. And the app was posting the same token twice a
        # second apart, so even a new phone hit the second, non-creating call.
        #
        # The app now asks explicitly (`confirm: true`) when somebody has just
        # turned notifications on. Reopening the app does not ask, so nobody is
        # greeted every launch.
        wants_confirm = bool(request.data.get('confirm'))
        delivered = None
        if created or wants_confirm:
            try:
                from . import push
                sent = push.send_to_member(
                    member, 'assigned', 'Notifications are on',
                    'This phone is set up. You will be told when work needs you.',
                )
                delivered = bool(sent)
            except Exception as exc:  # noqa: BLE001 — never fail a registration
                import logging
                logging.getLogger(__name__).warning('welcome notification failed: %s', exc)
                delivered = False

        return Response({'registered': True, 'id': device.id, 'welcome_sent': delivered})

    def patch(self, request):
        from .models import PushDevice
        from .push import KIND_KEYS
        token = str(request.data.get('token') or '').strip()
        device = PushDevice.objects.filter(token=token).first() if token else None
        if device is None:
            return Response({'error': 'This phone is not registered.'}, status=404)
        prefs = dict(device.prefs or {})
        for k, v in (request.data.get('prefs') or {}).items():
            if k in KIND_KEYS:
                prefs[k] = bool(v)
        device.prefs = prefs
        device.save(update_fields=['prefs'])
        return Response({'prefs': prefs})

    def delete(self, request):
        from .models import PushDevice
        token = str(request.data.get('token') or request.query_params.get('token') or '').strip()
        if token:
            PushDevice.objects.filter(token=token).update(is_active=False)
        return Response(status=204)


class ContentWorkloadView(APIView):
    """Who is assigned how much, split by track.

    One unit per ASSIGNMENT, not per item: a piece with two writers counts as
    two writing assignments, because two people each did the work. Counting
    per item would hide exactly the overload this view exists to show.

    ?range=30|90|year|all  (default all)
    Filtering uses release_date when the item has one and created_at when it
    does not, so an unscheduled idea still lands in a sensible bucket.
    """
    permission_classes = [IsAuthenticated, ContentPermission]

    TRACKS = (
        ('writing', 'content_assignees'),
        ('editing', 'editor_assignees'),
        ('graphics', 'graphics_assignees'),
    )

    def get(self, request):
        from datetime import timedelta
        from django.utils import timezone

        rng = (request.query_params.get('range') or 'all').lower()
        mode = (request.query_params.get('mode') or ('current' if rng == 'current' else 'total')).lower()
        if mode not in ('total', 'current'):
            return Response({'error': 'Invalid workload mode.'}, status=400)
        qs = (ContentItem.objects
              .prefetch_related(*[f for _, f in self.TRACKS])
              .filter(archived_at__isnull=True))
        tier, member = _tier(request.user)
        own_work_only = tier == 'assignee' and member and 'edit_all' not in _caps(request.user)
        if own_work_only:
            qs = qs.filter(Q(content_assignees=member) | Q(editor_assignees=member)
                           | Q(graphics_assignees=member)).distinct()

        since = None
        today = timezone.now().date()
        if rng == '30':
            since = today - timedelta(days=30)
        elif rng == '90':
            since = today - timedelta(days=90)
        elif rng == 'year':
            since = today.replace(month=1, day=1)

        if mode == 'current':
            # Every assigned, non-published piece is still on someone's duty,
            # whether or not its linked task has been started.
            qs = qs.exclude(status='published')
        elif since is not None:
            # An item with no release date is placed by when it was created,
            # so unscheduled work is not silently dropped from the totals.
            qs = qs.filter(
                Q(release_date__gte=since)
                | Q(release_date__isnull=True, created_at__date__gte=since)
            )

        items = list(qs)

        def person_row(m):
            return {
                'id': m.id,
                'name': (m.candidate_name or '').strip() or 'Unnamed',
                'role': ', '.join(
                    str(d).title() for d in (getattr(m, 'assigned_departments', None) or [])
                ) or (getattr(m, 'role_offered', '') or '').strip(),
                'crew_id': (getattr(m, 'crew_id', '') or '').strip(),
                'avatar': '',
                'writing': 0, 'editing': 0, 'graphics': 0,
                'total': 0, 'items': 0,
                'pieces': [],
            }

        # Current mode keeps the active HR roster visible even when nobody has
        # an unpublished assignment. Assignees without wider access see only themselves.
        people = {}
        if mode == 'current':
            roster = [member] if own_work_only else _members_qs()
            people = {m.id: person_row(m) for m in roster}
        # status -> count, so the page can show what state the work is in
        by_status = {}
        items_seen = set()
        touched = {}          # person id -> {item ids}
        pieces = {}           # (person id, item id) -> piece dict
        unassigned = 0

        # One pass over the prefetched rows: counts, distinct items and the
        # unassigned tally all come from the same read.
        for item in items:
            counted_here = False
            for track, field in self.TRACKS:
                for m in getattr(item, field).all():
                    row = people.setdefault(m.id, person_row(m))
                    row[track] += 1
                    row['total'] += 1
                    touched.setdefault(m.id, set()).add(item.id)
                    # What the number is made of, so a person can be opened
                    # and read rather than taken on trust.
                    piece = pieces.setdefault((m.id, item.id), {
                        'id': item.id,
                        'title': item.title or '(untitled)',
                        'status': item.status or '',
                        'content_type': item.content_type or '',
                        'release_date': item.release_date.isoformat() if item.release_date else None,
                        'due_date': item.due_date.isoformat() if item.due_date else None,
                        'roles': [],
                    })
                    if track not in piece['roles']:
                        piece['roles'].append(track)
                    counted_here = True
            if counted_here:
                items_seen.add(item.id)
                s = item.status or 'unknown'
                by_status[s] = by_status.get(s, 0) + 1
            elif mode == 'total':
                # Work nobody is on at all: the gap the totals cannot show.
                unassigned += 1

        # avatar_map does the member -> user -> profile hop in two queries for
        # everyone at once. A member with no picture simply has no entry, and
        # the page falls back to initials.
        avatars = avatar_map(people.keys())
        for pid, row in people.items():
            row['avatar'] = avatars.get(pid, '')

        # Newest first inside each person, so opening someone shows recent work.
        for (pid, _iid), piece in pieces.items():
            people[pid]['pieces'].append(piece)
        for row in people.values():
            row['pieces'].sort(
                key=lambda x: (x['release_date'] or '', x['id']), reverse=True)

        rows = sorted(people.values(), key=lambda r: (-r['total'], r['name'].lower()))

        # Distinct items per person, which is NOT their assignment count: one
        # piece can give the same person two roles, and someone on ten pieces
        # once each is carrying more than someone on two pieces five ways.
        # Built in the same pass as the counts above, from the prefetched rows.
        for r in rows:
            r['items'] = len(touched.get(r['id'], ()))

        totals = {
            'writing': sum(r['writing'] for r in rows),
            'editing': sum(r['editing'] for r in rows),
            'graphics': sum(r['graphics'] for r in rows),
            'people': sum(r['total'] > 0 for r in rows),
            'items': len(items_seen),
        }
        totals['assignments'] = totals['writing'] + totals['editing'] + totals['graphics']

        return Response({
            'mode': mode,
            'range': 'all' if mode == 'current' else rng,
            'rows': rows,
            'totals': totals,
            'by_status': by_status,
            'unassigned': unassigned if mode == 'total' else None,
        })


# ── Portal Access ────────────────────────────────────────────────────────────
class ContentMyAccessView(APIView):
    """What the signed-in person may do, and whether they may grant to others.

    The page calls this first so it can show the right controls without
    guessing, exactly like the Career portal's /my-access/.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from . import content_access
        tier, member = _tier(request.user)
        return Response({
            'tier': tier,
            'capabilities': sorted(content_access.member_capabilities(request.user)),
            'can_grant': content_access.can_grant(request.user),
            'member_id': getattr(member, 'id', None),
        })


class ContentAccessAdminView(APIView):
    """GET: every verified member with their Content capabilities (granters
    only). POST {member_id, capabilities:[...]}: set them (empty = revoke)."""
    permission_classes = [IsAuthenticated]

    def _denied(self, request):
        from . import content_access
        if content_access.can_grant(request.user):
            return None
        return Response(
            {'error': 'Only a superadmin or the Content lead can manage Content Calendar access.'},
            status=403)

    def get(self, request):
        from career_app import access as career_access_mod
        from career_app.models import ContentAccess, MemberAccount, OnboardingSubmission
        from . import content_access
        denied = self._denied(request)
        if denied:
            return denied
        rows = {ca.member_id: (ca.capabilities or []) for ca in ContentAccess.objects.all()}
        linked = set(MemberAccount.objects.exclude(user_id=None)
                     .values_list('submission_id', flat=True))
        members = []
        for m in OnboardingSubmission.objects.filter(status='verified').order_by('candidate_name'):
            in_dept = career_access_mod._in_content_department(m)
            leads = career_access_mod._leads_content(m)
            implied = leads or (m.portal_role or '') in career_access_mod.ORG_WIDE_ROLES
            # Everyone in the department, anyone already granted, and anyone
            # whose role implies access. Not the whole org.
            if not (in_dept or implied or m.id in rows):
                continue
            members.append({
                'id': m.id,
                'name': m.candidate_name or m.candidate_email or f'Member {m.id}',
                'email': m.candidate_email or '',
                'departments': m.assigned_departments or [],
                'role': m.portal_role or '',
                'crew_id': getattr(m, 'crew_id', '') or '',
                'in_content_dept': in_dept,
                # Roles that already hold everything: the switches are shown
                # locked rather than hidden, so it is obvious why.
                'implied': implied,
                'has_login': m.id in linked,
                'capabilities': rows.get(m.id, []),
            })
        needed = {r['id'] for r in members}
        try:
            avatars = avatar_map(needed)
        except Exception:  # noqa: BLE001
            avatars = {}
        for r in members:
            r['avatar_url'] = avatars.get(r['id'], '')
        return Response({
            'members': members,
            'granted_ids': sorted(rows),
            'all_capabilities': [{'key': k, 'label': label}
                                 for k, label in content_access.CAPABILITIES],
        })

    def post(self, request):
        from career_app.models import ContentAccess, DocumentAuditLog, OnboardingSubmission
        from . import content_access
        denied = self._denied(request)
        if denied:
            return denied
        mid = request.data.get('member_id') or request.data.get('member')
        caps = [c for c in (request.data.get('capabilities') or [])
                if c in content_access.CAP_KEYS]
        member = OnboardingSubmission.objects.filter(pk=mid, status='verified').first()
        if not member:
            return Response({'error': 'Member not found.'}, status=404)

        actor = _actor_display(request.user) or 'a lead'
        if caps:
            row, _ = ContentAccess.objects.update_or_create(
                member=member,
                defaults={'capabilities': caps, 'granted_by_user': request.user})
            note = f'Content Calendar access: {", ".join(caps)}'
            result = row.capabilities
        else:
            ContentAccess.objects.filter(member=member).delete()
            note = 'Content Calendar access removed'
            result = []
        # Same audit trail the Career and HR grant pages write, so every
        # access change in the org is readable from one place.
        try:
            DocumentAuditLog.objects.create(
                submission=member, doc_type=DocumentAuditLog.DOC_ACCOUNT_STATUS,
                action=DocumentAuditLog.ACTION_CHANGED,
                performed_by_name=actor, note=note)
        except Exception:  # noqa: BLE001 — the grant must not fail over its log
            pass
        return Response({'member_id': member.id, 'capabilities': result})
