"""The Tiesverse mail design, as one shell every HR and Career email uses.

The look is taken from the webinar invite the founder approved: a soft grey
page, a black rounded container, the .ties/verse wordmark, then a white card
holding an orange kicker, a title, the message, an optional detail table, an
optional black button, a sign-off, and the support footer.

Scope, deliberately: HR and Career mail only. The Webinar portal templates
(including the webinar certificate) are edited by hand and must NOT be
rewritten by this module — passing one of those keys is a mistake worth
raising rather than silently reformatting somebody's work.

Every builder here returns finished HTML with {{tokens}} left intact, so the
existing template engine fills them exactly as before. Nothing about how mail
is sent changes; only how it looks.
"""

# Webinar templates own their own design. Never restyle these.
WEBINAR_KEYS = {
    'custom_webinar_certificate', 'custom_webinar_inviteprom',
    'custom_webinar_joining_link', 'webinar_confirmation', 'webinar_followup',
    'webinar_reminder', 'webinar_updated', 'webinar_session_summary',
}

ORANGE = '#ea580c'
INK = '#09090b'
BODY = '#52525b'
LABEL = '#18181b'
MUTED = '#71717a'
HAIR = '#f4f4f5'


def _row(label, value):
    return (
        '        <tr>\n'
        f'          <td style="padding: 8px 0; border-bottom: 1px solid {HAIR}; vertical-align: top; width: 120px;">\n'
        f'            <strong style="color: {LABEL};">{label}</strong>\n'
        '          </td>\n'
        f'          <td style="padding: 8px 0; border-bottom: 1px solid {HAIR}; color: {BODY};">\n'
        f'            {value}\n'
        '          </td>\n'
        '        </tr>\n'
    )


def build(*, kicker, title, greeting='Dear {{name}},', paragraphs=(),
          rows=(), button=None, button_url='', note='', sign_off='Tiesverse Team',
          subject_title=None):
    """One Tiesverse email.

    kicker      small orange word above the title ('ONBOARDING', 'OFFER')
    title       the headline
    paragraphs  body paragraphs, in order
    rows        [(label, value)] for the detail table; omitted when empty
    button      label for the black button; omitted when falsy
    note        a small grey line under the button (optional)
    """
    head_title = subject_title or title
    parts = [
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n'
        '  <meta charset="UTF-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        f'  <title>{head_title}</title>\n</head>\n'
        '<body style="margin: 0; padding: 30px 15px; background-color: #f4f4f5; '
        "font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;\">\n\n"
        '  <div style="max-width: 520px; margin: 0 auto; background-color: #0d0f12; '
        'border-radius: 28px; padding: 32px 20px 24px 20px; box-sizing: border-box;">\n\n'
        '    <div style="text-align: center; margin-bottom: 24px;">\n'
        '      <span style="font-size: 24px; font-weight: 800; color: #ffffff; letter-spacing: -0.5px;">.ties</span>'
        f'<span style="font-size: 24px; font-weight: 800; color: {ORANGE}; letter-spacing: -0.5px;">verse</span>\n'
        '    </div>\n\n'
        '    <div style="background-color: #ffffff; border-radius: 20px; padding: 32px 28px; text-align: left; box-sizing: border-box;">\n\n'
    ]
    if kicker:
        parts.append(
            f'      <p style="color: {ORANGE}; font-size: 11px; font-weight: 700; letter-spacing: 1.2px; '
            f'text-transform: uppercase; margin: 0 0 14px 0;">{kicker}</p>\n\n')
    parts.append(
        f'      <h1 style="color: {INK}; font-size: 20px; font-weight: 700; line-height: 1.35; margin: 0 0 18px 0;">\n'
        f'        {title}\n      </h1>\n\n')
    if greeting:
        parts.append(
            f'      <p style="color: #3f3f46; font-size: 14px; line-height: 1.6; margin: 0 0 16px 0;">{greeting}</p>\n\n')
    for p in paragraphs:
        parts.append(
            f'      <p style="color: {BODY}; font-size: 14px; line-height: 1.6; margin: 0 0 16px 0;">{p}</p>\n')
    if rows:
        parts.append(
            '\n      <table style="width: 100%; border-collapse: collapse; margin: 8px 0 24px 0; '
            f'font-size: 14px; color: #3f3f46;">\n')
        for label, value in rows:
            parts.append(_row(label, value))
        parts.append('      </table>\n')
    if button:
        parts.append(
            '\n      <table style="border-collapse: collapse; margin: 4px 0 8px 0;">\n        <tr>\n'
            f'          <td style="border-radius: 10px; background-color: {INK};">\n'
            f'            <a href="{button_url}" target="_blank" style="display: inline-block; padding: 12px 24px; '
            'font-size: 14px; font-weight: 600; color: #ffffff; text-decoration: none; border-radius: 10px; '
            f'text-align: center;">{button}</a>\n'
            '          </td>\n        </tr>\n      </table>\n')
    if note:
        parts.append(f'\n      <p style="color: {MUTED}; font-size: 12px; line-height: 1.55; margin: 10px 0 0 0;">{note}</p>\n')
    parts.append(
        f'\n      <hr style="border: none; border-top: 1px solid {HAIR}; margin: 24px 0 16px 0;">\n\n'
        f'      <p style="margin: 0; font-size: 13px; color: {MUTED};">Warm regards,</p>\n'
        f'      <p style="margin: 3px 0 0 0; font-size: 14px; font-weight: 700; color: {LABEL};">{sign_off}</p>\n'
        '    </div>\n\n'
        '    <div style="text-align: center; margin: 18px 0 0 0;">\n'
        f'      <p style="font-size: 11px; color: {MUTED}; margin: 0 0 6px 0;">\n'
        '        For queries, reach out to <a href="mailto:support@tiesverse.com" '
        f'style="color: {ORANGE}; text-decoration: underline;">support@tiesverse.com</a>\n      </p>\n'
        f'      <p style="font-size: 11px; color: {MUTED}; margin: 0;">\n'
        '        This is an automated message. Please do not reply directly to this address.\n      </p>\n'
        '    </div>\n\n  </div>\n\n</body>\n</html>')
    return ''.join(parts)


