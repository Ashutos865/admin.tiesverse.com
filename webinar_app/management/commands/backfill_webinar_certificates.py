"""Bring every webinar certificate on record under the one set of rules.

Before the inline and queued paths were unified, the worker filed webinar
certificates as source_type 'campaign' with subject 'Certificate', the person's
job role as position, and no event at all — so the verify page said
"Certificate · College Student" and the re-send rule (which only looked at
'webinar' rows) could not find them and would have minted second numbers.

This re-files those rows as webinar certificates of their event (keeping the
printed number untouched), fills the event into rows that lack it, and puts the
number on the registration row. Idempotent; --dry-run shows the plan only.

    manage.py backfill_webinar_certificates [--dry-run]
"""
import json
from datetime import datetime, timezone

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Re-file worker-issued webinar certificates as webinar certificates of their event.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **opts):
        from webinar_app import turso_client as tc
        from webinar_app import certificates as wc
        from webinar_app.turso_client import store_registration_certificate
        dry = bool(opts.get('dry_run'))
        if not tc.is_configured():
            self.stdout.write('Turso is not configured; nothing to do.')
            return
        tc.setup_tables()
        rows = tc.execute(
            """SELECT id, certificate_id, source_type, source_ref, person_name, person_email,
                      subject_title, template_id, template_name, data_json, created_at
               FROM certificate_records WHERE source_type IN ('webinar', 'campaign')
               ORDER BY created_at ASC""", {}) or []
        existing_refs = {(r['source_type'], r['source_ref'], str(r.get('template_id') or '')) for r in rows}
        refiled = filled = written = skipped = 0
        for r in rows:
            try:
                data = json.loads(r.get('data_json') or '{}') or {}
            except Exception:  # noqa: BLE001
                data = {}
            title = wc.record_event_title(r)
            ev = wc.find_event('', title) if title else None
            if ev is None and not title and r['source_type'] == 'campaign':
                ev = wc.find_event_by_template_name(r.get('template_name'))
                title = ev.title if ev is not None else str(r.get('template_name') or '')
            if ev is None:
                if r['source_type'] == 'campaign':
                    continue   # an HR / other campaign certificate
                skipped += 1
                self.stdout.write(f'  ? {r["certificate_id"]}: no event matches {title!r}')
                continue
            ctx = wc.event_context('', ev.title)
            email = str(r.get('person_email') or '').strip().lower()
            who = (email or str(r.get('person_name') or '') or r['certificate_id']).strip().lower()
            new_ref = f'{wc.fold(ev.title)[:120]}|{who}'[:255]
            new_data = {**data, 'doc_type': wc.DOC_TYPE, 'event': ctx['event_title'],
                        'event_key': ctx['event_key'], 'event_date': ctx['event_date'],
                        'event_type': ctx['event_type'], 'speakers': ctx['event_speaker_names']}
            if not new_data.get('position') or new_data['position'] == 'Participant':
                new_data['position'] = data.get('position') or 'Participant'
            changes = {}
            if r['source_type'] == 'campaign':
                # Re-file under the webinar unless a webinar row already holds
                # this person + event + template (the unique key).
                if ('webinar', new_ref, str(r.get('template_id') or '')) in existing_refs:
                    changes['data_json'] = json.dumps(new_data, ensure_ascii=False)
                else:
                    changes.update({'source_type': 'webinar', 'source_ref': new_ref,
                                    'subject_title': ev.title, 'data_json': json.dumps(new_data, ensure_ascii=False)})
                    existing_refs.add(('webinar', new_ref, str(r.get('template_id') or '')))
                    refiled += 1
            else:
                if data.get('event') != ctx['event_title'] or data.get('doc_type') != wc.DOC_TYPE \
                        or not r.get('subject_title'):
                    changes['data_json'] = json.dumps(new_data, ensure_ascii=False)
                    if not r.get('subject_title'):
                        changes['subject_title'] = ev.title
                    filled += 1
            if changes:
                self.stdout.write(f'  {r["certificate_id"]:<22} {email:<36} -> {ev.title[:40]!r} '
                                  + ('(re-filed)' if changes.get('source_type') else '(event filled)'))
                if not dry:
                    sets = ', '.join(f'{k} = :{k}' for k in changes)
                    tc.execute(f'UPDATE certificate_records SET {sets}, updated_at = :u WHERE id = :id',
                               {**changes, 'u': datetime.now(timezone.utc).isoformat(), 'id': r['id']})
            if email and not dry:
                if store_registration_certificate(ev.title, email, r['certificate_id']):
                    written += 1
        self.stdout.write(f'{"DRY RUN: " if dry else ""}re-filed {refiled}, event filled on {filled}, '
                          f'registration rows checked {written}, unmatched {skipped}')
