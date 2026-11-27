"""One email-safe visual system for webinar and workshop messages."""

from html import escape
from html.parser import HTMLParser
import re
from urllib.parse import quote

from django.utils.text import slugify


def sender_for_kind(kind):
    """Choose the transactional sender from the actual session type."""
    kind = str(kind or '').strip().lower()
    if kind == 'workshop':
        return '"Tiesverse Workshops" <noreply-workshop@mail.tiesverse.com>'
    if kind == 'event':
        return '"Tiesverse Events" <noreply-events@mail.tiesverse.com>'
    return '"Tiesverse Webinars" <noreply-webinar@mail.tiesverse.com>'


EVENT_FROM_EMAIL = sender_for_kind('webinar')
CERTIFICATE_EMAIL_KEY = 'custom_webinar_certificate'
CERTIFICATE_EMAIL_SUBJECT = 'Your certificate for {{topic}} | Tiesverse'


def event_art_url(title):
    slug = slugify(title or '')
    if not slug:
        return ''
    return f'https://hq.tiesverse.com/api/webinar/share-card/{quote(slug)}.jpg?v=7'


def _with_event_art(body, event_title):
    """Keep an unfamiliar edited layout intact, with its event art shown once."""
    art = event_art_url(event_title)
    if not art or not body or 'share-card/' in body:
        return body
    image = (f'<img src="{escape(art, quote=True)}" alt="Event artwork: {escape(event_title, quote=True)}" '
             'width="300" style="display:block;width:100%;max-width:300px;height:auto;border:0">')
    card = re.search(r'<table\b[^>]*\bmax-width\s*:\s*\d+px[^>]*>', body, re.I)
    if card:
        return body[:card.end()] + '<tr><td style="padding:18px">' + image + '</td></tr>' + body[card.end():]
    card = re.search(r'<div\b[^>]*\bmax-width\s*:\s*\d+px[^>]*>', body, re.I)
    if card:
        return body[:card.end()] + '<div style="padding:18px">' + image + '</div>' + body[card.end():]
    opening = re.search(r'<body\b[^>]*>', body, re.I)
    if opening:
        return body[:opening.end()] + image + body[opening.end():]
    return image + body


def with_document_labels(body, attachments, *, certificate=False):
    """Name extra documents in the message without exposing upload filenames.

    The actual attachment filename stays intact for downloads. A separate
    staff-written label tells the recipient what that file contains.
    """
    labels = []
    for meta in (attachments or []):
        if not isinstance(meta, dict):
            continue
        label = str(meta.get('display_name') or '').strip()
        if certificate and not label:
            from config.attachments import AttachmentError
            raise AttachmentError('Name every extra document before previewing or sending a certificate email.')
        if not label:
            label = 'Additional document'
        if certificate and str(meta.get('filename') or '').lower().endswith('.pdf') and not re.search(r'\bPDF\b', label, re.I):
            label += ' PDF'
        labels.append(label)
    if not labels or not body:
        return body
    if certificate:
        named = [escape(label) for label in labels]
        if len(named) > 1:
            documents = ', '.join(named[:-1]) + ' and ' + named[-1]
        else:
            documents = named[0]
        body = body.replace(
            'Your personal certificate is attached as a PDF. You can verify it',
            f'Your personal certificate is attached as a PDF, together with {documents}. You can verify it',
            1,
        )
        body = body.replace('Your certificate PDF</td>',
                            f'Your certificate PDF + {documents}</td>', 1)
    lines = ''.join(
        f'<tr><td style="padding:5px 0;color:#e6e6e6;font-size:13px;line-height:1.5">'
        f'&#8226;&nbsp; {escape(label)}</td></tr>' for label in labels)
    summary = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
               f'style="margin-top:22px;border-top:1px solid #393939">'
               f'<tr><td style="padding:16px 0 7px;color:#ff8a7b;font-size:12px;font-weight:700">'
               f'Included with this email</td></tr>{lines}</table>')
    if '<!-- extra-documents -->' in body:
        return body.replace('<!-- extra-documents -->', summary, 1)
    return re.sub(r'</body\s*>', summary + '</body>', body, count=1, flags=re.I) if re.search(r'</body\s*>', body, re.I) else body + summary


