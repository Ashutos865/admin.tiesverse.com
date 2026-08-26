"""IWT Dialogue registrants -> master sheet, and one webinar's invite + reminder to them.

Three jobs, each idempotent, so cron may fire them as often as it likes:

  --sync       Every IWT Dialogue registrant (the Data API store `iwt-summit-2026`)
               becomes a MailContact, tagged with the IWT event. New sign-ups
               appear on the master sheet within one cron tick.
  --invite     Send the webinar invitation to every IWT registrant who has not
               had it *from this command*. `--until` closes the window: after
               that moment the job is a no-op, so the cron line can stay in
               place without sending late invitations.
  --reminder   The day-of reminder. IWT registrants get the reminder with the
               webinar PAGE as its link (the webinar is paid; they register and
               pay there). Registrants who have PAID get the reminder with the
               real Meet link. Someone in both groups gets the paid version.

Every send goes through the same unsubscribe machinery as a broadcast (List-
Unsubscribe headers + footer link), respects suppressed contacts, and writes
one EmailSendLog row under context `iwt_outreach`, which is also what the
de-duplication reads — so a re-run never mails anyone twice, but it *does*
reach people the earlier master-sheet broadcast already invited (that was
the instruction: resend to them too).

Usage on the server (cron uses server local time, which is IST):
  */10 * * * *  manage.py iwt_webinar_outreach --sync --invite --until 2026-08-27T10:00:00+05:30
  30 10 27 8 *  manage.py iwt_webinar_outreach --sync --reminder
Add --dry-run to see who would be mailed without sending.
"""
import json
import logging
import time

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from accounts_app.models import EmailSendLog, EmailTemplate, MailContact, MailContactEvent

logger = logging.getLogger(__name__)

IWT_STORE_SLUG = 'iwt-summit-2026'
IWT_EVENT_KEY = 'iwt-dialogue-2026'
IWT_EVENT_TITLE = 'Indus Waters Treaty Dialogue 2026'
IWT_EVENT_DATE = '19 September 2026'

WEBINAR_TITLE_MATCH = 'Water, War and Words'
WEBINAR_KEY = 'water-war-and-words-pakistan-s-indus-hydropolitics-and-cognitive-warfare-against-india'
WEBINAR_PAGE = ('https://www.tiesverse.com/webinars/'
                'water-war-and-words-pakistan-s-indus-hydropolitics-and-cognitive-warfare-against-india'
                '?utm_source=email&utm_medium=email&utm_campaign=iwt-dialogue')

INVITE_TPL = 'custom_webinar_inviteprom'
REMINDER_TPL = 'webinar_reminder'
REMINDER_REGISTER_TPL = 'custom_iwt_webinar_reminder'   # same reminder, button says "Reserve your seat"
JOIN_TPL = 'custom_webinar_joinlink'                    # confirmed attendees: the Meet link, on the brand layout
JOIN_CONTEXT = 'iwt_outreach_join'                       # today's joining-link send, logged apart from the reminder
JOIN_INTRO_TODAY = ('Thank you for registering. Your seat is confirmed, and here is your joining link for '
                    'tomorrow\u2019s session. Keep this email handy \u2014 you will use the same link on the day.')
JOIN_INTRO_REMINDER = ('We go live in about 30 minutes. Here is your joining link \u2014 the same one as before, '
                       'in case it is easier to find here.')
