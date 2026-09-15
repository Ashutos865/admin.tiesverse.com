"""Content Calendar business logic: task linking, status sync, activity log.

The content board has production stages a generic task does not (Scripting,
Design, Editing…). Rather than force one vocabulary on both, the two statuses are
mapped: a content item's stage implies a task state, and a task moving to Done
implies the content is Published.

Every mutation here is defensive — a failure on the task side must never block a
content save. The content row is the user's work; the task is a convenience.
"""
from .models import (
    ContentActivity, ContentItem, STATUS_CHOICES,
    STATUS_IDEA, STATUS_SCRIPTING, STATUS_DESIGN, STATUS_EDITING,
    STATUS_REVIEW, STATUS_SCHEDULED, STATUS_PUBLISHED,
)

# content stage → task state
CONTENT_TO_TASK = {
    STATUS_IDEA: 'todo',
    STATUS_SCRIPTING: 'todo',
    STATUS_DESIGN: 'in_progress',
    STATUS_EDITING: 'in_progress',
    STATUS_REVIEW: 'review',
    STATUS_SCHEDULED: 'in_progress',
    STATUS_PUBLISHED: 'done',
}

# task state → content stage, used only when the task is moved from the task
# tracker. Deliberately conservative: we never demote a specific stage
# (Editing, Scheduled…) to a vague one, we only react to the decisive moves.
TASK_TO_CONTENT = {
    'done': STATUS_PUBLISHED,
    'review': STATUS_REVIEW,
}


