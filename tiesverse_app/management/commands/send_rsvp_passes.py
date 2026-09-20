"""Mail every confirmed guest their entry pass.

One mail per PERSON, not per record: a registrant and their plus one each get
their own QR, because the door now admits them separately and two people
sharing one code cannot be counted.

The plus one's mail goes to the address the registrant typed for them, which is
never verified, so it is only sent when that address looks real. If it does
not, the registrant's own mail carries both passes instead and says so - the
guest is never left without a way in.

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
            'Please have the QR code below ready at the entrance &mdash; on your '
            'phone is fine. It is scanned once on arrival.',
        ] + ([note] if note else []),
        info_rows=[('Event', escape(event)), ('Date', escape(date)),
                   ('Venue', escape(venue))],
        footer_note='Please arrive a few minutes early so we can admit you without a queue.',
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
        date = 'Tuesday, 22 September 2026, 4:00 PM'
        venue = 'Constitution Club of India, New Delhi'

        planned, skipped = [], []
        for r in recs:
            d = r.data or {}
            main_to = str(d.get('email') or '').strip()
            gname = str(d.get('guest_name') or '').strip()
            gmail = str(d.get('guest_email') or '').strip()

            if not EMAIL_RE.match(main_to):
                skipped.append((r.id, main_to, 'registrant address is not usable'))
                continue

            # A guest whose address is unusable is not left out: their pass
            # rides along in the registrant's mail.
            guest_ok = bool(gname) and bool(EMAIL_RE.match(gmail)) and gmail.lower() != main_to.lower()
            carry = bool(gname) and not guest_ok

            planned.append({
                'rec': r, 'to': main_to, 'name': str(d.get('full_name') or ''),
                'who': 'main', 'carries_guest': carry, 'guest_name': gname,
            })
            if guest_ok:
                planned.append({
                    'rec': r, 'to': gmail, 'name': gname, 'who': 'guest',
                    'carries_guest': False, 'host': str(d.get('full_name') or ''),
                })

        if only:
            planned = [p for p in planned if p['to'].lower() in only]
        if o['limit']:
            planned = planned[:o['limit']]

        self.stdout.write('store          : %s' % store.slug)
        self.stdout.write('records        : %d' % len(recs))
        self.stdout.write('mails planned  : %d  (%d registrants, %d plus ones)' % (
            len(planned), sum(1 for p in planned if p['who'] == 'main'),
            sum(1 for p in planned if p['who'] == 'guest')))
        self.stdout.write('carried passes : %d  (guest address unusable)' %
                          sum(1 for p in planned if p.get('carries_guest')))
        if skipped:
            self.stdout.write('SKIPPED        : %d' % len(skipped))
            for rid, addr, why in skipped[:10]:
                self.stdout.write('   rec %-5s %-34s %s' % (rid, addr[:33], why))
        if not o['send']:
            self.stdout.write('')
            self.stdout.write('DRY RUN - nothing sent. Add --send to actually mail.')
            for p in planned[:12]:
                self.stdout.write('   would mail %-34s %-6s %s' % (
                    p['to'][:33], p['who'], p['name'][:28]))
            return

        from config.email_utils import send_email
        ok = fail = 0
        for p in planned:
            r = p['rec']
            if p['who'] == 'guest':
                blocks = qr_block(make_pass(r, 'guest'), 'Your pass')
                note = ('You are booked as the guest of <strong>%s</strong>. '
                        'This pass is yours &mdash; please bring it with you.'
                        % __import__('html').escape(p.get('host') or ''))
                attach = [('entry-pass.png', pass_png(make_pass(r, 'guest'), box=8), 'png')]
            else:
                blocks = qr_block(make_pass(r), 'Your pass')
                note = ''
                attach = [('entry-pass.png', pass_png(make_pass(r), box=8), 'png')]
                if p['carries_guest']:
                    blocks += qr_block(make_pass(r, 'guest'),
                                       'Pass for %s' % __import__('html').escape(p['guest_name']))
                    note = ('Both passes are below: one for you and one for '
                            '<strong>%s</strong>. Each is scanned separately at the door.'
                            % __import__('html').escape(p['guest_name']))
                    attach.append(('entry-pass-guest.png',
                                   pass_png(make_pass(r, 'guest'), box=8), 'png'))

            html, text = build(p['name'], event, date, venue, blocks, note)
            res = send_email(p['to'], 'Your entry pass — %s' % event, html,
                             text_body=text, attachments=attach,
                             reply_to=cfg.get('reply_to') or None, detailed=True)
            good = bool(res.get('ok')) if isinstance(res, dict) else bool(res)
            ok, fail = ok + (1 if good else 0), fail + (0 if good else 1)
            self.stdout.write('  %-34s %-6s %s' % (
                p['to'][:33], p['who'], 'sent' if good else 'FAILED: %s' % res))
            time.sleep(max(0.0, o['sleep']))
        self.stdout.write('')
        self.stdout.write('sent: %d   failed: %d' % (ok, fail))
