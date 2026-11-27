"""Event-specific certificate wording and approval for webinar/workshop sends."""
import hashlib
import json
import re

from config.certificate_text import TOKEN_RE

WORDING_FIELDS = ('title', 'paragraph')
WORDING_LIMITS = {'title': 200, 'paragraph': 1200}
REQUIRED_MARKERS = ('{{title}}', '{{speaker}}', '{{date}}')


def default_wording(ev):
    event_type = 'Workshop' if ev.kind == 'workshop' else 'Policy Dialogue'
    return {
        'title': str(getattr(ev, 'title', '') or '').strip(),
        'paragraph': (f'For participating in the {event_type} on {{{{title}}}} '
                      'featuring {{speaker}} as Guest Speaker(s).\n\n'
                      'Organised by Tiesverse Foundation on {{date}}.\n\n'
                      'We appreciate your active engagement and commitment to advancing youth dialogue.'),
    }


def wording_for(ev, proposed=None):
    result = default_wording(ev)
    saved = ev.certificate_wording or {}
    if 'paragraph' in saved:
        result.update({key: saved[key] for key in WORDING_FIELDS if key in saved})
    elif all(key in saved for key in ('before_title', 'before_speaker', 'after_speaker', 'before_date', 'closing')):
        # Existing approved records used five fragments. Present their exact
        # wording in the new editor so review does not silently discard it.
        result['paragraph'] = (f"{saved['before_title']} {{{{title}}}} "
                               f"{saved['before_speaker']} {{{{speaker}}}} "
                               f"{saved['after_speaker']}\n\n"
                               f"{saved['before_date']} {{{{date}}}}.\n\n"
                               f"{saved['closing']}")
    if proposed is not None:
        if not isinstance(proposed, dict):
            raise ValueError('Certificate title and paragraph are required.')
        for key in WORDING_FIELDS:
            if key not in proposed:
                raise ValueError(f'Missing certificate wording: {key}.')
            value = str(proposed[key]).strip()
            if not value or len(value) > WORDING_LIMITS[key] or re.search(r'\*\*|\[\[|\]\]', value):
                raise ValueError(f'Use plain text of 1–{WORDING_LIMITS[key]} characters for {key}.')
            if key == 'title' and ('{{' in value or '}}' in value):
                raise ValueError('Use plain text for the certificate title.')
            result[key] = value
        paragraph = result['paragraph']
        markers = re.findall(r'\{\{[^{}]*\}\}', paragraph)
        if sorted(markers) != sorted(REQUIRED_MARKERS) or re.search(r'\{\{|\}\}', re.sub(r'\{\{[^{}]*\}\}', '', paragraph)):
            raise ValueError('Keep {{title}}, {{speaker}}, and {{date}} exactly once in the paragraph. Their positions can change.')
    return {key: result[key] for key in WORDING_FIELDS}


def _role(name):
    low = str(name or '').lower()
    if low in ('event_type', 'type', 'kind', 'event_date', 'date', 'when',
               'event_time', 'time', 'event_key'):
        return ''
    if any(key in low for key in ('speaker', 'guest', 'people', 'presenter')):
        return 'speaker'
    if any(key in low for key in ('event', 'webinar', 'workshop', 'topic', 'title', 'session')):
        return 'title'
    return ''


def statement_element(elements):
    """Find the designed text object that contains BOTH protected facts."""
    for element in elements or []:
        if str(element.get('element_type') or 'text').lower() != 'text':
            continue
        tokens = TOKEN_RE.findall(str(element.get('content') or ''))
        titles = [name for name in tokens if _role(name) == 'title']
        speakers = [name for name in tokens if _role(name) == 'speaker']
        if titles and speakers:
            return element, titles[0], speakers[0]
    raise ValueError(
        'This certificate design has no editable paragraph containing both the event title '
        'and guest speaker. In Certificate Studio, make the circled paragraph one text object '
        'with title and speaker fields before approving certificates.')


