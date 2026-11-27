"""Once a webinar is over, forget WHO each sharer brought — keep HOW MANY.

The analytics screen shows a sharer and the people who registered under them.
That list is only useful while the event is being run and followed up. After
the event it is a standing list of one person's contacts sitting in an admin
panel for no ongoing purpose, so it is cleared.

The credit is not cleared. Before the list goes, the totals are banked onto
the sharer's own rows (`referred_archived`), so "Ahalya brought 4" survives
forever while the four names do not.

What is actually deleted: the `utm_content` link on the *referred person's*
registration row — the thread that ties them to whoever shared. Their
registration, payment and every other detail are untouched; they simply stop
being labelled as somebody's referral.

Runs hourly from the scheduler, right behind flip_past_events.
"""
import logging

from django.core.management.base import BaseCommand
from django.db.models import F
from django.utils import timezone

from webinar_app.models import ShareEvent
from webinar_app import turso_client

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'After an event ends, clear who-referred-whom but keep the referral counts.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Show what would be purged; change nothing.')
        parser.add_argument('--event-id', default='',
                            help='Purge one event only (otherwise every past event).')

    def handle(self, *args, **opts):
        dry = opts['dry_run']
        only = (opts.get('event_id') or '').strip()

        if not turso_client.is_configured():
            self.stdout.write('Turso not configured; nothing to do.')
            return

        # Which events are over? `status` is flipped to 'past' by
        # flip_past_events, so this simply follows that decision rather than
        # re-parsing dates and risking a different answer.
        from tiesverse_app.models import EventRegistration
        past = EventRegistration.objects.using('turso_db').filter(status='past')
        if only:
            past = past.filter(id=only)
        # The registrations table keys events by the slug of the title.
        from django.utils.text import slugify
        past_ids = {slugify(e.title or ''): (e.title or '') for e in past}
        if not past_ids:
            self.stdout.write('No past events.')
            return

        purged_events = 0
        for event_id, title in past_ids.items():
            # Anything still carrying a referral link for this event?
            try:
                rows = turso_client.execute(
                    "SELECT utm_content, payment_status FROM registrations "
                    "WHERE event_id=:e AND lower(coalesce(utm_medium,''))='share' "
                    "AND coalesce(utm_content,'') <> ''", {'e': event_id}) or []
            except turso_client.TursoError as exc:
                logger.warning('purge_share_referrals read failed for %s: %s', event_id, exc)
                continue
            if not rows:
                continue

            # Bank the credit before deleting the link that proves it.
            banked = {}
            for r in rows:
                code = (r.get('utm_content') or '').strip().lower()
                if not code:
                    continue
                b = banked.setdefault(code, {'n': 0, 'paid': 0})
                b['n'] += 1
                if str(r.get('payment_status') or '').lower() in ('paid', 'refunded'):
                    b['paid'] += 1

            if dry:
                self.stdout.write(
                    f'[dry] "{title[:44]}" — would clear {len(rows)} referral link(s) '
                    f'across {len(banked)} sharer(s), banking their counts first')
                continue

            for code, b in banked.items():
                # The sharer is identified by the email their share was recorded
                # under. Bank onto every row they have for this event.
                updated = ShareEvent.objects.filter(
                    sharer_email__iexact=code, event_id=event_id,
                    referrals_purged_at__isnull=True,
                ).update(
                    referred_archived=F('referred_archived') + b['n'],
                    referred_paid_archived=F('referred_paid_archived') + b['paid'],
                    referrals_purged_at=timezone.now(),
                )
                if not updated:
                    logger.info('purge: no share rows for %s on %s; credit not banked',
                                code, event_id)

            # Now cut the thread. The registration itself is untouched — only
            # the label saying whose referral it was.
            try:
                turso_client.execute(
                    "UPDATE registrations SET utm_content='' "
                    "WHERE event_id=:e AND lower(coalesce(utm_medium,''))='share'",
                    {'e': event_id})
            except turso_client.TursoError as exc:
                logger.error('purge_share_referrals write failed for %s: %s', event_id, exc)
                continue

            purged_events += 1
            self.stdout.write(
                f'"{title[:44]}" — cleared {len(rows)} referral link(s), '
                f'banked counts for {len(banked)} sharer(s)')

        self.stdout.write(f'done: {purged_events} event(s) purged')
