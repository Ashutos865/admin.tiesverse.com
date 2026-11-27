"""Webinar-only team work, backed by the existing per-person HQ Task records."""
from datetime import date
from urllib.parse import urlparse

from django.db import transaction
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from career_app import access
from career_app.models import OnboardingSubmission, Task
from tiesverse_app.models import EventRegistration
from .models import WebinarTaskAssignment, WebinarTeamTask
from .webinar_access import _in_portal_dept, _leads_webinar, can_grant, webinar_can


def _team_members():
    return [m for m in OnboardingSubmission.objects.filter(status='verified')
            if _in_portal_dept(m, 'webinar')]


def _allowed(user):
    if not webinar_can(user, 'view', 'webinar'):
        return False
    if user.is_superuser:
        return True
    member = access.get_member_for_user(user)
    return bool(member and member.status == 'verified' and
                (_in_portal_dept(member, 'webinar') or _leads_webinar(member, 'webinar')))


def _manager(user):
    return _allowed(user) and can_grant(user, 'webinar')


def _as_id(raw):
    try:
        result = int(raw)
        return result if result > 0 else None
    except (ValueError, TypeError):
        return None


def _fields(data, *, creating=False):
    """Validate the complete proposed task before any group or HQ task write."""
    allowed = {'title', 'description', 'priority', 'due_date', 'notes', 'links', 'event_id', 'assignee_ids', 'owner_id'}
    extra = set(data) - allowed
    if extra:
        raise ValueError(f'Unknown fields: {", ".join(sorted(extra))}')
    result = {}
    if creating or 'title' in data:
        title = str(data.get('title') or '').strip()
        if not title or len(title) > 500:
            raise ValueError('Enter a task title of at most 500 characters.')
        result['title'] = title
    for key, limit in (('description', 20000), ('notes', 20000)):
        if key in data:
            value = str(data.get(key) or '').strip()
            if len(value) > limit:
                raise ValueError(f'{key} is too long.')
            result[key] = value
    if 'priority' in data:
        if data['priority'] not in ('low', 'medium', 'high', 'urgent'):
            raise ValueError('Choose a valid priority.')
        result['priority'] = data['priority']
    if 'due_date' in data:
        raw = data['due_date']
        if raw in (None, ''):
            result['due_date'] = None
        else:
            try:
                result['due_date'] = date.fromisoformat(raw)
            except (ValueError, TypeError):
                raise ValueError('Use a valid due date (YYYY-MM-DD).') from None
    if 'links' in data:
        links = data['links']
        if not isinstance(links, list) or len(links) > 20:
            raise ValueError('Links must be a list of at most 20 URLs.')
        cleaned = []
        for link in links:
            if not isinstance(link, str) or len(link) > 2048:
                raise ValueError('Each link must be a URL of at most 2048 characters.')
            parsed = urlparse(link.strip())
            if parsed.scheme not in ('http', 'https') or not parsed.netloc:
                raise ValueError('Links must start with http:// or https://.')
            cleaned.append(link.strip())
        result['links'] = cleaned
    if 'event_id' in data:
        raw = data['event_id']
        if raw in (None, ''):
            result['event'] = None
        else:
            event_id = _as_id(raw)
            event = EventRegistration.objects.filter(pk=event_id, kind__iexact='webinar').first()
            if not event:
                raise ValueError('Choose an existing webinar.')
            result['event'] = event
    if creating or 'assignee_ids' in data:
        ids = data.get('assignee_ids')
        if not isinstance(ids, list) or not ids or len(ids) > 50:
            raise ValueError('Choose 1 to 50 Webinar team members.')
        parsed = [_as_id(value) for value in ids]
        if None in parsed or len(set(parsed)) != len(parsed):
            raise ValueError('Choose distinct, valid assignees.')
        members = {m.id: m for m in _team_members()}
        if any(mid not in members for mid in parsed):
            raise ValueError('Assignees must be verified Webinar team members.')
        result['assignees'] = [members[mid] for mid in parsed]
    if 'owner_id' in data:
        owner_id = _as_id(data['owner_id'])
        owner = next((m for m in _team_members() if m.id == owner_id), None)
        if not owner:
            raise ValueError('Owner must be a verified Webinar team member.')
        result['owner'] = owner
    return result


def _payload(group):
    assignments = sorted(group.assignments.all(), key=lambda item: item.id)
    states = [a.task.status for a in assignments]
    if states and 'done' in states and all(s in ('done', 'cancelled') for s in states):
        status = 'done'
    elif states and all(s == 'cancelled' for s in states):
        status = 'cancelled'
    elif 'review' in states:
        status = 'review'
    elif any(s in ('in_progress', 'done') for s in states):
        status = 'in_progress'
    else:
        status = 'todo'
    return {
        'id': group.id, 'title': group.title, 'description': group.description,
        'priority': group.priority, 'due_date': group.due_date,
        'notes': group.notes, 'links': group.links,
        'event_id': group.event_id, 'event_title': group.event.title if group.event else '',
        'owner_id': group.owner_id, 'owner_name': group.owner.candidate_name,
        'created_at': group.created_at, 'updated_at': group.updated_at, 'status': status,
        'assignees': [{'member_id': a.member_id, 'name': a.member.candidate_name,
                       'task_id': a.task_id, 'status': a.task.status,
                       'progress': a.task.progress,
                       'completion_note': a.task.completion_note}
                      for a in assignments],
    }


def _add_assignment(group, member, user):
    task = Task.objects.create(
        title=group.title, description=group.description,
        priority=group.priority, due_date=group.due_date,
        assigned_to=member, assigned_by=access.get_member_for_user(user),
        assigned_by_admin=user,
    )
    WebinarTaskAssignment.objects.create(team_task=group, member=member, task=task)