JOIN_HTML = r'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{{headline}}</title>
</head>
<body style="margin: 0; padding: 30px 15px; background-color: #f4f4f5; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;">
  <div style="max-width: 520px; margin: 0 auto; background-color: #0d0f12; border-radius: 28px; padding: 32px 20px 24px 20px; box-sizing: border-box;">
    <div style="text-align: center; margin-bottom: 24px;">
      <span style="font-size: 24px; font-weight: 800; color: #ffffff; letter-spacing: -0.5px;">.ties</span><span style="font-size: 24px; font-weight: 800; color: #ea580c; letter-spacing: -0.5px;">verse</span>
    </div>
    <div style="background-color: #ffffff; border-radius: 20px; padding: 32px 28px; text-align: left; box-sizing: border-box;">
      <p style="color: #ea580c; font-size: 11px; font-weight: 700; letter-spacing: 1.2px; text-transform: uppercase; margin: 0 0 14px 0;">
        WEBINAR &middot; {{headline}}
      </p>
      <h1 style="color: #09090b; font-size: 20px; font-weight: 700; line-height: 1.35; margin: 0 0 18px 0;">
        Water, War and Words: Pakistan&rsquo;s Indus Hydropolitics and Cognitive Warfare against India
      </h1>
      <p style="color: #3f3f46; font-size: 14px; line-height: 1.6; margin: 0 0 16px 0;">Dear {{name}},</p>
      <p style="color: #52525b; font-size: 14px; line-height: 1.6; margin: 0 0 20px 0;">{{intro}}</p>

      <table style="width: 100%; border-collapse: collapse; margin-bottom: 24px; font-size: 14px; color: #3f3f46;">
        <tr>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; vertical-align: top; width: 85px;"><strong style="color: #18181b;">Date:</strong></td>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; color: #52525b;">Wednesday, 27 August 2026</td>
        </tr>
        <tr>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; vertical-align: top;"><strong style="color: #18181b;">Time:</strong></td>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; color: #52525b;">11:00 AM IST (India Standard Time)</td>
        </tr>
        <tr>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; vertical-align: top;"><strong style="color: #18181b;">Where:</strong></td>
          <td style="padding: 8px 0; border-bottom: 1px solid #f4f4f5; color: #52525b;">Online, on Google Meet</td>
        </tr>
        <tr>
          <td style="padding: 8px 0; vertical-align: top;"><strong style="color: #18181b;">Speakers:</strong></td>
          <td style="padding: 8px 0; color: #52525b; line-height: 1.5;">
            &bull; <strong>Prof. Jyoti M. Pathania</strong> (Professor of IR, O.P. Jindal Global University)<br>
            &bull; <strong>Dr. Uttam Sinha</strong> (Senior Fellow, MP-IDSA)
          </td>
        </tr>
      </table>

      <table role="presentation" border="0" cellpadding="0" cellspacing="0" style="margin-bottom: 14px;">
        <tr>
          <td style="border-radius: 10px; background-color: #09090b;">
            <a href="{{join_link}}" target="_blank"
               style="display: inline-block; padding: 13px 26px; font-size: 14px; font-weight: 600; color: #ffffff; text-decoration: none; border-radius: 10px; text-align: center;">
               Join on Google Meet
            </a>
          </td>
        </tr>
      </table>
      <p style="color: #52525b; font-size: 13px; line-height: 1.6; margin: 0 0 24px 0;">
        Or copy this link into your browser:<br>
        <a href="{{join_link}}" style="color: #ea580c; font-family: Menlo, Consolas, monospace; font-size: 13px; word-break: break-all;">{{join_link}}</a>
      </p>

      <div style="background-color: #fff7ed; border-radius: 12px; padding: 14px 16px; margin-bottom: 24px;">
        <p style="color: #9a3412; font-size: 12px; font-weight: 700; letter-spacing: .6px; text-transform: uppercase; margin: 0 0 8px 0;">Before you join</p>
        <ul style="margin: 0; padding-left: 18px; color: #52525b; font-size: 13px; line-height: 1.7;">
          <li>Join 5 minutes early so we can start on time.</li>
          <li>Use the Google account you registered with, so the host recognises you.</li>
          <li>Keep your microphone muted; put questions for the speakers in the chat.</li>
          <li>This link is personal to your registration &mdash; please do not forward it.</li>
        </ul>
      </div>

      <hr style="border: none; border-top: 1px solid #f4f4f5; margin: 24px 0 16px 0;">
      <p style="margin: 0; font-size: 13px; color: #71717a;">See you there,</p>
      <p style="margin: 3px 0 0 0; font-size: 14px; font-weight: 700; color: #18181b;">Tiesverse Team</p>
    </div>
    <div style="text-align: center; margin: 18px 0 0 0;">
      <p style="font-size: 11px; color: #71717a; margin: 0 0 6px 0;">
        Questions? Write to <a href="mailto:support@tiesverse.com" style="color: #ea580c; text-decoration: underline;">support@tiesverse.com</a>
      </p>
      <p style="font-size: 11px; color: #71717a; margin: 0;">This is an automated message. Please do not reply directly to this address.</p>
    </div>
  </div>