def actor_name(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return 'system'
    return (user.get_full_name() or user.username or 'system')


def log(item, verb, detail='', actor=None):
    """Write one activity row. Never raises — history is not worth a 500."""
    try:
        return ContentActivity.objects.create(
            item=item, verb=verb, detail=detail,
            actor_admin=actor if (actor and actor.is_authenticated) else None,
            actor_name=actor_name(actor),
        )
    except Exception:  # noqa: BLE001
        return None


def assignees_of(item):
    """Everyone working on this item, with the track they are on.

    Returns [(member, 'Content'|'Editing'|'Graphics')]. Somebody on more than
    one track appears once (they only need one task), attributed to the first.
    """
    seen, out = set(), []
    for m in item.content_assignees.all():
        if m.id not in seen:
            seen.add(m.id)
            out.append((m, 'Content'))
    for m in item.editor_assignees.all():
        if m.id not in seen:
            seen.add(m.id)
            out.append((m, 'Editing'))
    for m in item.graphics_assignees.all():
        if m.id not in seen:
            seen.add(m.id)
            out.append((m, 'Graphics'))
    return out


def ensure_task(item, actor=None):
    """Create/update/remove one Task PER ASSIGNEE for this content item.

    `career_app.Task.assigned_to` is a ForeignKey, so a single task can only name
    one person — with three people on a piece of content, one task means two of
    them never see the work. So each assignee gets their own task, all linked
    back to the item through `item.tasks`.

    Idempotent and reconciling: called on every save, it creates tasks for new
    assignees, updates existing ones, and deletes tasks for people who have been
    removed (unless that person already finished, in which case the record of
    their work is kept). Returns the list of live tasks.
    """
    try:
        from career_app.models import Task

        pairs = assignees_of(item)
        want = {m.id: (m, track) for m, track in pairs}

        existing = {t.assigned_to_id: t for t in item.tasks.all() if t.assigned_to_id}

        # Someone was un-assigned: drop their task, unless they already did it.
        for member_id, task in list(existing.items()):
            if member_id not in want:
                if task.status == 'done':
                    item.tasks.remove(task)          # keep the completed record
                else:
                    item.tasks.remove(task)
                    task.delete()
                existing.pop(member_id, None)

        common = {
            'title': item.title[:500],
            'description': (item.notes or '')[:5000],
            'priority': item.priority,
            'status': CONTENT_TO_TASK.get(item.status, 'todo'),
            'due_date': item.due_date,
        }

        live = []
        for member_id, (member, track) in want.items():
            task = existing.get(member_id)
            if task is not None:
                for k, v in common.items():
                    setattr(task, k, v)
                task.assigned_to_department = track
                task.save(update_fields=[*common.keys(), 'assigned_to_department'])
            else:
                task = Task.objects.create(
                    assigned_to=member,
                    assigned_to_department=track,
                    assigned_by_admin=actor if (actor and actor.is_authenticated) else None,
                    **common,
                )
                item.tasks.add(task)
                log(item, 'task_linked',
                    f'Task #{task.id} assigned to {member.candidate_name} ({track}).', actor)
                # Only NEW assignees are notified — re-saving an item must not
                # message everyone again.
                if item.notify_on_assign:
                    try:
                        from . import whatsapp
                        whatsapp.notify_assignment(item, member, track, actor)
                    except Exception:  # noqa: BLE001 — never block the save
                        pass
            live.append(task)

        # `task` stays as the primary pointer so older reads keep working.
        primary = live[0] if live else None
        if (primary.id if primary else None) != item.task_id:
            ContentItem.objects.filter(pk=item.pk).update(task=primary)
            item.task = primary
        return live
    except Exception:  # noqa: BLE001 — task linking must never break a content save
        return []


def sync_task_status(item, actor=None):
    """Push the content stage onto EVERY linked task, not just the first."""
    try:
        want = CONTENT_TO_TASK.get(item.status)
        if not want:
            return
        from django.utils import timezone
        for task in item.tasks.all():
            if task.status == want:
                continue
            task.status = want
            if want == 'done':
                task.completed_at = timezone.now()
                task.progress = 100
                task.save(update_fields=['status', 'completed_at', 'progress'])
            else:
                task.save(update_fields=['status'])
    except Exception:  # noqa: BLE001
        pass


def items_for_task(task_id):
    """Every content item a task belongs to. One Q, see sync_from_task."""
    from django.db.models import Q
    return ContentItem.objects.filter(
        Q(tasks__id=task_id) | Q(task_id=task_id)).distinct()


def set_stage_from_task(task, stage, actor=None):
    """Move the content item to an exact stage, chosen on the task itself.

    `sync_from_task` only reacts to 'done' and 'review', because a task has
    five blunt states and guessing a content stage from them would drag a piece
    backwards — a task saying 'in progress' cannot tell Design from Editing
    from Scheduled. So somebody working on content had to leave the task
    tracker and open the calendar to say where the piece actually was.

    This is the way round that: the stage is named outright rather than
    inferred, so all seven are reachable from the task. The task's own state
    follows via CONTENT_TO_TASK, which keeps the two from contradicting each
    other on the card.

    Publishing is NOT gated on the other assignees here. Choosing 'Published'
    by name is a deliberate act by someone who can see the whole piece, unlike
    'done' on one person's task, which only ever meant "my part is finished".
    """
    try:
        stage = (stage or '').strip()
        if stage not in dict(STATUS_CHOICES):
            return 0
        changed = 0
        for item in items_for_task(task.id):
            if item.status == stage:
                continue
            old = item.status
            item.status = stage
            item.save(update_fields=['status', 'updated_at'])
            log(item, 'status_changed',
                f'{old} → {stage} (from task #{task.id}).', actor)
            changed += 1
            # Keep every sibling task honest about the new stage, the same way
            # a move on the board does.
            sync_task_status(item, actor)
        return changed
    except Exception as exc:  # noqa: BLE001 — never break the caller's task save
        print(f'[content set_stage_from_task] task={task.id}: {exc}')
        return 0


def _first_doc_link(text):
    """The first Google Docs/Drive link in some text, or ''.

    People paste the draft they just wrote into 'What you did'. That link is the
    single most useful thing on the whole card, and it was landing somewhere the
    calendar never read.
    """
    if not text:
        return ''
    import re
    m = re.search(r'https?://(?:docs|drive)\.google\.com/\S+', text)
    return m.group(0).rstrip('.,;)') if m else ''


def sync_progress_from_task(task, actor=None, note=None):
    """Carry a task update onto the content item: the note, and the draft link.

    `ensure_task` copies a piece of work OUT to each assignee, and
    `sync_from_task` brings the decisive status moves back. Neither carried the
    thing people actually write: the update note. Somebody finishes a script,
    pastes the Google Doc into 'What you did', and whoever plans the content
    never learns the draft exists — they see 0% and an untouched card.

    So the note is written to the item's activity feed, where the rest of its
    history already lives, and a Doc link inside it fills `doc_url` when the
    item has none — the field was built for exactly that and was being filled by
    hand, if at all.

    Status is NOT handled here; `sync_from_task` owns that and is deliberately
    conservative about it.
    """
    try:
        note = (note if note is not None else (task.completion_note or '')).strip()
        if not note:
            return 0
        from django.db.models import Q

        changed = 0
        items = ContentItem.objects.filter(
            Q(tasks__id=task.id) | Q(task_id=task.id)).distinct()
        who = actor_name(actor) or 'A member'
        pct = task.progress if task.progress is not None else 0
        line = f'{who} on task #{task.id} ({pct}%): {note}'[:2000]

        for item in items:
            # Don't write the same update twice — a task saved again for some
            # other reason must not repost what it already said.
            #
            # Compared whole, and only against THIS task's own last note. A
            # substring test looked equivalent and was not: posting "Draft:
            # <link>" and later just "<link>" would have silently dropped the
            # second one, because the shorter note sits inside the longer.
            last = (item.activity.filter(verb='commented',
                                         detail__contains=f'task #{task.id} ')
                    .order_by('-created_at').first())
            if last and (last.detail or '') == line:
                continue

            log(item, 'commented', line, actor)
            changed += 1

            # A draft link is worth more than a log line — put it where the
            # calendar shows it. Never overwrite a doc somebody set by hand.
            link = _first_doc_link(note)
            if link and not (item.doc_url or '').strip():
                item.doc_url = link[:1000]
                item.save(update_fields=['doc_url', 'updated_at'])
                log(item, 'updated', f'Draft link set from task #{task.id}.', actor)
        return changed
    except Exception as exc:  # noqa: BLE001 — never break the caller's task save
        print(f'[content sync_progress_from_task] task={task.id}: {exc}')
        return 0


def sync_from_task(task, actor=None):
    """React to a task moved in the task tracker.

    Only the decisive transitions map back, so a content item sitting in
    'Editing' is not dragged backwards by a task that merely says 'in progress'.

    With one task per assignee, a content item is only Published once EVERY
    assignee is done — one person finishing their part does not finish the piece.
    """
    try:
        want = TASK_TO_CONTENT.get(task.status)
        if not want:
            return 0
        from django.db.models import Q

        changed = 0
        # One Q, not two querysets ORed together — combining a .distinct() qs
        # with a plain one raises "Cannot combine a unique query with a
        # non-unique query", which the except below would silently swallow.
        items = ContentItem.objects.filter(
            Q(tasks__id=task.id) | Q(task_id=task.id)).distinct()
        for item in items:
            if item.status == want:
                continue
            if want == STATUS_PUBLISHED:
                # Read the sibling statuses FRESH — `item.tasks.all()` may be a
                # prefetched cache from the queryset above, which would still
                # show the status the moved task had before it was saved.
                pending = (item.tasks.exclude(status='done')
                           .exclude(status='cancelled').count())
                if pending:
                    continue          # somebody else is still working on it
            old = item.status
            item.status = want
            item.save(update_fields=['status', 'updated_at'])
            log(item, 'status_changed', f'{old} → {want} (from task #{task.id}).', actor)
            changed += 1
        return changed
    except Exception as exc:  # noqa: BLE001 — never break the caller's task save
        # Log it: a silent `return 0` here once hid a real query bug for a while.
        print(f'[content sync_from_task] task={task.id}: {exc}')
        return 0


def reorder_column(status, ordered_ids):
    """Persist card order within one Kanban column."""
    for position, pk in enumerate(ordered_ids):
        ContentItem.objects.filter(pk=pk, status=status).update(order=position)


def next_order(status):
    """Position for a card appended to the end of a column."""
    last = (ContentItem.objects.filter(status=status)
            .order_by('-order').values_list('order', flat=True).first())
    return (last or 0) + 1
