import './WebinarsWorkshops.css';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import SeoCoach from '../../components/SeoCoach';
import DescriptionReview from '../../components/DescriptionReview';
import EventEditorialFields from '../../components/EventEditorialFields';
import FormQuestionsTab from '../../components/FormQuestionsTab';
import { fuzzyMatch } from '../../utils/fuzzySearch';
import { useNavigate } from 'react-router-dom';
import {
  ArrowLeft, Award, BarChart3, CalendarClock, ChevronDown, ChevronUp, ClipboardList, Download, Edit2, FileQuestion,
  Mail, Mic2, Plus, Save, Search, Send, Trash2, Upload, Users, Video, X,
} from 'lucide-react';
import {
  createEventRegistration, deleteEventRegistration,
  updateEventRegistration, getEventRegistrations,
  refundRegistration, syncRegistrationPayment, manageMeetingGuest,
  getFormQuestions, createFormQuestion, updateFormQuestion,
  deleteFormQuestion, reorderFormQuestions,
  getFormSections, createFormSection, updateFormSection,
  deleteFormSection, reorderFormSections,
  getEventGuests, createEventSpeaker, deleteEventSpeaker,
  fetchWebinarRegistrationQr, downloadWebinarRegistrationQr, openWebinarRegistrationQr,
  getWebinarRegistrationsFull, markAttended, getMasterSheetAudience,
  getActiveCrewRegistrationPreview, registerActiveCrewBatch,
  webinarBroadcast, webinarEmailPreview, getWebinarSendHistory, getWebinarMyAccess,
  getAutoCertificates, saveAutoCertificates, previewWebinarCertificate, saveCustomReminder,
  generateWebinarMeeting, getWebinarMeetingGuests,
  getEmailTemplates, getEmailTemplatesSlim, getSESSenders,
  uploadImage, uploadFile,
} from '../../apiClient';
import { listCertificateTemplates, getCertificateTemplate, generateCertificate } from '../Certificates/certificateApi';
import { variableNamesFromElements } from '../Certificates/certificateUtils';
import ScheduleCalendar from '../../components/ScheduleCalendar.jsx';

/* ─── constants ─────────────────────────────────────────────── */
const EMPTY_ITEM = {
  kind: 'webinar', title: '', description: '', date: '', time_tz: '',
  start_date: '', end_date: '', public_faqs: [], interesting_facts: [],
  host: '', host_image_url: '', price: 0, recovery_discount_inr: 0, cover_url: '', status: 'upcoming',
};

const toSlug = (str) =>
  String(str || '').toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
const recoveryDiscount = (form) =>
  form.kind === 'webinar' && Number(form.price) > 0
    ? Number(form.recovery_discount_inr) || 0 : 0;

// Registrant data fields available to map onto certificate fields + email tokens.
const REG_FIELDS = [
  ['name', 'Participant name'],
  ['email', 'Email'],
  ['phone', 'Phone'],
  ['organization', 'Organisation'],
  ['role', 'Role / designation'],
  ['city', 'City'],
  ['country', 'Country'],
  ['event_title', 'Event title'],
  ['event_date', 'Event date'],
  ['event_speakers', 'Guest speakers (from the Guest Speaker tab)'],
  ['event_type', 'Event type (Policy Dialogue / Workshop)'],
];
const REG_SAMPLE = {
  name: 'Aarav Sharma', email: 'aarav@example.com', phone: '+91 98765 43210',
  organization: 'IIT Bombay', role: 'Student', city: 'Mumbai', country: 'India',
};
// Certificate fields auto-filled from the EVENT itself (title, date, speakers,
// type) — the server puts these on every recipient row, so nothing is typed.
const EVENT_SOURCES = new Set(['event_title', 'event_date', 'event_speakers', 'event_type']);
// Guess the best registrant field for a certificate variable name.
// Mirrored by _auto_cert_source in webinar_app/views.py — keep the two in step.
const autoCertSource = (varName) => {
  const n = (varName || '').toLowerCase();
  if (n.includes('speaker') || n.includes('guest')) return 'event_speakers';
  if (n === 'event_type' || n === 'type' || n === 'kind' || n.includes('event_type')) return 'event_type';
  // 'title' is the EVENT title; a job title is position / designation / role.
  if (n.includes('event') || n.includes('webinar') || n.includes('workshop') || n.includes('topic') || n.includes('course') || n.includes('title')) return 'event_title';
  if (n.includes('email')) return 'email';
  if (/(^|[^a-z])id([^a-z]|$)|cert/.test(n)) return 'id';
  if (n.includes('name')) return 'name';
  if (n.includes('position') || n.includes('designation') || n.includes('role')) return 'role';
  if (n.includes('org') || n.includes('company') || n.includes('institut') || n.includes('college') || n.includes('university')) return 'organization';
  if (n.includes('city')) return 'city';
  if (n.includes('country')) return 'country';
  if (n.includes('date')) return 'event_date';
  if (n.includes('phone') || n.includes('mobile')) return 'phone';
  return 'custom';
};

const makeDefaultQuestions = (eKey, eType) => [
  { label: 'Full Name',                    field_type: 'text',     required: true,  order: 0, section: 1, maps_to: 'name',             placeholder: 'Your full name',                   event_key: eKey, event_type: eType },
  { label: 'Email Address',                field_type: 'email',    required: true,  order: 1, section: 1, maps_to: 'email',            placeholder: 'you@example.com',                   event_key: eKey, event_type: eType },
  { label: 'WhatsApp Number',              field_type: 'phone',    required: true,  order: 2, section: 1, maps_to: 'phone',            placeholder: 'Include country code (e.g. +91)',    event_key: eKey, event_type: eType },
  { label: 'Current Role',                 field_type: 'select',   required: true,  order: 3, section: 2, maps_to: 'role',             placeholder: 'Select your role',                   options: 'College Student,Working Professional,Researcher / Analyst,NGO / Non-Profit,Teacher / Professor,Other', event_key: eKey, event_type: eType },
  { label: 'Organization / University',    field_type: 'text',     required: true,  order: 4, section: 2, maps_to: 'organization',     placeholder: 'Where do you study or work?',        event_key: eKey, event_type: eType },
  { label: 'Country',                      field_type: 'text',     required: true,  order: 5, section: 2, maps_to: 'country',          placeholder: 'e.g. India',                         event_key: eKey, event_type: eType },
  { label: 'City',                         field_type: 'text',     required: true,  order: 6, section: 2, maps_to: 'city',             placeholder: 'e.g. New Delhi',                     event_key: eKey, event_type: eType },
  { label: 'How did you hear about this?', field_type: 'select',   required: true,  order: 7, section: 3, maps_to: 'source',           placeholder: 'Select one',                         options: 'LinkedIn,X / Twitter,Instagram,Email from TIES,TIES Website,Referral', event_key: eKey, event_type: eType },
  { label: 'What do you hope to learn?',   field_type: 'textarea', required: true,  order: 8, section: 3, maps_to: 'expectations',     placeholder: 'Your interest in this session…', event_key: eKey, event_type: eType },
  { label: 'Question for the Speaker',     field_type: 'textarea', required: false, order: 9, section: 3, maps_to: 'speaker_question', placeholder: 'Ask a targeted question (optional)', event_key: eKey, event_type: eType },
];

/* The public address of a listing.
 *
 * A workshop lives under /workshops and a webinar under /webinars. This used
 * to take `kind` and ignore it, always saying /webinars — so the link shown
 * here for a workshop pointed at a page that did not exist, and the person who
 * copied it reasonably concluded the listing was broken and made a second one. */
const previewUrl = (kind, title) =>
  `https://tiesverse.com/${kind === 'workshop' ? 'workshops' : 'webinars'}/${toSlug(title)}`;

/* Parse the listing's free-text date/time ("20 Jul 2026", "6:00 PM IST") into
   a datetime-local value, so the Meet scheduler prefills itself from the
   listing instead of the date being retyped (mirrors event_time.py). */
const MONTHS3 = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 };
function parseListingDate(text) {
  if (!text) return null;
  const t = String(text).trim().toLowerCase().replace(/,/g, ' ');
  let m = t.match(/(\d{4})-(\d{1,2})-(\d{1,2})/);                       // ISO
  if (m) return { y: +m[1], mo: +m[2] - 1, d: +m[3] };
  m = t.match(/(\d{1,2})\s*[/.]\s*(\d{1,2})\s*[/.]\s*(\d{4})/);         // 20/07/2026
  if (m) return { y: +m[3], mo: +m[2] - 1, d: +m[1] };
  m = t.match(/(\d{1,2})(?:st|nd|rd|th)?\s+(?:and\s+\d{1,2}(?:st|nd|rd|th)?\s+)?([a-z]{3,9})\s+(\d{4})/);
  if (m && MONTHS3[m[2].slice(0, 3)] !== undefined) return { y: +m[3], mo: MONTHS3[m[2].slice(0, 3)], d: +m[1] };
  m = t.match(/(\d{1,2})\s+([a-z]{3,9})\s+(\d{4})/);                    // 20 Jul 2026
  if (m && MONTHS3[m[2].slice(0, 3)] !== undefined) return { y: +m[3], mo: MONTHS3[m[2].slice(0, 3)], d: +m[1] };
  m = t.match(/([a-z]{3,9})\s+(\d{1,2})\s+(\d{4})/);                    // Jul 20 2026
  if (m && MONTHS3[m[1].slice(0, 3)] !== undefined) return { y: +m[3], mo: MONTHS3[m[1].slice(0, 3)], d: +m[2] };
  return null;
}
function parseListingTime(text) {
  const m = String(text || '').trim().toLowerCase().match(/(\d{1,2})(?::(\d{2}))?\s*(am|pm)?/);
  if (!m) return null;
  let h = +m[1];
  const min = +(m[2] || 0);
  if (m[3] === 'pm' && h !== 12) h += 12;
  if (m[3] === 'am' && h === 12) h = 0;
  return (h >= 0 && h <= 23 && min <= 59) ? { h, min } : null;
}
function formatListingDates(start, end) {
  if (!start) return '';
  const fmt = iso => {
    const [year, month, day] = iso.split('-').map(Number);
    return new Date(year, month - 1, day).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
  };
  if (!end || end === start) return fmt(start);
  const [sy, sm, sd] = start.split('-').map(Number);
  const [ey, em, ed] = end.split('-').map(Number);
  return sy === ey && sm === em ? `${sd} and ${ed} ${new Date(sy, sm - 1, 1).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })}` : `${fmt(start)} and ${fmt(end)}`;
}
function timeInputValue(value) {
  const t = parseListingTime(value);
  return t ? `${String(t.h).padStart(2, '0')}:${String(t.min).padStart(2, '0')}` : '';
}
function formatIST(value) {
  if (!value) return '';
  const [hours, minutes] = value.split(':').map(Number);
  return `${hours % 12 || 12}:${String(minutes).padStart(2, '0')} ${hours < 12 ? 'AM' : 'PM'} IST`;
}
function updateSessionDate(form, change) {
  const next = { ...form, ...change };
  next.date = formatListingDates(next.start_date, next.end_date);
  return next;
}
function listingStartLocal(item) {
  if (item.meeting_start) return String(item.meeting_start).slice(0, 16);

  /* The stored start date wins over the typed text.
   *
   * A session written as "26th and 27th September 2026" matches none of the
   * patterns below, so the scheduler used to prefill nothing and the meeting
   * had to be dated by hand. It also has to be the FIRST day: a two-day
   * workshop opens on the 26th, and a link dated the 27th would be a day late
   * for everyone who turned up on time. start_date is that first day. */
  if (item.start_date) {
    const iso = String(item.start_date).slice(0, 10);
    const tm0 = parseListingTime(item.time_tz) || { h: 18, min: 0 };
    const p0 = (n) => String(n).padStart(2, '0');
    return `${iso}T${p0(tm0.h)}:${p0(tm0.min)}`;
  }

  const d = parseListingDate(item.date);
  if (!d) return '';
  const tm = parseListingTime(item.time_tz) || { h: 18, min: 0 };   // visible in the field either way
  const p = (n) => String(n).padStart(2, '0');
  return `${d.y}-${p(d.mo + 1)}-${p(d.d)}T${p(tm.h)}:${p(tm.min)}`;
}
const EMPTY_Q = { label: '', field_type: 'text', placeholder: '', options: '', required: true , section: 1 };
const EMPTY_SPEAKER = { name: '', role: '', org: '', photo_url: '', quote: '', featured: false };
const FIELD_TYPES = [
  { value: 'text',     label: 'Short Text' },
  { value: 'textarea', label: 'Long Text' },
  { value: 'email',    label: 'Email' },
  { value: 'phone',    label: 'Phone' },
  { value: 'select',  label: 'Dropdown' },
  { value: 'radio',   label: 'Radio' },
  { value: 'checkbox',label: 'Checkbox' },
];
// Which capability each detail tab needs (details is always shown to viewers).
const TAB_CAP = {
  details: 'view', questions: 'manage_questions', registrations: 'manage_registrations',
  meeting: 'manage_meeting', emails: 'send_emails', speaker: 'manage_speakers',
  analytics: 'view',
};
const TABS = [
  { key: 'details',       label: 'Details',        icon: Edit2 },
  { key: 'questions',     label: 'Form Questions', icon: FileQuestion },
  { key: 'registrations', label: 'Registrations',  icon: ClipboardList },
  { key: 'meeting',       label: 'Meeting',        icon: Video },
  { key: 'emails',        label: 'Emails',         icon: Mail },
  { key: 'speaker',       label: 'Guest Speaker',  icon: Mic2 },
  { key: 'analytics',     label: 'Analytics',      icon: BarChart3 },
];

/* ─── helpers ────────────────────────────────────────────────── */
const eventKey = (item) => String(item?.id || item?.title || '');
const badge = (kind) => kind === 'webinar' ? 'Webinar' : 'Workshop';

/* ═══════════════════════════════════════════════════════════════
   Sub-component: RegistrationsTab
   ═══════════════════════════════════════════════════════════════ */
/* ═══════════════════════════════════════════════════════════════
   Sub-component: AnalyticsTab — one screen answering "how is this going?"
   ═══════════════════════════════════════════════════════════════ */

// Enough hues to tell channels apart, ordered so the first few stay distinct.
const CHART_COLOURS = ['#fe7a00', '#2563eb', '#10b981', '#a855f7', '#f43f5e', '#0891b2', '#eab308', '#64748b'];

/** A donut drawn as SVG arcs — no chart library, so nothing else to ship. */
function Donut({ slices, total, size = 168, label }) {
  const stroke = 22;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  let offset = 0;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label}>
      <g transform={`rotate(-90 ${size / 2} ${size / 2})`}>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--outline-variant)" strokeWidth={stroke} />
        {total > 0 && slices.map((s, i) => {
          const len = (s.value / total) * c;
          const el = (
            <circle key={s.label} cx={size / 2} cy={size / 2} r={r} fill="none"
              stroke={s.colour} strokeWidth={stroke}
              strokeDasharray={`${len} ${c - len}`} strokeDashoffset={-offset}>
              <title>{`${s.label}: ${s.value}`}</title>
            </circle>
          );
          offset += len;
          return el;
        })}
      </g>
      <text x="50%" y="47%" textAnchor="middle" fontSize="26" fontWeight="800" fill="var(--text-main)">{total}</text>
      <text x="50%" y="62%" textAnchor="middle" fontSize="10.5" fill="var(--text-muted)"
        style={{ letterSpacing: '.08em', textTransform: 'uppercase' }}>registered</text>
    </svg>
  );
}

const Stat = ({ label, value, sub, tone }) => (
  <div style={{
    border: '1px solid var(--outline-variant)', borderRadius: 12, padding: '14px 16px',
    background: 'var(--surface)', minWidth: 0,
  }}>
    <div style={{ fontSize: 11, fontWeight: 700, letterSpacing: '.06em', textTransform: 'uppercase', color: 'var(--text-muted)' }}>{label}</div>
    <div style={{ fontSize: 26, fontWeight: 800, lineHeight: 1.15, marginTop: 4, color: tone || 'var(--text-main)' }}>{value}</div>
    {sub && <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 2 }}>{sub}</div>}
  </div>
);

