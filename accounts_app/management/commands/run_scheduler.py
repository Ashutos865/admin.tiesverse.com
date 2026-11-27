"""One warm process for every scheduled job, instead of 116 cold starts an hour.

Each cron entry used to spawn a fresh Python that spent ~1.2 s importing
Django before doing, usually, nothing. This command imports Django once and
runs every job on an internal timer, one after another — so the SQLite files
never see two batch writers at once, which is what caused the 16 Aug
"database is locked" incident.

Design notes, learned the hard way or checked deliberately:
  * The server's clock is IST (checked, not assumed) — daily lanes keep the
    exact local times the crontab used, so nothing shifts by 5½ hours.
  * A lane that throws is logged and counted, and the loop continues; five
    consecutive failures send one alert mail (6 h cooldown), because a lane
    that breaks quietly is the BaseCamp story again.
  * Routine output is only logged when it CHANGES: flush_mail_outbox prints
    "checked=0 ..." every run, and 8,640 identical journal lines a day helps
    nobody.
  * On start, interval lanes are staggered a few seconds apart rather than
    all firing at once; daily lanes only ever schedule FORWARD, so a service
    restart never re-runs a job that already ran today.
  * systemd stops with SIGTERM: the handler lets the current lane finish and
    exits between lanes, the same guarantee cron gave a running command.

Testing hooks:  --list shows the lanes;  --once <lane> runs exactly one lane
now and exits (used to verify each lane before the crontab was retired).
"""
import io
import json
import os
import signal
import threading
import time
import traceback
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

# Django pins the process TZ to settings.TIME_ZONE, so datetime.now() is NOT
# the wall clock the old crontab lived in. Daily lanes are computed in IST
# explicitly, or every nightly job would drift by five and a half hours —
# caught by the --once sqlite_maintenance test stamping yesterday's date.
IST = ZoneInfo('Asia/Kolkata')

STATUS_PATH = '/opt/admin/scheduler-status.json'
BACKUP_DIR = '/opt/admin/backups'
BACKUP_KEEP_DAYS = 7
# Off-server copies. Local backups sit on the same disk as the database, so a
# single disk failure loses both — these exist for that case only.
BACKUP_R2_PREFIX = 'db-backups'
BACKUP_R2_KEEP_DAYS = 30
ALERT_AFTER_FAILURES = 5
ALERT_COOLDOWN = 6 * 3600


def _backup_offsite(paths, stamp):
    """Copy tonight's backups to R2 and prune old ones there.

    Local backups live on the same disk as the database they protect, which
    covers an accidental delete but not the disk itself failing. These copies
    are the answer to that, and only that.

    Never raises: a storage outage must not take down the nightly lane, which
    also checkpoints the WAL. The local backup has already been written by the
    time this runs, so a failure here costs the off-site copy, not the backup.
    """
    try:
        from career_app.providers import R2Storage
        r2 = R2Storage()
    except Exception as exc:  # noqa: BLE001 — storage not configured
        return f'offsite skipped: {exc}'

    out = []
    for path in paths:
        key = f'{BACKUP_R2_PREFIX}/{stamp}/{os.path.basename(path)}'
        try:
            # The file object is passed, not its contents: these are 15 MB+ and
            # boto3 streams them (see put_object).
            with open(path, 'rb') as fh:
                r2.put_object(key, fh, 'application/x-sqlite3')
            out.append(f'up:{os.path.basename(path)}')
        except Exception as exc:  # noqa: BLE001
            out.append(f'up FAILED {os.path.basename(path)}: {exc}')

    # Prune remotely too, or this grows without limit (~6.4 GB/year).
    try:
        cutoff = (datetime.now(IST) - timedelta(days=BACKUP_R2_KEEP_DAYS)).strftime('%Y%m%d')
        client = r2.client()
        bucket = os.environ.get('CLOUDFLARE_R2_BUCKET')
        killed = 0
        token = None
        while True:
            kw = {'Bucket': bucket, 'Prefix': f'{BACKUP_R2_PREFIX}/'}
            if token:
                kw['ContinuationToken'] = token
            page = client.list_objects_v2(**kw)
            for obj in page.get('Contents', []):
                parts = obj['Key'].split('/')
                # db-backups/<YYYYMMDD>/<file> — compare the date as a string,
                # which sorts correctly for this format and needs no parsing.
                if len(parts) >= 3 and parts[1].isdigit() and parts[1] < cutoff:
                    client.delete_object(Bucket=bucket, Key=obj['Key'])
                    killed += 1
            if not page.get('IsTruncated'):
                break
            token = page.get('NextContinuationToken')
        if killed:
            out.append(f'pruned {killed} remote')
    except Exception as exc:  # noqa: BLE001
        out.append(f'remote prune skipped: {exc}')
    return ' '.join(out)


