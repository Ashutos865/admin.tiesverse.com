"""Telling somebody by email that work has been assigned to them.

The calendar has always sent a phone notification and nothing else. That was
fine while the app was the plan, but of 75 verified members only 7 have it
installed — so 68 people were assigned work and told nothing at all. They found
out by opening the board, which is the exact thing a notification exists to
prevent.

So everybody gets an email, whether or not they carry the app. Somebody with
the app gets both: a push is easy to miss or swipe away, and the mail is the
record they can come back to.

Nothing here may break a save. Assigning somebody must still succeed when the
mail server is unreachable, when their address is wrong, or when this module
has a bug — every failure is caught and logged, and the caller is never told
about it beyond a count.
"""
import logging

from django.conf import settings

logger = logging.getLogger(__name__)

# Which track a person is on, said the way a person would say it.
TRACK_LABEL = {
    'content_assignees': 'Writing',
    'editor_assignees': 'Editing',
    'graphics_assignees': 'Graphics',
}


def _portal_link(item_id):
    base = (getattr(settings, 'ADMIN_PORTAL_URL', '') or 'https://admin.tiesverse.com').rstrip('/')
    return f'{base}/content/calendar?item={item_id}'


def _tracks_for(item, member):
    """Which parts of this item belong to this person: ['Writing', 'Editing']."""
    out = []
    for field, label in TRACK_LABEL.items():
        try:
            if getattr(item, field).filter(pk=member.pk).exists():
                out.append(label)
        except Exception:  # noqa: BLE001 — a missing track is not worth failing over
            continue
    return out


def _team_line(item, exclude_member_id=None):
    """Who else is on this, and what they are doing.

    Named rather than counted, because the commonest question after "what am I
    doing" is "who is my editor" — and that used to require opening the board
    and knowing where to look.
    """
    parts = []
    for field, label in TRACK_LABEL.items():
        try:
            names = [m.candidate_name or m.candidate_email
                     for m in getattr(item, field).all()
                     if m.id != exclude_member_id]
        except Exception:  # noqa: BLE001
            names = []
        if names:
            parts.append(f'{label}: {", ".join(names)}')
    return ' · '.join(parts)


def send_assignment_email(item, member, tracks=None, is_new=True, assigned_by=''):
    """One person, one email. Returns True when it actually went.

    Never raises.
    """
    try:
        to = (getattr(member, 'candidate_email', '') or '').strip()
        if not to:
            return False

        from config.email_utils import send_email
        from config.ties_mail_shell import build

        name = getattr(member, 'candidate_name', '') or 'there'
        title = getattr(item, 'title', '') or 'Untitled'
        mine = tracks if tracks is not None else _tracks_for(item, member)
        mine_label = ', '.join(mine) if mine else 'On this item'

        rows = [('Item', title)]
        if mine:
            rows.append(('Your part', ', '.join(mine)))
        brand = getattr(getattr(item, 'category', None), 'name', '') or ''
        if brand:
            rows.append(('Project', brand))
        if getattr(item, 'release_date', None):
            rows.append(('Release date', item.release_date.strftime('%d %B %Y')))
        if getattr(item, 'due_date', None):
            rows.append(('Due', item.due_date.strftime('%d %B %Y')))
        others = _team_line(item, exclude_member_id=member.id)
        if others:
            rows.append(('Also on this', others))

        paragraphs = [
            f'You have been put on <strong>{title}</strong>'
            + (f' for <strong>{mine_label.lower()}</strong>.' if mine else '.'),
        ]
        if not is_new:
            paragraphs.append('This item already existed — your part of it has just been set.')
        if getattr(item, 'notes', ''):
            note = str(item.notes).strip()
            if note:
                paragraphs.append(f'Notes from the brief: {note[:400]}')
        paragraphs.append('Open the calendar to see the brief, the links and where it stands.')

        html = build(
            kicker='CONTENT CALENDAR',
            title='New work assigned to you',
            greeting=f'Hi {name},',
            paragraphs=paragraphs,
            rows=rows,
            button='Open the calendar',
            button_url=_portal_link(getattr(item, 'id', '')),
            note=(f'Assigned by {assigned_by}.' if assigned_by else ''),
        )
        subject = f'Assigned to you: {title}'
        return bool(send_email(to, subject, html))
    except Exception as exc:  # noqa: BLE001 — an email must never break a save
        logger.warning('assignment email failed for member %s on item %s: %s',
                       getattr(member, 'id', '?'), getattr(item, 'id', '?'), exc)
        return False


def notify_assigned(item, members, is_new=True, exclude_member_id=None, assigned_by=''):
    """Email everybody newly on this item. Returns how many were reached.

    `exclude_member_id` is the person who made the change: nobody needs an email
    telling them what they just did themselves.
    """
    sent, seen = 0, set()
    for m in members or []:
        if m is None or m.id in seen or m.id == exclude_member_id:
            continue
        seen.add(m.id)
        if send_assignment_email(item, m, is_new=is_new, assigned_by=assigned_by):
            sent += 1
    return sent