def render_event_email(*, event_title, heading, message, name='', date='', time='',
                       button_label='', button_url='', note='', detail_rows=(),
                       art_url=None, unsubscribe_url='', eyebrow='TIESVERSE · EVENTS',
                       greeting=None, footer_lines=(), closing_paragraphs=()):
    """Render a restrained, table-based email with inline styles and a URL fallback.

    `message` can be a newline-delimited string or a sequence of paragraphs.
    `greeting` and `footer_lines` let edited templates retain their own copy.
    """
    e = lambda value: escape(str(value or ''), quote=True)
    art = event_art_url(event_title) if art_url is None else art_url
    section = re.sub(r'\btiesverse\b', '', str(eyebrow or ''), flags=re.I).strip(' ·/- ').capitalize() or 'Events'
    artwork = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
               f'style="margin:0 0 14px"><tr><td align="left">'
               f'<img src="{e(art)}" alt="" role="presentation" width="300" '
               f'style="display:block;width:100%;max-width:300px;height:auto;border:0;border-radius:6px">'
               f'</td></tr></table>') if art else ''
    rows = [(label, value) for label, value in [('Date', date), ('Time', time), *detail_rows] if value]
    facts = ''.join(
        f'<tr><td width="82" valign="top" style="padding:{16 if index == 0 else 8}px 12px 8px 0;'
        f'font-size:12px;line-height:1.5;color:#b7b7b7">{e(str(label).rstrip(":"))}</td>'
        f'<td valign="top" style="padding:{16 if index == 0 else 8}px 0 8px;'
        f'font-size:14px;line-height:1.5;color:#f5f5f5;word-break:break-word">{e(value)}</td></tr>'
        for index, (label, value) in enumerate(rows)
    )
    facts = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
             f'style="margin:24px 0 0;border-top:1px solid #393939;border-collapse:collapse">{facts}</table>') if facts else ''
    if isinstance(message, str):
        paragraphs = [line for line in message.split('\n') if line.strip()]
    else:
        paragraphs = [line for line in message if str(line).strip()]
    salutation = greeting if greeting is not None else f'Hi {name or "there"},'
    body = ''.join(
        f'<p style="margin:0 0 16px;font-size:14px;line-height:1.6;color:#e6e6e6">{e(line)}</p>'
        for line in ([salutation] if salutation else []) + paragraphs
    )
    action = (f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:24px 0 0">'
              f'<tr><td bgcolor="#e84b38" style="background:#e84b38;border-radius:6px">'
              f'<a href="{e(button_url)}" style="display:inline-block;padding:12px 16px;'
              f'font-size:14px;line-height:20px;font-weight:600;color:#ffffff;text-decoration:none">'
              f'{e(button_label)}</a></td></tr></table>'
              f'<p style="margin:12px 0 0;font-size:12px;line-height:1.5;color:#b7b7b7">'
              f'If the button does not open, use this link:<br>'
              f'<a href="{e(button_url)}" style="color:#ff8a7b;text-decoration:underline;'
              f'word-break:break-all">{e(button_url)}</a></p>') if button_url else ''
    note_html = (f'<p style="margin:22px 0 0;padding-top:16px;border-top:1px solid #393939;'
                 f'font-size:12px;line-height:1.6;color:#b7b7b7">{e(note)}</p>') if note else ''
    closing = ''.join(
        f'<p style="margin:0 0 5px;font-size:12px;line-height:1.6;color:#b7b7b7">{e(line)}</p>'
        for line in closing_paragraphs
    )
    if closing:
        closing = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                   f'style="margin:28px 0 0"><tr><td>{closing}</td></tr></table>')
    if footer_lines:
        footer = ''.join(f'<p style="margin:0 0 5px">{line}</p>' for line in footer_lines)
    else:
        footer = ('Tiesverse Events<br>Questions? Write to '
                  '<a href="mailto:contact@tiesverse.com" style="color:#ff8a7b">contact@tiesverse.com</a>.')
    if unsubscribe_url:
        footer += (f'<p style="margin:9px 0 0"><a href="{e(unsubscribe_url)}" '
                   'style="color:#ff8a7b">Unsubscribe from payment offers</a></p>')
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#101010;font-family:Arial,Helvetica,sans-serif;color:#f5f5f5">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#101010" style="background:#101010">
<tr><td align="center" style="padding:22px 12px 30px">
<!--[if mso]><table role="presentation" align="center" width="560" cellpadding="0" cellspacing="0"><tr><td width="560"><![endif]-->
<table role="presentation" align="center" width="100%" cellpadding="0" cellspacing="0" bgcolor="#191919"
style="width:100%;max-width:560px;background:#191919;border:1px solid #393939;border-radius:10px">
<tr><td style="padding:24px 26px 28px">
<p style="margin:0 0 16px;font-size:13px;font-weight:600;line-height:1.5;color:#f5f5f5">Tiesverse <span style="font-weight:400;color:#ff8a7b">/ {e(section)}</span></p>
{artwork}
<h1 style="margin:0 0 8px;font-size:24px;line-height:1.25;font-weight:600;color:#f5f5f5">{e(heading)}</h1>
<p style="margin:0 0 22px;font-size:15px;line-height:1.5;font-weight:400;color:#d2d2d2">{e(event_title)}</p>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td style="border-top:1px solid #393939;padding-top:20px">{body}</td></tr></table>
{facts}{action}{note_html}{closing}<!-- extra-documents -->
</td></tr></table>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px">
<tr><td style="padding:17px 16px 0;font-size:11px;line-height:1.6;color:#b7b7b7">{footer}</td></tr>
</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr></table></body></html>'''


def render_certificate_email(*, event_title, date='', time='',
                             name='{{name}}', certificate_id='{{certificate_id}}',
                             verify_url='{{verify_url}}'):
    """Dedicated certificate note; tokens resolve after each PDF and ID exist."""
    return render_event_email(
        event_title=event_title, heading='Your certificate is ready',
        message='Thank you for taking part. Your personal certificate is attached as a PDF. You can verify it using the button below or the QR printed on the certificate.',
        name=name, date=date, time=time,
        detail_rows=(('Certificate ID', certificate_id), ('Attachment', 'Your certificate PDF')),
        button_label='Verify your certificate', button_url=verify_url,
        note='Keep this email and the attached PDF for your records.',
        eyebrow='CERTIFICATE · TIESVERSE',
    )


class _Node:
    def __init__(self, tag='', attrs=(), parent=None):
        self.tag = tag
        self.attrs = dict(attrs)
        self.parent = parent
        self.children = []

    def all(self, tag):
        for child in self.children:
            if isinstance(child, _Node):
                if child.tag == tag:
                    yield child
                yield from child.all(tag)

    def text(self):
        return ''.join(child if isinstance(child, str) else child.text()
                       for child in self.children).strip()


class _MailParser(HTMLParser):
    _VOID = {'area', 'base', 'br', 'col', 'hr', 'img', 'input', 'link', 'meta'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node()
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, attrs, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in self._VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


_EDITED_PURPOSES = {
    'custom_webinar_inviteprom': 'INVITATION · TIESVERSE',
    'webinar_reminder': 'REMINDER · TIESVERSE',
    'webinar_updated': 'SCHEDULE UPDATE · TIESVERSE',
    'webinar_followup': 'FOLLOW-UP · TIESVERSE',
    'webinar_confirmation': 'CONFIRMATION · TIESVERSE',
}


def _inline_copy(node):
    """Retain text and links from a staff-edited footer, discarding old styles."""
    result = ''
    for child in node.children:
        if isinstance(child, str):
            result += escape(child)
        elif child.tag == 'a':
            href = escape(child.attrs.get('href', ''), quote=True)
            result += f'<a href="{href}" style="color:#ff8a7b">{escape(child.text())}</a>'
        else:
            result += _inline_copy(child)
    return result.strip()


def _render_edited_email(template_key, event_title, source):
    """Reflow recognizable edited mail without replacing its copy or tokens."""
    parser = _MailParser()
    parser.feed(source)
    headings = list(parser.root.all('h1'))
    if len(headings) != 1:
        return None
    # Preserve unfamiliar editor content rather than flattening lists, extra
    # images, or secondary actions into the simple notice format.
    if any(next(parser.root.all(tag), None) is not None
           for tag in ('h2', 'h3', 'h4', 'h5', 'h6', 'li', 'blockquote')):
        return None
    if list(parser.root.all('img')):
        return None
    heading_node = headings[0]
    container = heading_node.parent
    paragraphs = list(container.all('p'))
    if not paragraphs:
        return None
    links = [a for a in container.all('a') if a.attrs.get('href', '')
             and not a.attrs['href'].lower().startswith('mailto:')]
    if len(links) != 1:
        return None
    rows = []
    for tr in container.all('tr'):
        cells = [child for child in tr.children if isinstance(child, _Node) and child.tag == 'td']
        if len(cells) == 2:
            rows.append((cells[0].text(), cells[1].text()))
    heading = heading_node.text()
    if heading == '{{webinar_title}}':
        title = heading
        heading = 'An invitation for you'
    else:
        title = event_title
    # Only the invitation's category paragraph precedes its heading.
    body_paragraphs = [p for p in paragraphs if p is not heading_node and p.text()]
    eyebrow = _EDITED_PURPOSES[template_key]
    if body_paragraphs and body_paragraphs[0].text().isupper() and body_paragraphs[0].text() == 'WEBINAR':
        eyebrow = 'TIESVERSE EVENTS'
        body_paragraphs.pop(0)
    greeting = body_paragraphs.pop(0).text() if body_paragraphs and re.match(r'^(Hi|Dear)\b', body_paragraphs[0].text()) else ''
    closing = []
    if body_paragraphs and 'Tiesverse Team' in body_paragraphs[-1].text():
        closing.insert(0, body_paragraphs.pop().text())
        if body_paragraphs and body_paragraphs[-1].text().lower().startswith('warm regards'):
            closing.insert(0, body_paragraphs.pop().text())
    footer_paragraphs = [p for p in parser.root.all('p') if p not in paragraphs and p.text()]
    button_label = links[0].text()
    if template_key == 'custom_webinar_inviteprom' and button_label.strip().lower() == 'joining details':
        button_label = 'View event and register'
    result = render_event_email(
        event_title=title, heading=heading, greeting=greeting,
        message=[p.text() for p in body_paragraphs],
        detail_rows=rows, button_label=button_label,
        button_url=links[0].attrs['href'],
        eyebrow=eyebrow,
        footer_lines=[_inline_copy(p) for p in footer_paragraphs],
        closing_paragraphs=closing,
        art_url=event_art_url(event_title),
    )
    tokens = set(re.findall(r'{{\s*\w+\s*}}', source))
    source_urls = {a.attrs.get('href') for a in parser.root.all('a') if a.attrs.get('href')}
    if not all(token in result for token in tokens):
        return None
    if not all(escape(url, quote=True) in result for url in source_urls):
        return None
    return result


def manual_event_email_body(template_key, event_title, template):
    """Use one layout for built-in and recognizable staff-edited event mail."""
    from config.email_templates import EMAIL_TEMPLATES, render_content

    built_in = EMAIL_TEMPLATES.get(template_key)
    if not template:
        return ''
    if not built_in or template.body_html != render_content(built_in.get('content') or {}):
        if template_key in _EDITED_PURPOSES:
            transformed = _render_edited_email(template_key, event_title, template.body_html)
            if transformed:
                return transformed
        return _with_event_art(template.body_html, event_title)

    shared = dict(event_title=event_title, name='{{name}}', date='{{date}}', time='{{time}}')
    if template_key == 'custom_webinar_inviteprom':
        return render_event_email(
            **shared, heading='An invitation for you',
            message='We would like to invite you to this session. The date and time are below; you can review the details and register on the event page.',
            button_label='View event and register', button_url='{{webinar_link}}',
            note='Joining details follow once your registration is confirmed.',
            eyebrow='INVITATION · TIESVERSE',
        )
    if template_key == 'webinar_reminder':
        return render_event_email(
            **shared, heading='Your session is coming up',
            message='A reminder about the session you registered for. Use your joining page when it is time to attend.',
            button_label='Open your joining page', button_url='{{join_link}}',
            note='Please join a few minutes early.', eyebrow='REMINDER · TIESVERSE',
        )
    if template_key == 'webinar_updated':
        return render_event_email(
            **shared, heading='The timing has changed',
            message='The session you registered for has a new date or time. Please use the updated details below. Your joining page remains the same.',
            button_label='Open your joining page', button_url='{{join_link}}',
            eyebrow='SCHEDULE UPDATE · TIESVERSE',
        )
    if template_key == 'webinar_followup':
        return render_event_email(
            **shared, heading='Thank you for joining',
            message='Thank you for taking part in this session. You can revisit it using the recording below.',
            button_label='Watch the recording', button_url='{{recording_link}}',
            eyebrow='FOLLOW-UP · TIESVERSE',
        )
    if template_key == 'webinar_confirmation':
        return render_event_email(
            **shared, heading='Your seat is confirmed',
            message='Here are your confirmed session details and joining page. Keep this message for the day of the event.',
            button_label='Open your joining page', button_url='{{join_link}}',
            note='Use the email address you registered with when opening the joining page.',
            eyebrow='CONFIRMATION · TIESVERSE',
        )
    return template.body_html