def _sqlite_maintenance():
    """Nightly: dated backup of both DBs, copy them off the server, prune, WAL."""
    import sqlite3

    from django.conf import settings
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now(IST).strftime('%Y%m%d')
    out = []
    made = []
    for alias, cfg in settings.DATABASES.items():
        path = cfg.get('NAME')
        if not path or not str(path).endswith('.sqlite3') or not os.path.exists(path):
            continue
        dest = os.path.join(BACKUP_DIR, f'{os.path.basename(path)}.{stamp}')
        src = sqlite3.connect(path)
        dst = sqlite3.connect(dest)
        with dst:
            src.backup(dst)          # consistent even while the app writes
        dst.close(); src.close()
        out.append(f'{alias}->{os.path.getsize(dest)//1024}KB')
        made.append(dest)
        from django.db import connections
        try:
            with connections[alias].cursor() as c:
                c.execute('PRAGMA wal_checkpoint(TRUNCATE);')
                c.execute('PRAGMA optimize;')
        except Exception as exc:  # noqa: BLE001 — maintenance must not break the night
            out.append(f'{alias} pragma skipped: {exc}')
    # Off-server copy happens AFTER the local backups are complete on disk, so
    # a storage failure never leaves a half-written local file behind.
    if made:
        out.append(_backup_offsite(made, stamp))
    cutoff = time.time() - BACKUP_KEEP_DAYS * 86400
    for f in os.listdir(BACKUP_DIR):
        p = os.path.join(BACKUP_DIR, f)
        if os.path.isfile(p) and os.path.getmtime(p) < cutoff:
            os.remove(p)
            out.append(f'pruned {f}')
    return ' '.join(out) or 'nothing to back up'


_steal_state = {'prev': None, 'high_streak': 0, 'last_alert': 0.0}


def _steal_watch():
    """Free substitute for buying dedicated cores: notice when the host
    starts stealing our CPU again and say so, instead of everyone wondering
    why the panel got slow. Alerts when steal stays above 30% for three
    samples in a row (15 minutes), at most once a day."""
    with open('/proc/stat') as f:
        parts = f.readline().split()
    # cpu user nice system idle iowait irq softirq steal ...
    total = sum(int(x) for x in parts[1:9])
    steal = int(parts[8])
    prev = _steal_state['prev']
    _steal_state['prev'] = (total, steal)
    if prev is None:
        return 'first sample'
    dt, ds = total - prev[0], steal - prev[1]
    pct = round(ds * 100.0 / dt, 1) if dt > 0 else 0.0
    if pct >= 30.0:
        _steal_state['high_streak'] += 1
    else:
        _steal_state['high_streak'] = 0
    if (_steal_state['high_streak'] >= 3
            and time.time() - _steal_state['last_alert'] > 86400):
        _steal_state['last_alert'] = time.time()
        try:
            from config.email_utils import send_email
            send_email(
                to='website.ties@gmail.com',
                subject=f'[VPS ALERT] CPU steal is back: {pct}%',
                html_body=(f'<p>The host is taking our CPU again: <b>{pct}%</b> '
                           f'steal, sustained for 15+ minutes. Expect the panel '
                           f'to feel slow while it lasts.</p>'
                           f'<p>This is the condition Task 11 (dedicated-CPU '
                           f'hosting) would remove; nothing on our side is '
                           f'broken and nothing needs restarting.</p>'),
                text_body=f'CPU steal back at {pct}% for 15+ min. Task 11 territory.')
        except Exception:  # noqa: BLE001
            pass
        return f'steal {pct}% - ALERT SENT'
    return f'steal {pct}%'