class WebinarTeamTaskList(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _allowed(request.user):
            return Response({'error': 'Webinar team access required.'}, status=403)
        members = _team_members()
        groups = WebinarTeamTask.objects.select_related('event', 'owner').prefetch_related('assignments__member', 'assignments__task')
        return Response({'tasks': [_payload(group) for group in groups],
                         'members': [{'id': m.id, 'name': m.candidate_name} for m in members],
                         'events': [{'id': e.id, 'title': e.title} for e in
                                    EventRegistration.objects.filter(kind__iexact='webinar').order_by('-id')],
                         'can_manage': _manager(request.user)})

    def post(self, request):
        if not _manager(request.user):
            return Response({'error': 'Only the Webinar lead, co-lead or superadmin can assign tasks.'}, status=403)
        try:
            fields = _fields(request.data, creating=True)
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)
        members = fields.pop('assignees')
        owner = fields.get('owner') or members[0]
        if owner.id not in {member.id for member in members}:
            return Response({'error': 'Owner must also be assigned to the task.'}, status=400)
        fields['owner'] = owner
        with transaction.atomic(using='turso_db'):
            group = WebinarTeamTask.objects.create(**fields, created_by=access.get_member_for_user(request.user))
            for member in members:
                _add_assignment(group, member, request.user)
        return Response(_payload(group), status=201)


class WebinarTeamTaskDetail(APIView):
    permission_classes = [IsAuthenticated]

    def _get(self, request, pk):
        if not _allowed(request.user):
            return None
        return WebinarTeamTask.objects.select_related('event', 'owner').filter(pk=pk).first()

    def get(self, request, pk):
        group = self._get(request, pk)
        return Response(_payload(group)) if group else Response({'error': 'Not found'}, status=404)

    def patch(self, request, pk):
        if not _manager(request.user):
            return Response({'error': 'Only the Webinar lead, co-lead or superadmin can edit tasks.'}, status=403)
        group = self._get(request, pk)
        if not group:
            return Response({'error': 'Not found'}, status=404)
        try:
            fields = _fields(request.data)
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)
        members = fields.pop('assignees', None)
        owner = fields.get('owner', group.owner)
        member_ids = {m.id for m in members} if members is not None else set(
            group.assignments.values_list('member_id', flat=True))
        if owner.id not in member_ids:
            return Response({'error': 'Owner must also be assigned to the task.'}, status=400)
        with transaction.atomic(using='turso_db'):
            group = WebinarTeamTask.objects.select_for_update().get(pk=pk)
            for key, value in fields.items():
                setattr(group, key, value)
            group.save()
            current = {a.member_id: a for a in group.assignments.all()}
            if members is not None:
                desired = {m.id: m for m in members}
                for mid, assignment in current.items():
                    if mid not in desired:
                        task = assignment.task
                        assignment.delete()
                        task.delete()
                for mid, member in desired.items():
                    if mid not in current:
                        _add_assignment(group, member, request.user)
            for assignment in group.assignments.select_related('task'):
                Task.objects.filter(pk=assignment.task_id).update(
                    title=group.title, description=group.description,
                    priority=group.priority, due_date=group.due_date)
        return Response(_payload(group))

    def delete(self, request, pk):
        if not _manager(request.user):
            return Response({'error': 'Only the Webinar lead, co-lead or superadmin can delete tasks.'}, status=403)
        group = self._get(request, pk)
        if not group:
            return Response({'error': 'Not found'}, status=404)
        with transaction.atomic(using='turso_db'):
            task_ids = list(group.assignments.values_list('task_id', flat=True))
            group.delete()
            Task.objects.filter(pk__in=task_ids).delete()
        return Response(status=204)


class WebinarAssignmentDetail(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk, member_id):
        if not _allowed(request.user):
            return Response({'error': 'Webinar team access required.'}, status=403)
        assignment = WebinarTaskAssignment.objects.select_related('task', 'team_task').filter(
            team_task_id=pk, member_id=member_id).first()
        if not assignment:
            return Response({'error': 'Not found'}, status=404)
        mine = access.get_member_for_user(request.user)
        if not _manager(request.user) and (not mine or mine.id != member_id):
            return Response({'error': 'You can update only your own task.'}, status=403)
        if not set(request.data).issubset({'status', 'progress', 'completion_note'}):
            return Response({'error': 'Only status, progress and completion note can be updated here.'}, status=400)
        task = assignment.task
        try:
            progress = int(request.data.get('progress', task.progress))
        except (TypeError, ValueError):
            return Response({'error': 'Progress must be a number.'}, status=400)
        if not 0 <= progress <= 100:
            return Response({'error': 'Progress must be between 0 and 100.'}, status=400)
        status = request.data.get('status', task.status)
        if 'progress' in request.data and 'status' not in request.data:
            status = 'done' if progress == 100 else 'todo' if progress == 0 else 'in_progress'
        if status not in ('todo', 'in_progress', 'review', 'done', 'cancelled'):
            return Response({'error': 'Invalid status.'}, status=400)
        note = request.data.get('completion_note', task.completion_note)
        if not isinstance(note, str) or len(note) > 20000:
            return Response({'error': 'Completion note is too long.'}, status=400)
        with transaction.atomic(using='turso_db'):
            task.status = status
            task.progress = (100 if status == 'done' else 0 if status == 'todo'
                             else max(1, min(progress, 99)) if status in ('in_progress', 'review')
                             else progress)
            task.completion_note = note
            task.completed_at = timezone.now() if status == 'done' else None
            task.save(update_fields=['status', 'progress', 'completion_note', 'completed_at'])
        return Response(_payload(assignment.team_task))
