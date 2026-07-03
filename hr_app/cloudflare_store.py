import hashlib
import json
import re
import secrets
from datetime import datetime, timezone

from career_app.cloudflare_proxy import D1Error, _query


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def slugify(value):
    return re.sub(r'[^a-z0-9]+', '-', str(value or '').lower()).strip('-') or 'general'


def certificate_rows(source_type='', template_id=''):
    clauses, params = [], []
    if source_type:
        clauses.append('source_type=?')
        params.append(source_type)
    if template_id:
        clauses.append('template_id=?')
        params.append(template_id)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ''
    return _query(
        f'SELECT * FROM hr_certificate_records{where} ORDER BY created_at DESC LIMIT 1000',
        params,
    )


def certificate_source_refs(template_id, source_type):
    return {
        str(row.get('source_ref') or '')
        for row in _query(
            'SELECT source_ref FROM hr_certificate_records WHERE template_id=? AND source_type=?',
            [template_id, source_type],
        )
    }


def insert_certificate(record):
    _query(
        """INSERT INTO hr_certificate_records
           (id,certificate_id,category,source_type,source_ref,person_name,person_email,
            subject_title,template_id,template_name,data_json,email_status,created_at,updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [
            record['id'], record['certificate_id'], record['category'],
            record['source_type'], record['source_ref'], record['person_name'],
            record['person_email'], record['subject_title'], record['template_id'],
            record['template_name'], json.dumps(record['data'], ensure_ascii=False),
            record.get('email_status', 'not_sent'), record['created_at'], record['updated_at'],
        ],
    )
    rows = _query('SELECT * FROM hr_certificate_records WHERE id=? LIMIT 1', [record['id']])
    return rows[0] if rows else record


def update_certificate_email(record_id, email_status):
    _query(
        'UPDATE hr_certificate_records SET email_status=?,updated_at=? WHERE id=?',
        [email_status, now_iso(), record_id],
    )


def template_metadata():
    return {
        'categories': _query(
            'SELECT * FROM certificate_categories ORDER BY name COLLATE NOCASE'
        ),
        'templates': _query(
            'SELECT * FROM certificate_template_metadata ORDER BY updated_at DESC'
        ),
    }


def save_template_metadata(template_id, template_name, category_name):
    category_name = str(category_name or 'General').strip() or 'General'
    category_id = slugify(category_name)
    now = now_iso()
    _query(
        """INSERT INTO certificate_categories (id,name,created_at)
           VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name""",
        [category_id, category_name, now],
    )
    _query(
        """INSERT INTO certificate_template_metadata
           (template_id,template_name,category_id,category_name,created_at,updated_at)
           VALUES (?,?,?,?,?,?)
           ON CONFLICT(template_id) DO UPDATE SET
             template_name=excluded.template_name,category_id=excluded.category_id,
             category_name=excluded.category_name,updated_at=excluded.updated_at""",
        [template_id, template_name, category_id, category_name, now, now],
    )
    return {
        'template_id': template_id, 'template_name': template_name,
        'category_id': category_id, 'category_name': category_name,
    }


def policy_rows():
    return _query('SELECT * FROM hr_policies ORDER BY policy_id')


def save_policy(data, policy_id=None):
    now = now_iso()
    if policy_id:
        _query(
            """UPDATE hr_policies SET policy_name=?,category=?,version=?,effective_date=?,
               approved_by=?,drive_link=?,status=?,content=?,updated_at=? WHERE policy_id=?""",
            [
                data['policy_name'], data.get('category', ''), data.get('version', 'v1.0'),
                data.get('effective_date'), data.get('approved_by', ''), data.get('drive_link', ''),
                data.get('status', 'draft'), data.get('content', ''), now, policy_id,
            ],
        )
        return policy_id
    rows = _query("SELECT policy_id FROM hr_policies ORDER BY policy_id DESC LIMIT 1")
    number = int(re.sub(r'\D', '', rows[0]['policy_id'])) + 1 if rows else 1
    new_id = data.get('policy_id') or f'POL-{number:02d}'
    _query(
        """INSERT INTO hr_policies
           (policy_id,policy_name,category,version,effective_date,approved_by,drive_link,
            status,content,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        [
            new_id, data['policy_name'], data.get('category', ''), data.get('version', 'v1.0'),
            data.get('effective_date'), data.get('approved_by', ''), data.get('drive_link', ''),
            data.get('status', 'draft'), data.get('content', ''), now, now,
        ],
    )
    return new_id


def delete_policy(policy_id):
    _query('DELETE FROM hr_policies WHERE policy_id=?', [policy_id])


def mail_template_rows():
    return _query(
        'SELECT * FROM hr_mail_templates ORDER BY template_key'
    )


def mail_template(template_key):
    rows = _query(
        'SELECT * FROM hr_mail_templates WHERE template_key=? LIMIT 1',
        [template_key],
    )
    return rows[0] if rows else None


def save_mail_template(template_key, data):
    _query(
        """UPDATE hr_mail_templates SET name=?,subject=?,heading=?,body=?,
           button_text=?,footer=?,sender_name=?,primary_color=?,background_color=?,
           card_color=?,text_color=?,button_text_color=?,font_family=?,html_mode=?,
           custom_html=?,updated_at=? WHERE template_key=?""",
        [
            data['name'], data['subject'], data['heading'], data['body'],
            data['button_text'], data.get('footer', ''),
            data.get('sender_name', 'Tiesverse HR'),
            data.get('primary_color', '#3525cd'),
            data.get('background_color', '#f3f4fa'),
            data.get('card_color', '#ffffff'),
            data.get('text_color', '#1b1b1f'),
            data.get('button_text_color', '#ffffff'),
            data.get('font_family', 'Arial, sans-serif'),
            1 if data.get('html_mode') else 0,
            data.get('custom_html', ''), now_iso(), template_key,
        ],
    )
    return mail_template(template_key)


def create_document_request(candidate, phase, requirements, expires_at):
    request_id = secrets.token_hex(16)
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    now = now_iso()
    _query(
        """INSERT INTO hr_document_requests
           (id,candidate_id,candidate_name,candidate_email,phase,token_hash,requirements_json,
            status,expires_at,created_at,updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        [
            request_id, str(candidate.id), candidate.full_name, candidate.email, phase,
            token_hash, json.dumps(requirements), 'pending', expires_at, now, now,
        ],
    )
    return request_id, token


def request_by_token(token):
    token_hash = hashlib.sha256(str(token).encode()).hexdigest()
    rows = _query(
        'SELECT * FROM hr_document_requests WHERE token_hash=? LIMIT 1',
        [token_hash],
    )
    if not rows:
        return None
    row = rows[0]
    row['requirements'] = json.loads(row.get('requirements_json') or '[]')
    row['documents'] = _query(
        """SELECT id,document_type,original_filename,content_type,size_bytes,uploaded_at
           FROM hr_candidate_documents WHERE request_id=? ORDER BY uploaded_at DESC""",
        [row['id']],
    )
    return row


def save_candidate_document(request_id, candidate_id, document_type, filename, content_type, size, r2_key):
    document_id = secrets.token_hex(16)
    _query(
        """INSERT INTO hr_candidate_documents
           (id,request_id,candidate_id,document_type,original_filename,content_type,
            size_bytes,r2_key,uploaded_at) VALUES (?,?,?,?,?,?,?,?,?)""",
        [
            document_id, request_id, candidate_id, document_type, filename,
            content_type, size, r2_key, now_iso(),
        ],
    )
    return document_id


def mark_request_submitted(request_id):
    _query(
        "UPDATE hr_document_requests SET status='submitted',submitted_at=?,updated_at=? WHERE id=?",
        [now_iso(), now_iso(), request_id],
    )
