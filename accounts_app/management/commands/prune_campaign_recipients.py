"""Clear the stored recipient list from campaigns that already finished.

New campaigns clear themselves when they end (`_drop_recipients` in
campaign_jobs). This is the one-off catch-up for campaigns that finished
before that existed, and a safety net if one is ever missed.

What is removed: `job_config['recipients']` only, and only on campaigns whose
status is `done` or `canceled`. Everything else in job_config stays, because
announce.py and clicks.py both query `job_config__event_key`.

What is NOT touched: EmailSendLog. That is the permanent per-recipient record
and is what Send History reads — the list being cleared here is a duplicate of
it, kept only so an interrupted campaign could resume.

Safe to run repeatedly. Run with --dry-run first.
"""
import json
import logging

from django.core.management.base import BaseCommand

from accounts_app.models import EmailCampaign

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Clear stored recipient lists from finished email campaigns.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Show what would be cleared; change nothing.')
        parser.add_argument('--id', type=int, default=0,
                            help='Only this campaign id.')

    def handle(self, *args, **opts):
        dry = opts['dry_run']
        one = opts.get('id') or 0

        qs = EmailCampaign.objects.filter(status__in=('done', 'canceled'))
        if one:
            qs = qs.filter(id=one)

        freed = 0
        touched = 0
        for camp in qs.only('id', 'name', 'status', 'job_config').iterator():
            cfg = camp.job_config or {}
            recips = cfg.get('recipients') or []
            if not recips:
                continue
            size = len(json.dumps(recips))
            freed += size
            touched += 1
            label = (camp.name or '')[:40]
            if dry:
                self.stdout.write(
                    f'[dry] id={camp.id:<5} {camp.status:<9} {len(recips):>5} recipients '
                    f'{size / 1024:>7.0f} KB  {label}')
                continue

            new_cfg = {**cfg, 'recipients': [], 'recipients_cleared': len(recips)}
            # The status filter is repeated in the UPDATE so a campaign that is
            # re-queued between the read and the write is not stripped of the
            # list its resume depends on.
            updated = EmailCampaign.objects.filter(
                id=camp.id, status__in=('done', 'canceled'),
            ).update(job_config=new_cfg)
            if updated:
                self.stdout.write(
                    f'id={camp.id:<5} cleared {len(recips):>5} recipients '
                    f'({size / 1024:.0f} KB)  {label}')
            else:
                self.stdout.write(
                    f'id={camp.id:<5} SKIPPED — status changed while running')

        verb = 'would free' if dry else 'freed'
        self.stdout.write(
            f'\n{touched} campaign(s), {verb} {freed / 1024:.0f} KB')
