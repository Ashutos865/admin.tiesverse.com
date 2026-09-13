"""Telling the rest of a piece that the work has been handed over.

A writer finishes a draft, pastes the link on the item, and — until this —
nothing happened. The editor was not told, the board looked unchanged, and the
handover happened in a WhatsApp message or not at all.

The board already notified people when they were *assigned*. It never notified
anybody when the work itself arrived, which is the moment the next person
actually cares about.

Nothing here may break a save. Somebody submitting their draft must succeed
even when the mail server is unreachable — the link is the point, the
notification is the courtesy.
"""
import logging

logger = logging.getLogger(__name__)

# The link fields worth telling people about, and how to say it.
#
# `notes` is deliberately absent: notes are edited constantly while work is in
# progress, and a message for every keystroke-sized edit is how a team learns to
# ignore notifications.
LINK_FIELDS = {
    'doc_url': 'the draft',
    'posting_url': 'the published link',
}


def describe_change(before, after):
    """What changed, in words, or '' when nothing worth announcing did.

    Only a link that was *added or replaced* counts. Clearing one is somebody
    tidying up, not a handover, and does not deserve everybody's attention.
    """
    parts = []
    for field, label in LINK_FIELDS.items():
        old = (before.get(field) or '').strip()
        new = (after.get(field) or '').strip()
        if new and new != old:
            parts.append(f'{"updated" if old else "submitted"} {label}')

    old_extra = before.get('extra_links') or []
    new_extra = after.get('extra_links') or []
    if len(new_extra) > len(old_extra):
        n = len(new_extra) - len(old_extra)
        parts.append(f'added {n} link{"" if n == 1 else "s"}')

    if not parts:
        return ''
    return parts[0] if len(parts) == 1 else ', '.join(parts[:-1]) + ' and ' + parts[-1]


def notify_submission(item, actor_member, actor_name, what):
    """Tell everybody else on this piece that work has been handed over.

    Returns (push_count, mail_count). Never raises.
    """
    pushed = mailed = 0
    try:
        from . import push as _push
        from . import assignment_mail

        audience = [m for m in _push.item_audience(item)
                    if not (actor_member and m.id == actor_member.id)]
        if not audience:
            return 0, 0            # a piece with nobody else on it: nothing to say

        title = item.title or 'Untitled'
        line = f'{actor_name} {what}'

        try:
            pushed = _push.notify_members(
                audience, 'assigned',
                'Work handed over',
                f'{line} · {title}',
                item_id=item.id)
        except Exception as exc:  # noqa: BLE001
            logger.warning('submission push failed for item %s: %s', item.id, exc)

        for m in audience:
            try:
                if _send_one(item, m, actor_name, what):
                    mailed += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning('submission email failed for %s on item %s: %s',
                               getattr(m, 'id', '?'), item.id, exc)
        return pushed, mailed
    except Exception as exc:  # noqa: BLE001 — a notice must never break a save
        logger.warning('submission notification failed for item %s: %s',
                       getattr(item, 'id', '?'), exc)
        return pushed, mailed


def _send_one(item, member, actor_name, what):
    to = (getattr(member, 'candidate_email', '') or '').strip()
    if not to:
        return False

    from django.conf import settings
    from config.email_utils import send_email
    from config.ties_mail_shell import build

    title = item.title or 'Untitled'
    base = (getattr(settings, 'ADMIN_PORTAL_URL', '') or 'https://admin.tiesverse.com').rstrip('/')

    rows = [('Item', title), ('From', actor_name)]
    if getattr(item, 'doc_url', ''):
        rows.append(('Draft', item.doc_url))
    if getattr(item, 'posting_url', ''):
        rows.append(('Published at', item.posting_url))
    if getattr(item, 'release_date', None):
        rows.append(('Release date', item.release_date.strftime('%d %B %Y')))

    html = build(
        kicker='CONTENT CALENDAR',
        title='Work handed over to you',
        greeting=f'Hi {getattr(member, "candidate_name", "") or "there"},',
        paragraphs=[
            f'<strong>{actor_name}</strong> {what} on <strong>{title}</strong>.',
            'It is ready for your part of the work.',
        ],
        rows=rows,
        button='Open the item',
        button_url=f'{base}/content/calendar?item={item.id}',
    )
    return bool(send_email(to, f'Ready for you: {title}', html))