def _content_calendar_sheet_export():
    from content_app.sheet_sync import export_if_changed

    result = export_if_changed()
    if result['updated']:
        return f"exported {result['rows']} calendar items"
    return ''


class Lane:
    def __init__(self, name, run, interval=None, daily_at=None, args=(), timeout=300):
        self.name = name
        self.run = run                     # command name (str) or callable
        self.interval = interval           # seconds, for interval lanes
        self.daily_at = daily_at           # 'HH:MM' server-local, for daily lanes
        self.args = args
        self.timeout = timeout        # seconds before a run counts as hung
        self.next_due = None
        self.runs = 0
        self.errors = 0
        self.consec_fail = 0
        self.last_alert = 0.0
        self.last_output = None
        self.last_start = ''

    def schedule_first(self, offset):
        if self.interval:
            self.next_due = time.monotonic() + offset
        else:
            self.next_due = self._next_daily()

    def _next_daily(self):
        now = datetime.now(IST)
        h, m = (int(x) for x in self.daily_at.split(':'))
        due = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if due <= now:                      # already passed today -> tomorrow,
            due += timedelta(days=1)        # so a restart never re-runs a day
        return due

    def due(self):
        if self.interval:
            return time.monotonic() >= self.next_due
        return datetime.now(IST) >= self.next_due

    def reschedule(self):
        if self.interval:
            self.next_due = time.monotonic() + self.interval
        else:
            self.next_due = self._next_daily()


LANES = [
    # interval lanes — the old noisy crontab, minus the cold starts
    Lane('flush_mail_outbox', 'flush_mail_outbox', interval=10),
    Lane('reconcile_email_changes', 'reconcile_email_changes', interval=300),
    Lane('send_email_change_notices', 'send_email_change_notices', interval=30),
    Lane('ingest_portal_mail', 'ingest_portal_mail', interval=120),
    Lane('send_custom_webinar_reminders', 'send_webinar_reminders', interval=60, args=('--custom-only',)),
    Lane('send_webinar_reminders', 'send_webinar_reminders', interval=600),
    # Indexed due-job dispatch only; each checkout schedules its own two-hour deadline.
    Lane('send_payment_recovery', 'send_payment_recovery', interval=60, timeout=120),
    # Certificates go out by themselves N hours after a webinar ends.
    Lane('send_webinar_certificates', 'send_webinar_certificates', interval=900, timeout=600),
    Lane('poll_nimble_monitor', 'poll_nimble_monitor', interval=900, timeout=600),
    Lane('prune_nimble_monitor', 'prune_nimble_monitor', interval=3600, timeout=120),
    Lane('content_calendar_sheet_export', _content_calendar_sheet_export, interval=300, timeout=120),
    # Social discovery, metadata and video work run in run_social_worker.
    Lane('flip_past_events', 'flip_past_events', interval=3600),
    # Right behind flip_past_events: once an event is marked past, forget who
    # each sharer brought while keeping how many (purge_share_referrals).
    Lane('purge_share_referrals', 'purge_share_referrals', interval=3600),
    Lane('queue_article_notifications', 'queue_article_notifications', interval=300),
    Lane('notify_subscribers', 'notify_subscribers', interval=3600),
    Lane('autosync_payments', 'autosync_payments', interval=21600, args=('--quiet',), timeout=900),
    Lane('steal_watch', _steal_watch, interval=300, timeout=60),
    # daily lanes — same IST times the crontab used
    Lane('finalize_work_day', 'finalize_work_day', daily_at='00:20'),
    Lane('escalate_overdue_tasks', 'escalate_overdue_tasks', daily_at='00:30'),
    Lane('reconcile_cert_records', 'reconcile_cert_records', daily_at='00:45'),
    Lane('revoke_expired_offboarding', 'revoke_expired_offboarding', daily_at='00:50'),
    # Probation day-10 notices, internship end notices, founder escalations.
    Lane('tenure_alerts', 'tenure_alerts', daily_at='08:30'),
    # After the reminders, so a term that ends today has already had its
    # warning, and a decision made this morning still wins.
    Lane('end_internships', 'end_internships', daily_at='09:00'),
    # 'Due tomorrow' for content items. Sends nothing while notifications
    # are off, so this lane is harmless until they are switched on.
    Lane('content_due_reminders', 'content_due_reminders', daily_at='09:15'),
    # And the other side of it: items that have already slipped. Speaks on day
    # one, then at a week and a fortnight, so a long slip does not become a
    # daily notification people learn to ignore.
    Lane('content_overdue_reminders', 'content_overdue_reminders', daily_at='09:20'),
    Lane('crew_alerts', 'crew_alerts', daily_at='00:55'),
    Lane('iwt_outreach_sync', 'iwt_webinar_outreach', daily_at='01:05', args=('--sync',)),
    Lane('sqlite_maintenance', _sqlite_maintenance, daily_at='02:30', timeout=900),
    Lane('prune_visitor_analytics', 'prune_visitor_analytics', daily_at='02:55', timeout=120),
    Lane('purge_expired_project_chats', 'purge_expired_project_chats', daily_at='03:00'),
    Lane('send_project_deadline_reminders', 'send_project_deadline_reminders', daily_at='09:00'),
    Lane('fetch_exchange_rates', 'fetch_exchange_rates', daily_at='21:30'),
]


