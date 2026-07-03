-- Tiesverse HR schema for Cloudflare D1 (SQLite)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS certificate_categories (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS certificate_template_metadata (
  template_id TEXT PRIMARY KEY,
  template_name TEXT NOT NULL,
  category_id TEXT NOT NULL,
  category_name TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (category_id) REFERENCES certificate_categories(id)
);

INSERT OR IGNORE INTO certificate_categories VALUES
('general','General',datetime('now')),
('webinar','Webinar',datetime('now')),
('offer-letter','Offer Letter',datetime('now')),
('internship','Internship',datetime('now')),
('employment','Employment',datetime('now'));

CREATE TABLE IF NOT EXISTS hr_certificate_records (
  id TEXT PRIMARY KEY,
  certificate_id TEXT NOT NULL UNIQUE,
  category TEXT NOT NULL DEFAULT 'general',
  source_type TEXT NOT NULL,
  source_ref TEXT NOT NULL,
  person_name TEXT NOT NULL,
  person_email TEXT NOT NULL DEFAULT '',
  subject_title TEXT NOT NULL,
  template_id TEXT NOT NULL,
  template_name TEXT NOT NULL,
  data_json TEXT NOT NULL DEFAULT '{}',
  email_status TEXT NOT NULL DEFAULT 'not_sent',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(source_type, source_ref, template_id)
);
CREATE INDEX IF NOT EXISTS idx_hr_certificates_created ON hr_certificate_records(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_hr_certificates_source ON hr_certificate_records(source_type, source_ref);
CREATE INDEX IF NOT EXISTS idx_hr_certificates_category ON hr_certificate_records(category);

CREATE TABLE IF NOT EXISTS hr_policies (
  policy_id TEXT PRIMARY KEY,
  policy_name TEXT NOT NULL,
  category TEXT NOT NULL,
  version TEXT NOT NULL DEFAULT 'v1.0',
  effective_date TEXT,
  approved_by TEXT NOT NULL DEFAULT '',
  drive_link TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('active','draft','archived')),
  content TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hr_document_requests (
  id TEXT PRIMARY KEY,
  candidate_id TEXT NOT NULL,
  candidate_name TEXT NOT NULL,
  candidate_email TEXT NOT NULL,
  phase TEXT NOT NULL CHECK(phase IN ('pre_joining','post_joining')),
  token_hash TEXT NOT NULL UNIQUE,
  requirements_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','submitted','expired','cancelled')),
  expires_at TEXT NOT NULL,
  submitted_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hr_doc_requests_candidate ON hr_document_requests(candidate_id, phase);

CREATE TABLE IF NOT EXISTS hr_candidate_documents (
  id TEXT PRIMARY KEY,
  request_id TEXT NOT NULL,
  candidate_id TEXT NOT NULL,
  document_type TEXT NOT NULL,
  original_filename TEXT NOT NULL,
  content_type TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  r2_key TEXT NOT NULL UNIQUE,
  uploaded_at TEXT NOT NULL,
  FOREIGN KEY (request_id) REFERENCES hr_document_requests(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_hr_documents_request ON hr_candidate_documents(request_id);

CREATE TABLE IF NOT EXISTS hr_mail_templates (
  template_key TEXT PRIMARY KEY CHECK(template_key IN ('pre_joining','post_joining')),
  name TEXT NOT NULL,
  subject TEXT NOT NULL,
  heading TEXT NOT NULL,
  body TEXT NOT NULL,
  button_text TEXT NOT NULL,
  footer TEXT NOT NULL DEFAULT '',
  sender_name TEXT NOT NULL DEFAULT 'Tiesverse HR',
  primary_color TEXT NOT NULL DEFAULT '#3525cd',
  background_color TEXT NOT NULL DEFAULT '#f3f4fa',
  card_color TEXT NOT NULL DEFAULT '#ffffff',
  text_color TEXT NOT NULL DEFAULT '#1b1b1f',
  button_text_color TEXT NOT NULL DEFAULT '#ffffff',
  font_family TEXT NOT NULL DEFAULT 'Arial, sans-serif',
  html_mode INTEGER NOT NULL DEFAULT 0,
  custom_html TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL
);

INSERT OR IGNORE INTO hr_mail_templates
(template_key,name,subject,heading,body,button_text,footer,sender_name,
 primary_color,background_color,card_color,text_color,button_text_color,font_family,
 html_mode,custom_html,updated_at) VALUES
('pre_joining','Pre-joining Documents','Pre-joining document submission — Tiesverse',
 'Pre-joining documents',
 'Dear {{candidate_name}},\n\nPlease submit the required pre-joining documents securely using the button below. This unique link expires in seven days.',
 'Upload required documents',
 'If you were not expecting this request, contact the Tiesverse HR team.',
 'Tiesverse HR','#3525cd','#f3f4fa','#ffffff','#1b1b1f','#ffffff','Arial, sans-serif',0,'',datetime('now')),
('post_joining','Post-joining Documents','Post-joining document submission — Tiesverse',
 'Post-joining documents',
 'Dear {{candidate_name}},\n\nPlease complete your employee records by submitting the required post-joining documents using the secure button below. This unique link expires in seven days.',
 'Upload required documents',
 'If you need help, contact the Tiesverse HR team.',
 'Tiesverse HR','#3525cd','#f3f4fa','#ffffff','#1b1b1f','#ffffff','Arial, sans-serif',0,'',datetime('now'));

INSERT OR IGNORE INTO hr_policies VALUES
('POL-01','Code of Conduct','Ethics','v1.0','2026-01-01','HR Head','','active','',datetime('now'),datetime('now')),
('POL-02','Leave & Attendance Policy','Attendance','v1.0','2026-01-01','HR Head','','active','',datetime('now'),datetime('now')),
('POL-03','Grievance Redressal Policy','Welfare','v1.0','2026-01-01','HR Head','','active','',datetime('now'),datetime('now')),
('POL-04','Internship & Volunteer Policy','Programs','v1.0','2026-02-01','HR Head','','active','',datetime('now'),datetime('now')),
('POL-05','Anti-Harassment Policy','Ethics','v1.1','2026-03-01','HR Head','','active','',datetime('now'),datetime('now')),
('POL-06','Performance Review Policy','Performance','v1.0','2026-04-01','HR Head','','active','',datetime('now'),datetime('now')),
('POL-07','Hiring & Recruitment SOP','Hiring','v1.0','2026-05-01','HR Head','','active','',datetime('now'),datetime('now')),
('POL-08','Award & Recognition Policy','Engagement','v1.0','2026-06-01','HR Head','','draft','',datetime('now'),datetime('now'));
