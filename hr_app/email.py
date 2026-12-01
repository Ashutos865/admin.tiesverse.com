import logging
from html import escape

from django.conf import settings

from . import cloudflare_store

logger = logging.getLogger(__name__)


def send_document_request_email(candidate_name, candidate_email, phase, upload_url):
    phase_label = 'Pre-joining' if phase == 'pre_joining' else 'Post-joining'
    try:
        template = cloudflare_store.mail_template(phase)
    except Exception:
        logger.exception('Could not load HR mail template %s; using fallback', phase)
        template = None
    template = template or {
        'subject': f'{phase_label} document submission — Tiesverse',
        'heading': f'{phase_label} documents',
        'body': (
            'Dear {{candidate_name}},\n\nPlease submit the required documents securely '
            'using the button below. The link is unique to you and expires in seven days.'
        ),
        'button_text': 'Upload required documents',
        'footer': 'If you were not expecting this request, contact the Tiesverse HR team.',
        'sender_name': 'Tiesverse HR',
        'primary_color': '#3525cd',
        'background_color': '#f3f4fa',
        'card_color': '#ffffff',
        'text_color': '#1b1b1f',
        'button_text_color': '#ffffff',
        'font_family': 'Arial, sans-serif',
        'html_mode': 0,
        'custom_html': '',
    }
    replacements = {
        '{{candidate_name}}': candidate_name,
        '{{candidate_email}}': candidate_email,
        '{{phase_label}}': phase_label,
        '{{upload_url}}': upload_url,
    }
    rendered = {}
    for field in [
        'subject', 'heading', 'body', 'button_text', 'footer', 'sender_name',
        'primary_color', 'background_color', 'card_color', 'text_color',
        'button_text_color', 'font_family', 'custom_html',
    ]:
        value = str(template.get(field) or '')
        for placeholder, replacement in replacements.items():
            value = value.replace(placeholder, replacement)
        rendered[field] = value
    subject = rendered['subject']
    upload_button = (
        f'<a href="{escape(upload_url)}" style="display:inline-block;'
        f'background:{escape(rendered["primary_color"])};'
        f'color:{escape(rendered["button_text_color"])};text-decoration:none;'
        f'padding:13px 22px;border-radius:8px;font-weight:700">'
        f'{escape(rendered["button_text"])}</a>'
    )
    html_mode = str(template.get('html_mode', 0)).lower() in {'1', 'true', 'yes'}
    if html_mode and rendered['custom_html'].strip():
        html = rendered['custom_html']
        html_replacements = {
            '{{candidate_name}}': escape(candidate_name),
            '{{candidate_email}}': escape(candidate_email),
            '{{phase_label}}': escape(phase_label),
            '{{upload_url}}': escape(upload_url),
            '{{upload_button}}': upload_button,
            '{{primary_color}}': escape(rendered['primary_color']),
            '{{background_color}}': escape(rendered['background_color']),
            '{{card_color}}': escape(rendered['card_color']),
            '{{text_color}}': escape(rendered['text_color']),
            '{{button_text_color}}': escape(rendered['button_text_color']),
            '{{font_family}}': escape(rendered['font_family']),
        }
        for placeholder, replacement in html_replacements.items():
            html = html.replace(placeholder, replacement)
    else:
        body_html = '<br>'.join(escape(rendered['body']).splitlines())
        html = f"""
<div style="margin:0;padding:28px;background:{escape(rendered['background_color'])};font-family:{escape(rendered['font_family'])};color:{escape(rendered['text_color'])}">
  <div style="max-width:600px;margin:auto;background:{escape(rendered['card_color'])}">
    <div style="background:{escape(rendered['primary_color'])};padding:24px 30px;color:{escape(rendered['button_text_color'])};font-size:22px;font-weight:700">{escape(rendered['sender_name'])}</div>
    <div style="padding:32px;border:1px solid #e2e2e8;border-top:0">
      <h2 style="margin-top:0;color:{escape(rendered['text_color'])}">{escape(rendered['heading'])}</h2>
      <p style="line-height:1.65;color:{escape(rendered['text_color'])}">{body_html}</p>
      <p style="margin:28px 0">{upload_button}</p>
      <p style="font-size:13px;opacity:.72;color:{escape(rendered['text_color'])}">{escape(rendered['footer'])}</p>
    </div>
  </div>
</div>"""
    text = f"{rendered['heading']}\n\n{rendered['body']}\n\n{rendered['button_text']}:\n{upload_url}\n\n{rendered['footer']}"
    key = getattr(settings, 'AWS_SES_ACCESS_KEY_ID', '')
    secret = getattr(settings, 'AWS_SES_SECRET_ACCESS_KEY', '')
    sender = getattr(settings, 'SES_HR_FROM_EMAIL', '') or getattr(settings, 'SES_FROM_EMAIL', '')
    if not all([key, secret, sender]):
        logger.warning('SES not configured; document request link created but not emailed to %s', candidate_email)
        return False
    try:
        import boto3
        client = boto3.client(
            'ses', region_name=settings.AWS_SES_REGION,
            aws_access_key_id=key, aws_secret_access_key=secret,
        )
        client.send_email(
            Source=sender,
            Destination={'ToAddresses': [candidate_email]},
            Message={
                'Subject': {'Data': subject},
                'Body': {'Html': {'Data': html}, 'Text': {'Data': text}},
            },
        )
        return True
    except Exception as exc:
        logger.error('Document request email failed for %s: %s', candidate_email, exc)
        return False