# ── The HR / Career set ───────────────────────────────────────────────────
# Each entry rebuilds one template's body in the house style. Tokens are the
# ones each template already declares, so nothing else has to change.

TEMPLATES = {
    'onboarding_invite': dict(
        kicker='ONBOARDING', title='Welcome to Tiesverse',
        paragraphs=[
            'Congratulations, and welcome aboard. Before your first day we need a few documents from you.',
            'Use the private link below to upload your Aadhaar, college ID and a passport-style photograph. '
            'It takes two minutes and the link is yours alone.',
        ],
        rows=[('Role', '{{role}}')],
        button='Upload my documents', button_url='{{upload_link}}',
        note='If any document is attached to this email, please read it as well.'),

    'onboarding_credentials': dict(
        kicker='YOUR ACCOUNT', title='Your account is ready',
        paragraphs=[
            'Your documents have been verified and your Tiesverse portal account is now open.',
            'Sign in with the details below. The password is temporary — please change it as soon '
            'as you are in, from your profile menu.',
        ],
        rows=[('Login ID', '{{username}}'), ('Temporary password', '{{password}}'),
              ('Role', '{{role_label}}')],
        button='Sign in to the portal', button_url='{{login_url}}',
        note='Keep these details to yourself. If you were not expecting this email, tell HR straight away.'),

    'offer_letter': dict(
        kicker='OFFER', title='Your offer from Tiesverse',
        paragraphs=['We are delighted to offer you a place on the team. Your offer letter is attached to this email.',
                    'Please read it and confirm your acceptance by replying to HR.'],
        rows=[('Role', '{{role}}'), ('Department', '{{department}}')],
        note='This offer and the attached letter are personal to you.'),

    'interview_shortlisted': dict(
        kicker='INTERVIEW', title='You have been shortlisted',
        paragraphs=['Thank you for applying to Tiesverse. We would like to speak with you.',
                    'Your interview is confirmed for the time below. The joining link is sent separately, closer to the day.'],
        rows=[('Role', '{{role}}'), ('Date', '{{interview_date}}'), ('Time', '{{interview_time}}'), ('Duration', '{{duration}}')],
        note='If this time does not suit you, reply to this email and we will find another.'),

    'interview_link': dict(
        kicker='INTERVIEW', title='Your interview joining link',
        paragraphs=['Your interview is coming up. Use the button below to join at the scheduled time.',
                    'Please join from a quiet place with a stable connection.'],
        rows=[('Role', '{{role}}'), ('Date', '{{interview_date}}'), ('Time', '{{interview_time}}')],
        button='Join the interview', button_url='{{meet_link}}',
        note='The link opens a few minutes before the start.'),

    'interview_rescheduled': dict(
        kicker='INTERVIEW', title='Your interview has been moved',
        paragraphs=['The time of your interview has changed. We are sorry for the inconvenience.',
                    'Your joining link stays the same, so anything you have already saved still works.'],
        rows=[('Role', '{{role}}'), ('New date', '{{interview_date}}'), ('New time', '{{interview_time}}'),
              ('Previously', '{{previous_date}} {{previous_time}}')],
        button='Join at the new time', button_url='{{meet_link}}'),

    'certificate_issue': dict(
        kicker='CERTIFICATE', title='Your {{document}} is ready',
        paragraphs=['Congratulations. Your {{document}} is attached to this email.',
                    'It carries a certificate number and a QR code, so anyone can verify it as genuine.'],
        rows=[('Document', '{{document}}'), ('Issued by', '{{issued_by}}')],
        button='Verify this certificate', button_url='{{portal_url}}'),

    'application_rejected': dict(
        kicker='APPLICATION', title='An update on your application',
        paragraphs=['Thank you for your interest in Tiesverse and for the time you gave to your application.',
                    'On this occasion we are not taking it further. This was a difficult decision, and it is no reflection '
                    'on the effort you put in.',
                    'We would be glad to hear from you again for future openings.']),

    'career_application': dict(
        kicker='APPLICATION', title='We have your application',
        paragraphs=['Thank you for applying to Tiesverse. Your application is with our team.',
                    'If your background fits what we need, we will be in touch to arrange a conversation.'],
        rows=[('Role', '{{role}}')]),

    'offboarding_approved': dict(
        kicker='OFFBOARDING', title='Your last working day is confirmed',
        paragraphs=['Your request has been approved. Your details are below.',
                    'Please hand over any pending work and return any equipment before your last day.'],
        rows=[('Last working day', '{{last_working_day}}')],
        note='Thank you for everything you have given to Tiesverse.'),

    'offboarding_revoked': dict(
        kicker='OFFBOARDING', title='Your access has ended',
        paragraphs=['Your engagement with Tiesverse has now ended and your portal access has been closed.',
                    'Your record and Crew ID are kept, so a future return is straightforward.'],
        note='If you need a certificate or a reference letter, please write to HR.'),
}


def html_for(key):
    """The house-style HTML for one HR/Career template key, or None."""
    if key in WEBINAR_KEYS:
        raise ValueError(f'{key} is a Webinar template — its design is edited by hand, not generated.')
    spec = TEMPLATES.get(key)
    return build(**spec) if spec else None