function AnalyticsTab({ item }) {
  const eKey = toSlug(item.title || '');
  const [rows, setRows] = useState(null);

  useEffect(() => {
    let alive = true;
    getWebinarRegistrationsFull(eKey, item.id)
      .then((r) => { if (alive) setRows(Array.isArray(r) ? r : []); })
      .catch(() => { if (alive) setRows([]); });
    return () => { alive = false; };
  }, [eKey, item.id]);

  if (rows === null) return <div className="ww-tab-body"><p className="ww-tab-hint">Loading…</p></div>;

  const total = rows.length;
  const isPaidRow = (r) => (!Number(r.payment_required) ? true : String(r.payment_status || '').toLowerCase() === 'paid');
  const paid = rows.filter(isPaidRow).length;
  const pending = rows.filter((r) => String(r.payment_status || '').toLowerCase() === 'pending').length;
  const failed = rows.filter((r) => String(r.payment_status || '').toLowerCase() === 'failed').length;
  const refunded = rows.filter((r) => String(r.payment_status || '').toLowerCase().includes('refund')).length;
  const attended = rows.filter((r) => Number(r.attended) === 1).length;

  // Revenue: final_amount is stored in paise and already reflects coupons.
  //
  // Gross is every payment that was actually taken, INCLUDING the ones later
  // refunded — money has to be counted in before it can be counted back out.
  // Netting refunds off a gross that excluded refunded rows produced a
  // negative "Collected": three 99-rupee refunds were subtracted from a gross
  // that had never contained them.
  const tookMoney = (r) => {
    if (!Number(r.payment_required)) return false;   // free seats are not revenue
    const st = String(r.payment_status || '').toLowerCase();
    return st === 'paid' || st.includes('refund');
  };
  const grossPaise = rows.filter(tookMoney)
    .reduce((s, r) => s + Number(r.final_amount || r.amount || 0), 0);
  const refundedPaise = rows.reduce((s, r) => s + Number(r.refund_amount || 0), 0);
  const inr = (paise) => `₹${Math.round(paise / 100).toLocaleString('en-IN')}`;

  // Where they came from — the campaign tag, else the self-reported answer.
  const tally = new Map();
  rows.forEach((r) => {
    const key = String(r.utm_source || '').trim().toLowerCase()
      || String(r.source || '').trim().toLowerCase()
      || 'direct / untagged';
    tally.set(key, (tally.get(key) || 0) + 1);
  });
  const sources = [...tally.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([label, value], i) => ({ label, value, colour: CHART_COLOURS[i % CHART_COLOURS.length] }));
  const topCount = sources[0]?.value || 1;

  // Sign-ups are only half the story: a channel can fill the list and sell
  // nothing. Credit goes to the link the payment actually came through, since
  // someone who retries can arrive from a different link each time.
  const paidTally = new Map();
  rows.forEach((r) => {
    if (String(r.payment_status || '').toLowerCase() !== 'paid') return;
    const key = String(r.utm_source || '').trim().toLowerCase()
      || String(r.source || '').trim().toLowerCase()
      || 'direct / untagged';
    const acc = paidTally.get(key) || { paid: 0, paise: 0 };
    acc.paid += 1;
    acc.paise += Number(r.final_amount || r.amount || 0);
    paidTally.set(key, acc);
  });
  const revenueSources = sources
    .map((s) => {
      const acc = paidTally.get(s.label) || { paid: 0, paise: 0 };
      return {
        ...s,
        paid: acc.paid,
        paise: acc.paise,
        conversion: s.value ? Math.round((acc.paid / s.value) * 100) : 0,
      };
    })
    .sort((a, b) => b.paise - a.paise || b.value - a.value);
  const topRevenue = Math.max(1, ...revenueSources.map((s) => s.paise));

  // Registrations per day, most recent fortnight, so a push is visible.
  const byDay = new Map();
  rows.forEach((r) => {
    const d = String(r.registered_at || '').slice(0, 10);
    if (d) byDay.set(d, (byDay.get(d) || 0) + 1);
  });
  const days = [...byDay.entries()].sort((a, b) => a[0].localeCompare(b[0])).slice(-14);
  const dayMax = Math.max(1, ...days.map(([, n]) => n));

  const pct = (n) => (total ? Math.round((n / total) * 100) : 0);

  return (
    <div className="ww-tab-body">
      <p className="ww-tab-hint" style={{ margin: '0 0 14px' }}>
        Everything about this {badge(item.kind).toLowerCase()} at a glance — who registered, who paid,
        who turned up, and which link brought them.
      </p>

      {total === 0 ? (
        <p style={{ fontSize: 13.5, color: 'var(--text-muted)' }}>No registrations yet. Share a link from the Details tab and the numbers appear here.</p>
      ) : (
        <>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: 12, marginBottom: 18 }}>
            <Stat label="Registered" value={total} />
            <Stat label="Paid / confirmed" value={paid} sub={`${pct(paid)}% of registrations`} tone="#10b981" />
            <Stat label="Pending payment" value={pending} sub={pending ? 'Not yet paid' : 'Nothing outstanding'} tone={pending ? '#d97706' : undefined} />
            <Stat label="Attended" value={attended} sub={`${pct(attended)}% turned up`} />
            {/* Both halves of the sum, so the net figure can be checked at a
                glance rather than taken on trust. */}
            <Stat label="Collected" value={inr(grossPaise - refundedPaise)}
              sub={refundedPaise
                ? `${inr(grossPaise)} in, ${inr(refundedPaise)} refunded to ${refunded}`
                : (failed ? `${failed} failed` : 'net of refunds')} />
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 260px) minmax(0, 1fr)', gap: 18, alignItems: 'start' }}>
            <div style={{ border: '1px solid var(--outline-variant)', borderRadius: 12, padding: 16, background: 'var(--surface)' }}>
              <h4 style={{ margin: '0 0 12px', fontSize: 13, fontWeight: 800, color: 'var(--text-main)' }}>Where they came from</h4>
              <div style={{ display: 'grid', placeItems: 'center' }}>
                <Donut slices={sources} total={total} label="Registrations by source" />
              </div>
              <div style={{ display: 'grid', gap: 6, marginTop: 12 }}>
                {sources.slice(0, 8).map((s) => (
                  <div key={s.label} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }}>
                    <span style={{ width: 10, height: 10, borderRadius: 3, background: s.colour, flex: 'none' }} />
                    <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: 'var(--text-main)' }}>{s.label}</span>
                    <strong style={{ color: 'var(--text-main)' }}>{s.value}</strong>
                    <span style={{ color: 'var(--text-muted)', minWidth: 34, textAlign: 'right' }}>{pct(s.value)}%</span>
                  </div>
                ))}
              </div>
            </div>

            <div style={{ display: 'grid', gap: 18 }}>
              <div style={{ border: '1px solid var(--outline-variant)', borderRadius: 12, padding: 16, background: 'var(--surface)' }}>
                <h4 style={{ margin: '0 0 12px', fontSize: 13, fontWeight: 800, color: 'var(--text-main)' }}>Registrations by channel</h4>
                <div style={{ display: 'grid', gap: 9 }}>
                  {sources.map((s) => (
                    <div key={s.label} style={{ display: 'grid', gridTemplateColumns: '130px 1fr 40px', gap: 10, alignItems: 'center' }}>
                      <span style={{ fontSize: 12, color: 'var(--text-main)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{s.label}</span>
                      <span style={{ height: 9, borderRadius: 6, background: 'var(--outline-variant)', overflow: 'hidden' }}>
                        <span style={{ display: 'block', height: '100%', width: `${(s.value / topCount) * 100}%`, background: s.colour, borderRadius: 6 }} />
                      </span>
                      <strong style={{ fontSize: 12.5, textAlign: 'right', color: 'var(--text-main)' }}>{s.value}</strong>
                    </div>
                  ))}
                </div>
              </div>

              <div style={{ border: '1px solid var(--outline-variant)', borderRadius: 12, padding: 16, background: 'var(--surface)' }}>
                <h4 style={{ margin: '0 0 4px', fontSize: 13, fontWeight: 800, color: 'var(--text-main)' }}>Paying customers by channel</h4>
                <p style={{ margin: '0 0 12px', fontSize: 11.5, color: 'var(--text-muted)' }}>
                  Which links bring money, not just sign-ups. Credited to the link the payment came through.
                </p>
                {paid === 0 ? (
                  <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-muted)' }}>No payments yet.</p>
                ) : (
                  <div style={{ display: 'grid', gap: 9 }}>
                    {revenueSources.map((s) => (
                      <div key={s.label} style={{ display: 'grid', gridTemplateColumns: '130px 1fr 92px', gap: 10, alignItems: 'center' }}>
                        <span style={{ fontSize: 12, color: 'var(--text-main)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{s.label}</span>
                        <span style={{ height: 9, borderRadius: 6, background: 'var(--outline-variant)', overflow: 'hidden' }}>
                          <span style={{
                            display: 'block', height: '100%', borderRadius: 6,
                            width: `${(s.paise / topRevenue) * 100}%`,
                            // Grey where a channel produced sign-ups but no money,
                            // so a dead channel cannot be mistaken for a small one.
                            background: s.paise ? s.colour : 'var(--outline-variant)',
                          }} />
                        </span>
                        <span style={{ fontSize: 12, textAlign: 'right', color: 'var(--text-main)', whiteSpace: 'nowrap' }}>
                          <strong>{inr(s.paise)}</strong>
                          <span style={{ color: 'var(--text-muted)' }}> · {s.paid}/{s.value}</span>
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div style={{ border: '1px solid var(--outline-variant)', borderRadius: 12, padding: 16, background: 'var(--surface)' }}>
                <h4 style={{ margin: '0 0 4px', fontSize: 13, fontWeight: 800, color: 'var(--text-main)' }}>Sign-ups per day</h4>
                <p style={{ margin: '0 0 12px', fontSize: 11.5, color: 'var(--text-muted)' }}>Last {days.length} day{days.length === 1 ? '' : 's'} with registrations</p>
                <div style={{ display: 'flex', alignItems: 'flex-end', gap: 6, height: 110 }}>
                  {days.map(([d, n]) => (
                    <div key={d} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 5, minWidth: 0 }}>
                      <span style={{ fontSize: 10.5, color: 'var(--text-muted)' }}>{n}</span>
                      <span title={`${d}: ${n}`} style={{
                        width: '100%', maxWidth: 34, height: `${(n / dayMax) * 76}px`, minHeight: 4,
                        background: 'var(--primary, #fe7a00)', borderRadius: '5px 5px 0 0',
                      }} />
                      <span style={{ fontSize: 9.5, color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>{d.slice(8)}/{d.slice(5, 7)}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div style={{ border: '1px solid var(--outline-variant)', borderRadius: 12, padding: 16, background: 'var(--surface)' }}>
                <h4 style={{ margin: '0 0 12px', fontSize: 13, fontWeight: 800, color: 'var(--text-main)' }}>Payment status</h4>
                <div style={{ display: 'flex', height: 12, borderRadius: 7, overflow: 'hidden', background: 'var(--outline-variant)' }}>
                  {[['Paid', paid, '#10b981'], ['Pending', pending, '#d97706'], ['Failed', failed, '#dc2626'], ['Refunded', refunded, '#64748b']]
                    .filter(([, n]) => n > 0)
                    .map(([label, n, colour]) => (
                      <span key={label} title={`${label}: ${n}`} style={{ width: `${(n / total) * 100}%`, background: colour }} />
                    ))}
                </div>
                <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', marginTop: 10, fontSize: 12 }}>
                  {[['Paid', paid, '#10b981'], ['Pending', pending, '#d97706'], ['Failed', failed, '#dc2626'], ['Refunded', refunded, '#64748b']]
                    .map(([label, n, colour]) => (
                      <span key={label} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--text-muted)' }}>
                        <span style={{ width: 9, height: 9, borderRadius: 3, background: colour }} />
                        {label} <strong style={{ color: 'var(--text-main)' }}>{n}</strong>
                      </span>
                    ))}
                </div>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

/**
 * Which channels actually brought people in.
 *
 * Counts the tagged link each registrant arrived through. Untagged arrivals
 * are shown as "direct or untagged" rather than hidden, so the numbers always
 * add up to the total and a channel is never credited by omission.
 */
function SourceBreakdown({ rows, active = 'all', onPick }) {
  if (!rows.length) return null;
  const tally = new Map();
  rows.forEach((r) => {
    const key = String(r.utm_source || '').trim().toLowerCase() || 'direct or untagged';
    tally.set(key, (tally.get(key) || 0) + 1);
  });
  const sorted = [...tally.entries()].sort((a, b) => b[1] - a[1]);
  if (sorted.length === 1 && sorted[0][0] === 'direct or untagged') return null;

  return (
    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', margin: '0 0 12px' }}>
      <span style={{ fontSize: 11.5, fontWeight: 700, letterSpacing: '.04em', color: 'var(--text-muted)', textTransform: 'uppercase' }}>
        Came from
      </span>
      {sorted.map(([src, n]) => {
        const on = active === src;
        return (
          <button key={src} type="button" onClick={() => onPick && onPick(on ? 'all' : src)}
            title={on ? 'Show everyone' : `Show only people who came from ${src}`}
            style={{
              display: 'inline-flex', alignItems: 'baseline', gap: 6, padding: '4px 11px', borderRadius: 20,
              border: `1px solid ${on ? 'var(--primary)' : 'var(--outline-variant)'}`,
              background: on ? 'var(--primary)' : 'var(--surface)', fontSize: 12, cursor: onPick ? 'pointer' : 'default',
              fontFamily: 'inherit',
            }}>
            <strong style={{ color: on ? '#fff' : 'var(--text-main)' }}>{src}</strong>
            <span style={{ color: on ? 'rgba(255,255,255,.8)' : 'var(--text-muted)' }}>{n}</span>
          </button>
        );
      })}
    </div>
  );
}

/**
 * Refund controls for one registration.
 *
 * Money leaves the account here, so nothing happens on a single click: the
 * amount is shown, a reason is asked for, and the confirm step names the
 * person and the sum. "Check with Razorpay" re-reads the payment for rows that
 * drifted (a refund issued from Razorpay's own dashboard, say).
 */
/** Answers to the admin's own questions, as [question, answer] pairs.
 *  Anything unreadable is skipped rather than thrown: one malformed row must
 *  not take the whole registrations list down with it. */
function parseCustomAnswers(raw) {
  if (!raw) return [];
  try {
    const obj = typeof raw === 'string' ? JSON.parse(raw) : raw;
    if (!obj || typeof obj !== 'object') return [];
    return Object.entries(obj).filter(([q, a]) => q && a);
  } catch { return []; }
}

function RefundPanel({ row, paidAmount, eventKey, onDone, setMsg }) {
  const [open, setOpen]     = useState(false);
  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy]     = useState(false);

  /* Refunding somebody does not decide whether they should still be in the
     room: a partial refund often means they are still coming, and a full one
     usually means they are not. Rather than guess, the guest list is left to
     be set here by hand, next to the refund that prompted the question. */
  const setGuest = async (action) => {
    const email = (row.email || '').trim();
    if (!email) return setMsg('That registration has no email address.');
    const who = row.name ? `${row.name} (${email})` : email;
    if (!window.confirm(
      action === 'add'
        ? `Add ${who} to the meeting guest list?\n\nThey will be able to join the Meet.`
        : `Remove ${who} from the meeting guest list?\n\nThey will no longer be able to join the Meet.`,
    )) return;
    setBusy(true);
    const res = await manageMeetingGuest({ event_key: eventKey, action, email, notify: false });
    setBusy(false);
    if (res?.status === 'ok') {
      setMsg(action === 'add' ? `${email} added to the guest list.` : `${email} removed from the guest list.`);
    } else {
      setMsg(res?.error || 'Could not update the guest list.');
    }
  };

  const refundedRupees = Math.round(Number(row.refund_amount || 0) / 100);
  const remaining = Math.max(0, paidAmount - refundedRupees);
  const fullyRefunded = String(row.payment_status || '') === 'refunded' || remaining <= 0;

  const doRefund = async () => {
    const asked = amount.trim() === '' ? remaining : Number(amount);
    if (!Number.isFinite(asked) || asked <= 0) return setMsg('Enter a refund amount in rupees.');
    if (asked > remaining) return setMsg(`Only ₹${remaining.toLocaleString('en-IN')} is still refundable.`);
    if (!window.confirm(
      `Refund ₹${asked.toLocaleString('en-IN')} to ${row.name || row.email}?\n\n`
      + 'This sends the money back through Razorpay and cannot be undone.',
    )) return;
    setBusy(true);
    const res = await refundRegistration({
      registration_id: row.id,
      amount: amount.trim() === '' ? undefined : asked,
      reason: reason.trim(),
    });
    setBusy(false);
    if (res?.success) {
      setMsg(`Refunded ₹${Math.round((res.refund_amount || 0) / 100).toLocaleString('en-IN')} — ${res.payment_status.replace(/_/g, ' ')}.`);
      setOpen(false); setAmount(''); setReason('');
      onDone?.();
    } else setMsg(res?.error || 'Refund failed.');
  };

  const doSync = async () => {
    setBusy(true);
    const res = await syncRegistrationPayment({ registration_id: row.id });
    setBusy(false);
    if (res?.success) {
      setMsg(`Razorpay says: ${res.razorpay_status || '—'}`
        + (res.amount_refunded ? `, ₹${Math.round(res.amount_refunded / 100).toLocaleString('en-IN')} refunded.` : ', nothing refunded.'));
      onDone?.();
    } else setMsg(res?.error || 'Could not reach Razorpay.');
  };

  return (
    <div className="ww-reg-exp-qa" style={{ borderTop: '1px solid var(--outline-variant)', paddingTop: 12, marginTop: 4 }}>
      <label>Payment</label>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginTop: 6 }}>
        <span style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
          Paid ₹{paidAmount.toLocaleString('en-IN')}
          {refundedRupees > 0 && ` · refunded ₹${refundedRupees.toLocaleString('en-IN')}`}
          {!fullyRefunded && refundedRupees > 0 && ` · ₹${remaining.toLocaleString('en-IN')} left`}
        </span>
        <button type="button" className="ww-btn ww-btn-ghost" onClick={doSync} disabled={busy} style={{ padding: '5px 11px', fontSize: 12 }}>
          Check with Razorpay
        </button>
        {!fullyRefunded && (
          <button type="button" className="ww-btn ww-btn-ghost" onClick={() => setOpen((o) => !o)} disabled={busy}
            style={{ padding: '5px 11px', fontSize: 12, color: '#dc2626', borderColor: '#dc2626' }}>
            {open ? 'Cancel' : 'Refund…'}
          </button>
        )}
        {fullyRefunded && (
          <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-muted)' }}>FULLY REFUNDED</span>
        )}
      </div>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginTop: 8 }}>
        <span style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>Meeting guest list</span>
        <button type="button" className="ww-btn ww-btn-ghost" onClick={() => setGuest('add')} disabled={busy}
          style={{ padding: '5px 11px', fontSize: 12 }}>
          Add to guest list
        </button>
        <button type="button" className="ww-btn ww-btn-ghost" onClick={() => setGuest('remove')} disabled={busy}
          style={{ padding: '5px 11px', fontSize: 12, color: '#dc2626', borderColor: '#dc2626' }}>
          Remove from guest list
        </button>
      </div>
      {row.refund_notes && (
        <p style={{ margin: '6px 0 0', fontSize: 11.5, color: 'var(--text-muted)' }}>{row.refund_notes}</p>
      )}
      {open && (
        <div style={{ display: 'grid', gap: 8, marginTop: 10, maxWidth: 460 }}>
          <input
            value={amount} onChange={(e) => setAmount(e.target.value)}
            placeholder={`Amount in ₹ (blank = full ₹${remaining.toLocaleString('en-IN')})`}
            style={{ padding: '8px 11px', borderRadius: 8, border: '1px solid var(--outline-variant)', background: 'var(--surface)', color: 'var(--text-main)', fontSize: 13.5 }}
          />
          <input
            value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder="Reason (kept with the refund, e.g. could not attend)"
            style={{ padding: '8px 11px', borderRadius: 8, border: '1px solid var(--outline-variant)', background: 'var(--surface)', color: 'var(--text-main)', fontSize: 13.5 }}
          />
          <button type="button" className="ww-btn ww-btn-primary" onClick={doRefund} disabled={busy} style={{ justifySelf: 'start' }}>
            {busy ? 'Refunding…' : `Refund ₹${(amount.trim() === '' ? remaining : Number(amount) || 0).toLocaleString('en-IN')}`}
          </button>
        </div>
      )}
    </div>
  );
}

function RegistrationsTab({ item, canRegisterCrew }) {
  const eKey  = toSlug(item.title || '');

  const [rows,     setRows]     = useState([]);
  const [loading,  setLoading]  = useState(true);
  const [sel,      setSel]      = useState(new Set());
  const [expanded, setExpanded] = useState(new Set());
  const [marking,  setMarking]  = useState(false);
  const [msg,      setMsg]      = useState('');
  const [crewOpen, setCrewOpen] = useState(false);
  const [crewPreview, setCrewPreview] = useState(null);
  const [crewBusy, setCrewBusy] = useState(false);
  const [crewError, setCrewError] = useState('');
  const [crewStats, setCrewStats] = useState(null);
  // Filters. Everything is cut client-side: one event's list is small.
  const [q,        setQ]        = useState('');
  const [payF,     setPayF]     = useState('all');
  const [attF,     setAttF]     = useState('all');
  const [srcF,     setSrcF]     = useState('all');
  const [ctryF,    setCtryF]    = useState('all');
  const [fromD,    setFromD]    = useState('');
  const [toD,      setToD]      = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    // Pass the pk too: slugs collide when two events ever shared a title.
    const regs = await getWebinarRegistrationsFull(eKey, item.id);
    setRows(Array.isArray(regs) ? regs : []);
    setLoading(false);
  }, [eKey, item.id]);

  // One label per row for the payment filter, matching how the row is drawn.
  const payKind = (r) => {
    const tookMoney = r.payment_required && r.payment_required !== '0' && r.payment_required !== 0;
    const status = String(r.payment_status || '').toLowerCase();
    if (tookMoney) return status.includes('refund') ? 'refunded' : (status || 'pending');
    if (r.coupon_code === 'TIES-CREW') return 'crew';
    if (r.coupon_code && Math.round(parseInt(r.discount_amount || 0) / 100) > 0) return 'free-coupon';
    return 'free';
  };
  const PAY_LABELS = { paid: 'Paid', pending: 'Payment pending', failed: 'Payment failed', refunded: 'Refunded',
                       free: 'Free', 'free-coupon': 'Free (coupon)', crew: 'Crew' };
  const dayOf = (s) => { const d = new Date(s); return isNaN(d) ? '' : d.toISOString().slice(0, 10); };
  const payOptions = useMemo(() => [...new Set(rows.map(payKind))].sort(), [rows]);
  const countryOptions = useMemo(
    () => [...new Set(rows.map((r) => String(r.country || '').trim()).filter(Boolean))].sort(), [rows]);
  const filtering = q || payF !== 'all' || attF !== 'all' || srcF !== 'all' || ctryF !== 'all' || fromD || toD;
  const clearFilters = () => { setQ(''); setPayF('all'); setAttF('all'); setSrcF('all'); setCtryF('all'); setFromD(''); setToD(''); };

  const visible = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return rows.filter((r) => {
      if (payF !== 'all' && payKind(r) !== payF) return false;
      const att = !!(r.attended && r.attended !== '0' && r.attended !== 0);
      if (attF === 'yes' && !att) return false;
      if (attF === 'no' && att) return false;
      if (srcF !== 'all' && (String(r.utm_source || '').trim().toLowerCase() || 'direct or untagged') !== srcF) return false;
      if (ctryF !== 'all' && String(r.country || '').trim() !== ctryF) return false;
      if (fromD || toD) {
        const day = dayOf(r.registered_at);
        if (!day || (fromD && day < fromD) || (toD && day > toD)) return false;
      }
      if (!needle) return true;
      return fuzzyMatch(needle, [r.name, r.email, r.phone, r.role, r.organization, r.city, r.country, r.coupon_code,
                                 r.source, r.utm_source, r.utm_campaign, r.razorpay_payment_id]);
    });
  }, [rows, q, payF, attF, srcF, ctryF, fromD, toD]);

  useEffect(() => { load(); }, [load]);

  const toggleSel = (id) => setSel(prev => {
    const n = new Set(prev); n.has(id) ? n.delete(id) : n.add(id); return n;
  });
  const allSel  = visible.length > 0 && visible.every((r) => sel.has(r.id));
  const someSel = sel.size > 0 && !allSel;
  const toggleAll = () => setSel(allSel ? new Set() : new Set(visible.map(r => r.id)));
  const toggleExp = (id) => setExpanded(prev => {
    const n = new Set(prev); n.has(id) ? n.delete(id) : n.add(id); return n;
  });

  const handleMark = async (attended) => {
    if (!sel.size) return;
    setMarking(true); setMsg('');
    await markAttended([...sel], attended, toSlug(item.title), item.id);
    await load();
    setSel(new Set());
    setMarking(false);
  };

  const openCrewPreview = async () => {
    setCrewBusy(true);
    setCrewError('');
    setCrewStats(null);
    setCrewPreview(null);
    setCrewOpen(true);
    try {
      const preview = await getActiveCrewRegistrationPreview(item.id);
      if (preview?.error) throw new Error(preview.error);
      setCrewPreview(preview);
    } catch (error) {
      setCrewError(error.message || 'Unable to check crew registrations.');
    } finally {
      setCrewBusy(false);
    }
  };

  const registerCrew = async () => {
    if (!crewPreview || crewBusy) return;
    setCrewBusy(true);
    setCrewError('');
    const totals = { processed: 0, registered: 0, skipped: 0, emailed: 0, email_failed: 0 };
    let afterId = 0;
    try {
      for (;;) {
        const batch = await registerActiveCrewBatch(item.id, afterId, crewPreview.max_member_id);
        if (batch?.error) throw new Error(batch.error);
        for (const key of Object.keys(totals)) totals[key] += Number(batch[key] || 0);
        setCrewStats({ ...totals });
        if (batch.done) break;
        if (Number(batch.next_after_id) <= afterId) throw new Error('Crew registration made no progress.');
        afterId = Number(batch.next_after_id);
      }
      await load();
      const preview = await getActiveCrewRegistrationPreview(item.id);
      if (preview?.error) throw new Error(preview.error);
      setCrewPreview(preview);
    } catch (error) {
      setCrewError(`${error.message || 'Crew registration stopped.'} Reopen the preview to resume safely.`);
    } finally {
      setCrewBusy(false);
    }
  };

  const fmtMoney = (n) => parseInt(n || 0) > 0 ? `₹${parseInt(n).toLocaleString('en-IN')}` : 'Free';
  const fmtDate  = (s) => {
    if (!s) return '—';
    const d = new Date(s);
    return isNaN(d) ? s : d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  };

  return (
    <div className="ww-tab-body">
      <div className="ww-tab-header">
        <p className="ww-tab-hint">
          {loading ? 'Loading…'
            : filtering ? `${visible.length} of ${rows.length} registrations`
            : `${rows.length} registration${rows.length !== 1 ? 's' : ''}`}
          {sel.size > 0 && <strong> · {sel.size} selected</strong>}
        </p>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {canRegisterCrew && item.status === 'upcoming' && (
            <button type="button" className="ww-btn ww-btn-ghost" onClick={openCrewPreview}>
              <Users size={15} /> Register crew
            </button>
          )}
          {sel.size > 0 && (<>
            <button className="ww-btn ww-btn-ghost" onClick={() => handleMark(true)} disabled={marking}>
              {marking ? 'Saving…' : '✓ Mark attended'}
            </button>
            <button className="ww-btn ww-btn-ghost" onClick={() => handleMark(false)} disabled={marking}>
              ✗ Unmark
            </button>
          </>)}
          <button className="ww-btn ww-btn-ghost" onClick={load} title="Refresh">↺</button>
        </div>
      </div>

      {msg && <p className="ww-err" style={{ margin: '0 0 12px' }}>{msg}</p>}

      {crewOpen && (
        <div className="ww-inner-overlay" onClick={() => { if (!crewBusy) setCrewOpen(false); }}>
          <div className="ww-inner-modal" role="dialog" aria-modal="true" aria-label="Register active crew"
            onClick={event => event.stopPropagation()}>
            <div className="ww-inner-modal-head">
              <h4>Register active crew</h4>
              <button type="button" onClick={() => setCrewOpen(false)} disabled={crewBusy} aria-label="Close">
                <X size={16} />
              </button>
            </div>
            <div className="ww-inner-modal-body">
              {crewError && <p className="ww-err" role="alert">{crewError}</p>}
              {crewPreview && (
                <>
                  <p className="ww-tab-hint">
                    {crewPreview.to_register} new seats, {crewPreview.email_retry} confirmation retries,
                    {' '}{crewPreview.already_registered} already registered.
                    {crewPreview.email_review > 0 && (
                      <> {crewPreview.email_review} email outcomes need manual review.</>
                    )}
                  </p>
                  {Number(item.price) > 0 && crewPreview.to_register > 0 && (
                    <p className="ww-tab-hint">New crew seats are complimentary. No payment will be collected.</p>
                  )}
                </>
              )}
              {crewStats && (
                <p className="ww-tab-hint" role="status">
                  {crewStats.registered} registered, {crewStats.emailed} confirmations sent,
                  {' '}{crewStats.skipped} skipped, {crewStats.email_failed} email failures.
                </p>
              )}
              {crewBusy && <p className="ww-loading" role="status">Processing crew registrations...</p>}
            </div>
            <div className="ww-inner-modal-foot">
              <button type="button" className="ww-btn ww-btn-ghost" onClick={() => setCrewOpen(false)} disabled={crewBusy}>
                Close
              </button>
              <button type="button" className="ww-btn ww-btn-primary" onClick={registerCrew}
                disabled={crewBusy || !crewPreview || (!crewPreview.to_register && !crewPreview.email_retry)}>
                <Send size={14} /> Register and email
              </button>
            </div>
          </div>
        </div>
      )}

      <SourceBreakdown rows={rows} active={srcF} onPick={setSrcF} />

      {rows.length > 0 && (
        <div className="ww-reg-filters" aria-label="Filter registrations">
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)}
            placeholder="Search name, email, phone, organisation, coupon, payment ID…" className="ww-reg-filter-search" />
          <select value={payF} onChange={(e) => setPayF(e.target.value)} aria-label="Payment">
            <option value="all">Payment: any</option>
            {payOptions.map((k) => <option key={k} value={k}>{PAY_LABELS[k] || k}</option>)}
          </select>
          <select value={attF} onChange={(e) => setAttF(e.target.value)} aria-label="Attendance">
            <option value="all">Attended: any</option>
            <option value="yes">Attended</option>
            <option value="no">Not attended</option>
          </select>
          {countryOptions.length > 1 && (
            <select value={ctryF} onChange={(e) => setCtryF(e.target.value)} aria-label="Country">
              <option value="all">Country: any</option>
              {countryOptions.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          )}
          <label>From <input type="date" value={fromD} max={toD || undefined} onChange={(e) => setFromD(e.target.value)} /></label>
          <label>to <input type="date" value={toD} min={fromD || undefined} onChange={(e) => setToD(e.target.value)} /></label>
          {filtering && (
            <button type="button" className="ww-btn ww-btn-ghost" onClick={clearFilters} style={{ padding: '6px 11px', fontSize: 12 }}>
              Clear filters
            </button>
          )}
        </div>
      )}

      <p className="ww-tab-hint" style={{ margin: '0 0 12px' }}>
        Mark who attended here. To issue certificates, go to the <strong>Emails</strong> tab and turn on <strong>“Attach a certificate PDF.”</strong>
      </p>

      {loading ? (
        <p className="ww-loading">Loading registrations…</p>
      ) : rows.length === 0 ? (
        <div className="ww-empty">
          <Users size={36} strokeWidth={1.3}/>
          <p>No registrations yet for this event.</p>
        </div>
      ) : visible.length === 0 ? (
        <div className="ww-empty">
          <Users size={36} strokeWidth={1.3}/>
          <p>No registrations match these filters.</p>
          <button type="button" className="ww-btn ww-btn-ghost" onClick={clearFilters}>Clear filters</button>
        </div>
      ) : (
        <div className="ww-reg-wrap">
          <table className="ww-reg-table">
            <thead>
              <tr>
                <th className="ww-reg-th-chk">
                  <input type="checkbox" checked={allSel} ref={el => { if (el) el.indeterminate = someSel; }} onChange={toggleAll} />
                </th>
                <th>Name / Contact</th>
                <th>Role &amp; Org</th>
                <th>Country</th>
                <th>Payment</th>
                <th>Attended</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {visible.map(r => {
                const isExp = expanded.has(r.id);
                const isSel = sel.has(r.id);
                const paid   = r.payment_required && r.payment_required !== '0' && r.payment_required !== 0;
                // Stored in paise. final_amount is what they actually paid
                // after any coupon; the base amount is only a fallback for
                // rows that predate coupons.
                const amt    = Math.round(parseInt(r.final_amount || r.amount || 0) / 100);
                const discount = Math.round(parseInt(r.discount_amount || 0) / 100);
                const status = (r.payment_status || 'free').toLowerCase();
                const attended = r.attended && r.attended !== '0' && r.attended !== 0;
                return (
                  <React.Fragment key={r.id}>
                    <tr className={`ww-reg-row${isSel ? ' is-sel' : ''}`}>
                      <td><input type="checkbox" checked={isSel} onChange={() => toggleSel(r.id)} /></td>
                      <td>
                        <span className="ww-reg-name">{r.name || '—'}</span>
                        <span className="ww-reg-sub">{r.email}</span>
                        {r.phone && <span className="ww-reg-sub">{r.phone}</span>}
                        {r.attended_at && <span className="ww-reg-sub" title="Pressed Join Now on the join page">joined {new Date(r.attended_at).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}</span>}
                        {/* On the row itself, not only in the expanded panel:
                            the whole point of a tagged link is being able to
                            see at a glance which one brought someone. */}
                        {r.utm_source && (
                          <span className="ww-badge ww-badge-blue" style={{ marginTop: 4, display: 'inline-block' }}
                            title={[r.utm_medium, r.utm_campaign].filter(Boolean).join(' · ')}>
                            via {r.utm_source}
                          </span>
                        )}
                      </td>
                      <td>
                        <span className="ww-reg-role">{r.role || '—'}</span>
                        {r.organization && <span className="ww-reg-sub">{r.organization}</span>}
                      </td>
                      <td><span className="ww-reg-country">{r.country || r.city || '—'}</span></td>
                      <td>
                        {paid ? (
                          <span className={`ww-badge ww-badge-${
                            status === 'paid' ? 'green'
                              : status === 'refunded' ? 'gray'
                              : status === 'partially_refunded' ? 'amber' : 'amber'}`}>
                            {fmtMoney(amt)} · {status.replace(/_/g, ' ')}
                          </span>
                        ) : r.coupon_code === 'TIES-CREW' ? (
                          /* A crew comp is not a coupon redemption, and reading
                             "Free · coupon" against a staff seat made it look
                             like someone had used a public discount code. The
                             Crew ID is carried in `source`, so the title shows
                             exactly who was comped. */
                          <span className="ww-badge ww-badge-blue" title={r.source || 'Current TIES crew — free seat'}>Crew</span>
                        ) : r.coupon_code && discount > 0 ? (
                          <span className="ww-badge ww-badge-gray" title={`Coupon ${r.coupon_code} covered the full price`}>Free · coupon</span>
                        ) : (
                          <span className="ww-badge ww-badge-gray">Free</span>
                        )}
                        {paid && discount > 0 && (
                          <span className="ww-reg-sub" title={`Coupon ${r.coupon_code || ''}`}>
                            after coupon −₹{discount.toLocaleString('en-IN')}
                          </span>
                        )}
                        {Number(r.refund_amount) > 0 && (
                          <span className="ww-reg-sub" title={r.refund_notes || ''}>
                            refunded ₹{Math.round(Number(r.refund_amount) / 100).toLocaleString('en-IN')}
                          </span>
                        )}
                      </td>
                      <td>
                        {attended
                          ? <span className="ww-badge ww-badge-green">✓ Yes</span>
                          : <span className="ww-badge ww-badge-gray">—</span>}
                      </td>
                      <td>
                        <button className="ww-reg-exp-btn" onClick={() => toggleExp(r.id)} title="Show details">
                          {isExp ? <ChevronUp size={14}/> : <ChevronDown size={14}/>}
                        </button>
                      </td>
                    </tr>
                    {isExp && (
                      <tr className="ww-reg-exp-row">
                        <td colSpan={7}>
                          <div className="ww-reg-exp-body">
                            <div className="ww-reg-exp-grid">
                              {r.city      && <div><label>City</label><span>{r.city}</span></div>}
                              {r.source    && <div><label>How they heard</label><span>{r.source}</span></div>}
                              {r.registered_at && <div><label>Registered</label><span>{fmtDate(r.registered_at)}</span></div>}
                              {(r.utm_source || r.referrer) && (
                                <div>
                                  <label>Came from</label>
                                  <span>
                                    {r.utm_source || '—'}
                                    {r.utm_medium ? ` · ${r.utm_medium}` : ''}
                                    {r.utm_campaign ? ` · ${r.utm_campaign}` : ''}
                                  </span>
                                </div>
                              )}
                              {r.razorpay_payment_id && <div><label>Payment ID</label><span>{r.razorpay_payment_id}</span></div>}
                              {r.coupon_code && <div><label>Coupon</label><span>{r.coupon_code}{discount > 0 ? ` (−₹${discount.toLocaleString('en-IN')})` : ''}</span></div>}
                              {r.webinar_certificate_id && (
                                <div>
                                  <label>Certificate</label>
                                  <span style={{ fontFamily: 'monospace', fontSize: 12.5 }}>
                                    <a href={`https://tiesverse.com/verify?id=${encodeURIComponent(r.webinar_certificate_id)}`}
                                       target="_blank" rel="noreferrer" style={{ color: '#fe7a00', fontWeight: 700 }}>
                                      {r.webinar_certificate_id}
                                    </a>
                                  </span>
                                </div>
                              )}
                              {paid && <div><label>Paid (after coupon)</label><span>₹{amt.toLocaleString('en-IN')}</span></div>}
                            </div>
                            {r.expectations && (
                              <div className="ww-reg-exp-qa">
                                <label>What they hope to learn</label>
                                <p>{r.expectations}</p>
                              </div>
                            )}
                            {r.speaker_question && (
                              <div className="ww-reg-exp-qa">
                                <label>Question for the speaker</label>
                                <p>{r.speaker_question}</p>
                              </div>
                            )}
                            {/* Answers to questions added in the Form Questions
                                tab. Stored against the wording used at the time,
                                so a later rename does not relabel an old reply. */}
                            {parseCustomAnswers(r.custom_answers).map(([q, a]) => (
                              <div className="ww-reg-exp-qa" key={q}>
                                <label>{q}</label>
                                <p>{a}</p>
                              </div>
                            ))}
                            {r.razorpay_payment_id && (
                              <RefundPanel row={r} paidAmount={amt} eventKey={eKey} onDone={load} setMsg={setMsg} />
                            )}
                          </div>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/* FormQuestionsTab now lives in components/FormQuestionsTab.jsx, shared with
   the Events screen — a city event's registration form is the same thing. */

function GuestSpeakerTab({ item }) {
  const [speakers, setSpeakers] = useState([]);   // guests of THIS webinar
  const [form, setForm]         = useState(EMPTY_SPEAKER);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving]     = useState(false);
  const [msg, setMsg]           = useState('');
  const [success, setSuccess]   = useState('');
  // A counter, not the message text: two saves with the same outcome must
  // still refresh the list, or the second guest looks like it never saved.
  const [reload, setReload]     = useState(0);
  const [removingId, setRemovingId] = useState(null);
  const fileRef = useRef(null);

  const removeSpeaker = async (s) => {
    if (!window.confirm(`Remove ${s.name} from this ${badge(item.kind).toLowerCase()}?`)) return;
    setRemovingId(s.id);
    const res = await deleteEventSpeaker(s.id);
    setRemovingId(null);
    if (res?.error) setMsg(res.error);
    else setReload(n => n + 1);
  };

  useEffect(() => {
    getEventGuests(item.id).then(r => setSpeakers(Array.isArray(r) ? r : []));
  }, [reload, item.id]);

  const pickPhoto = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    const res = await uploadImage(file);
    if (res?.secure_url) setForm(f => ({ ...f, photo_url: res.secure_url }));
    else setMsg(res?.error || 'Upload failed');
    setUploading(false);
  };

  const save = async () => {
    if (!form.name.trim() || !form.role.trim()) return setMsg('Name and Role are required.');
    setSaving(true);
    setMsg('');
    const res = await createEventSpeaker({ ...form, event: item.id });
    if (res?.id) {
      setSuccess(res.published
        ? `Speaker "${res.name}" added — live on the website guest section.`
        : `Speaker "${res.name}" added to this ${badge(item.kind).toLowerCase()} — they go live on the website automatically after it ends.`);
      setForm(EMPTY_SPEAKER);
      setReload(n => n + 1);
    } else {
      // Show what the server actually said, not a generic shrug.
      const detail = typeof res === 'object' && res
        ? (res.error || Object.entries(res).map(([k, v]) => `${k}: ${v}`).join(' · '))
        : '';
      setMsg(detail || 'Failed to save speaker.');
    }
    setSaving(false);
  };

  return (
    <div className="ww-tab-body">
      <p className="ww-tab-hint">
        Add one or more guests for this {badge(item.kind).toLowerCase()}.
        They join the guest list right away, and appear on the website&apos;s guest
        section automatically once the {badge(item.kind).toLowerCase()} ends.
      </p>

      {/* Speakers are managed HERE — the listing has no separate host field. */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '0 0 14px', padding: '9px 12px',
        background: 'var(--accent-soft, #fff7ed)', border: '1px solid var(--rule, #eadfce)', borderRadius: 10, fontSize: 12.5 }}>
        <Mic2 size={14} />
        <span>This is the one place for speakers — add as many as the {badge(item.kind).toLowerCase()} has.
        <strong> All of them appear together on the website listing</strong>, with equal standing.</span>
      </div>

      {success && (
        <div className="ww-success-banner">
          <Award size={16}/> {success}
        </div>
      )}

      <div className="ww-speaker-form">
        <h4>Add / Invite a Speaker</h4>
        {msg && <p className="ww-err">{msg}</p>}
        <div className="ww-two-col">
          <label>Name <span>*</span>
            <input value={form.name} onChange={e => setForm(f => ({...f, name: e.target.value}))} placeholder="Speaker full name" />
          </label>
          <label>Title / Role <span>*</span>
            <input value={form.role} onChange={e => setForm(f => ({...f, role: e.target.value}))} placeholder="e.g. CEO, UX Lead" />
          </label>
        </div>
        <label>Organization
          <input value={form.org} onChange={e => setForm(f => ({...f, org: e.target.value}))} placeholder="Company or institution" />
        </label>
        <label>Bio / Quote
          <textarea rows={2} value={form.quote} onChange={e => setForm(f => ({...f, quote: e.target.value}))} placeholder="Short bio or keynote quote" />
        </label>

        {/* Photo */}
        <label>Photo</label>
        <div className="ww-photo-row">
          {form.photo_url
            ? <img src={form.photo_url} alt="preview" className="ww-photo-preview" />
            : <div className="ww-photo-placeholder"><Mic2 size={28}/></div>
          }
          <div>
            <button className="ww-btn ww-btn-ghost" onClick={() => fileRef.current?.click()} disabled={uploading}>
              <Upload size={14}/> {uploading ? 'Uploading…' : 'Upload Photo'}
            </button>
            {form.photo_url && (
              <button className="ww-btn-danger-sm" onClick={() => setForm(f => ({...f, photo_url: ''}))}>
                <X size={12}/> Remove
              </button>
            )}
            <input type="file" ref={fileRef} accept="image/*" style={{display:'none'}} onChange={pickPhoto} />
          </div>
        </div>

        <label className="ww-checkbox-label">
          <input type="checkbox" checked={form.featured} onChange={e => setForm(f => ({...f, featured: e.target.checked}))} />
          Feature on homepage
        </label>

        <button className="ww-btn ww-btn-primary" onClick={save} disabled={saving || uploading}>
          {saving ? 'Saving…' : <><Plus size={14}/> Add Speaker to Website</>}
        </button>
      </div>

      {/* This webinar's speakers */}
      {speakers.length > 0 && (
        <div className="ww-speakers-recent">
          <h4>Speakers of this {badge(item.kind).toLowerCase()} ({speakers.length})</h4>
          <div className="ww-speakers-grid">
            {speakers.map(s => (
              <div key={s.id} className="ww-speaker-chip" style={{ position: 'relative' }}>
                {s.photo_url
                  ? <img src={s.photo_url} alt={s.name} />
                  : <div className="ww-speaker-initials">{s.name?.[0]}</div>
                }
                <div>
                  <strong>{s.name}</strong>
                  <span>{s.role}</span>
                  <span style={{ display: 'block', fontSize: 11, fontWeight: 600,
                    color: s.published ? '#059669' : '#b45309' }}>
                    {s.published ? '● Live on website' : '○ Goes live after it ends'}
                  </span>
                </div>
                <button type="button" title={`Remove ${s.name}`} onClick={() => removeSpeaker(s)}
                  disabled={removingId === s.id}
                  style={{ position: 'absolute', top: 6, right: 6, background: 'none', border: 'none',
                    cursor: 'pointer', color: 'var(--text-muted, #8a8aa0)', padding: 2, lineHeight: 0 }}>
                  <X size={13}/>
                </button>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/* ═══════════════════════════════════════════════════════════════
   Sub-component: MeetingTab — one Google Meet per event + host controls
   ═══════════════════════════════════════════════════════════════ */
function MeetingTab({ item, showToast }) {
  const [start, setStart]         = useState(listingStartLocal(item));
  const [duration, setDuration]   = useState(item.meeting_duration_min || 60);
  const [hosts, setHosts]         = useState((item.meeting_hosts || []).join(', '));
  const [joinAccess, setJoinAccess] = useState(item.meeting_join_access || 'invited');
  const [guestsSee, setGuestsSee] = useState(!!item.meeting_guests_see_each_other);
  const [moderation, setModeration] = useState(item.meeting_moderation !== false);
  const [autoRecord, setAutoRecord] = useState(!!item.meeting_auto_record);
  const [link, setLink]           = useState(item.meeting_link || '');
  const [busy, setBusy]           = useState(false);
  const [guestInfo, setGuestInfo] = useState(null);   // { attendees, guests_can_see_other_guests, has_meeting }

  const loadGuests = useCallback(async () => {
    const g = await getWebinarMeetingGuests(item.id);
    setGuestInfo(g || null);
  }, [item.id]);
  useEffect(() => { loadGuests(); }, [loadGuests]);

  /* Anyone who paid before this meeting was generated was never invited —
     there was no calendar event to invite them to. This invites whoever is
     still missing; it is safe to press repeatedly, since adding somebody who
     is already on the list does nothing. */
  const syncPaidGuests = async () => {
    // try/finally on every one of these: setBusy(false) used to sit on the
    // happy path, so a network error or a timeout left the button disabled and
    // reading "Creating..." for good, with no way back but a page reload.
    setBusy(true);
    let res;
    try {
      res = await manageMeetingGuest({ event_pk: item.id, action: 'sync', notify: false });
    } catch (err) {
      showToast?.('Could not reach the server. Nothing was changed.', 'error');
      return;
    } finally {
      setBusy(false);
    }
    if (res?.status === 'ok') {
      showToast?.(res.added
        ? `${res.added} confirmed registrant${res.added === 1 ? '' : 's'} added to the guest list.`
        : 'Every confirmed registrant (paid and free seats) is already on the guest list.', 'success');
      loadGuests();
    } else showToast?.(res?.error || 'Could not sync the guest list.', 'error');
  };

  const generate = async () => {
    if (!start) return showToast?.('Pick a meeting date and time.', 'error');
    setBusy(true);
    let res;
    try {
      res = await generateWebinarMeeting({
        event_pk: item.id,
        start, duration_min: Number(duration) || 60,
        hosts: hosts.split(',').map((s) => s.trim()).filter(Boolean),
        join_access: joinAccess, guests_see_each_other: guestsSee,
        moderation, auto_record: autoRecord,
      });
    } catch (err) {
      // The request may still have landed on the server, so do not imply it
      // definitely failed - a second press was how five calendar events got
      // created for one webinar.
      showToast?.('No reply from the server. Refresh before pressing this again — '
        + 'the meeting may already have been created.', 'error');
      return;
    } finally {
      setBusy(false);
    }
    if (res?.meeting_link) {
      setLink(res.meeting_link);
      showToast?.(res.updated
        ? 'Meeting updated — the link already sent stays valid.'
        : 'Meeting created — Google Meet link generated.', 'success');
      loadGuests();
    } else if (res?.updated) {
      showToast?.(res.message || 'Meeting updated.', 'success');
      loadGuests();
    } else showToast?.(res?.error || 'Could not create the meeting.', 'error');
  };

  const F = {
    field: { display: 'grid', gap: 6, fontSize: 12.5, fontWeight: 600, color: 'var(--ink)' },
    input: { padding: '9px 12px', border: '1px solid #dcdce6', borderRadius: 8, fontSize: 14, fontFamily: 'inherit', fontWeight: 400 },
    check: { display: 'flex', gap: 9, alignItems: 'center', fontSize: 13.5, fontWeight: 500, cursor: 'pointer' },
    checkbox: { width: 'auto', margin: 0 },
  };

  return (
    <div className="ww-tab-body">
      <p className="ww-tab-hint">
        One Google Meet for this {badge(item.kind).toLowerCase()}. <strong>Only confirmed registrants get the link</strong> —
        paid seats are added as guests on payment, free seats (crew, 100% coupons, free webinars) on registration.
        Set the host controls, then generate.
      </p>

      {link && (
        <div style={{ background: '#ecfdf5', border: '1px solid #a7f3d0', borderRadius: 10, padding: '12px 14px', marginBottom: 16, fontSize: 13 }}>
          <strong style={{ color: '#065f46' }}>Meet link:</strong>{' '}
          <a href={link} target="_blank" rel="noreferrer" style={{ color: 'var(--primary, #6366f1)', fontWeight: 600, wordBreak: 'break-all' }}>{link}</a>
        </div>
      )}

      <div style={{ display: 'grid', gap: 14, maxWidth: 560 }}>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 160px', gap: 12 }}>
          <label style={F.field}>Date &amp; time
            <input type="datetime-local" style={F.input} value={start} onChange={(e) => setStart(e.target.value)} />
            {!item.meeting_start && start && (
              <span style={{ fontSize: 11.5, fontWeight: 500, color: 'var(--soft, #8a8aa0)' }}>
                Auto-filled from the listing ({item.date}{item.time_tz ? ` · ${item.time_tz}` : ''}) — check before generating.
              </span>
            )}
          </label>
          <label style={F.field}>Duration (min)<input type="number" min="15" step="15" style={F.input} value={duration} onChange={(e) => setDuration(e.target.value)} /></label>
        </div>
        <label style={F.field}>Hosts / co-hosts <span style={{ fontWeight: 400, color: 'var(--soft)' }}>(emails, comma-separated — get the invite + host controls)</span>
          <input style={F.input} value={hosts} onChange={(e) => setHosts(e.target.value)} placeholder="host@tiesverse.com, cohost@tiesverse.com" />
        </label>
        <label style={F.field}>Who can join
          <select style={F.input} value={joinAccess} onChange={(e) => setJoinAccess(e.target.value)}>
            <option value="invited">Invited only (confirmed registrants + hosts)</option>
            <option value="org">Anyone in the organisation</option>
            <option value="open">Anyone with the link</option>
          </select>
        </label>
        <label style={F.check}><input type="checkbox" style={F.checkbox} checked={guestsSee} onChange={(e) => setGuestsSee(e.target.checked)} /> Guests can see each other</label>
        <label style={F.check}><input type="checkbox" style={F.checkbox} checked={moderation} onChange={(e) => setModeration(e.target.checked)} /> Moderation on — only hosts can present &amp; chat</label>
        <label style={F.check}><input type="checkbox" style={F.checkbox} checked={autoRecord} onChange={(e) => setAutoRecord(e.target.checked)} /> Auto-record the session</label>
        {/* Neither the Meet API nor the Calendar API exposes a lobby or a
            wait-for-host field, so this one cannot be set from here. Saying so
            is better than leaving it looking handled. */}
        <p className="ww-tab-hint" style={{ margin: '2px 0 0', fontSize: 12, lineHeight: 1.5 }}>
          <strong>Host joins first:</strong> Google does not expose this to the API — moderation
          above limits what an early guest can do, but not whether they can enter. Open the meeting
          in Google Meet once and switch on <em>“Host must join before others”</em> there.
        </p>
        <button className="ww-btn ww-btn-primary" onClick={generate} disabled={busy} style={{ justifySelf: 'start' }}>
          <Video size={14} /> {busy ? 'Creating…' : (link ? 'Regenerate meeting' : 'Generate Meet link')}
        </button>
      </div>

      {/* Guest list (live from Google Calendar) */}
      {guestInfo && guestInfo.has_meeting && (
        <div style={{ marginTop: 20, border: '1px solid var(--rule, #eadfce)', borderRadius: 12, padding: 16, maxWidth: 560 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 10, flexWrap: 'wrap' }}>
            <strong style={{ fontSize: 13.5 }}>Guest list ({(guestInfo.attendees || []).length})</strong>
            <span style={{ fontSize: 12, fontWeight: 700, padding: '3px 9px', borderRadius: 999,
              background: guestInfo.guests_can_see_other_guests ? '#e0f2fe' : '#f3f4f6',
              color: guestInfo.guests_can_see_other_guests ? '#075985' : '#6b7280' }}>
              {guestInfo.guests_can_see_other_guests ? '👁 Guests CAN see each other' : '🙈 Guests can’t see each other'}
            </span>
            <button className="ww-btn ww-btn-ghost" onClick={syncPaidGuests} disabled={busy}
              title="Invite every confirmed registrant (paid or free seat, including crew) who is not on the list yet"
              style={{ padding: '4px 10px', fontSize: 12 }}>
              Sync confirmed registrants
            </button>
            <button className="ww-btn ww-btn-ghost" onClick={loadGuests} title="Refresh" style={{ padding: '4px 10px' }}>↺</button>
          </div>
          {(guestInfo.attendees || []).length === 0 ? (
            <p className="ww-tab-hint" style={{ margin: 0 }}>
              No guests yet. Hosts appear here after generating; paid registrants are added when they pay and
              free seats when they register. Anyone who registered before this meeting was generated can be
              swept in with “Sync confirmed registrants”.
            </p>
          ) : (
            <div style={{ display: 'grid', gap: 4 }}>
              {guestInfo.attendees.map((a) => (
                <div key={a.email} style={{ display: 'flex', justifyContent: 'space-between', gap: 10, fontSize: 13, padding: '5px 0', borderTop: '1px solid var(--hair, #f0f0f5)' }}>
                  <span>{a.email}{a.organizer ? ' · organiser' : ''}</span>
                  <span style={{ color: 'var(--soft, #8a8aa0)', fontSize: 12 }}>{a.status === 'accepted' ? '✓ accepted' : a.status === 'declined' ? '✗ declined' : 'invited'}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <p className="ww-tab-hint" style={{ marginTop: 14 }}>
        Guest visibility &amp; the Meet link work now. Moderation, join-access and recording apply once the
        <strong> Meet API</strong> step is enabled. True in-call <strong>co-host</strong> is a one-click action during the meeting (Google has no API for it).
      </p>
    </div>
  );
}

/* ═══════════════════════════════════════════════════════════════
   Sub-component: EmailsTab — per-webinar mail automation + analytics
   ═══════════════════════════════════════════════════════════════ */
const WEBINAR_EMAIL_ACTIONS = [
  { key: 'custom_webinar_inviteprom', title: 'Invite people to register', type: 'Promotion',
    description: 'Invite contacts who have not registered yet. This email has no joining link.',
    recipient: 'Unregistered master sheet contacts' },
  { key: 'webinar_reminder', title: 'Reminder now', type: 'Before the event',
    description: 'Send an extra reminder outside the scheduled reminders.',
    recipient: 'Confirmed registrants' },
  { key: 'webinar_updated', title: 'Schedule update', type: 'When details change',
    description: 'First edit the date or time in Details. An automatic update may already have been sent.',
    recipient: 'Confirmed registrants' },
  { key: 'webinar_followup', title: 'Follow-up / recording', type: 'After the event',
    description: 'Thank attendees and share the recording.',
    recipient: 'Attended, confirmed participants' },
  { key: 'webinar_confirmation', title: 'Resend confirmation', type: 'One person',
    description: 'Send the joining details again to one confirmed registrant.',
    recipient: 'One selected confirmed registrant' },
];
const isEventTimingToken = (name) => /^(?:(?:event|webinar)_)?(?:start_)?(?:date|time|datetime)(?:_tz)?$/i.test(name);
const displayEventDate = (value) => {
  const raw = String(value || '').trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;
  const [year, month, day] = raw.split('-').map(Number);
  const date = new Date(year, month - 1, day);
  return date.getFullYear() === year && date.getMonth() === month - 1 && date.getDate() === day
    ? date.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' }) : raw;
};
const displayEventSubject = (subject, title, date, time) => {
  const values = {
    topic: title, event_title: title, webinar_title: title,
    date, event_date: date, webinar_date: date,
    time, event_time: time, webinar_time: time,
    webinar_datetime: [date, time].filter(Boolean).join(' · '),
  };
  return String(subject || '').replace(/\{\{\s*([a-z_]+)\s*\}\}/gi,
    (token, name) => Object.hasOwn(values, name.toLowerCase()) ? (values[name.toLowerCase()] || 'Set event date and time') : token);
};

function EmailsTab({ item, showToast }) {
  const eKey  = toSlug(item.title || '');
  const eType = item.kind === 'webinar' ? 'webinar' : 'workshop';
  const certificateEmailKey = 'custom_webinar_certificate';
  const requestId = useRef(0);

  const [templates, setTemplates] = useState([]);
  const [rows, setRows]           = useState([]);      // registrants (for counts + audience)
  const [history, setHistory]     = useState({ summary: {}, recipients: [], log: [] });
  const [loading, setLoading]     = useState(true);
  const [loadError, setLoadError] = useState('');

  const [chosenTplKey, setChosenTplKey] = useState('custom_webinar_inviteprom');
  const [recLink, setRecLink]     = useState('');
  const [testEmail, setTestEmail] = useState('');
  const [busy, setBusy]           = useState(false);

  // Recipient source: this webinar's registrants, or a custom list (CSV / manual)
  const [recipMode, setRecipMode] = useState('master'); // invitation: 'master' | 'custom'
  // Counted on the server: the master sheet spans every webinar, so the
  // number cannot be derived from the rows this screen already holds.
  const [masterCounts, setMasterCounts] = useState({});
  const [masterError, setMasterError] = useState('');
  const [customList, setCustomList] = useState([]);           // [{ name, email }]
  const [mName, setMName]         = useState('');
  const [mEmail, setMEmail]       = useState('');

  // Automatic certificates after the webinar ends — the setting lives on the
  // webinar; the 15-minute job does the sending.
  const [auto, setAuto] = useState(null);
  const [autoBusy, setAutoBusy] = useState(false);
  const [reviewMode, setReviewMode] = useState('');
  const [reviewWording, setReviewWording] = useState(null);
  const [reviewPreviewUrl, setReviewPreviewUrl] = useState('');
  const [reviewPreviewToken, setReviewPreviewToken] = useState('');
  const [reviewPreviewBusy, setReviewPreviewBusy] = useState(false);
  const [reviewConfirmed, setReviewConfirmed] = useState(false);
  const [showCertificateEmail, setShowCertificateEmail] = useState(false);
  const [certificateEmailPreview, setCertificateEmailPreview] = useState(null);
  const [certificateEmailBusy, setCertificateEmailBusy] = useState(false);
  const [attachFiles, setAttachFiles] = useState([]);
  const [uploadingFile, setUploadingFile] = useState(false);
  const attachInputRef = useRef(null);
  const [recipientSearch, setRecipientSearch] = useState('');
  const [selectedRecipient, setSelectedRecipient] = useState('');
  const [customReminderAt, setCustomReminderAt] = useState('');
  useEffect(() => {
    let alive = true;
    getAutoCertificates(item.title || eKey, item.id).then((d) => { if (alive && d && !d.error) setAuto(d); });
    return () => { alive = false; };
  }, [item.id, item.title, eKey]);
  // While a certificate send is queued, keep the counts moving: the worker
  // checkpoints every recipient, so a refresh every few seconds shows real
  // progress instead of "Sent" with nothing behind it.
  const deliveryActive = !!auto?.delivery?.campaign?.active;
  useEffect(() => {
    if (!deliveryActive) return undefined;
    const t = setInterval(() => {
      getAutoCertificates(item.title || eKey, item.id).then((d) => { if (d && !d.error) setAuto(d); });
    }, 6000);
    return () => clearInterval(t);
  }, [deliveryActive, item.id, item.title, eKey]);
  const patchAuto = async (patch) => {
    setAutoBusy(true);
    const d = await saveAutoCertificates({ event_key: item.title || eKey, event_pk: item.id, ...patch });
    setAutoBusy(false);
    if (d?.error) return showToast?.(d.error, 'error');
    setAuto(d);
    if ('enabled' in patch) showToast?.(patch.enabled ? 'Automatic certificates on.' : 'Automatic certificates off.', 'success');
  };
  const openCertificateReview = (mode) => {
    if (reviewPreviewUrl) URL.revokeObjectURL(reviewPreviewUrl);
    setReviewPreviewUrl('');
    setReviewPreviewToken('');
    setReviewWording({ ...(auto?.certificate_wording || {}) });
    setReviewConfirmed(false);
    setReviewMode(mode);
  };
  const changeReviewWording = (field, value) => {
    if (reviewPreviewUrl) URL.revokeObjectURL(reviewPreviewUrl);
    setReviewPreviewUrl('');
    setReviewPreviewToken('');
    setReviewConfirmed(false);
    setReviewWording((current) => ({ ...current, [field]: value }));
  };
  const previewReviewedCertificate = async () => {
    setReviewPreviewBusy(true);
    try {
      const preview = await previewWebinarCertificate({
        event_key: item.title || eKey, event_pk: item.id, wording: reviewWording,
        test_name: autoTestName.trim() || 'Sample Participant Name',
      });
      if (reviewPreviewUrl) URL.revokeObjectURL(reviewPreviewUrl);
      if (!preview.previewToken) throw new Error('Preview confirmation is unavailable. Please try again.');
      setReviewPreviewUrl(URL.createObjectURL(preview.blob));
      setReviewPreviewToken(preview.previewToken);
      setReviewConfirmed(false);
    } catch (error) {
      showToast?.(error.message || 'Could not render certificate.', 'error');
    }
    setReviewPreviewBusy(false);
  };
  const approveCertificateReview = async () => {
    if (!reviewPreviewUrl || !reviewPreviewToken || !reviewConfirmed) return;
    const patch = { approve_certificate: true, wording: reviewWording, preview_token: reviewPreviewToken };
    if (reviewMode === 'send') patch.send_now = true;
    if (reviewMode === 'automatic') patch.enabled = true;
    if (reviewMode === 'test') {
      patch.test_email = autoTestEmail.trim();
      patch.test_name = autoTestName.trim() || 'Test Name';
    }
    setAutoBusy(true);
    const result = await saveAutoCertificates({ event_key: item.title || eKey, event_pk: item.id, ...patch });
    setAutoBusy(false);
    if (result?.error) return showToast?.(result.error, 'error');
    setAuto(result);
    URL.revokeObjectURL(reviewPreviewUrl);
    setReviewPreviewUrl('');
    setReviewPreviewToken('');
    setReviewMode('');
    setReviewConfirmed(false);
    showToast?.(reviewMode === 'send' ? 'Certificates queued.' : reviewMode === 'automatic'
      ? 'Certificate reviewed; automatic sending is on.' : reviewMode === 'test'
        ? (result.test_sent ? `Test certificate sent to ${result.test_to}.` : 'Test certificate was not sent.')
        : 'Certificate wording approved.', reviewMode === 'test' && !result.test_sent ? 'error' : 'success');
  };
  useEffect(() => () => { if (reviewPreviewUrl) URL.revokeObjectURL(reviewPreviewUrl); }, [reviewPreviewUrl]);
  const changeCustomReminder = async (payload) => {
    setAutoBusy(true);
    const d = await saveCustomReminder({
      event_key: item.title || eKey,
      event_pk: item.id,
      ...payload,
    });
    setAutoBusy(false);
    if (d?.error) return showToast?.(d.error, 'error');
    setAuto((current) => ({ ...(current || {}), custom_reminders: d.custom_reminders || [] }));
    if (payload.action === 'cancel') {
      showToast?.('Custom reminder cancelled.', 'success');
    } else {
      setCustomReminderAt('');
      showToast?.('Custom reminder scheduled.', 'success');
    }
  };
  const scheduleCustomReminder = () => {
    const selected = new Date(customReminderAt);
    if (!customReminderAt || Number.isNaN(selected.getTime())) {
      return showToast?.('Choose a valid send date and time.', 'error');
    }
    return changeCustomReminder({ action: 'schedule', scheduled_for: selected.toISOString() });
  };
  // Extra PDF(s) for the automatic certificate mail — stored on the webinar.
  const [autoUploading, setAutoUploading] = useState(false);
  const [extraOpen, setExtraOpen] = useState(false);
  const autoFileRef = useRef(null);
  const pickAutoPdf = async (e) => {
    const files = Array.from(e.target.files || []);
    if (e.target) e.target.value = '';
    if (!files.length || !auto) return;
    setAutoUploading(true);
    const next = [...(auto.attachments || [])];
    for (const f of files) {
      const res = await uploadFile(f).catch(() => ({ error: 'Upload failed' }));
      if (res && res.url) next.push({ url: res.url, filename: res.filename || f.name, bytes: res.bytes || f.size, display_name: '' });
      else showToast?.(res?.error || `Could not upload ${f.name}`, 'error');
    }
    setAutoUploading(false);
    await patchAuto({ attachments: next });
  };
  const removeAutoPdf = (idx) => patchAuto({ attachments: (auto?.attachments || []).filter((_, i) => i !== idx) });
  // A test of the automatic certificate mail: any name, any address.
  const [autoTestName, setAutoTestName] = useState('');
  const [autoTestEmail, setAutoTestEmail] = useState('');
  const sendAutoTest = async () => {
    if (!autoTestEmail.trim()) return showToast?.('Enter a test email address.', 'error');
    openCertificateReview('test');
  };
  const toggleCertificateEmailPreview = async () => {
    if (showCertificateEmail) { setShowCertificateEmail(false); return; }
    setShowCertificateEmail(true);
    setCertificateEmailBusy(true);
    const result = await webinarEmailPreview({
      event_key: eKey, event_pk: item.id, event_title: item.title || '',
      template_key: certificateEmailKey,
      attachments: auto?.attachments || [],
    }).catch((error) => ({ error: error?.message || 'Preview unavailable.' }));
    setCertificateEmailBusy(false);
    if (result?.error) {
      setCertificateEmailPreview(null);
      showToast?.(result.error, 'error');
      return;
    }
    setCertificateEmailPreview(result);
  };

  const fmtSize = (n) => { n = Number(n) || 0; return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`; };

  const [histAll, setHistAll] = useState(false);
  const loadAllHistory = async () => {
    setHistAll(true);
    const hist = await getWebinarSendHistory(eKey, 0, item.id);
    setHistory(hist || { summary: {}, recipients: [], log: [] });
  };
  const readEmails = useCallback(() => Promise.all([
      // Only metadata is needed here; the server renders the preview and send.
      getEmailTemplatesSlim().catch(() => []),
      getWebinarRegistrationsFull(eKey, item.id).catch(() => []),
      getWebinarSendHistory(eKey, 300, item.id),
    ]), [eKey, item.id]);
  const applyEmails = useCallback(([tpls, regs, hist]) => {
    const error = [tpls, regs, hist].find(result => result?.error)?.error;
    if (error) { setLoadError(error); return; }
    setLoadError('');
    setTemplates(Array.isArray(tpls) ? tpls : []);
    setRows(Array.isArray(regs) ? regs : []);
    setHistory(hist || { summary: {}, recipients: [], log: [] });
  }, []);
  const load = useCallback(async () => {
    const id = ++requestId.current;
    setLoading(true);
    try {
      const result = await readEmails();
      if (id === requestId.current) applyEmails(result);
    } catch (err) {
      if (id === requestId.current) setLoadError(err.message || 'Unable to load email tools.');
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [readEmails, applyEmails]);
  useEffect(() => {
    const id = ++requestId.current;
    readEmails()
      .then(result => { if (id === requestId.current) applyEmails(result); })
      .catch(err => { if (id === requestId.current) setLoadError(err.message || 'Unable to load email tools.'); })
      .finally(() => { if (id === requestId.current) setLoading(false); });
    return () => { requestId.current += 1; };
  }, [readEmails, applyEmails]);

  const action = WEBINAR_EMAIL_ACTIONS.find((entry) => entry.key === chosenTplKey) || WEBINAR_EMAIL_ACTIONS[0];
  const tplKey = action.key;
  const currentTpl = templates.find(t => t.key === tplKey) || null;
  const subject = currentTpl?.subject || '';

  const [showPreview, setShowPreview] = useState(false);
  const [previewHtml, setPreviewHtml] = useState('');
  const [previewSubj, setPreviewSubj] = useState('');
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewDetails, setPreviewDetails] = useState(null);


  const total    = rows.length;
  const attended = rows.filter(r => Number(r.attended) === 1).length;
  // A free session has no payment step, so those registrants count as paid —
  // otherwise every registrant of a free webinar looks unpaid. Mirrors
  // _has_paid() on the server, which is what actually filters the send.
  const hasPaid  = (r) => (!Number(r.payment_required) ? true : String(r.payment_status || '').toLowerCase() === 'paid');
  const confirmed = rows.filter((r) => hasPaid(r) && r.email);
  const attendedConfirmed = confirmed.filter((r) => Number(r.attended) === 1);
  const confirmedByEmail = [...new Map(confirmed.map((r) => [String(r.email).trim().toLowerCase(), r])).values()];
  const attendedByEmail = [...new Map(attendedConfirmed.map((r) => [String(r.email).trim().toLowerCase(), r])).values()];
  const matchedRecipients = confirmedByEmail.filter((r) => `${r.name || ''} ${r.email}`.toLowerCase().includes(recipientSearch.trim().toLowerCase()));
  const selectedRegistration = confirmedByEmail.find((r) => String(r.email).trim().toLowerCase() === selectedRecipient);

  // Event timing tokens are server-owned for these five actions. A template
  // may declare them, but this screen must not offer stale local overrides.
  const [tplVars, setTplVars] = useState({});          // { name: typed override }
  const chosenTpl = templates.find((t) => t.key === tplKey) || null;
  const FIXED_VARS = ['join_link', 'recording_link', 'name', 'email'];
  const declaredVars = (chosenTpl?.variables || [])
    .filter((v) => v && v.name && !FIXED_VARS.includes(v.name) && !isEventTimingToken(v.name));

  const extraCtx = useCallback(() => {
    const out = { recording_link: recLink };
    // The server resolves the public joining page. item.meeting_link is the
    // private Meet address and must never be sent as its substitute.
    // Only send what was actually typed: an empty value falls through to the
    // server's own auto-fill rather than blanking it.
    Object.entries(tplVars).forEach(([k, v]) => {
      if (!isEventTimingToken(k) && String(v || '').trim()) out[k] = v;
    });
    return out;
  }, [recLink, tplVars]);

  /* The preview is rendered by the server, using the same context builder as
     the real send. Substituting tokens here in JS meant any token this screen
     did not know about survived into the preview and showed as a blank line. */
  useEffect(() => {
    if (!showPreview || !currentTpl) return undefined;
    let alive = true;
    const t = setTimeout(async () => {
      setPreviewBusy(true);
      const res = await webinarEmailPreview({
        event_key: eKey, event_pk: item.id, event_title: item.title || '',
        template_key: tplKey, extra_context: extraCtx(), attachments: attachmentsPayload(),
      }).catch(() => null);
      if (!alive) return;
      setPreviewBusy(false);
      if (res && !res.error) {
        setPreviewHtml(res.html || ''); setPreviewSubj(res.subject || '');
        setPreviewDetails(res);
      } else {
        setPreviewDetails(null);
        setPreviewHtml('<p style="padding:24px;font-family:sans-serif;color:#c33">Could not build the preview.</p>');
      }
    }, 250);   // typing in a variable should not fire a request per keystroke
    return () => { alive = false; clearTimeout(t); };
  }, [showPreview, currentTpl, tplKey, eKey, item.id, item.title, extraCtx, attachFiles]);
  const fmt = (iso) => { if (!iso) return '—'; const d = new Date(iso); return isNaN(d) ? iso : d.toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); };

  // ── custom recipient list (CSV upload + manual entry) ──
  const dateTimeInputValue = (date) => {
    if (!date || Number.isNaN(date.getTime())) return '';
    return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  };
  const leadLabel = (minutes) => {
    const n = Number(minutes);
    if (!Number.isFinite(n) || n <= 0) return '';
    if (n >= 90) return `About ${Math.max(2, Math.round(n / 60))} hours before the event`;
    if (n >= 45) return 'About 1 hour before the event';
    const rounded = Math.round(n);
    return `About ${rounded} minute${rounded === 1 ? '' : 's'} before the event`;
  };
  const selectedLeadMinutes = customReminderAt && auto?.event_start
    ? (new Date(auto.event_start).getTime() - new Date(customReminderAt).getTime()) / 60000
    : null;
  const eventStartDate = auto?.event_start ? new Date(auto.event_start) : null;
  const maxCustomReminder = eventStartDate
    ? dateTimeInputValue(new Date(eventStartDate.getTime() - 5 * 60000))
    : '';

  const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
  const validCustom = customList.filter(r => EMAIL_RE.test((r.email || '').trim()));
  // Fetched when the tab is opened rather than on every render: it is a
  // server round-trip over the whole contact list, and the number only
  // changes when registrations do.
  useEffect(() => {
    if (recipMode !== 'master' || tplKey !== 'custom_webinar_inviteprom') return;
    let cancelled = false;
    getMasterSheetAudience(item?.slug || item?.title || '', tplKey)
      .then((result) => {
        if (cancelled) return;
        if (result?.error) setMasterError(result.error);
        else if (result) { setMasterCounts(result); setMasterError(''); }
      })
      .catch(() => { if (!cancelled) setMasterError('Could not count master sheet contacts.'); });
    return () => { cancelled = true; };
  }, [recipMode, item?.slug, item?.title, tplKey]);

  const sendCount = tplKey === 'custom_webinar_inviteprom'
    ? (recipMode === 'custom' ? validCustom.length : Number(masterCounts.remaining) || 0)
    : tplKey === 'webinar_confirmation' ? (selectedRegistration ? 1 : 0)
      : tplKey === 'webinar_followup' ? attendedByEmail.length : confirmedByEmail.length;
  const certificateAudienceCount = Number(auto?.audience === 'confirmed' ? auto?.confirmed : auto?.attended) || 0;
  const certificateAudienceLabel = `${certificateAudienceCount} ${auto?.audience === 'confirmed'
    ? (certificateAudienceCount === 1 ? 'confirmed registrant' : 'confirmed registrants')
    : (certificateAudienceCount === 1 ? 'attendee' : 'attendees')}`;
  const recordingLinkValid = /^https?:\/\/\S+$/i.test(recLink.trim());
  const audienceLabel = tplKey === 'custom_webinar_inviteprom'
    ? (recipMode === 'custom' ? `${sendCount} address${sendCount === 1 ? '' : 'es'} on your one-off list`
      : `${sendCount} master sheet contact${sendCount === 1 ? '' : 's'} eligible for this invite`)
    : tplKey === 'webinar_confirmation'
      ? (selectedRegistration ? `${selectedRegistration.name || selectedRegistration.email} (${selectedRegistration.email})` : 'Select one confirmed registrant')
      : `${sendCount} ${tplKey === 'webinar_followup' ? 'attended, confirmed participant' : 'confirmed registrant'}${sendCount === 1 ? '' : 's'}`;
  const resolvedEvent = previewDetails?.resolved || previewDetails || {};
  const eventDate = (previewDetails && 'event_date' in previewDetails
    ? previewDetails.event_date : resolvedEvent.webinar_date ?? item.start_date ?? item.date ?? '');
  const eventTime = (previewDetails && 'event_time' in previewDetails
    ? previewDetails.event_time : resolvedEvent.webinar_time ?? item.time_tz ?? '');
  const readableEventDate = displayEventDate(eventDate);
  const subjectForDisplay = displayEventSubject(
    previewSubj || subject, item.title || 'this event', readableEventDate, eventTime);
  const previewHasTiming = previewDetails && ('event_date' in previewDetails || 'event_time' in previewDetails || 'resolved' in previewDetails);
  const missingDetails = Array.isArray(previewDetails?.missing) ? previewDetails.missing : [];
  const missingTiming = !String(eventDate).trim() || !String(eventTime).trim()
    || missingDetails.some((field) => /date|time/i.test(String(field)));
  const joinPageMissing = tplKey !== 'custom_webinar_inviteprom' && (
    missingDetails.some((field) => /join|link/i.test(String(field)))
    || previewDetails?.join_page_ready === false
  );
  const sendNotReady = previewDetails?.ready === false || missingTiming || joinPageMissing;

  const parseCSV = (text) => {
    const out = []; let i = 0, f = '', row = [], q = false;
    const pf = () => { row.push(f); f = ''; }; const pr = () => { out.push(row); row = []; };
    while (i < text.length) {
      const c = text[i];
      if (q) { if (c === '"') { if (text[i + 1] === '"') { f += '"'; i++; } else q = false; } else f += c; }
      else if (c === '"') q = true;
      else if (c === ',') pf();
      else if (c === '\r') { /* skip */ }
      else if (c === '\n') { pf(); pr(); }
      else f += c;
      i++;
    }
    if (f.length || row.length) { pf(); pr(); }
    return out.filter(r => r.some(c => (c || '').trim() !== ''));
  };
  const onCsv = (file) => {
    const reader = new FileReader();
    reader.onload = () => {
      const rows = parseCSV(String(reader.result || ''));
      if (!rows.length) { showToast?.('CSV looks empty.', 'error'); return; }
      const headers = rows[0].map(h => h.trim().toLowerCase());
      let ei = headers.findIndex(h => /e-?mail/.test(h));
      let ni = headers.findIndex(h => /name/.test(h));
      let data;
      if (ei === -1) { // no recognisable header → treat every row as data, guess columns
        data = rows;
        ei = rows[0].findIndex(c => EMAIL_RE.test((c || '').trim()));
        if (ei === -1) ei = 0;
        ni = ei === 0 ? 1 : 0;
      } else { data = rows.slice(1); }
      const list = data
        .map(r => ({ name: (r[ni] || '').trim(), email: (r[ei] || '').trim() }))
        .filter(x => x.email);
      setCustomList(list);
      setRecipMode('custom');
      showToast?.(`Loaded ${list.length} recipient(s) from CSV.`, 'success');
    };
    reader.readAsText(file);
  };
  const addManual = () => {
    const em = mEmail.trim();
    if (!EMAIL_RE.test(em)) return showToast?.('Enter a valid email address.', 'error');
    if (customList.some(r => r.email.toLowerCase() === em.toLowerCase())) return showToast?.('That email is already on the list.', 'info');
    setCustomList(prev => [...prev, { name: mName.trim(), email: em }]);
    setMName(''); setMEmail('');
  };
  const removeRecip = (idx) => setCustomList(prev => prev.filter((_, i) => i !== idx));

  const pickAttachments = async (event) => {
    const files = Array.from(event.target.files || []);
    event.target.value = '';
    if (!files.length) return;
    setUploadingFile(true);
    for (const file of files) {
      const result = await uploadFile(file).catch(() => ({ error: 'Upload failed' }));
      if (result?.url) {
        setAttachFiles((previous) => [...previous, {
          url: result.url, filename: result.filename || file.name, bytes: result.bytes || file.size, display_name: '',
        }]);
      } else showToast?.(result?.error || 'Could not upload attachment.', 'error');
    }
    setUploadingFile(false);
  };
  const attachmentsPayload = () => attachFiles.map((file) => ({ url: file.url, filename: file.filename, display_name: file.display_name }));

  const doTest = async () => {
    if (attachFiles.some(file => !file.display_name?.trim())) return showToast?.('Name each extra file as it should appear in the email.', 'error');
    if (!currentTpl) return showToast?.('This email is unavailable until its template is installed.', 'error');
    if (tplKey === 'webinar_followup' && !recordingLinkValid) return showToast?.('Enter a valid recording link first.', 'error');
    if (!EMAIL_RE.test(testEmail.trim())) return showToast?.('Enter a valid test email address.', 'error');
    if (!window.confirm(`Send a test of “${action.title}” to ${testEmail.trim()}?`)) return;
    setBusy(true);
    const res = await webinarBroadcast({
      event_key: eKey, event_pk: item.id, event_type: eType, event_title: item.title,
      template_key: tplKey, extra_context: extraCtx(), test_email: testEmail.trim(),
      attachments: attachmentsPayload(),
    }).catch((error) => ({ error: error?.message || 'Test failed.' }));
    setBusy(false);
    if (res?.sent) showToast?.(`Test sent to ${testEmail.trim()}`, 'success');
    else if (res?.stubbed) showToast?.('Test stubbed — email sending is off or SES creds are missing.', 'info');
    else showToast?.(res?.error || 'Test failed.', 'error');
  };

  const doSend = async () => {
    if (attachFiles.some(file => !file.display_name?.trim())) return showToast?.('Name each extra file as it should appear in the email.', 'error');
    if (!currentTpl) return showToast?.('This email is unavailable until its template is installed.', 'error');
    if (sendNotReady) return showToast?.('Check the event timing and joining page before sending.', 'error');
    if (tplKey === 'webinar_followup' && !recordingLinkValid) return showToast?.('Enter a valid recording link first.', 'error');
    if (!sendCount) return showToast?.('No valid recipients selected.', 'error');
    if (!window.confirm(`Send “${action.title}” to ${audienceLabel}?\n\nThis will send real email.`)) return;
    setBusy(true);
    const payload = {
      event_key: eKey, event_pk: item.id, event_type: eType, event_title: item.title,
      template_key: tplKey, extra_context: extraCtx(),
      attachments: attachmentsPayload(),
    };
    if (tplKey === 'custom_webinar_inviteprom') {
      if (recipMode === 'custom') payload.recipients = validCustom;
      else payload.audience = 'master_sheet';
    } else if (tplKey === 'webinar_confirmation') {
      payload.recipients = [{ name: selectedRegistration.name || '', email: selectedRegistration.email }];
      payload.skip_already_sent = false;
    } else if (tplKey === 'webinar_followup') {
      payload.recipients = attendedByEmail.map((r) => ({ name: r.name || '', email: r.email }));
    } else {
      payload.recipients = confirmedByEmail.map((r) => ({ name: r.name || '', email: r.email }));
    }
    const res = await webinarBroadcast(payload).catch((error) => ({ error: error?.message || 'Send failed.' }));
    setBusy(false);
    if (!res) return showToast?.('Send failed.', 'error');
    if (res?.error) return showToast?.(res.error, 'error');
    if (res?.queued) { showToast?.(res.message || `${res.total} emails queued.`, 'success'); load(); return; }
    if (res?.message && !res?.sent) { showToast?.(res.message, 'info'); load(); return; }
    const parts = [`${res.sent || 0} sent`];
    if (res.stubbed) parts.push(`${res.stubbed} stubbed`);
    if (res.skipped) parts.push(`${res.skipped} skipped`);
    showToast?.(`Broadcast complete — ${parts.join(', ')}.`, 'success');
    load();
  };

  const S = {
    label: { display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 6, fontSize: 12.5, fontWeight: 600, color: 'var(--text-main)', margin: '0 0 6px' },
    input: { width: '100%', padding: '9px 12px', border: '1px solid var(--outline-variant)', borderRadius: 8, fontSize: 13, fontFamily: 'inherit', background: 'var(--surface-container-low)', color: 'var(--text-main)' },
  };

  if (loading) return <p className="ww-loading">Loading email tools…</p>;
  if (loadError) return <div className="ww-tab-body"><p className="ww-err" role="alert">{loadError}</p><button className="ww-btn ww-btn-ghost" onClick={load}>Refresh</button></div>;

  return (
    <div className="ww-tab-body ww-email-desk">
      <header className="ww-email-desk-head">
        <div className="ww-email-desk-title">
          <h2>Emails</h2>
          <p>Choose a message, check its audience, then preview before sending.</p>
        </div>
        <div className="ww-email-desk-summary" aria-label="Email activity">
          <span><strong>{total}</strong> registered</span>
          <span><strong>{attended}</strong> attended</span>
          <span><strong>{history.summary?.total_sends || 0}</strong> sent</span>
        </div>
      </header>

      <div className="ww-email-workspace">
      <section className="ww-email-section ww-email-purpose" aria-labelledby="ww-manual-title">
        <div className="ww-email-heading">
          <p className="ww-email-eyebrow">Manual messages</p>
          <h3 id="ww-manual-title">What do you need to send?</h3>
        </div>
        <div className="ww-email-actions">
          {WEBINAR_EMAIL_ACTIONS.map((entry) => {
            const available = templates.some((template) => template.key === entry.key);
            return (
              <button key={entry.key} type="button"
                className={'ww-email-action' + (tplKey === entry.key ? ' is-selected' : '')}
                aria-pressed={tplKey === entry.key}
                aria-label={`${entry.title}. ${entry.type}. To ${entry.recipient}`}
                onClick={() => { setChosenTplKey(entry.key); setTplVars({}); setAttachFiles([]); setShowPreview(false); setPreviewHtml(''); setPreviewSubj(''); setPreviewDetails(null); if (entry.key === 'custom_webinar_inviteprom' && tplKey !== entry.key) { setMasterCounts({}); setMasterError(''); } }}>
                <span className="ww-email-action-copy">
                  <span className="ww-email-action-top"><strong>{entry.title}</strong><small className="ww-email-action-context">{entry.type}</small></span>
                </span>
                {!available && <span className="ww-email-availability is-missing">Design missing</span>}
              </button>
            );
          })}
        </div>
      </section>

      <section className="ww-email-section ww-email-composer" aria-labelledby="ww-compose-title">
        <div className="ww-email-heading">
          <p className="ww-email-eyebrow">Manual message · {action.type}</p>
          <h3 id="ww-compose-title">{action.title}</h3>
          <p>{action.description}</p>
        </div>
        <div className="ww-email-timing" role="status">
          <strong>Event timing</strong>
          <span>{readableEventDate || 'Date missing'} · {eventTime || 'Time missing'}</span>
          {missingTiming && <em>Complete date and time in Details before a real send.</em>}
          {joinPageMissing && <em>Joining page is missing. Check the event setup before sending.</em>}
        </div>
        {!currentTpl ? (
          <div className="ww-email-unavailable" role="status">
            <strong>This email is unavailable.</strong>
            <span>Its template is missing from Email Designer. Ask an administrator to add it before previewing, testing, or sending.</span>
          </div>
        ) : recipMode === 'master' ? (
          <div style={{ marginBottom: 14 }}>
            <div style={S.row}>
              {[
                ['master_sheet', 'Not yet registered',
                 masterCounts.not_registered,
                 'Everyone on the list except people already signed up for this webinar'],
                ['master_sheet_all', 'Everyone on the list',
                 masterCounts.all_active,
                 'All active contacts, including people who already registered'],
              ].map(([v, l, n, hint]) => (
                <div key={v} style={S.aud(audience === v)} onClick={() => setAudience(v)}>
                  <div style={S.audN}>{l}</div>
                  <div style={S.audL}>
                    {n == null ? 'counting…' : `${n} recipient${n !== 1 ? 's' : ''}`}
                  </div>
                  <div style={{ ...S.audL, marginTop: 4, fontSize: 11, opacity: .75 }}>{hint}</div>
                </div>
              ))}
            </div>

            {/* An interrupted send leaves the audience split in two. Say which
                is which, so re-running is an informed click rather than a
                gamble on whether people get it twice. */}
            {masterCounts.already_sent > 0 && (
              <div style={{ marginTop: 10, padding: '10px 14px', borderRadius: 10,
                            background: '#fff8ee', border: '1px solid #f2d9b0', fontSize: 12.5 }}>
                <strong style={{ color: '#8a5a00' }}>
                  {masterCounts.already_sent} already received this email for this webinar
                </strong>
                {typeof masterCounts.remaining === 'number' && (
                  <> &middot; <strong style={{ color: '#0f766e' }}>
                    {masterCounts.remaining} still to go
                  </strong></>
                )}
                <div style={{ marginTop: 3, color: '#7a6a55' }}>
                  Sending again skips the ones already done and mails only the rest.
                  A different webinar always starts fresh.
                </div>
              </div>
            )}
            <p className="ww-tab-hint" style={{ margin: '10px 0 0' }}>
              One mail per person, however many times they registered.
              {masterCounts.suppressed
                ? ` ${masterCounts.suppressed} unsubscribed or bad address${masterCounts.suppressed === 1 ? '' : 'es'} already excluded.`
                : ''}
              {masterCounts.already_registered
                ? ` ${masterCounts.already_registered} already registered for this one.`
                : ''}
            </p>
          </div>
        ) : (
          <>
            <div className="ww-email-recipient-box">
              <strong>Recipients</strong>
              {tplKey === 'custom_webinar_inviteprom' ? (
                <p className="ww-email-audience-primary" aria-label={audienceLabel}>
                  <span>{sendCount}</span> {recipMode === 'master' ? 'contacts eligible to invite' : 'addresses on your one-off list'}
                </p>
              ) : <p>{audienceLabel}</p>}
              {tplKey === 'custom_webinar_inviteprom' && (
                <>
                  <p className="ww-email-note">Promotional invite only. No Meet or joining link is included.</p>
                  <div className="ww-email-mode" role="group" aria-label="Invite audience">
                    <button type="button" className={'ww-btn ' + (recipMode === 'master' ? 'ww-btn-primary' : 'ww-btn-ghost')} onClick={() => { if (recipMode !== 'master') { setMasterCounts({}); setMasterError(''); } setRecipMode('master'); }}>Master sheet · not registered</button>
                    <button type="button" className={'ww-btn ' + (recipMode === 'custom' ? 'ww-btn-primary' : 'ww-btn-ghost')} onClick={() => setRecipMode('custom')}>One-off list</button>
                  </div>
                  {recipMode === 'master' && (masterError
                    ? <p className="ww-email-note" role="alert">{masterError}</p>
                    : masterCounts.remaining == null
                      ? <p className="ww-email-note">Counting eligible contacts…</p>
                      : <dl className="ww-email-audience-breakdown" aria-label="Master sheet audience breakdown">
                          <div><dt>Not registered</dt><dd>{masterCounts.not_registered || 0}</dd></div>
                          <div><dt>Already invited</dt><dd>{masterCounts.already_sent || 0}</dd></div>
                          <div><dt>Suppressed</dt><dd>{masterCounts.suppressed || 0}</dd></div>
                        </dl>
                  )}
                  {recipMode === 'custom' && (
                    <div className="ww-email-list">
                      <div className="ww-email-list-tools">
                        <label className="ww-btn ww-btn-ghost"><Upload size={14} /> Upload CSV
                          <input type="file" accept=".csv,text/csv" hidden onChange={(e) => e.target.files?.[0] && onCsv(e.target.files[0])} />
                        </label>
                        <span>CSV columns: name, email</span>
                        {customList.length > 0 && <button type="button" className="ww-btn ww-btn-ghost" onClick={() => setCustomList([])}>Clear list</button>}
                      </div>
                      <div className="ww-email-list-tools">
                        <input aria-label="Recipient name" style={S.input} value={mName} onChange={(e) => setMName(e.target.value)} placeholder="Name (optional)" />
                        <input aria-label="Recipient email" type="email" style={S.input} value={mEmail} onChange={(e) => setMEmail(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && addManual()} placeholder="email@example.com" />
                        <button type="button" className="ww-btn ww-btn-ghost" onClick={addManual}><Plus size={14} /> Add</button>
                      </div>
                      {customList.length > 0 && (
                        <div className="ww-email-list-rows">
                          {customList.map((person, index) => (
                            <div key={person.email + '-' + index}>
                              <span>{person.name || 'Unnamed'} · {person.email}{!EMAIL_RE.test(person.email) && ' · invalid'}</span>
                              <button type="button" className="ww-btn ww-btn-ghost" aria-label={'Remove ' + person.email} onClick={() => removeRecip(index)}><Trash2 size={13} /></button>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </>
              )}
              {tplKey === 'webinar_confirmation' && (
                <div className="ww-email-person">
                  <label htmlFor="ww-confirmed-search">Find a confirmed registrant</label>
                  <input id="ww-confirmed-search" style={S.input} value={recipientSearch} onChange={(e) => setRecipientSearch(e.target.value)} placeholder="Search name or email" />
                  <select aria-label="Confirmed registrant" style={S.input} value={selectedRecipient} onChange={(e) => setSelectedRecipient(e.target.value)}>
                    <option value="">Select one person…</option>
                    {matchedRecipients.map((person) => (
                      <option key={person.email} value={String(person.email).trim().toLowerCase()}>{person.name || 'Unnamed'} · {person.email}</option>
                    ))}
                    {selectedRegistration && !matchedRecipients.some((person) => String(person.email).trim().toLowerCase() === selectedRecipient) && (
                      <option value={selectedRecipient}>{selectedRegistration.name || 'Unnamed'} · {selectedRegistration.email}</option>
                    )}
                  </select>
                  <p className="ww-email-note">Only registered free seats and paid seats appear here. This action resends to one person only.</p>
                </div>
              )}
              {tplKey === 'webinar_updated' && <p className="ww-email-note">Edit the event in Details first. Changing Details may already have triggered an automatic update.</p>}
              {tplKey === 'webinar_followup' && <p className="ww-email-note">Only confirmed participants marked attended are included.</p>}
              {sendCount === 0 && <p className="ww-email-zero" role="status">No eligible recipients selected. Real send is disabled.</p>}
            </div>
            <div className="ww-email-fields">
              <div className="ww-email-template-subject" aria-label="Template subject">
                <span>Subject line</span>
                <strong>{subjectForDisplay || 'No subject set in Email Designer'}</strong>
              </div>
              {tplKey === 'webinar_followup' && (
                <label>Recording link
                  <input type="url" style={S.input} value={recLink} onChange={(e) => setRecLink(e.target.value)} placeholder="https://…" />
                </label>
              )}
            </div>
            {tplKey === 'webinar_followup' && !recordingLinkValid && <p className="ww-email-note">Add a valid recording link before testing or sending this follow-up.</p>}
            <details className="ww-email-advanced">
              <summary>Advanced email fields</summary>
              <p>Values left blank use the event details or template defaults.</p>
              <p>Event date, time and joining page come from Details and the generated meeting. Preview to check the resolved values above.</p>
              {declaredVars.map((variable) => (
                <label key={variable.name}>{(variable.label || variable.name).replace(/\s*\(auto\)\s*$/i, '')}
                  <input style={S.input} value={tplVars[variable.name] || ''} onChange={(e) => setTplVars((prev) => ({ ...prev, [variable.name]: e.target.value }))} placeholder="From event or template" />
                </label>
              ))}
              <div className="ww-email-attachments">
                <strong>Files attached to this email</strong>
                <p>The same files go to every recipient, including the test address.</p>
                {attachFiles.map((file, index) => (
                  <div key={file.url + index}>
                    <span>{file.filename} · {fmtSize(file.bytes)}</span>
                    <input aria-label={`Name for ${file.filename} in email`} placeholder="Name shown in email, e.g. Session summary" maxLength={100}
                      value={file.display_name || ''} onChange={e => setAttachFiles(previous => previous.map((entry, itemIndex) => itemIndex === index ? { ...entry, display_name: e.target.value } : entry))} />
                    <button type="button" className="ww-btn ww-btn-ghost" onClick={() => setAttachFiles((previous) => previous.filter((_, itemIndex) => itemIndex !== index))}>Remove</button>
                  </div>
                ))}
                <input ref={attachInputRef} type="file" multiple hidden accept=".pdf,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.txt,.csv,image/*" onChange={pickAttachments} />
                <button type="button" className="ww-btn ww-btn-ghost" disabled={uploadingFile} onClick={() => attachInputRef.current?.click()}>
                  <Upload size={14} /> {uploadingFile ? 'Uploading…' : 'Add files'}
                </button>
              </div>
            </details>
            <div className="ww-email-controls">
              <button type="button" className="ww-btn ww-btn-ghost" aria-expanded={showPreview} onClick={() => setShowPreview((value) => !value)}>
                {showPreview ? 'Hide preview' : 'Preview email'}
              </button>
              <div className="ww-email-test">
                <strong>Test only · sends to one address</strong>
                <label htmlFor="ww-test-address">Test address</label>
                <input id="ww-test-address" type="email" style={S.input} value={testEmail} onChange={(e) => setTestEmail(e.target.value)} placeholder="you@tiesverse.com" />
                <button type="button" className="ww-btn ww-btn-ghost" onClick={doTest} disabled={busy || uploadingFile || (tplKey === 'webinar_followup' && !recordingLinkValid)}>Send test email</button>
              </div>
              <div className="ww-email-real">
                <strong>Send to real audience · {audienceLabel}</strong>
                <button type="button" className="ww-btn ww-btn-primary" onClick={doSend}
                  disabled={busy || uploadingFile || !sendCount || sendNotReady || (tplKey === 'webinar_followup' && !recordingLinkValid)}>
                  <Send size={14} /> {busy ? 'Working…' : 'Send to ' + sendCount}
                </button>
              </div>
            </div>
            {showPreview && (
              <div className="ww-email-preview">
                <div><strong>Subject:</strong> {previewBusy ? 'Building preview…' : subjectForDisplay || 'No subject set in Email Designer'}</div>
                {previewHasTiming && <div className="ww-email-preview-resolution">Resolved event timing: {previewDetails.event_date != null ? (previewDetails.event_date || 'date missing') : (resolvedEvent.webinar_date || 'date missing')} · {previewDetails.event_time != null ? (previewDetails.event_time || 'time missing') : (resolvedEvent.webinar_time || 'time missing')}</div>}
                {previewDetails?.ready === false && <div className="ww-email-preview-warning" role="alert">Not ready for a real send. {missingDetails.length ? `Missing: ${missingDetails.map((detail) => String(detail).replaceAll('_', ' ')).join(', ')}.` : 'Check the event details and joining page.'}</div>}
                <iframe title="Email preview" sandbox="" srcDoc={previewBusy && !previewHtml
                  ? '<p style="padding:24px;font-family:sans-serif">Building preview…</p>' : previewHtml} />
              </div>
            )}
          </>
        )}
      </section>
      </div>

      {/* automation: everything that goes out by itself for this webinar */}
      <section className="ww-email-stream" aria-labelledby="ww-auto-title">
        <div className="ww-email-block-head"><span>02 / Automatic stream</span><h3 id="ww-auto-title">What goes out by itself</h3><p>Confirmation, scheduled reminders, and certificates follow the event record.</p></div>
        {!auto ? (
          <p className="ww-tab-hint" style={{ margin: 0 }}>Loading…</p>
        ) : (
          <div className="ww-email-stream-rows">
            <AutoRow icon="01" title="Confirmation" when="When a seat is confirmed · joining page to the registrant"
              status={<Pill tone="ok">Always on</Pill>} />
            {(auto.reminders || []).map((r, index) => (
              <AutoRow key={r.key} icon={String(index + 2).padStart(2, '0')} title={r.label} when={r.at ? `${fmt(r.at)} · joining page to confirmed registrants` : 'Needs a start time on the Details tab'}
                status={r.sent_count ? <Pill tone="ok">Sent to {r.sent_count}</Pill> : auto.reminders_paused ? <Pill tone="warn">Paused</Pill> : <Pill tone="info">Scheduled</Pill>}
                controls={(
                  <label style={{ display: 'inline-flex', flexDirection: 'row', alignItems: 'center', gap: 6, fontSize: 12.5, cursor: 'pointer' }}>
                    <input type="checkbox" style={{ width: 'auto', margin: 0 }} checked={!auto.reminders_paused} disabled={autoBusy} onChange={(e) => patchAuto({ reminders_paused: !e.target.checked })} />
                    {auto.reminders_paused ? 'Paused' : 'On'}
                  </label>
                )} />
            ))}
            <AutoRow
              icon={String((auto.reminders || []).length + 2).padStart(2, '0')}
              title="Custom reminder"
              when={leadLabel(selectedLeadMinutes) || 'No custom send time selected'}
              status={(
                <Pill tone={(auto.custom_reminders || []).some((r) => ['scheduled', 'sending', 'partial'].includes(r.status)) ? 'info' : 'warn'}>
                  {(auto.custom_reminders || []).filter((r) => ['scheduled', 'sending', 'partial'].includes(r.status)).length || 'None'} active
                </Pill>
              )}
            >
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'flex-end' }}>
                <label style={{ ...S.label, flex: '1 1 230px', maxWidth: 330 }}>Send at
                  <input
                    type="datetime-local"
                    style={S.input}
                    value={customReminderAt}
                    max={maxCustomReminder}
                    disabled={autoBusy || !auto.event_start}
                    onChange={(e) => setCustomReminderAt(e.target.value)}
                  />
                </label>
                <button
                  type="button"
                  className="ww-btn ww-btn-primary"
                  style={{ padding: '8px 12px', fontSize: 12.5 }}
                  disabled={autoBusy || !customReminderAt || !auto.event_start || selectedLeadMinutes <= 5}
                  onClick={scheduleCustomReminder}
                >
                  <CalendarClock size={14} /> Schedule
                </button>
              </div>
              {(auto.custom_reminders || []).length > 0 && (
                <div style={{ display: 'grid', gap: 7, marginTop: 10 }}>
                  {(auto.custom_reminders || []).map((r) => {
                    const active = ['scheduled', 'partial'].includes(r.status);
                    const statusText = r.status === 'sent' ? `Sent to ${r.sent_count}`
                      : r.status === 'partial' ? 'Retry pending'
                        : r.status === 'sending' ? 'Sending'
                          : r.status.charAt(0).toUpperCase() + r.status.slice(1);
                    return (
                      <div key={r.id} style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', borderTop: '1px solid #ececf3', paddingTop: 7 }}>
                        <span style={{ flex: '1 1 220px', fontSize: 12.5, color: 'var(--text-muted)' }}>
                          {fmt(r.scheduled_for)} · {leadLabel(r.lead_minutes)}
                          {r.note && <span style={{ display: 'block', marginTop: 2, color: 'var(--text-muted)', fontSize: 11.5 }}>{r.note}</span>}
                        </span>
                        <Pill tone={r.status === 'sent' ? 'ok' : ['missed', 'partial'].includes(r.status) ? 'warn' : 'info'}>{statusText}</Pill>
                        {active && (
                          <button
                            type="button"
                            className="ww-btn ww-btn-ghost"
                            style={{ width: 30, height: 30, padding: 0, color: '#dc2626' }}
                            title="Cancel reminder"
                            aria-label="Cancel reminder"
                            disabled={autoBusy}
                            onClick={() => changeCustomReminder({ action: 'cancel', reminder_id: r.id })}
                          >
                            <X size={14} />
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </AutoRow>
            <AutoRow icon={String((auto.reminders || []).length + 3).padStart(2, '0')} title="Certificates" when={auto.due_at ? `${fmt(auto.due_at)} · ${auto.delay_hours} h after ${item.end_date ? 'the final day’s start' : 'the event start'}` : 'Needs event timing on the Details tab'}
              status={deliveryPill(auto, fmt)}
              controls={(
                <label style={{ display: 'inline-flex', flexDirection: 'row', alignItems: 'center', gap: 6, fontSize: 12.5, cursor: 'pointer' }}>
                  <input type="checkbox" style={{ width: 'auto', margin: 0 }} checked={!!auto.enabled} disabled={autoBusy} onChange={(e) => e.target.checked ? openCertificateReview('automatic') : patchAuto({ enabled: false })} />
                  {auto.enabled ? 'Automatic sending on' : 'Turn on automatic sending'}
                </label>
              )}>
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'flex-end' }}>
                <label style={S.label}>Send to
                  <select style={S.input} value={auto.audience} disabled={autoBusy} onChange={(e) => patchAuto({ audience: e.target.value })}>
                    <option value="attended">People who pressed Join Now / marked attended ({auto.attended})</option>
                    <option value="confirmed">Everyone confirmed ({auto.confirmed})</option>
                  </select>
                </label>
                <label style={S.label}>{item.end_date ? 'Hours after final day’s start' : 'Hours after event start'}
                  <input type="number" min="0" max="168" style={{ ...S.input, width: 90 }} value={auto.delay_hours} disabled={autoBusy} onChange={(e) => setAuto({ ...auto, delay_hours: e.target.value })} onBlur={(e) => patchAuto({ delay_hours: Number(e.target.value) || 0 })} />
                </label>
                <div className="ww-email-cert-design">
                  <span>Certificate design</span>
                  {auto.template_id ? (
                    <>
                      <strong>{auto.template_name || auto.template_id}{auto.template_source === 'default' ? ' (webinar default)' : ''}</strong>
                      <a href={`/certificates/templates/${encodeURIComponent(String(auto.template_id))}/editor`} target="_blank" rel="noreferrer" aria-label="Preview certificate design in Certificate Studio (opens a new tab)">Preview certificate design</a>
                    </>
                  ) : <span className="ww-email-cert-design-missing">None — choose one in Details or Certificate Automation</span>}
                </div>
              </div>
              {auto.template_error && <p className="ww-tab-hint" style={{ color: '#b45309', margin: '4px 0' }}>{auto.template_error}</p>}
              <p className="ww-tab-hint">Change the certificate title and entire paragraph before a test, a real send, or automatic sending. The participant and guest speaker names stay linked to their records. Check the rendered PDF before approval.</p>
              <div className="ww-certificate-review-status">
                <span>{auto.certificate_approved ? `Wording approved${auto.certificate_reviewed_by ? ` by ${auto.certificate_reviewed_by}` : ''}` : 'Certificate wording needs review before sending'}</span>
                <button type="button" className="ww-btn ww-btn-ghost" disabled={autoBusy || !auto.template_id} onClick={() => openCertificateReview('edit')}>Review certificate PDF</button>
              </div>
              {auto.certificate_review_error && <p className="ww-err" role="alert">{auto.certificate_review_error}</p>}
              <div className="ww-email-cert-preview">
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                  <div>
                    <strong style={{ display: 'block', fontSize: 13.5, color: 'var(--text-main)' }}>Certificate email · selected automatically</strong>
                    <span style={{ display: 'block', marginTop: 4, fontSize: 12, color: 'var(--text-muted)' }}>
                      Uses this event’s poster, each person’s certificate ID and verification link. Sent from noreply-webinar@mail.tiesverse.com.
                    </span>
                  </div>
                  <button type="button" className="ww-btn ww-btn-ghost" style={{ padding: '6px 12px', fontSize: 12.5 }}
                    aria-expanded={showCertificateEmail} onClick={toggleCertificateEmailPreview} disabled={certificateEmailBusy}>
                    {certificateEmailBusy ? 'Loading preview…' : showCertificateEmail ? 'Hide email preview' : 'Preview email'}
                  </button>
                </div>
                {showCertificateEmail && certificateEmailPreview && (
                  <div style={{ marginTop: 12, overflow: 'hidden', border: '1px solid #dfe3e7', borderRadius: 9 }}>
                    <div style={{ padding: '9px 12px', background: 'var(--surface-container-lowest)', borderBottom: '1px solid var(--outline-variant)', fontSize: 12.5, color: 'var(--text-main)' }}>
                      <strong>Subject:</strong> {certificateEmailPreview.subject}
                    </div>
                    <iframe title="Certificate email preview" sandbox="" srcDoc={certificateEmailPreview.html || ''}
                      style={{ display: 'block', width: '100%', height: 1040, border: 0, background: '#101214' }} />
                    <p style={{ margin: 0, padding: '8px 12px', background: 'var(--surface-container-lowest)', color: 'var(--text-muted)', fontSize: 11.5 }}>
                      Sample name and ID only. “Send a test” below includes a test PDF; real recipients receive their own certificate.
                    </p>
                  </div>
                )}
              </div>
              <div style={{ display: 'grid', gap: 6, marginTop: 8 }}>
                <label style={{ display: 'inline-flex', flexDirection: 'row', alignItems: 'center', gap: 6, fontSize: 12.5, cursor: 'pointer' }}>
                  <input type="checkbox" style={{ width: 'auto', margin: 0 }} checked={extraOpen || (auto.attachments || []).length > 0} disabled={autoBusy}
                    onChange={(e) => { setExtraOpen(e.target.checked); if (!e.target.checked && (auto.attachments || []).length) patchAuto({ attachments: [] }); }} />
                  Attach an extra PDF with the certificate (the same file to everyone)
                </label>
                {(extraOpen || (auto.attachments || []).length > 0) && (
                  <div style={{ display: 'grid', gap: 6, paddingLeft: 22 }}>
                    {(auto.attachments || []).map((f, i) => (
                      <div key={f.url} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5 }}>
                        📎 <span style={{ flex: 1 }}>{f.filename} <span style={{ color: 'var(--text-muted)' }}>({fmtSize(f.bytes)})</span></span>
                        <input aria-label={`Name for ${f.filename} in certificate email`} placeholder="Name shown in email, e.g. Session summary"
                          defaultValue={f.display_name || ''} maxLength={100} disabled={autoBusy}
                          onBlur={e => { const display_name = e.target.value.trim(); if (display_name !== (f.display_name || '')) patchAuto({ attachments: auto.attachments.map((entry, index) => index === i ? { ...entry, display_name } : entry) }); }} />
                        <button type="button" className="ww-btn ww-btn-ghost" style={{ padding: '2px 8px', fontSize: 12, color: '#dc2626' }} disabled={autoBusy} onClick={() => removeAutoPdf(i)}>Remove</button>
                      </div>
                    ))}
                    <div>
                      <button type="button" className="ww-btn ww-btn-ghost" style={{ padding: '4px 10px', fontSize: 12.5 }} disabled={autoUploading || autoBusy} onClick={() => autoFileRef.current?.click()}>
                        {autoUploading ? 'Uploading…' : (auto.attachments || []).length ? '+ Add another PDF' : 'Upload PDF'}
                      </button>
                      <input ref={autoFileRef} type="file" accept=".pdf" multiple hidden onChange={pickAutoPdf} />
                    </div>
                    <span className="ww-tab-hint" style={{ margin: 0 }}>Uploaded files stay on record for this webinar. Keep the total under about 10 MB.</span>
                  </div>
                )}
              </div>
              <div className="ww-email-cert-test">
                <strong style={{ flexBasis: '100%', fontSize: 12 }}>Test only · send a sample certificate to one address</strong>
                <label style={S.label}>Test name
                  <input style={{ ...S.input, width: 170 }} value={autoTestName} onChange={(e) => setAutoTestName(e.target.value)} placeholder="Name on the certificate" />
                </label>
                <label style={S.label}>Test email
                  <input style={{ ...S.input, width: 220 }} value={autoTestEmail} onChange={(e) => setAutoTestEmail(e.target.value)} placeholder="you@tiesverse.com" />
                </label>
                <button type="button" className="ww-btn ww-btn-ghost" style={{ padding: '6px 12px', fontSize: 12.5 }} disabled={autoBusy || !auto.template_id} onClick={sendAutoTest}>Send a test</button>
              </div>
              <div className="ww-email-cert-send">
                <strong style={{ flexBasis: '100%', fontSize: 12 }}>Real send · {certificateAudienceLabel}</strong>
                <button type="button" className="ww-btn ww-btn-primary" style={{ padding: '6px 12px', fontSize: 12.5 }} disabled={autoBusy || !auto.template_id || !certificateAudienceCount}
                  onClick={() => openCertificateReview('send')}>
                  Send now to {certificateAudienceLabel}
                </button>
                {auto.sent_at && (
                  <button type="button" className="ww-btn ww-btn-ghost" style={{ padding: '6px 12px', fontSize: 12.5 }} disabled={autoBusy} onClick={() => patchAuto({ reset: true })}>Send again to anyone new</button>
                )}
              </div>
              <DeliveryReport delivery={auto.delivery} fmt={fmt} title={item.title || eKey} />
            </AutoRow>
          </div>
        )}
      </section>
      {reviewMode && (
        <div className="ww-certificate-review-backdrop" role="presentation" onMouseDown={(event) => {
          if (event.target === event.currentTarget) setReviewMode('');
        }}>
          <section className="ww-certificate-review-dialog" role="dialog" aria-modal="true" aria-labelledby="ww-certificate-review-title">
            <div className="ww-certificate-review-head">
              <div><span>Certificate review</span><h3 id="ww-certificate-review-title">Check before {reviewMode === 'send' ? 'sending' : reviewMode === 'automatic' ? 'automatic sending' : reviewMode === 'test' ? 'sending a test' : 'approval'}</h3></div>
              <button type="button" className="ww-btn ww-btn-ghost" aria-label="Close certificate review" onClick={() => setReviewMode('')}><X size={16} /></button>
            </div>
            <p className="ww-tab-hint">Change the title and rewrite the whole paragraph here. Keep the three placeholders in the paragraph so the guest speaker and event date remain accurate. The recipient name is filled separately for each certificate.</p>
            <div className="ww-certificate-review-fields">
              <label>Certificate event title<input value={reviewWording?.title || ''} maxLength={200} onChange={(e) => changeReviewWording('title', e.target.value)} /></label>
              <label>Full certificate paragraph<textarea rows={7} value={reviewWording?.paragraph || ''} maxLength={1200} onChange={(e) => changeReviewWording('paragraph', e.target.value)} /></label>
              <span>Keep <code>{'{{title}}'}</code>, <code>{'{{speaker}}'}</code>, and <code>{'{{date}}'}</code> once each. You can move them within the paragraph. The guest speaker name comes from Speakers; the participant name is set for each recipient.</span>
            </div>
            <div className="ww-certificate-review-actions">
              <button type="button" className="ww-btn ww-btn-ghost" disabled={reviewPreviewBusy} onClick={previewReviewedCertificate}>{reviewPreviewBusy ? 'Rendering…' : 'Render PDF preview'}</button>
              {reviewPreviewUrl && <span>Review the name, paragraph, date and QR in the PDF below.</span>}
            </div>
            {reviewPreviewUrl && <iframe title="Certificate PDF preview" src={reviewPreviewUrl} className="ww-certificate-review-pdf" />}
            <div className="ww-certificate-review-footer">
              <label><input type="checkbox" checked={reviewConfirmed} disabled={!reviewPreviewUrl} onChange={(e) => setReviewConfirmed(e.target.checked)} /> I checked the PDF and confirm the event details and wording are accurate.</label>
              <button type="button" className="ww-btn ww-btn-primary" disabled={autoBusy || !reviewPreviewUrl || !reviewConfirmed} onClick={approveCertificateReview}>
                {reviewMode === 'send' ? `Approve and send to ${certificateAudienceLabel}` : reviewMode === 'automatic' ? 'Approve and enable automatic sending' : reviewMode === 'test' ? `Approve and send test to ${autoTestEmail.trim()}` : 'Approve certificate wording'}
              </button>
            </div>
          </section>
        </div>
      )}

      {/* send history / counts */}
      <section className="ww-email-ledger">
        <h3>Send history <span>{history.summary?.unique_recipients || 0} people · {history.summary?.total_sends || 0} emails</span></h3>
        {(!history.recipients || history.recipients.length === 0) ? (
          <p className="ww-tab-hint" style={{ margin: 0 }}>No emails sent for this {eType} yet. Your broadcasts will show here with per-person counts.</p>
        ) : (
          <>
            <HistoryRecipients recipients={history.recipients} fmt={fmt} />
            {!histAll && (history.summary?.unique_recipients || 0) > history.recipients.length && (
              <button type="button" style={{ marginTop: 8, padding: '7px 12px', borderRadius: 8, border: '1px solid var(--outline-variant,#d7dbe2)', background: 'transparent', cursor: 'pointer', fontSize: 12.5, fontWeight: 600 }}
                onClick={loadAllHistory}>
                Showing {history.recipients.length} of {history.summary.unique_recipients} — load all
              </button>
            )}
          </>
        )}
      </section>

      {/* certificates sent */}
      <section className="ww-email-ledger">
        <h3>Certificates sent <span>{history.summary?.certificates_sent || 0} deliveries</span></h3>
        {(!history.certificates || history.certificates.length === 0) ? (
          <p className="ww-tab-hint" style={{ margin: 0 }}>No certificates sent yet. Turn on Certificates above, send a test, or use Send now. Each recipient’s delivery and verification ID will appear here.</p>
        ) : (
          <div className="ww-reg-wrap">
            <table className="ww-reg-table">
              <thead><tr><th>Recipient</th><th>Certificate ID</th><th>Sent</th></tr></thead>
              <tbody>
                <CertRows certificates={history.certificates} fmt={fmt} />
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

/* History tables, memoised: EmailsTab re-renders on every keystroke of the
   compose fields, and repainting thousands of <tr>s per keypress was most of
   the "Emails tab is laggy" report. These only re-render when the history
   itself changes. */
/* One row of the Automation panel: what goes out, when, its state, its switch. */
const Pill = ({ tone, children }) => {
  return <span className={`ww-email-status is-${tone || 'info'}`}>{children}</span>;
};
const AutoRow = ({ icon, title, when, status, controls, children }) => (
  <div className="ww-email-auto-row">
    <div className="ww-email-auto-summary">
      <span className="ww-email-auto-index" aria-hidden="true">{icon}</span>
      <strong>{title}</strong>
      <span className="ww-email-auto-when">{when}</span>
      {status}
      {controls}
    </div>
    {children && <div className="ww-email-auto-detail">{children}</div>}
  </div>
);

/* The Certificates row's status pill, from the live delivery numbers rather
   than the note written when the send was queued: "Sent 28 of 29 · 1 skipped",
   "Sending 12 / 29…" while the worker runs, or the scheduling state. */
function deliveryPill(auto, fmt) {
  const d = auto.delivery || {};
  const c = d.campaign;
  if (c && c.active) return <Pill tone="info">Sending {c.processed_count || 0} / {c.recipient_count || 0}…</Pill>;
  if (d.total > 0) {
    const bad = (d.bounced || 0) + (d.failed || 0);
    const bits = [`Sent ${d.sent} of ${d.total}`];
    if (d.skipped) bits.push(`${d.skipped} skipped`);
    if (bad) bits.push(`${bad} failed`);
    return <Pill tone={bad ? 'warn' : 'ok'}>{bits.join(' · ')}</Pill>;
  }
  if (auto.sent_at) return <Pill tone="warn">{auto.note || `Marked sent ${fmt(auto.sent_at)} — nothing in the mail log`}</Pill>;
  if (!auto.enabled) return <Pill tone="warn">Automatic sending off</Pill>;
  if (auto.note) return <Pill tone="warn">{auto.note}</Pill>;
  return <Pill tone="info">Scheduled</Pill>;
}

/* Who got the certificate mail, who did not, and why — one row per person
   (their latest attempt), with a CSV for anyone who wants to analyse it. */
const DeliveryReport = React.memo(function DeliveryReport({ delivery, fmt, title }) {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState('all');
  if (!delivery || !delivery.total) return null;
  const c = delivery.campaign;
  const tones = { sent: '#15803d', skipped: '#b45309', bounced: '#b91c1c', failed: '#b91c1c' };
  const labels = { sent: 'Sent', skipped: 'Skipped', bounced: 'Bounced', failed: 'Failed' };
  const rows = (delivery.rows || []).filter((r) => filter === 'all' || r.status === filter);
  const stat = (key, n, color) => (
    <button type="button" onClick={() => { setFilter(filter === key ? 'all' : key); setOpen(true); }}
      style={{ flex: '1 1 90px', textAlign: 'left', cursor: 'pointer', background: filter === key ? 'rgba(99,102,241,.08)' : '#f8f8fb', border: `1px solid ${filter === key ? '#6366f1' : '#ececf3'}`, borderRadius: 9, padding: '8px 10px' }}>
      <div style={{ fontSize: 18, fontWeight: 800, lineHeight: 1, color }}>{n}</div>
      <div style={{ fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.06em', color: '#8a8aa0', marginTop: 4 }}>{labels[key]}</div>
    </button>
  );
  const downloadCsv = () => {
    const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const lines = [['Name', 'Email', 'Status', 'Certificate number', 'Sent at', 'Reason'].map(esc).join(',')];
    (delivery.rows || []).forEach((r) => lines.push([r.name, r.email, labels[r.status] || r.status, r.certificate_id, r.sent_at ? fmt(r.sent_at) : '', r.reason].map(esc).join(',')));
    const blob = new Blob([`\uFEFF${lines.join('\n')}`], { type: 'text/csv;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `certificates-${String(title || 'webinar').replace(/[^a-z0-9]+/gi, '-').slice(0, 60)}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  };
  return (
    <div style={{ marginTop: 12, borderTop: '1px dashed #e4e4ee', paddingTop: 10 }}>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginBottom: 8 }}>
        <strong style={{ fontSize: 12.5 }}>Delivery</strong>
        <span style={{ fontSize: 12, color: '#6b6b80', flex: '1 1 200px' }}>
          {delivery.total} {delivery.total === 1 ? 'person' : 'people'}
          {delivery.last_sent_at ? ` · last mail ${fmt(delivery.last_sent_at)}` : ''}
          {c && c.active ? ` · sending now, ${c.processed_count || 0} of ${c.recipient_count || 0} done` : ''}
        </span>
        <button type="button" className="ww-btn ww-btn-ghost" style={{ padding: '4px 10px', fontSize: 12 }} onClick={() => setOpen((o) => !o)}>{open ? 'Hide list' : 'Show list'}</button>
        <button type="button" className="ww-btn ww-btn-ghost" style={{ padding: '4px 10px', fontSize: 12 }} onClick={downloadCsv}>Download CSV</button>
      </div>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        {stat('sent', delivery.sent || 0, tones.sent)}
        {stat('skipped', delivery.skipped || 0, tones.skipped)}
        {stat('bounced', delivery.bounced || 0, tones.bounced)}
        {stat('failed', delivery.failed || 0, tones.failed)}
      </div>
      {open && (
        <div className="ww-reg-wrap" style={{ marginTop: 10 }}>
          <table className="ww-reg-table">
            <thead><tr><th>Recipient</th><th>Status</th><th>Certificate number</th><th>Sent</th><th>Reason</th></tr></thead>
            <tbody>
              {rows.length === 0 && <tr><td colSpan={5} style={{ color: '#8a8aa0', fontSize: 12.5 }}>Nobody in this group.</td></tr>}
              {rows.map((r) => (
                <tr key={r.email}>
                  <td><strong>{r.name || '—'}</strong><br /><span style={{ color: '#8a8aa0', fontSize: 12 }}>{r.email}</span></td>
                  <td><span style={{ fontWeight: 700, fontSize: 12.5, color: tones[r.status] || '#3a3a4d' }}>{labels[r.status] || r.status}</span></td>
                  <td style={{ fontFamily: 'monospace', fontSize: 12.5, fontWeight: 600 }}>{r.certificate_id || '—'}</td>
                  <td style={{ fontSize: 12.5 }}>{r.sent_at ? fmt(r.sent_at) : '—'}</td>
                  <td style={{ fontSize: 12, color: '#6a6a80', maxWidth: 320 }}>{r.reason || ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
});

const HistoryRecipients = React.memo(function HistoryRecipients({ recipients, fmt }) {
  return (
    <div className="ww-reg-wrap">
      <table className="ww-reg-table">
        <thead><tr><th>Recipient</th><th>Emails</th><th>Last sent</th><th>Templates</th></tr></thead>
        <tbody>
          {recipients.map(r => (
            <tr key={r.email}>
              <td><strong>{r.name || '—'}</strong><br /><span style={{ color: '#8a8aa0', fontSize: 12 }}>{r.email}</span></td>
              <td><span style={{ fontWeight: 800, color: '#6366f1' }}>{r.count}×</span></td>
              <td style={{ fontSize: 12.5 }}>{fmt(r.last_sent)}</td>
              <td style={{ fontSize: 12, color: '#6a6a80' }}>{(r.templates || []).join(', ')}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
});

const CertRows = React.memo(function CertRows({ certificates, fmt }) {
  return certificates.map((c, i) => (
    <tr key={`${c.email}-${i}`}>
      <td><strong>{c.name || '—'}</strong><br /><span style={{ color: '#8a8aa0', fontSize: 12 }}>{c.email}</span></td>
      <td style={{ fontFamily: 'monospace', fontSize: 12.5, fontWeight: 600 }}>{c.certificate_id || '—'}</td>
      <td style={{ fontSize: 12.5 }}>{fmt(c.sent_at)}</td>
    </tr>
  ));
});

/* ═══════════════════════════════════════════════════════════════
   Main component: WebinarsWorkshops
═══════════════════════════════════════════════════════════════ */
const WebinarsWorkshops = ({ portalKind = 'webinar' }) => {
  const [items, setItems]       = useState([]);
  const [calView, setCalView]   = useState('list');   // 'list' | 'calendar'
  const [loading, setLoading]   = useState(true);
  const [selected, setSelected] = useState(null);  // { item, tab }
  const [activeTab, setActiveTab] = useState('details');
  const [caps, setCaps] = useState(null);          // null = loading; array of capability keys
  const can = (c) => Array.isArray(caps) && caps.includes(c);
  const [formModal, setFormModal] = useState(null); // null | { mode, data }
  const [form, setForm]         = useState({ ...EMPTY_ITEM });
  const [saving, setSaving]     = useState(false);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [toast, setToast]       = useState({ msg: '', type: '' });
  const [search, setSearch]     = useState('');
  const [uploadingCover, setUploadingCover] = useState(false);
  const [uploadingHost, setUploadingHost]   = useState(false);
  const coverRef = useRef(null);
  const descriptionRef = useRef(null);
  const hostRef  = useRef(null);
  // Two-step create modal
  const [modalStep, setModalStep]             = useState(1);
  const [stepQs, setStepQs]                   = useState([]);
  const [stepQsLoading, setStepQsLoading]     = useState(false);
  const [stepCreatedItem, setStepCreatedItem] = useState(null);

  const showToast = (msg, type = 'success') => {
    setToast({ msg, type });
    window.setTimeout(() => setToast({ msg: '', type: '' }), 3500);
  };

  const pickCover = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingCover(true);
    const res = await uploadImage(file);
    if (res?.secure_url) setForm(f => ({ ...f, cover_url: res.secure_url }));
    else showToast(res?.error || 'Cover upload failed.', 'error');
    setUploadingCover(false);
    if (coverRef.current) coverRef.current.value = '';
  };

  const pickHostImg = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingHost(true);
    const res = await uploadImage(file);
    if (res?.secure_url) setForm(f => ({ ...f, host_image_url: res.secure_url }));
    else showToast(res?.error || 'Host image upload failed.', 'error');
    setUploadingHost(false);
    if (hostRef.current) hostRef.current.value = '';
  };

  const load = useCallback(async () => {
    setLoading(true);
    const res = await getEventRegistrations();
    const list = Array.isArray(res) ? res : [];
    setItems(list.filter((item) => item.kind === portalKind));
    // Re-point the open detail pane at its refreshed row. Without this the
    // pane keeps the snapshot it opened with, so a saved edit (or a Meet link
    // generated on another tab) is invisible until the page is reloaded.
    setSelected((s) => {
      if (!s?.item?.id) return s;
      const fresh = list.find((i) => i.id === s.item.id && i.kind === portalKind);
      return fresh ? { ...s, item: fresh } : null;
    });
    setLoading(false);
  }, [portalKind]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { getWebinarMyAccess(portalKind).then(r => setCaps(r?.capabilities || [])); }, [portalKind]);

  const closeModal = () => { setFormModal(null); setModalStep(1); setStepQs([]); setStepCreatedItem(null); };

  const openCreate = () => {
    setForm({ ...EMPTY_ITEM, kind: portalKind });
    setModalStep(1);
    setStepQs([]);
    setStepCreatedItem(null);
    setFormModal({ mode: 'create' });
  };

  const openEdit = (item) => {
    setForm({ ...item });
    setModalStep(1);
    setFormModal({ mode: 'edit', item });
  };

  // Step 1 → create item + seed default questions → Step 2
  const handleNext = async () => {
    if (!form.title.trim()) return showToast('Title is required.', 'error');
    if (recoveryDiscount(form) >= Number(form.price) && recoveryDiscount(form) > 0)
      return showToast('Recovery discount must be below the paid webinar price.', 'error');
    setSaving(true);
    const res = await createEventRegistration({ ...form, kind: portalKind, price: Number(form.price) || 0,
      recovery_discount_inr: recoveryDiscount(form) });
    if (res?.id || res?.title) {
      setStepCreatedItem(res);
      load();
      setStepQsLoading(true);
      setModalStep(2);
      const eKey  = toSlug(res.title || form.title);
      const eType = res.kind || form.kind || 'webinar';
      const defaults = makeDefaultQuestions(eKey, eType);
      const created = await Promise.all(defaults.map(q => createFormQuestion(q)));
      setStepQs(created.filter(q => q?.id));
      setStepQsLoading(false);
    } else {
      showToast(res?.error || 'Save failed.', 'error');
    }
    setSaving(false);
  };

  // Edit-only save
  const saveForm = async () => {
    if (!form.title.trim()) return showToast('Title is required.', 'error');
    if (recoveryDiscount(form) >= Number(form.price) && recoveryDiscount(form) > 0)
      return showToast('Recovery discount must be below the paid webinar price.', 'error');
    setSaving(true);
    const res = await updateEventRegistration(formModal.item.id, { ...form, kind: portalKind, price: Number(form.price) || 0,
      recovery_discount_inr: recoveryDiscount(form) });
    if (res?.id || res?.title) { closeModal(); load(); showToast('Updated.'); }
    else showToast(res?.error || 'Save failed.', 'error');
    setSaving(false);
  };

  // Toggle required on a step-2 default question
  const toggleStepQRequired = async (q) => {
    const updated = await updateFormQuestion(q.id, { ...q, required: !q.required });
    if (updated?.id) setStepQs(prev => prev.map(x => x.id === q.id ? { ...x, required: !x.required } : x));
  };

  // Close Step 2 and open the created item in detail panel
  const handleDone = () => {
    const item = stepCreatedItem;
    closeModal();
    if (item) { setSelected({ item }); setActiveTab('details'); showToast(`"${item.title}" created!`); }
  };

  const confirmDelete = async () => {
    await deleteEventRegistration(deleteTarget.id);
    setDeleteTarget(null);
    if (selected?.item?.id === deleteTarget.id) setSelected(null);
    load();
    showToast('Deleted.');
  };

  const openManage = (item) => {
    setSelected({ item });
    setActiveTab('details');
  };

  const visible = useMemo(() => items
    .filter((item) => fuzzyMatch(search, [item.title, item.host, item.date]))
    .sort((a, b) => {
      const dateKey = item => {
        const d = parseListingDate(item.start_date || item.date);
        return d ? Date.UTC(d.y, d.mo, d.d) : Date.parse(item.meeting_start || item.created_at || '') || 0;
      };
      const aDate = dateKey(a);
      const bDate = dateKey(b);
      return bDate - aDate || Number(b.id) - Number(a.id);
    }), [items, search]);
  const portalLabel = portalKind === 'workshop' ? 'Workshops' : 'Webinars';

  return (
    <div className="ww-root">
      {/* Toast */}
      {toast.msg && (
        <div className={`ww-toast ${toast.type === 'error' ? 'ww-toast-error' : 'ww-toast-ok'}`}>
          {toast.msg}
        </div>
      )}

      {/* Listing header + filters: only in list view — hidden while managing one item */}
      {!selected && (
      <>
      {/* Page header */}
      <div className="ww-page-header">
        <div>
          <h2>{portalLabel}</h2>
          <p>Manage listings, registration forms, speakers, and certificate distribution.</p>
        </div>
        {can('edit_event') && (
          <button className="ww-btn ww-btn-primary" onClick={openCreate}>
            <Plus size={15}/> New
          </button>
        )}
      </div>

      <div className="ww-filter-bar">
        <label className="ww-search">
          <Search size={16} aria-hidden="true" />
          <input type="search" value={search} onChange={(event) => setSearch(event.target.value)}
            placeholder={`Search ${portalLabel.toLowerCase()} by title, speaker or date`}
            aria-label={`Search ${portalLabel.toLowerCase()}`} />
        </label>
        <span className="ww-result-count">{visible.length} {portalLabel.toLowerCase()}</span>
        <div style={{ marginLeft: 'auto', display: 'inline-flex', gap: 2, border: '1px solid var(--rule, #e6e6ef)', borderRadius: 8, padding: 2 }}>
          <button type="button" onClick={() => setCalView('list')} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '6px 12px', border: 'none', borderRadius: 6, background: calView === 'list' ? 'var(--accent, #6366f1)' : 'transparent', color: calView === 'list' ? '#fff' : 'inherit', cursor: 'pointer', fontSize: 12.5, fontWeight: 600 }}><ClipboardList size={14} /> List</button>
          <button type="button" onClick={() => setCalView('calendar')} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '6px 12px', border: 'none', borderRadius: 6, background: calView === 'calendar' ? 'var(--accent, #6366f1)' : 'transparent', color: calView === 'calendar' ? '#fff' : 'inherit', cursor: 'pointer', fontSize: 12.5, fontWeight: 600 }}><Award size={14} /> Calendar</button>
        </div>
      </div>
      </>
      )}

      {calView === 'calendar' ? (
        <div style={{ padding: '4px 0' }}>
          <ScheduleCalendar
            accent="#6366f1"
            events={visible.map((it) => ({
              id: it.id,
              date: it.meeting_start || it.date,
              title: it.title,
              subtitle: it.host || badge(it.kind),
              link: it.meeting_link || '',
            }))}
            emptyLabel={`No ${portalLabel.toLowerCase()} with a date yet.`}
          />
        </div>
      ) : (
      <div className={`ww-layout ${selected ? 'is-detail' : ''}`}>
        {/* Left: cards */}
        <div className="ww-list">
          {loading ? (
            <p className="ww-loading">Loading…</p>
          ) : visible.length === 0 ? (
            <div className="ww-empty">
              <Video size={40} strokeWidth={1.2}/>
              <p>{search ? 'No matches. Try another search.' : `No ${portalLabel.toLowerCase()} yet.`}</p>
            </div>
          ) : (
            visible.map(item => (
              <div
                key={item.id}
                className={`ww-card ${selected?.item?.id === item.id ? 'is-selected' : ''}`}
                onClick={() => openManage(item)}
              >
                {item.cover_url
                  ? <img src={item.cover_url} alt="" className="ww-card-cover" />
                  : (
                    <div className="ww-card-cover-ph">
                      {item.kind === 'webinar' ? <Video size={22}/> : <Mic2 size={22}/>}
                      <b>{(item.title || '?').split(/\s+/).slice(0, 2).map(w => w[0]).join('').toUpperCase()}</b>
                    </div>
                  )}
                <div className="ww-card-body">
                  <div className="ww-card-badges">
                    <span className={`ww-badge ${item.kind === 'webinar' ? 'ww-badge-blue' : 'ww-badge-purple'}`}>
                      {badge(item.kind)}
                    </span>
                    <span className={`ww-badge ${item.status === 'upcoming' ? 'ww-badge-green' : 'ww-badge-gray'}`}>
                      {item.status}
                    </span>
                    {item.price > 0 && <span className="ww-badge ww-badge-amber">₹{item.price}</span>}
                  </div>
                  <h3 className="ww-card-title">{item.title}</h3>
                  <p className="ww-card-meta">{item.host && `${item.host} • `}{item.date}</p>
                </div>
                {can('edit_event') && (
                  <div className="ww-card-actions" onClick={e => e.stopPropagation()}>
                    <button onClick={() => openEdit(item)} title="Edit details"><Edit2 size={14}/></button>
                    <button onClick={() => setDeleteTarget(item)} title="Delete" className="ww-btn-danger-icon">
                      <Trash2 size={14}/>
                    </button>
                  </div>
                )}
              </div>
            ))
          )}
        </div>

        {/* Right: detail panel */}
        {selected ? (
          <div className="ww-detail">
            <div className="ww-detail-head">
              <div>
                <button className="ww-back-btn" onClick={() => setSelected(null)} title="Back to list">
                  <ArrowLeft size={16}/> Back to list
                </button>
                <h3>{selected.item.title}</h3>
                <span className={`ww-badge ${selected.item.kind === 'webinar' ? 'ww-badge-blue' : 'ww-badge-purple'}`}>
                  {badge(selected.item.kind)}
                </span>
              </div>
              <button onClick={() => setSelected(null)} title="Close"><X size={18}/></button>
            </div>

            <div className="ww-tabs">
              {/* Past events don't need the registration form or a meeting link;
                  keep Registrations for attendance + certificate distribution. */}
              {TABS.filter(tab => (tab.key === 'details' || can(TAB_CAP[tab.key]))
                && !(selected.item.status === 'past' && (tab.key === 'questions' || tab.key === 'meeting'))).map(tab => {
                const Icon = tab.icon;
                return (
                  <button
                    key={tab.key}
                    className={`ww-tab ${activeTab === tab.key ? 'is-active' : ''}`}
                    onClick={() => setActiveTab(tab.key)}
                  >
                    <Icon size={14}/> {tab.label}
                  </button>
                );
              })}
            </div>

            {/* Keyed on the event id: every tab seeds its form state from the
                item on mount, so without this React reuses the previous
                webinar's state and fields look empty (or stale) after
                switching events or saving. */}
            <div className="ww-tab-content">
              {activeTab === 'details'       && <DetailsTab key={selected.item.id} item={selected.item} onSaved={load} showToast={showToast} canEdit={can('edit_event')} onManageGuests={() => setActiveTab('speaker')} />}
              {activeTab === 'questions'     && <FormQuestionsTab key={selected.item.id} item={selected.item} />}
              {activeTab === 'registrations' && <RegistrationsTab key={selected.item.id} item={selected.item}
                canRegisterCrew={can('manage_registrations') && can('send_emails')} />}
              {activeTab === 'meeting'       && <MeetingTab key={selected.item.id} item={selected.item} showToast={showToast} />}
              {activeTab === 'emails'        && <EmailsTab key={selected.item.id} item={selected.item} showToast={showToast} />}
              {activeTab === 'speaker'       && <GuestSpeakerTab key={selected.item.id} item={selected.item} />}
              {activeTab === 'analytics'     && <AnalyticsTab key={selected.item.id} item={selected.item} />}
            </div>
          </div>
        ) : null}
      </div>
      )}

      {/* Create / Edit modal */}
      {formModal && (
        <div className="ww-overlay" onClick={closeModal}>
          <div className="ww-modal" onClick={e => e.stopPropagation()}>

          {/* ── Step 2: Form Questions ── */}
          {modalStep === 2 ? (<>
            <div className="ww-modal-head">
              <div>
                <h3>Registration Form Questions</h3>
                <span className="ww-step-chip">Step 2 of 2 · Question Setup</span>
              </div>
              <button onClick={handleDone}><X size={18}/></button>
            </div>
            <div className="ww-modal-body">
              <p style={{fontSize:13, color:'var(--text-muted)', margin:0, lineHeight:1.5}}>
                These questions appear on the registration form. Toggle any question optional or keep it required. Add more from the <strong>Form Questions</strong> tab later.
              </p>
              {stepQsLoading ? (
                <p className="ww-loading">Setting up default questions…</p>
              ) : (
                <div className="ww-step2-list">
                  {stepQs.map(q => (
                    <div key={q.id} className="ww-step2-q">
                      <div className="ww-step2-q-info">
                        <span className="ww-step2-q-label">{q.label}</span>
                        <span className="ww-step2-q-type">{q.field_type}</span>
                      </div>
                      <div className="ww-toggle-wrap" onClick={() => toggleStepQRequired(q)}>
                        <span className="ww-toggle-text">{q.required ? 'Required' : 'Optional'}</span>
                        <div className={`ww-toggle ${q.required ? 'is-on' : ''}`} role="switch" aria-checked={q.required}/>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              <div className="ww-step2-hint">
                <Plus size={13}/> Add more custom questions (dropdown, checkbox, etc.) from the <strong>Form Questions</strong> tab inside the panel.
              </div>
            </div>
            <div className="ww-modal-foot" style={{justifyContent:'space-between', alignItems:'center'}}>
              <span style={{fontSize:12, color:'var(--text-muted)'}}>{stepQs.length} default questions set up</span>
              <button className="ww-btn ww-btn-primary" onClick={handleDone}>Done — Open Panel →</button>
            </div>
          </>) : (<>

          {/* ── Step 1: Basic Info ── */}
            <div className="ww-modal-head">
              <div>
                <h3>{formModal.mode === 'create' ? `New ${portalKind === 'workshop' ? 'Workshop' : 'Webinar'}` : 'Edit Details'}</h3>
                {formModal.mode === 'create' && <span className="ww-step-chip">Step 1 of 2 · Basic Info</span>}
              </div>
              <button onClick={closeModal}><X size={18}/></button>
            </div>
            <div className="ww-modal-body">
              <div className="ww-two-col">
                <label>Type
                  <input value={portalKind === 'workshop' ? 'Workshop' : 'Webinar'} readOnly />
                </label>
                <label>Status
                  <select value={form.status} onChange={e => setForm(f => ({...f, status: e.target.value}))}>
                    <option value="upcoming">Upcoming</option>
                    <option value="past">Past</option>
                  </select>
                </label>
              </div>
              <label>Title <span>*</span>
                <input value={form.title} onChange={e => setForm(f => ({...f, title: e.target.value}))} placeholder="Session title" />
              </label>
              <label>Description
                <textarea ref={descriptionRef} rows={3} value={form.description} onChange={e => setForm(f => ({...f, description: e.target.value}))} placeholder="Brief description" />
              </label>
              <DescriptionReview form={form} onApply={description => setForm(f => ({ ...f, description }))} descriptionRef={descriptionRef} disabled={saving} />
              <EventEditorialFields form={form} setForm={setForm} />
              {/* What this title and description will look like in a search
                  result, while there is still time to change them. */}
              <SeoCoach
                kind={portalKind}
                title={form.title}
                description={form.description}
                extras={[
                  { label: 'The date', value: form.date },
                  { label: 'The speaker', value: form.host },
                ]}
              />
              <div className="ww-two-col">
                <label>Time (IST)
                  <input type="time" value={timeInputValue(form.time_tz)} onChange={e => setForm(f => ({...f, time_tz: formatIST(e.target.value)}))} />
                </label>
                <span>Shown to visitors: {form.date || 'Choose a start date'}</span>
              </div>
              <div className="ww-two-col">
                <label>Starts on
                  <input type="date" value={form.start_date || ''}
                    onChange={e => setForm(f => updateSessionDate(f, { start_date: e.target.value }))} />
                </label>
                <label>Ends on <span style={{fontWeight:400,opacity:.7}}>(only if it runs a second day)</span>
                  <input type="date" value={form.end_date || ''} min={form.start_date || undefined}
                    onChange={e => setForm(f => updateSessionDate(f, { end_date: e.target.value }))} />
                </label>
              </div>
              <small style={{color:'var(--text-muted)', fontSize:11, display:'block', marginTop:-6, marginBottom:10}}>
                These two decide sorting and whether the session still counts as
                upcoming. Leave "Ends on" empty for a single-day session. The Date
                box above is what visitors read, so write it however reads best.
              </small>
              <div className="ww-two-col">
                <div>
                  <div className="ww-field-label">Speakers</div>
                  <p style={{ margin: '4px 0 0', fontSize: 12.5, color: 'var(--text-muted)' }}>
                    Added after saving, in the <strong>Guest Speaker</strong> tab — one or many,
                    all shown together on the website listing.
                  </p>
                </div>
                <label>Price (₹ — 0 for free)
                  <input type="number" min={0} value={form.price} onChange={e => setForm(f => ({...f, price: e.target.value}))} />
                </label>
              </div>
              {form.kind === 'webinar' && Number(form.price) > 0 &&
                <label>Two-hour payment recovery discount (₹ — 0 to disable)
                  <input type="number" min={0} max={Math.max(0, Number(form.price) - 1)}
                    value={form.recovery_discount_inr || 0}
                    onChange={e => setForm(f => ({...f, recovery_discount_inr: e.target.value}))} />
                  <small>Sent once to an unpaid registrant after four hours. The personal code is tied to their email.</small>
                </label>}
              <div className="ww-field-label">Cover Image</div>
              <div className="ww-upload-row">
                {form.cover_url
                  ? <img src={form.cover_url} alt="cover" className="ww-cover-preview"/>
                  : <div className="ww-cover-placeholder"><Video size={22}/></div>
                }
                <div style={{display:'flex', flexDirection:'column', gap: 6}}>
                  <button type="button" className="ww-btn ww-btn-ghost" onClick={() => coverRef.current?.click()} disabled={uploadingCover || saving}>
                    <Upload size={14}/> {uploadingCover ? 'Uploading…' : 'Upload Cover Image'}
                  </button>
                  {form.cover_url && (
                    <button type="button" className="ww-btn-danger-sm" onClick={() => setForm(f => ({...f, cover_url:''}))}>
                      <X size={12}/> Remove
                    </button>
                  )}
                  <small style={{color:'var(--text-muted)', fontSize:11}}>JPG, PNG, WebP — recommended 16:9 ratio</small>
                </div>
                <input type="file" ref={coverRef} accept="image/*" style={{display:'none'}} onChange={pickCover}/>
              </div>
              {form.title && (
                <div className="ww-url-preview">
                  <span className="ww-url-preview-label">Registration URL (auto-generated)</span>
                  <span className="ww-url-preview-val">{previewUrl(form.kind, form.title)}</span>
                </div>
              )}
            </div>
            <div className="ww-modal-foot">
              <button className="ww-btn ww-btn-ghost" onClick={closeModal}>Cancel</button>
              {formModal.mode === 'create' ? (
                <button className="ww-btn ww-btn-primary" onClick={handleNext} disabled={saving || uploadingCover || uploadingHost}>
                  {saving ? 'Creating…' : 'Next — Form Questions →'}
                </button>
              ) : (
                <button className="ww-btn ww-btn-primary" onClick={saveForm} disabled={saving || uploadingCover || uploadingHost}>
                  {saving ? 'Saving…' : 'Save Changes'}
                </button>
              )}
            </div>
          </>)}
          </div>
        </div>
      )}

      {/* Delete confirm */}
      {deleteTarget && (
        <div className="ww-overlay" onClick={() => setDeleteTarget(null)}>
          <div className="ww-modal ww-modal-sm" onClick={e => e.stopPropagation()}>
            <div className="ww-modal-head">
              <h3>Delete "{deleteTarget.title}"?</h3>
              <button onClick={() => setDeleteTarget(null)}><X size={18}/></button>
            </div>
            <div className="ww-modal-body">
              <p>This will permanently remove the {badge(deleteTarget.kind).toLowerCase()} listing. This cannot be undone.</p>
            </div>
            <div className="ww-modal-foot">
              <button className="ww-btn ww-btn-ghost" onClick={() => setDeleteTarget(null)}>Cancel</button>
              <button className="ww-btn ww-btn-danger" onClick={confirmDelete}>Delete</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

/* ─── DetailsTab (inline edit inside panel) ──────────────────── */
/* Channels worth their own link out of the box. `medium` follows the usual
   convention so the numbers stay comparable with anything else you measure:
   social for a post, chat for a message someone forwards. */
const SHARE_CHANNELS = [
  { key: 'whatsapp',  label: 'WhatsApp',  medium: 'chat' },
  { key: 'instagram', label: 'Instagram', medium: 'social' },
  { key: 'linkedin',  label: 'LinkedIn',  medium: 'social' },
  { key: 'x',         label: 'X',         medium: 'social' },
  { key: 'telegram',  label: 'Telegram',  medium: 'chat' },
  { key: 'email',     label: 'Email',     medium: 'email' },
  { key: 'poster',    label: 'Poster QR', medium: 'print' },
];

const utmSlug = (s) => String(s || '').toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

function buildUtmUrl(base, { source, medium, campaign, content }) {
  if (!base) return '';
  const url = new URL(base, 'https://www.tiesverse.com');
  // Set rather than append: rebuilding a link that already had tags should
  // replace them, not stack a second copy.
  if (source) url.searchParams.set('utm_source', utmSlug(source));
  if (medium) url.searchParams.set('utm_medium', utmSlug(medium));
  if (campaign) url.searchParams.set('utm_campaign', utmSlug(campaign));
  if (content) url.searchParams.set('utm_content', utmSlug(content));
  return url.toString();
}

/**
 * Share links that say where a registration came from.
 *
 * Each channel gets the registration URL with campaign tags attached; the site
 * records them on arrival and stores them with the registration, so the
 * Registrations tab can total them by source. Custom channels cover anything
 * not listed (a newsletter, a partner, a specific person's story).
 */
function SharePanel({ item, baseUrl }) {
  const defaultCampaign = utmSlug(item.title || '').slice(0, 60);
  const [campaign, setCampaign] = useState(defaultCampaign);
  const [custom, setCustom] = useState('');
  const [extras, setExtras] = useState([]);          // custom source names
  const [copied, setCopied] = useState('');
  const [open, setOpen] = useState(false);

  const channels = [
    ...SHARE_CHANNELS,
    ...extras.map((e) => ({ key: e, label: e, medium: 'referral', custom: true })),
  ];

  const copy = async (text, key) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(key);
      window.setTimeout(() => setCopied(''), 1600);
    } catch { /* clipboard blocked */ }
  };

  const addCustom = () => {
    const name = utmSlug(custom);
    if (!name) return;
    if (!extras.includes(name) && !SHARE_CHANNELS.some((c) => c.key === name)) {
      setExtras((x) => [...x, name]);
    }
    setCustom('');
  };

  const plain = buildUtmUrl(baseUrl, {});

  return (
    <div style={{ marginTop: 18 }}>
      <div className="ww-field-label" style={{ marginBottom: 6, display: 'flex', alignItems: 'center', gap: 10 }}>
        <span>Share links</span>
        <button type="button" className="ww-btn ww-btn-ghost" style={{ padding: '3px 10px', fontSize: 11.5 }}
          onClick={() => setOpen((o) => !o)}>
          {open ? 'Hide' : 'Show'}
        </button>
      </div>
      <p style={{ margin: '0 0 10px', fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.5 }}>
        Copy a channel's link and post it there. Registrations that arrive through it are
        counted against that channel in the Registrations tab.
      </p>

      {open && (
        <>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 10, flexWrap: 'wrap' }}>
            <label style={{ fontSize: 12, color: 'var(--text-muted)' }}>Campaign name</label>
            <input value={campaign} onChange={(e) => setCampaign(e.target.value)}
              placeholder="e.g. water-war-and-words"
              style={{ flex: 1, minWidth: 220, padding: '7px 10px', borderRadius: 8, border: '1px solid var(--outline-variant)', background: 'var(--surface)', color: 'var(--text-main)', fontSize: 13 }} />
          </div>

          <div style={{ display: 'grid', gap: 6 }}>
            {channels.map((c) => {
              const url = buildUtmUrl(baseUrl, { source: c.key, medium: c.medium, campaign });
              return (
                <div key={c.key} style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap',
                  border: '1px solid var(--outline-variant)', borderRadius: 9, padding: '7px 10px', background: 'var(--surface)' }}>
                  <strong style={{ fontSize: 12.5, minWidth: 88, color: 'var(--text-main)' }}>{c.label}</strong>
                  <span style={{ flex: 1, minWidth: 200, fontSize: 11.5, color: 'var(--text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{url}</span>
                  <button type="button" className="ww-btn ww-btn-ghost" style={{ padding: '4px 11px', fontSize: 11.5 }}
                    onClick={() => copy(url, c.key)}>
                    {copied === c.key ? 'Copied' : 'Copy'}
                  </button>
                  {c.custom && (
                    <button type="button" className="ww-btn-danger-sm" title="Remove"
                      onClick={() => setExtras((x) => x.filter((e) => e !== c.key))}>×</button>
                  )}
                </div>
              );
            })}
          </div>

          <div style={{ display: 'flex', gap: 8, marginTop: 10, flexWrap: 'wrap' }}>
            <input value={custom} onChange={(e) => setCustom(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addCustom(); } }}
              placeholder="Add your own source (newsletter, a partner, a person…)"
              style={{ flex: 1, minWidth: 240, padding: '7px 10px', borderRadius: 8, border: '1px solid var(--outline-variant)', background: 'var(--surface)', color: 'var(--text-main)', fontSize: 13 }} />
            <button type="button" className="ww-btn ww-btn-ghost" onClick={addCustom} style={{ padding: '6px 14px', fontSize: 12.5 }}>Add</button>
            <button type="button" className="ww-btn ww-btn-ghost" onClick={() => copy(plain, 'plain')} style={{ padding: '6px 14px', fontSize: 12.5 }}>
              {copied === 'plain' ? 'Copied' : 'Copy plain link'}
            </button>
          </div>
        </>
      )}
    </div>
  );
}

function DetailsTab({ item, onSaved, showToast, onManageGuests, canEdit = true }) {
  const [form, setForm]                     = useState({ ...item });
  const [saving, setSaving]                 = useState(false);
  const [uploadingCover, setUploadingCover] = useState(false);
  const [certTemplates, setCertTemplates]   = useState([]);
  const [certLoadError, setCertLoadError]   = useState('');
  const [qrPreview, setQrPreview]           = useState(null);
  const [guests, setGuests]                 = useState([]);   // this event's speakers
  const coverRef = useRef(null);
  const descriptionRef = useRef(null);

  useEffect(() => {
    getEventGuests(item.id).then(r => setGuests(Array.isArray(r) ? r : []));
  }, [item.id]);
  useEffect(() => {
    let active = true;
    fetchWebinarRegistrationQr(item.id).then((url) => {
      if (active) setQrPreview(url);
      else if (url) URL.revokeObjectURL(url);
    });
    return () => { active = false; };
  }, [item.id, item.register_url]);
  useEffect(() => () => { if (qrPreview) URL.revokeObjectURL(qrPreview); }, [qrPreview]);
  useEffect(() => {
    let alive = true;
    listCertificateTemplates()
      .then((templates) => { if (alive) setCertTemplates(Array.isArray(templates) ? templates : []); })
      .catch(() => { if (alive) setCertLoadError('Certificate designs could not be loaded. The saved choice is unchanged.'); });
    return () => { alive = false; };
  }, []);

  // Read the typed date/time exactly as the server will. Deliberately ignores
  // meeting_start: a saved start would mask a typo in the field being edited.
  const parsedStart = (() => {
    const d = parseListingDate(form.date);
    const t = parseListingTime(form.time_tz);
    if (!d || !t) return '';
    const dt = new Date(d.y, d.mo, d.d, t.h, t.min);
    if (isNaN(dt.getTime())) return '';
    return dt.toLocaleString('en-IN', {
      weekday: 'short', day: 'numeric', month: 'short', year: 'numeric',
      hour: 'numeric', minute: '2-digit',
    });
  })();

  // An uploaded cover only reaches the database on Save. Warn before the tab
  // closes so a picture that looks attached is never quietly thrown away.
  const dirty = JSON.stringify({ ...item, ...form }) !== JSON.stringify({ ...item });
  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (e) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  const save = async () => {
    if (recoveryDiscount(form) >= Number(form.price) && recoveryDiscount(form) > 0)
      return showToast('Recovery discount must be below the paid webinar price.', 'error');
    setSaving(true);
    const editable = [
      'kind', 'status', 'title', 'description', 'date', 'time_tz', 'start_date', 'end_date', 'public_faqs', 'interesting_facts',
      'cover_url', 'certificate_template_id', 'certificate_template_name',
    ];
    const changes = Object.fromEntries(editable
      .filter((field) => form[field] !== item[field])
      .map((field) => [field, form[field]]));
    if (Number(form.price) !== Number(item.price)) changes.price = Number(form.price) || 0;
    if (recoveryDiscount(form) !== (Number(item.recovery_discount_inr) || 0))
      changes.recovery_discount_inr = recoveryDiscount(form);
    if (!Object.keys(changes).length) { setSaving(false); return; }
    const res = await updateEventRegistration(item.id, changes);
    if (res?.id || res?.title) { showToast('Saved.'); await onSaved(); }
    else showToast(res?.error || 'Save failed — nothing was changed. Please try again.', 'error');
    setSaving(false);
  };

  const pickCover = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingCover(true);
    const res = await uploadImage(file);
    if (res?.secure_url) setForm(f => ({ ...f, cover_url: res.secure_url }));
    else showToast(res?.error || 'Cover upload failed.', 'error');
    setUploadingCover(false);
    if (coverRef.current) coverRef.current.value = '';
  };

  return (
    <div className="ww-tab-body">
      {/* One disabled fieldset makes the whole form read-only for members who
          only have 'view': every control inside inherits it, so nothing can be
          typed into a form whose save would be refused by the server anyway. */}
      <fieldset disabled={!canEdit} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
      <div className="ww-two-col">
        <label>Type
          <select value={form.kind} onChange={e => setForm(f => ({...f, kind: e.target.value}))}>
            <option value="webinar">Webinar</option>
            <option value="workshop">Workshop</option>
          </select>
        </label>
        <label>Status
          <select value={form.status} onChange={e => setForm(f => ({...f, status: e.target.value}))}>
            <option value="upcoming">Upcoming</option>
            <option value="past">Past</option>
          </select>
        </label>
      </div>
      <label>Title
        <input value={form.title} onChange={e => setForm(f => ({...f, title: e.target.value}))} />
      </label>
      <label>Description
        <textarea ref={descriptionRef} rows={3} value={form.description} onChange={e => setForm(f => ({...f, description: e.target.value}))} />
      </label>
      <DescriptionReview form={form} onApply={description => setForm(f => ({ ...f, description }))} descriptionRef={descriptionRef} disabled={!canEdit || saving} />
      <EventEditorialFields form={form} setForm={setForm} disabled={!canEdit || saving} />
      <div className="ww-two-col">
        <label>Time (IST)
          <input type="time" value={timeInputValue(form.time_tz)} onChange={e => setForm(f => ({...f, time_tz: formatIST(e.target.value)}))} />
        </label>
        <span>Shown to visitors: {form.date || 'Choose a start date'}</span>
      </div>
              <div className="ww-two-col">
        <label>Starts on
          <input type="date" value={form.start_date || ''}
    onChange={e => setForm(f => updateSessionDate(f, { start_date: e.target.value }))} />
        </label>
        <label>Ends on <span style={{fontWeight:400,opacity:.7}}>(only if it runs a second day)</span>
          <input type="date" value={form.end_date || ''} min={form.start_date || undefined}
    onChange={e => setForm(f => updateSessionDate(f, { end_date: e.target.value }))} />
        </label>
      </div>
      <small style={{color:'var(--text-muted)', fontSize:11, display:'block', marginTop:-6, marginBottom:10}}>
        These two decide sorting and whether the session still counts as
        upcoming. Leave "Ends on" empty for a single-day session. The Date
        box above is what visitors read, so write it however reads best.
      </small>
      {/* These two fields drive the Meet link, the website listing and every
          reminder mail, so show what the server will actually read from them
          rather than letting a typo surface as a missing meeting later. */}
      <p style={{ margin: '-6px 0 12px', fontSize: 12.5, color: parsedStart ? 'var(--text-muted)' : '#b45309' }}>
        {parsedStart
          ? <>Reads as <strong>{parsedStart}</strong>. Saving a new date moves the Google Meet and emails everyone who has paid.</>
          : <>Date or time not understood yet — the meeting and reminders need both, e.g. “27 August 2026” and “11:00 AM IST”.</>}
      </p>
      <div className="ww-two-col">
        {/* Speakers come from the Guest Speaker tab — one place, any number. */}
        <div>
          <div className="ww-field-label">Speakers</div>
          {guests.length === 0 ? (
            <p style={{ margin: '4px 0 6px', fontSize: 12.5, color: 'var(--text-muted)' }}>
              None yet — add one or more in the Guest Speaker tab.
              They all appear together on the website listing.
            </p>
          ) : (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, margin: '4px 0 6px' }}>
              {guests.map(g => (
                <span key={g.id} style={{ display: 'inline-flex', alignItems: 'center', gap: 6,
                  padding: '4px 10px 4px 4px', border: '1px solid var(--rule, #eadfce)', borderRadius: 999, fontSize: 12.5 }}>
                  {g.photo_url
                    ? <img src={g.photo_url} alt="" style={{ width: 22, height: 22, borderRadius: '50%', objectFit: 'cover' }}/>
                    : <span style={{ width: 22, height: 22, borderRadius: '50%', background: 'var(--accent-soft, #fff7ed)',
                        display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}><Mic2 size={11}/></span>}
                  <strong>{g.name}</strong>
                  <span style={{ color: 'var(--text-muted)' }}>{g.role}</span>
                </span>
              ))}
            </div>
          )}
          <button type="button" className="ww-btn ww-btn-ghost ww-btn-sm" onClick={onManageGuests}>
            <Mic2 size={12}/> {guests.length ? 'Manage speakers' : 'Add speakers'} →
          </button>
        </div>
        <label>Price (₹)
          <input type="number" min={0} value={form.price} onChange={e => setForm(f => ({...f, price: e.target.value}))} />
        </label>
        {form.kind === 'webinar' && Number(form.price) > 0 &&
          <label>Two-hour payment recovery discount (₹ — 0 to disable)
            <input type="number" min={0} max={Math.max(0, Number(form.price) - 1)}
              value={form.recovery_discount_inr || 0}
              onChange={e => setForm(f => ({...f, recovery_discount_inr: e.target.value}))} />
          </label>}
      </div>
      <div className="ww-field-label">Cover Image</div>
      <div className="ww-upload-row">
        {form.cover_url
          ? <img src={form.cover_url} alt="cover" className="ww-cover-preview"/>
          : <div className="ww-cover-placeholder"><Video size={22}/></div>
        }
        <div style={{display:'flex', flexDirection:'column', gap: 6}}>
          <button type="button" className="ww-btn ww-btn-ghost" onClick={() => coverRef.current?.click()} disabled={uploadingCover || saving}>
            <Upload size={14}/> {uploadingCover ? 'Uploading…' : 'Upload Cover Image'}
          </button>
          {form.cover_url && (
            <button type="button" className="ww-btn-danger-sm" onClick={() => setForm(f => ({...f, cover_url:''}))}>
              <X size={12}/> Remove
            </button>
          )}
          <small style={{color:'var(--text-muted)', fontSize:11}}>JPG, PNG, WebP — recommended 16:9</small>
        </div>
        <input type="file" ref={coverRef} accept="image/*" style={{display:'none'}} onChange={pickCover}/>
      </div>
      <label>Certificate for this webinar
        <select value={form.certificate_template_id || ''} onChange={(e) => {
          const id = e.target.value;
          const template = certTemplates.find((entry) => String(entry.id) === id);
          setForm((current) => ({ ...current, certificate_template_id: id, certificate_template_name: template?.name || '' }));
        }}>
          <option value="">Use the webinar default from Certificate Automation</option>
          {form.certificate_template_id && !certTemplates.some((entry) => String(entry.id) === String(form.certificate_template_id)) && (
            <option value={String(form.certificate_template_id)}>{form.certificate_template_name || form.certificate_template_id} (current choice)</option>
          )}
          {certTemplates.map((template) => <option key={template.id} value={String(template.id)}>{template.name}</option>)}
        </select>
      </label>
      {certLoadError && <p className="ww-tab-hint" role="alert">{certLoadError}</p>}
      <div>
        <div className="ww-field-label" style={{marginBottom: 6}}>Registration URL</div>
        <div className="ww-url-display">
          <span>{item.register_url || previewUrl(item.kind, item.title)}</span>
          <button
            type="button"
            onClick={() => navigator.clipboard.writeText(item.register_url || previewUrl(item.kind, item.title))}
            title="Copy URL"
          >
            Copy
          </button>
        </div>
        <small style={{color:'var(--text-muted)', fontSize:11, marginTop: 4, display:'block'}}>
          Auto-generated from title · updates when you save a new title
        </small>
      </div>

      <SharePanel item={item} baseUrl={item.register_url || previewUrl(item.kind, item.title)} />

      {/* QR for the registration link — for posters, slides and print. The
          image is generated server-side so the download is print-resolution
          rather than an upscaled screen canvas. */}
      <div className="ww-field-label" style={{marginBottom: 6, marginTop: 18}}>Registration QR</div>
      <div style={{display:'flex', gap:16, alignItems:'flex-start', flexWrap:'wrap'}}>
        {qrPreview ? <img
          src={qrPreview}
          alt="QR code for the registration link"
          width={132}
          height={132}
          style={{
            borderRadius:10, border:'1px solid var(--outline-variant)',
            background:'#fff', padding:6, flex:'none',
          }}
        /> : <span style={{width:132, height:132}}>QR preview unavailable</span>}
        <div style={{minWidth:200, flex:1}}>
          <p style={{margin:'0 0 10px', fontSize:12.5, color:'var(--text-muted)', lineHeight:1.5}}>
            Scanning this opens the registration page. Download it at print size
            for posters, or copy the link above for anything digital.
          </p>
          <div style={{display:'flex', gap:8, flexWrap:'wrap'}}>
            <button
              type="button"
              className="ww-btn ww-btn-ghost"
              onClick={() => downloadWebinarRegistrationQr(item.id, item.title)
                .catch(() => showToast('QR download failed.', 'error'))}
            >
              <Download size={14}/> Download PNG
            </button>
            <button
              type="button"
              className="ww-btn ww-btn-ghost"
              onClick={() => openWebinarRegistrationQr(item.id)
                .then((result) => { if (result?.error) showToast(result.error, 'error'); })}
            >
              Open full size
            </button>
          </div>
        </div>
      </div>

      </fieldset>
      {canEdit ? (
        <button className="ww-btn ww-btn-primary" onClick={save} disabled={saving || uploadingCover} style={{marginTop: '8px'}}>
          <Save size={14}/> {saving ? 'Saving…' : 'Save Changes'}
        </button>
      ) : (
        <p style={{marginTop: 10, fontSize: 12.5, color: 'var(--text-muted)'}}>
          You have read-only access to this portal. Ask a team lead or an admin to make changes.
        </p>
      )}
    </div>
  );
}

export default WebinarsWorkshops;