class Command(BaseCommand):
    help = 'Run every scheduled job from one warm process (replaces the crontab).'

    def add_arguments(self, parser):
        parser.add_argument('--list', action='store_true', help='Show lanes and exit.')
        parser.add_argument('--once', metavar='LANE', help='Run one lane now and exit.')

    def handle(self, *args, **opts):
        if opts['list']:
            for l in LANES:
                when = f'every {l.interval}s' if l.interval else f'daily {l.daily_at} IST'
                self.stdout.write(f'  {l.name:34s} {when}')
            return
        if opts['once']:
            lane = next((l for l in LANES if l.name == opts['once']), None)
            if not lane:
                self.stderr.write(f'no lane named {opts["once"]!r}')
                return
            out = self._run_lane(lane)
            self.stdout.write(out or '(no output)')
            return

        stopping = {'now': False}

        def _stop(signum, frame):
            stopping['now'] = True          # finish the current lane, then exit
        signal.signal(signal.SIGTERM, _stop)

        for i, lane in enumerate(LANES):
            lane.schedule_first(offset=5 + i * 7)
        self.stdout.write(f'scheduler up: {len(LANES)} lanes')

        # The watchdog closes the one gap sequential lanes open: a lane that
        # HANGS (no exception, just never returns) blocks everything behind
        # it, and nothing would say so. This daemon thread watches the lane
        # currently running and mails once per incident when it overstays
        # its timeout. It never kills anything - killing a thread mid-write
        # is how databases get corrupted; a human decides, with full context.
        self._running = {}                  # {'lane', 'since'} while one runs

        def _watchdog():
            alerted_for = None
            while True:
                time.sleep(15)
                cur = dict(self._running)
                if not cur.get('lane'):
                    alerted_for = None
                    continue
                lane, since = cur['lane'], cur['since']
                overdue = time.monotonic() - since
                # one alert per incident: identity comparison on a fresh tuple
                # is always True, which the hang test caught as triple-firing
                if overdue > lane.timeout and alerted_for != (lane.name, since):
                    alerted_for = (lane.name, since)
                    self.stderr.write(
                        f'[watchdog] {lane.name} running {int(overdue)}s '
                        f'(timeout {lane.timeout}s) - looks HUNG')
                    self._alert_hang(lane, int(overdue))

        threading.Thread(target=_watchdog, daemon=True, name='watchdog').start()

        while not stopping['now']:
            for lane in LANES:
                if stopping['now']:
                    break
                if not lane.due():
                    continue
                lane.reschedule()           # before running: a slow lane must
                self._run_lane(lane)        # not fire again immediately after
            self._write_status()
            time.sleep(2)
        self.stdout.write('scheduler: stopped cleanly')

    # ── internals ────────────────────────────────────────────────────────────
    def _run_lane(self, lane):
        close_old_connections()             # a connection idle for hours is
        lane.last_start = timezone.now().isoformat()
        if not hasattr(self, '_running'):
            self._running = {}
        self._running.update(lane=lane, since=time.monotonic())
        buf = io.StringIO()                 # not one to trust with a query
        try:
            if callable(lane.run):
                output = str(lane.run() or '')
            else:
                call_command(lane.run, *lane.args, stdout=buf, stderr=buf)
                output = buf.getvalue().strip()
            lane.runs += 1
            lane.consec_fail = 0
            if output and output != lane.last_output:
                self.stdout.write(f'[{lane.name}] {output[:400]}')
            lane.last_output = output
            return output
        except Exception:
            lane.errors += 1
            lane.consec_fail += 1
            err = traceback.format_exc()
            self.stderr.write(f'[{lane.name}] FAILED ({lane.consec_fail} in a row)\n{err}')
            if (lane.consec_fail >= ALERT_AFTER_FAILURES
                    and time.time() - lane.last_alert > ALERT_COOLDOWN):
                lane.last_alert = time.time()
                self._alert(lane, err)
            return ''
        finally:
            self._running.update(lane=None, since=None)

    def _alert(self, lane, err):
        try:
            from config.email_utils import send_email
            send_email(
                to='website.ties@gmail.com',
                subject=f'[VPS ALERT] scheduler lane {lane.name} failing',
                html_body=(f'<p>The scheduler lane <b>{lane.name}</b> has failed '
                           f'{lane.consec_fail} times in a row.</p>'
                           f'<pre style="font-size:12px">{err[-2500:]}</pre>'),
                text_body=f'{lane.name} failing repeatedly.\n\n{err[-2500:]}')
        except Exception:  # noqa: BLE001 — alerting must never kill the loop
            self.stderr.write('alert mail could not be sent')

    def _alert_hang(self, lane, seconds):
        try:
            from config.email_utils import send_email
            send_email(
                to='website.ties@gmail.com',
                subject=f'[VPS ALERT] scheduler lane {lane.name} appears HUNG',
                html_body=(f'<p>Lane <b>{lane.name}</b> has been running for '
                           f'<b>{seconds}s</b> (timeout {lane.timeout}s). Lanes behind '
                           f'it are waiting. Nothing was killed automatically.</p>'
                           f'<p>Check: <code>journalctl -u tiesverse-scheduler -n 50</code>; '
                           f'a restart clears it: <code>systemctl restart '
                           f'tiesverse-scheduler</code>.</p>'),
                text_body=f'{lane.name} running {seconds}s (timeout {lane.timeout}s).')
        except Exception:  # noqa: BLE001
            self.stderr.write('hang alert mail could not be sent')

    def _write_status(self):
        try:
            snap = {l.name: {'last_start': l.last_start, 'runs': l.runs,
                             'errors': l.errors,
                             'last_output': (l.last_output or '')[:160]}
                    for l in LANES}
            tmp = STATUS_PATH + '.tmp'
            with open(tmp, 'w') as f:
                json.dump({'written': timezone.now().isoformat(), 'lanes': snap}, f, indent=1)
            os.replace(tmp, STATUS_PATH)
        except Exception:  # noqa: BLE001 — status is a convenience, never a risk
            pass
