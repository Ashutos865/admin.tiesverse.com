"""Career banners shared by transactional mail and the public careers sender.

No image downloads, database queries, or changes to message content are needed.
"""
from html import escape
from html.parser import HTMLParser
from secrets import choice


HEADER_URLS = (
    'https://admin.tiesverse.com/career-branding/career-header-white-v1.png',
    'https://admin.tiesverse.com/career-branding/career-header-orange-v1.png',
)
CAREER_TEMPLATE_KEYS = frozenset({
    'career_application', 'application_rejected', 'offer_letter',
    'interview_shortlisted', 'interview_link', 'interview_rescheduled',
    'onboarding_invite', 'onboarding_credentials', 'certificate_issue',
    'certificate_bulk', 'offboarding_approved', 'offboarding_revoked',
})
MARKER = 'data-ties-career-header'
HEADER_ALT = 'The rumours are true, you will never regret working with us at Ties'


def career_header_image(url=None):
    """Choose once for this message; both originals use a 4:1 aspect ratio."""
    selected = url if url in HEADER_URLS else choice(HEADER_URLS)
    return (
        f'<img src="{escape(selected, quote=True)}" alt="{HEADER_ALT}" width="560" '
        'style="display:block;width:100%;max-width:100%;height:auto;border:0;'
        'outline:none;text-decoration:none;">'
    )


class _HeaderLocator(HTMLParser):
    """Find the existing wordmark without reconstructing or escaping the body."""
    _void = frozenset({'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
                       'link', 'meta', 'param', 'source', 'track', 'wbr'})

    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.lines = [0]
        for index, character in enumerate(source):
            if character == '\n':
                self.lines.append(index + 1)
        self.stack = []
        self.headers = []
        self.body_end = None

    def _offset(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        start = self._offset()
        if tag == 'body':
            self.body_end = start + len(self.get_starttag_text())
        if tag == 'img':
            alt = (attrs.get('alt') or '').lower().replace('.', '').replace(' ', '')
            if alt == 'tiesverse':
                for node in self.stack:
                    node['wordmark'] = True
        if tag not in self._void:
            self.stack.append({'tag': tag, 'start': start, 'attrs': attrs,
                               'text': [], 'wordmark': False})

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self._void:
            self.handle_endtag(tag)

    def handle_data(self, data):
        for node in self.stack:
            node['text'].append(data)

    def handle_endtag(self, tag):
        match = next((i for i in range(len(self.stack) - 1, -1, -1)
                      if self.stack[i]['tag'] == tag), None)
        if match is None:
            return
        node = self.stack[match]
        del self.stack[match:]
        if tag not in ('td', 'div'):
            return
        text = ''.join(''.join(node['text']).split()).lower().replace('.', '')
        marked = MARKER in node['attrs']
        if marked or text == 'tiesverse' or (node['wordmark'] and not text):
            end = self.source.find('>', self._offset())
            if end >= 0:
                self.headers.append((marked, node['start'], end + 1, tag))


def apply_career_header(html, *, url=None):
    """Replace one branding header; preserve body text, links, and tables exactly.

    Marked headers are replaced on each send, so stored templates and batch
    snapshots still get a fresh random choice without accumulating banners.
    """
    if not html:
        return html
    locator = _HeaderLocator(html)
    locator.feed(html)
    image = career_header_image(url)
    if locator.headers:
        marked, start, end, tag = min(locator.headers, key=lambda item: (not item[0], item[1]))
        replacement = f'<{tag} {MARKER}="true" style="padding:0;background:#ffffff;">{image}</{tag}>'
        return html[:start] + replacement + html[end:]
    banner = (
        f'<div {MARKER}="true" style="width:100%;max-width:560px;margin:0 auto 20px;'
        f'background:#ffffff;">{image}</div>'
    )
    position = locator.body_end or 0
    return html[:position] + banner + html[position:]