</body>
</html>
'''

CONTEXT = 'iwt_outreach'
ACTOR = 'iwt_outreach'
SEND_GAP_SECONDS = 0.1        # ~10/s, under the SES 14/s ceiling


class Command(BaseCommand):
    help = 'IWT registrants into the master sheet; webinar invite/reminder to them.'

    def add_arguments(self, parser):
        parser.add_argument('--sync', action='store_true')
        parser.add_argument('--invite', action='store_true')
        parser.add_argument('--reminder', action='store_true')
        parser.add_argument('--joinlink', action='store_true',
                            help='Send the joining-link email to confirmed attendees (paid + crew) now')
        parser.add_argument('--test-to', default='',
                            help='Render the job\'s email for ONE address only, without logging (a preview)')
        parser.add_argument('--until', default='', help='ISO datetime with offset; --invite is a no-op after it')
        parser.add_argument('--on', default='', help='YYYY-MM-DD (IST); --reminder is a no-op on any other day, '
                                                     'so a date-specific cron line cannot fire again next year')
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--limit', type=int, default=0, help='Send to at most N people (testing)')
        parser.add_argument('--only', default='', help='Send only to this address (testing)')

    # ── data ──────────────────────────────────────────────────────────────
    def iwt_people(self):
        """One entry per email address from the IWT registration store."""
        from tiesverse_app.models import DataRecord, DataStore
        store = DataStore.objects.filter(slug=IWT_STORE_SLUG).first()
        if store is None:
            raise SystemExit(f'Data store {IWT_STORE_SLUG!r} not found')
        people = {}
        rows = DataRecord.objects.filter(store=store).order_by('created_at').values_list('data', 'created_at')
        for data, created in rows:
            data = data or {}
            payload = data.get('payload')
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except ValueError:
                    payload = {}
            payload = payload if isinstance(payload, dict) else {}
            email = str(data.get('email') or payload.get('email') or '').strip().lower()
            if not email or '@' not in email:
                continue
            name = str(payload.get('fullName') or data.get('fullName') or '').strip()
            submitted = parse_datetime(str(data.get('submittedAt') or payload.get('submittedAt') or '')) or created
            people[email] = {
                'email': email, 'name': name,
                'category': str(data.get('category') or ''), 'status': str(data.get('status') or ''),
                'registration_id': str(data.get('registrationId') or ''),
                'submitted_at': submitted,
            }
        return list(people.values())

    def webinar_event(self):
        from tiesverse_app.models import EventRegistration
        ev = EventRegistration.objects.using('turso_db').filter(title__icontains=WEBINAR_TITLE_MATCH).first()
        if ev is None:
            raise SystemExit('Webinar event not found')
        return ev

    def paid_registrants(self):
        """Confirmed attendees: everyone who paid, plus TIES crew admitted on the
        crew coupon (nothing due). Pending, failed, refunded and test-coupon
        rows are not attendees and never get the joining link."""
        from webinar_app import turso_client
        rows = turso_client.execute(
            "SELECT LOWER(email) AS email, name FROM registrations "
            "WHERE event_title LIKE :t AND (payment_status = 'paid' "
            "OR (payment_status = 'free' AND coupon_code = 'TIES-CREW'))",
            {'t': f'%{WEBINAR_TITLE_MATCH}%'})
        out = {}
        for r in rows:
            em = str(r.get('email') or '').strip().lower()
            if em and '@' in em:
                out[em] = str(r.get('name') or '').strip()
        return out

    def suppressed(self):
        return set(MailContact.objects.exclude(status='active')
                   .values_list('email', flat=True))

    def already_sent(self, template_key, context=CONTEXT):
        return {e.strip().lower() for e in EmailSendLog.objects
                .filter(template_key=template_key, context=context, status='sent')
                .values_list('recipient_email', flat=True)}

    # ── jobs ──────────────────────────────────────────────────────────────
    def sync(self, people, dry):
        from accounts_app.unsubscribe import get_or_create_contact
        created = linked = 0
        for p in people:
            if dry:
                continue
            existed = MailContact.objects.filter(email=p['email']).exists()
            contact = get_or_create_contact(p['email'], name=p['name'])
            if contact is None:
                continue
            created += 0 if existed else 1
            _, new = MailContactEvent.objects.update_or_create(
                contact=contact, event_key=IWT_EVENT_KEY,
                defaults={'event_title': IWT_EVENT_TITLE, 'event_date': IWT_EVENT_DATE,
                          'registered_at': p['submitted_at']})
            linked += 1 if new else 0
        self.stdout.write(f'sync: {len(people)} IWT registrants; new contacts {created}, newly linked {linked}'
                          + (' (dry run: nothing written)' if dry else ''))

    def register_reminder_template(self):
        """The reminder whose button sends people to register, cloned once from
        the standard reminder so it keeps the same look."""
        tpl = EmailTemplate.objects.filter(key=REMINDER_REGISTER_TPL).first()
        if tpl:
            return tpl
        base = EmailTemplate.objects.filter(key=REMINDER_TPL).first()
        if base is None:
            raise SystemExit(f'Template {REMINDER_TPL!r} not found')
        body = (base.body_html or '').replace('Join now', 'Reserve your seat')
        body = body.replace('See you there!', 'Seats are limited — register to receive the joining link.')
        return EmailTemplate.objects.create(
            key=REMINDER_REGISTER_TPL, name='Webinar — Reminder (register)',
            description='Day-of reminder for people who have not registered yet: the button opens the webinar page.',
            subject=base.subject, from_name=base.from_name, from_email=base.from_email,
            body_html=body, content_json=base.content_json, is_enabled=True,
            allow_attachment=False, is_custom=True, html_mode=True, variables=base.variables,
        )

    def join_template(self):
        """The joining-link email. The code is its source of truth: the body
        and subject are written back on every run so an edit here reaches the
        next send without touching the admin."""
        tpl, _ = EmailTemplate.objects.update_or_create(
            key=JOIN_TPL,
            defaults=dict(
                name='Webinar \u2014 Joining link (Water, War and Words)',
                description='Meet link for confirmed attendees, on the invitation\u2019s layout. Tokens: name, headline, intro, join_link.',
                subject='{{headline}}: Water, War and Words \u00b7 27 Aug, 11:00 AM IST',
                from_name='Tiesverse', from_email='webinar@tiesverse.com',
                body_html=JOIN_HTML, is_enabled=True, allow_attachment=False, is_custom=True, html_mode=True,
                variables=[{'name': 'name', 'label': 'Name', 'default': 'there'},
                           {'name': 'headline', 'label': 'Headline', 'default': 'Your joining link'},
                           {'name': 'intro', 'label': 'Intro', 'default': JOIN_INTRO_TODAY},
                           {'name': 'join_link', 'label': 'Google Meet link', 'default': ''}],
            ))
        return tpl

    def send_one(self, tpl, to_email, name, ctx, dry, context=CONTEXT, log=True):
        from config.email_templates import render_tokens, resolve_from, variable_defaults
        from config.email_utils import send_email
        from accounts_app.unsubscribe import get_or_create_contact, unsubscribe_headers, unsubscribe_link
        merged = {**variable_defaults(getattr(tpl, 'variables', None)), 'name': name or 'there', **ctx}
        subject = render_tokens(tpl.subject, merged)
        body = render_tokens(tpl.body_html, merged)
        if dry:
            return True, subject, ''
        contact = get_or_create_contact(to_email, name=name)
        headers = unsubscribe_headers(contact) or None
        url = unsubscribe_link(contact)
        if url:
            footer = ('<div style="margin-top:28px;padding-top:16px;border-top:1px solid #e5e7eb;'
                      'font-family:Arial,sans-serif;font-size:12px;line-height:1.5;color:#6b7280;'
                      'text-align:center">You are receiving this because you registered with TIESVERSE '
                      f'or signed up for our updates.<br><a href="{url}" style="color:#6b7280;'
                      'text-decoration:underline">Unsubscribe from these emails</a></div>')
            if '{{unsubscribe_url}}' in (tpl.body_html or ''):
                body = body.replace('{{unsubscribe_url}}', url)
            elif '</body>' in body:
                body = body.replace('</body>', footer + '</body>', 1)   # inside the document, not after it
            else:
                body += footer
        res = send_email(to_email, subject, body, from_email=resolve_from(tpl), enabled=True,
                         detailed=True, headers=headers)
        ok = bool(res.get('ok')) if isinstance(res, dict) else bool(res)
        msg_id = (res.get('message_id') if isinstance(res, dict) else '') or ''
        err = (res.get('error') if isinstance(res, dict) else '') or ''
        if log:
            EmailSendLog.objects.create(
                recipient_email=to_email, recipient_name=name, template_key=tpl.key, template_name=tpl.name,
                subject=subject[:300], context=context, event_key=WEBINAR_KEY, event_type='webinar',
                status='sent' if ok else 'failed', error=str(err)[:500], message_id=str(msg_id)[:200],
                sent_by=ACTOR,
            )
            if ok:
                MailContact.objects.filter(email=to_email).update(last_mailed_at=timezone.now())
        return ok, subject, err

    def deliver(self, label, tpl, recipients, ctx_for, opts, context=CONTEXT):
        """recipients: list of (email, name). Skips suppressed and already-sent."""
        dry, limit, only = opts['dry_run'], opts['limit'], opts['only'].strip().lower()
        test_to = (opts.get('test_to') or '').strip().lower()
        if test_to:
            # A preview: one copy to the given address, nothing logged, nobody else mailed.
            ok, subject, err = self.send_one(tpl, test_to, 'Ashutosh', ctx_for('Ashutosh'), dry, context=context, log=False)
            self.stdout.write(f'{label}: TEST copy to {test_to} \u2014 {"sent" if ok else "FAILED " + str(err)} \u2014 {subject}')
            return
        suppressed = self.suppressed()
        done = self.already_sent(tpl.key, context)
        todo = [(e, n) for e, n in recipients if e not in suppressed and e not in done]
        if only:
            todo = [(e, n) for e, n in todo if e == only]
        if limit:
            todo = todo[:limit]
        self.stdout.write(f'{label}: {len(recipients)} in group, {len(recipients) - len(todo)} skipped '
                          f'(suppressed/already sent/filtered), {len(todo)} to send'
                          + (' [DRY RUN]' if dry else ''))
        sent = failed = 0
        for email, name in todo:
            ok, subject, err = self.send_one(tpl, email, name, ctx_for(name), dry, context=context)
            sent += 1 if ok else 0
            failed += 0 if ok else 1
            if not ok:
                self.stdout.write(f'  FAILED {email}: {err}')
            elif dry:
                self.stdout.write(f'  would send to {email} — {subject}')
            if not dry:
                time.sleep(SEND_GAP_SECONDS)
        self.stdout.write(f'{label}: sent {sent}, failed {failed}')

    def invite(self, people, opts):
        until = opts['until'].strip()
        if until:
            deadline = parse_datetime(until)
            if deadline is None or timezone.is_naive(deadline):
                raise SystemExit('--until must be an ISO datetime with an offset, e.g. 2026-08-27T10:00:00+05:30')
            if timezone.now() >= deadline:
                self.stdout.write(f'invite: window closed at {deadline.isoformat()}; nothing to do')
                return
        tpl = EmailTemplate.objects.filter(key=INVITE_TPL).first()
        if tpl is None:
            raise SystemExit(f'Template {INVITE_TPL!r} not found')
        ev = self.webinar_event()
        ctx = {'topic': ev.title, 'event_title': ev.title, 'date': ev.date or '', 'time': ev.time_tz or ''}
        self.deliver('invite', tpl, [(p['email'], p['name']) for p in people], lambda n: ctx, opts)

    def joinlink(self, opts):
        """The Meet link to everyone confirmed (paid, or crew on the crew coupon), today."""
        ev = self.webinar_event()
        if not ev.meeting_link:
            raise SystemExit('The event has no meeting link')
        tpl = self.join_template()
        ctx = {'headline': 'Your joining link', 'intro': JOIN_INTRO_TODAY, 'join_link': ev.meeting_link}
        self.deliver('joining link (paid + crew)', tpl, sorted(self.paid_registrants().items()),
                     lambda n: ctx, opts, context=JOIN_CONTEXT)

    def reminder(self, people, opts):
        on = opts['on'].strip()
        if on:
            from zoneinfo import ZoneInfo
            today = timezone.now().astimezone(ZoneInfo('Asia/Kolkata')).date().isoformat()
            if today != on:
                self.stdout.write(f'reminder: scheduled for {on}, today is {today}; nothing to do')
                return
        ev = self.webinar_event()
        base_ctx = {'topic': ev.title, 'event_title': ev.title, 'date': ev.date or '', 'time': ev.time_tz or ''}
        paid = self.paid_registrants()
        # Paid people get the Meet link; everyone else from IWT gets the page.
        if ev.meeting_link:
            tpl_meet = self.join_template()
            self.deliver('reminder (paid, Meet link)', tpl_meet, sorted(paid.items()),
                         lambda n: {'headline': 'Starting in 30 minutes', 'intro': JOIN_INTRO_REMINDER,
                                    'join_link': ev.meeting_link}, opts)
        else:
            self.stdout.write('reminder: the event has no meeting link; paid registrants skipped')
        tpl_reg = self.register_reminder_template()
        iwt_only = [(p['email'], p['name']) for p in people if p['email'] not in paid]
        self.deliver('reminder (IWT, webinar page)', tpl_reg, iwt_only,
                     lambda n: {**base_ctx, 'join_link': WEBINAR_PAGE}, opts)

    # ── entry ─────────────────────────────────────────────────────────────
    def handle(self, *args, **opts):
        if not (opts['sync'] or opts['invite'] or opts['reminder'] or opts['joinlink']):
            raise SystemExit('Nothing to do: pass --sync, --invite, --joinlink and/or --reminder')
        self.stdout.write(f'--- {timezone.now().isoformat()} ---')
        people = self.iwt_people()
        if opts['sync']:
            self.sync(people, opts['dry_run'])
        if opts['invite']:
            self.invite(people, opts)
        if opts['joinlink']:
            self.joinlink(opts)
        if opts['reminder']:
            self.reminder(people, opts)