def reviewed_elements(elements, event_ctx, wording):
    target, title_var, speaker_var = statement_element(elements)
    title = str(wording.get('title') or '').strip()
    speakers = str(event_ctx.get('event_speakers') or '').strip()
    if not title or not speakers or not str(event_ctx.get('event_date') or '').strip():
        raise ValueError('Add the event title, date and at least one guest speaker before approving certificates.')
    date_var = next((name for name in TOKEN_RE.findall(str(target.get('content') or ''))
                     if 'date' in name.lower() or 'when' in name.lower()), None)
    if not date_var:
        raise ValueError('The certificate paragraph needs an editable event date field in Certificate Studio.')
    content = (wording['paragraph'].replace('{{title}}', f'**{{{{{title_var}}}}}**')
               .replace('{{speaker}}', f'**{{{{{speaker_var}}}}}**')
               .replace('{{date}}', f'{{{{{date_var}}}}}'))
    max_lines = _check_statement_fit(target, content, {title_var: title, speaker_var: speakers,
                                                       date_var: event_ctx['event_date']})
    # The existing paragraph position, font and wrap settings belong to the
    # certificate design. Never update the shared template for one event.
    changed = [{**element, 'content': content, 'wrap': True, 'max_lines': max_lines}
               if element is target else element for element in elements]
    return changed, {title_var.lower(): title, speaker_var.lower(): speakers,
                     date_var.lower(): str(event_ctx['event_date'])}


def _check_statement_fit(element, content, values):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from accounts_app.campaign_jobs import _font_for
    from config import certificate_text as ct

    size = float(element.get('font_size') or 24)
    width = (float(element.get('width') or 0) - float(element.get('padding_left') or 0)
             - float(element.get('padding_right') or 0))
    height = (float(element.get('height') or 0) - float(element.get('padding_top') or 0)
              - float(element.get('padding_bottom') or 0))
    if width <= 0 or height <= 0:
        raise ValueError('The certificate paragraph has no room for text in this design.')
    regular = _font_for(element)
    bold = _font_for({**element, 'is_bold': True})
    rendered = ct.expand(content, values)
    line_ratio = float(element.get('line_height') or 1.2)
    max_lines = max(1, int(height / (size * line_ratio)))
    font_size = size
    while font_size >= 9:
        lines = ct.wrap_lines(rendered, width,
                              lambda frag, is_bold: stringWidth(frag.replace('\u00a0', ' '),
                                                                bold if is_bold else regular, font_size),
                              float(element.get('letter_spacing') or 0))
        if len(lines) <= max_lines and len(lines) * font_size * line_ratio <= height + 1:
            return max_lines
        font_size -= 0.5
    if font_size < 9:
        raise ValueError('The certificate wording does not fit its designed space. Shorten the editable text and preview again.')


def fingerprint(ev, event_ctx, template_id, template, wording):
    reviewed_elements(template.get('text_elements') or [], event_ctx, wording)
    facts = {
        'event_id': ev.pk, 'title': event_ctx['event_title'],
        'speakers': event_ctx['event_speakers'], 'date': event_ctx.get('event_date'),
        'kind': ev.kind, 'template_id': str(template_id),
        'template_elements': template.get('text_elements') or [],
        'wording': wording,
    }
    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()


def review_status(ev, template_id, template):
    from webinar_app.certificates import event_context
    ctx = event_context(str(ev.pk), ev.title)
    wording = wording_for(ev)
    stamp = fingerprint(ev, ctx, template_id, template, wording)
    return stamp == ev.certificate_review_fingerprint, stamp, ctx, wording


def load_review(ev, template_id):
    from accounts_app.campaign_jobs import generator_get_template
    template = generator_get_template(template_id)
    if not isinstance(template, dict):
        raise ValueError('The certificate design could not be read.')
    approved, stamp, ctx, wording = review_status(ev, template_id, template)
    return template, approved, stamp, ctx, wording
