"""Keep a webinar's Meet event and its registrants in step with its listing.

Editing the date or time in the Details tab is the single source of truth. When
it changes we patch the existing Google Calendar event (same Meet link, so a
link anyone already saved keeps working), realign the stored meeting_start, and
email the people who are actually coming.

Kept out of views.py so the reschedule rules live in one readable place.
"""
import logging

logger = logging.getLogger(__name__)

# Who hears about a moved session. A free webinar has no payment step, so its
# registrants count as confirmed; a paid one only notifies people who paid,
# since an unpaid registration is an abandoned checkout, not a commitment.
UPDATE_TEMPLATE = 'webinar_updated'


def schedule_fields_changed(before, after):
    """Did the actual schedule change, rather than just its display wording?"""
    if str(before.get('time_tz') or '').strip() != str(after.get('time_tz') or '').strip():
        return True
    if before.get('start_date') or after.get('start_date'):
        return (before.get('start_date') != after.get('start_date')
                or before.get('end_date') != after.get('end_date'))
    return str(before.get('date') or '').strip() != str(after.get('date') or '').strip()


def sync_meeting_time(event):
    """Move the Google Calendar event to match the listing's date/time.

    Returns (moved, new_start_iso). `moved` is False when there is no meeting
    yet, the date cannot be parsed, or Google refuses — none of which should
    block the save that triggered this.
    """
    from config import google_calendar
    from .joining_email import IST, event_start

    new_start = event_start(event)
    if new_start is None:
        return False, ''
    # Calendar accepts a local clock plus Asia/Kolkata. Store the same aware
    # instant; project TIME_ZONE is UTC, but the event form's clock is IST.
    new_start = new_start.astimezone(IST)
    start_iso = new_start.strftime('%Y-%m-%dT%H:%M')

    # Keep the stored meeting timestamp aligned with the structured listing
    # so the site, calendar, and reminders describe the same instant.
    if event.meeting_start != new_start:
        event.meeting_start = new_start
        event.save(update_fields=['meeting_start'])

    if not event.calendar_event_id:
        return False, start_iso

    try:
        res = google_calendar.reschedule_event(
            event_id=event.calendar_event_id,
            start_iso=start_iso,
            duration_min=event.meeting_duration_min or 60,
            send_updates='all',      # Google emails its own invitees too
        )
    except Exception as exc:  # noqa: BLE001 — a calendar hiccup must not lose the edit
        logger.warning('reschedule_event failed for event %s: %s', event.id, exc)
        return False, start_iso
    return bool(res), start_iso


def notify_registrants(event, request=None):
    """Email confirmed registrants that the timing moved. Returns the count."""
    from django.utils.text import slugify

    from config.email_utils import send_email
    from .event_email import sender_for_kind, render_event_email
    from .join import join_page_url
    from .joining_email import event_labels

    from .views import _has_paid, _load_event_registrants

    rows = _load_event_registrants(slugify(event.title or ''), 'all')
    audience = [r for r in rows if _has_paid(r)]
    if not audience:
        return 0

    sent = 0
    date_label, time_label, _ = event_labels(event)
    for row in audience:
        to = str(row.get('email') or '').strip()
        if not to:
            continue
        name = str(row.get('name') or 'there')
        body = render_event_email(
            event_title=event.title, heading='The timing has changed', name=name,
            message='Please note the new date and time. Your existing joining page still works.',
            date=date_label, time=time_label,
            button_label='Open your joining page',
            button_url=join_page_url(event) if event.meeting_link else event.register_url,
            eyebrow='WORKSHOP' if event.kind == 'workshop' else 'WEBINAR',
        )
        try:
            # force=True: a schedule change is an explicit, time-critical action,
            # not marketing — it goes out even if broadcasts are switched off.
            if send_email(to, f'Updated timing for {event.title}', body,
                          from_email=sender_for_kind(event.kind), enabled=True):
                sent += 1
        except Exception as exc:  # noqa: BLE001 — one bad address must not stop the rest
            logger.warning('webinar_updated mail to %s failed: %s', to, exc)
    return sent


def handle_schedule_change(event, request=None):
    """Full reschedule: move the calendar, then tell the people coming."""
    moved, start_iso = sync_meeting_time(event)
    notified = notify_registrants(event, request=request)
    logger.info('Webinar %s rescheduled to %s (calendar moved=%s, %s notified)',
                event.id, start_iso, moved, notified)
    return {'calendar_moved': moved, 'notified': notified, 'start': start_iso}
