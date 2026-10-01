"""Copy and certificate rendering for the three BRICS follow-up demos.

This module does not select recipients or send mail. The only sending command
that uses it is locked to the owner's test inbox.
"""

from dataclasses import dataclass
from html import escape
EVENT_TITLE = "After the Summit: India's BRICS Presidency in Review, and the Road Ahead"
EVENT_DATE = '22 September 2026'
GALLERY_URL = 'https://brics2026.tiesverse.com/gallery/'
LINKEDIN_URL = 'https://www.linkedin.com/company/ties-in/'
BRAND_LOGO_URL = 'https://www.tiesverse.com/brand-logo.png'


@dataclass(frozen=True)
class Preview:
    kind: str
    subject: str
    html: str
    text: str
    has_certificate: bool


def _render(kind, subject, name, paragraphs, *, has_certificate, unsubscribe_url=''):
    safe_name = escape(name.strip() or 'there')
    body_html = ''.join(f'<p style="margin:0 0 17px;line-height:1.65">{part}</p>' for part in paragraphs)
    footer = (
        '<p style="margin:18px 0 0;font-size:12px;line-height:1.5;color:#666">'
        f'<a href="{escape(unsubscribe_url, quote=True)}" style="color:#666">Unsubscribe</a>'
        '</p>' if unsubscribe_url else ''
    )
    html = (
        '<!doctype html><html><body style="margin:0;background:#f5f5f3;color:#202020;'
        'font-family:Arial,Helvetica,sans-serif">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="background:#f5f5f3"><tr><td align="center" style="padding:24px 12px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="max-width:560px;background:#fff;border:1px solid #e8e5e0">'
        '<tr><td style="padding:27px 30px 20px;border-bottom:3px solid #f47721">'
        '<a href="https://www.tiesverse.com/" style="text-decoration:none">'
        f'<img src="{BRAND_LOGO_URL}" alt=".tiesverse" width="180" '
        'style="display:block;width:180px;max-width:100%;height:auto;border:0"></a></td></tr>'
        '<tr><td style="padding:28px 30px 32px;font-size:15px;line-height:1.65">'
        f'<p style="margin:0 0 20px">Hi {safe_name},</p>{body_html}'
        '<p style="margin:25px 0 0">Warm regards,<br><strong>Team TIES</strong></p>'
        f'{footer}</td></tr></table></td></tr></table></body></html>'
    )
    text_parts = []
    for part in paragraphs:
        text_parts.append(
            part.replace(f'<a href="{GALLERY_URL}">View the event gallery</a>', GALLERY_URL)
                .replace(f'<a href="{LINKEDIN_URL}">@TIES</a>', f'@TIES ({LINKEDIN_URL})')
        )
    text = '\n\n'.join([f'Hi {name.strip() or "there"},', *text_parts,
                        'Warm regards,\nTeam TIES'])
    if unsubscribe_url:
        text += f'\n\nUnsubscribe: {unsubscribe_url}'
    return Preview(kind, subject, html, text, has_certificate)


def build_previews(name='Sample Attendee', unsubscribe_url=''):
    """Return the approved order: attendee, unconfirmed request, no-show."""
    gallery = f'<a href="{GALLERY_URL}">View the event gallery</a>'
    linkedin = f'<a href="{LINKEDIN_URL}">@TIES</a>'
    return (
        _render(
            'attended', 'Your BRICS 2026 certificate and event photos', name,
            [
                'Thank you for joining us for the BRICS 2026 Policy Dialogue. '
                'Your certificate of participation is attached.',
                f'The official photo gallery is now live: {gallery}. '
                'We hope you find a moment worth keeping.',
                f'If you share a photo on LinkedIn, please tag {linkedin}. '
                'We would love to see your perspective and may share selected posts.',
                'Thank you for being part of the conversation. We hope to see you again.',
            ], has_certificate=True, unsubscribe_url=unsubscribe_url,
        ),
        _render(
            'waitlisted', 'Thank you for your interest in the BRICS dialogue', name,
            [
                'Thank you for your interest in the BRICS 2026 Policy Dialogue. '
                'We received more seat requests than the venue could accommodate, '
                'so we could not confirm a place for you. We are sorry we could not '
                'welcome you this time.',
                f'You can still see the day through the official photo gallery: {gallery}.',
                'We hope to have the chance to welcome you to a future dialogue. '
                f'You can follow {linkedin} for upcoming events.',
            ], has_certificate=False, unsubscribe_url=unsubscribe_url,
        ),
        _render(
            'no_show', 'We missed you at the BRICS 2026 dialogue', name,
            [
                'We missed you at the BRICS 2026 Policy Dialogue. We know plans '
                'can change.',
                f'The official photo gallery is now live: {gallery}.',
                f'If you share the gallery on LinkedIn, please tag {linkedin}. '
                'We hope to see you at a future dialogue.',
            ], has_certificate=False, unsubscribe_url=unsubscribe_url,
        ),
    )


def attendee_certificate(name, email):
    """Render a checked-in person's certificate with the webinar design.

    Returns the attachment, certificate ID, template ID, template name and
    whether this person's existing event certificate number was reused. The
    caller records a new ID only after checking attendance.
    """
    import fitz

    from career_app.cert_slots import template_for
    from webinar_app import certificates as webinar_certificates
    from webinar_app.views import (
        _build_cert_data, _cert_template_vars, _crop_to_artwork,
        _generate_certificate_pdf, _stamp_verify_qr,
    )

    template_id, _, error = template_for('webinar.default')
    if not template_id or error:
        raise RuntimeError(error or 'The webinar certificate design is not configured.')

    name_var, id_var, variables, elements, template_name = _cert_template_vars(template_id)
    cert_id, reused = webinar_certificates.certificate_number(email, EVENT_TITLE, 'brics-2026', template_id)
    row = {
        'name': name,
        'event_title': EVENT_TITLE,
        'event_date': EVENT_DATE,
        'event_type': 'Policy Dialogue',
        'event_speakers': '',
    }
    values = _build_cert_data({}, row, name, cert_id, name_var, id_var, variables)
    pdf = _generate_certificate_pdf(template_id, values)
    if not pdf:
        raise RuntimeError('The certificate renderer returned no PDF.')
    pdf = _stamp_verify_qr(pdf, cert_id, elements) or pdf
    pdf = _crop_to_artwork(pdf) or pdf

    document = fitz.open(stream=pdf, filetype='pdf')
    try:
        if len(document) != 1:
            raise RuntimeError('Expected a one-page certificate.')
        page = document[0]
        extracted = ' '.join(page.get_text().split())
        if name not in extracted or EVENT_TITLE not in extracted or cert_id not in extracted:
            raise RuntimeError('The certificate is missing its name, event, or ID.')
    finally:
        document.close()
    return (f'BRICS-2026-certificate-{name.replace(" ", "-")}.pdf', pdf, 'pdf'), cert_id, template_id, template_name, reused
