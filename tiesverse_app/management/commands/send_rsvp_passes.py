"""Mail every confirmed registrant their entry pass.

ONE QR per record - but BOTH people are mailed it.

The registrant and their plus one receive the same code, because the door
admits them one at a time off that single pass. The guest's copy says plainly
that they were registered by the person who booked them, so a mail arriving
out of the blue makes sense.

If the guest's address is missing or unusable, only the registrant is mailed
and their copy says the pass covers them both.

DRY RUN BY DEFAULT. Nothing is sent unless --send is passed, and --limit or
--only exist so a real send can be proved on one address first.

    # see what would happen
    ./.venv/bin/python manage.py send_rsvp_passes

    # one real test to a cleared address
    ./.venv/bin/python manage.py send_rsvp_passes --send --only ashutosp865@gmail.com

    # the whole list
    ./.venv/bin/python manage.py send_rsvp_passes --send
"""
import re
import time

from django.core.management.base import BaseCommand

from tiesverse_app.models import DataStore, DataRecord
from tiesverse_app.rsvp_pass import make_pass, pass_png

EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]{2,}$')
API = 'https://admin.tiesverse.com'


def qr_block(token, caption):
    """The QR shown IN the message, not only attached.

    Two copies of the same code on purpose: an <img> so it is visible the
    moment the mail is opened, and an attachment so it survives a client that
    blocks remote images. The src is the public pass endpoint, which serves a
    PNG without a session precisely so a pass can be fetched from a mail app.
    """
    url = f'{API}/api/public/rsvp-pass.png?p={token}&size=8'
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="margin:22px 0;"><tr><td align="center">'
        '<div style="display:inline-block;padding:18px 18px 12px;border:1px solid #e5e7eb;'
        'border-radius:16px;background:#ffffff;">'
        f'<img src="{url}" width="220" height="220" alt="Entry pass QR code" '
        'style="display:block;width:220px;height:220px;border-radius:10px;" />'
        '<div style="margin-top:10px;font-size:12px;font-weight:700;letter-spacing:.08em;'
        f'text-transform:uppercase;color:#6b7280;">{caption}</div>'
        '</div>'
        '<div style="margin-top:9px;font-size:12px;color:#9ca3af;">'
        'If the code does not appear, the same pass is attached to this email.'
        '</div>'
        '</td></tr></table>'
    )


def build(person_name, event, date, venue, blocks, note=''):
    from html import escape
    from config.email_utils import render_email
    first = (person_name or 'there').strip().split(' ')[0]
    html, text = render_email(
        heading=f'Your entry pass, {escape(first)}',
        paragraphs=[
            f'Your seat at <strong>{escape(event)}</strong> is confirmed.',
            'Please have the QR code below ready at the entrance.',
            # The window is the single most useful line in this mail: a guest
            # who arrives at 4:25 has missed registration entirely.
            'Registration is open from <strong>3:30 PM to 4:15 PM</strong>. '
            'Please be on time.',
        ] + ([note] if note else []),
        info_rows=[('Event', escape(event)), ('Date', escape(date)),
                   ('Registration', '3:30 PM to 4:15 PM'),
                   ('Venue', escape(venue))],
        footer_note='Registration closes at 4:15 PM, so please allow time to reach the venue.',
        preheader=f'Your entry pass for {event}',
    )
    # The QR goes directly above the sign-off, after the details box.
    marker = '<p style="margin:0 0 15px;font-size:15px;line-height:1.65;color:#3f3f46;">'
    if blocks and marker in html:
        last = html.rindex(marker)
        end = html.index('</p>', last) + 4
        html = html[:end] + blocks + html[end:]
    elif blocks:
        html = html.replace('</body>', blocks + '</body>', 1)
    return html, text


class Command(BaseCommand):
    help = 'Mail each confirmed guest (and each plus one) their own entry pass.'

    def add_arguments(self, p):
        p.add_argument('--store', default='brics-dialogue-rsvp')
        p.add_argument('--send', action='store_true',
                       help='Actually send. Without it nothing leaves the building.')
        p.add_argument('--only', default='',
                       help='Send to this address only (comma-separated).')
        p.add_argument('--limit', type=int, default=0)
        p.add_argument('--sleep', type=float, default=0.35,
                       help='Pause between sends, to stay under the SES rate.')

    def handle(self, *a, **o):
        store = DataStore.objects.filter(slug=o['store']).first()
        if store is None:
            self.stderr.write('No such store: %s' % o['store'])
            return
        cfg = store.notify or {}
        only = {e.strip().lower() for e in o['only'].split(',') if e.strip()}

        recs = list(DataRecord.objects.filter(store=store).order_by('id'))
        event = str((recs[0].data or {}).get('event') or store.name) if recs else store.name
        # No start time here: the Registration row below carries the only
        # time that matters to a guest, and two times in one box invites
        # somebody to arrive at the wrong one.
        date = 'Tuesday, 22 September 2026'
        venue = 'Constitution Club of India, New Delhi'

        planned, skipped = [], []
        for r in recs:
            d = r.data or {}
            main_to = str(d.get('email') or '').strip()
            gname = str(d.get('guest_name') or '').strip()
            gmail = str(d.get('guest_email') or '').strip()

            # A queued or declined booking holds NO seat, so it must never be
            # sent a working pass: this mailer predates the waiting list and
            # would otherwise contradict the note those people were sent.
            if d.get('waitlisted') or d.get('waitlist_rejected'):
                continue

            if not EMAIL_RE.match(main_to):
                skipped.append((r.id, main_to, 'registrant address is not usable'))
                continue

            planned.append({
                'rec': r, 'to': main_to, 'name': str(d.get('full_name') or ''),
                'role': 'main', 'guest_name': gname,
            })
            # The plus one gets the SAME code, in their own mail, told who
            # booked them. Skipped when the address is unusable or is simply
            # the registrant's again - that would just be a duplicate.
            if gname and EMAIL_RE.match(gmail) and gmail.lower() != main_to.lower():
                planned.append({
                    'rec': r, 'to': gmail, 'name': gname,
                    'role': 'guest', 'guest_name': '',
                    'host': str(d.get('full_name') or ''),
                })

        if only:
            planned = [p for p in planned if p['to'].lower() in only]
        if o['limit']:
            planned = planned[:o['limit']]

        self.stdout.write('store          : %s' % store.slug)
        self.stdout.write('records        : %d' % len(recs))
        self.stdout.write('mails planned  : %d  (%d registrants + %d plus ones)' % (
            len(planned), sum(1 for p in planned if p['role'] == 'main'),
            sum(1 for p in planned if p['role'] == 'guest')))
        self.stdout.write('  same QR to both; %d records carry a plus one' %
                          sum(1 for p in planned if p.get('guest_name')))
        if skipped:
            self.stdout.write('SKIPPED        : %d' % len(skipped))
            for rid, addr, why in skipped[:10]:
                self.stdout.write('   rec %-5s %-34s %s' % (rid, addr[:33], why))
        if not o['send']:
            self.stdout.write('')
            self.stdout.write('DRY RUN - nothing sent. Add --send to actually mail.')
            for p in planned[:12]:
                self.stdout.write('   would mail %-34s %-7s %-26s %s' % (
                    p['to'][:33], p['role'], p['name'][:25],
                    ('(+1 %s)' % p['guest_name'][:18]) if p['guest_name']
                    else ('(guest of %s)' % p.get('host','')[:18] if p['role']=='guest' else '')))
            return

        from config.email_utils import send_email
        ok = fail = 0
        for p in planned:
            from html import escape as _esc
            r = p['rec']
            token = make_pass(r)
            blocks = qr_block(token, 'Your pass')
            attach = [('entry-pass.png', pass_png(token, box=8), 'png')]
            note = ''
            if p['role'] == 'guest':
                # Why this mail has arrived at all. Without saying it, a pass
                # from an event they never signed up for reads as a mistake.
                note = ('You were registered for this dialogue by '
                        '<strong>%s</strong>, who booked you as their guest. '
                        'This is the same pass they hold: the desk '
                        'admits you each in turn from it, so either of you may '
                        'present it.' % _esc(p.get('host') or ''))
            elif p['guest_name']:
                # One code for the pair; the guest has been sent it too.
                note = ('This pass covers both you and your guest, '
                        '<strong>%s</strong>, who has been sent the same code. '
                        'The desk admits you each in turn from it.'
                        % _esc(p['guest_name']))

            html, text = build(p['name'], event, date, venue, blocks, note)
            # The event title already carries a colon, so repeating the pattern
            # read badly and ran past what a phone shows. The short form says
            # what the mail is; the title is in the first line anyway.
            res = send_email(p['to'], 'Your entry pass for the BRICS Policy Dialogue',
                             html,
                             text_body=text, attachments=attach,
                             from_email='"Tiesverse Events" <noreply-events@mail.tiesverse.com>',
                             reply_to=cfg.get('reply_to') or None, detailed=True)
            good = bool(res.get('ok')) if isinstance(res, dict) else bool(res)
            ok, fail = ok + (1 if good else 0), fail + (0 if good else 1)
            self.stdout.write('  %-34s %-10s %s' % (
                p['to'][:33], ('(+1)' if p['guest_name'] else ''),
                'sent' if good else 'FAILED: %s' % res))
            time.sleep(max(0.0, o['sleep']))
        self.stdout.write('')
        self.stdout.write('sent: %d   failed: %d' % (ok, fail))
