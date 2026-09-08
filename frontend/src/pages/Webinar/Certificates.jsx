import { useCallback, useEffect, useMemo, useState } from 'react';
import { Award, Download, ExternalLink, Mail, RefreshCw, Search, UserCheck, Users } from 'lucide-react';
import { getWebinarCertificates } from '../../apiClient';
import './Certificates.css';

/* The certificate warehouse: every webinar certificate ever issued, per
   webinar — who got the mail, their name, their number — and a search by
   name / email / number that says how many certificates a person holds.
   Nothing new is stored: it reads certificate_records, the registration rows
   and the mail log the sends already write. */

const fmt = (iso, withTime = true) => {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat('en-IN', {
    day: '2-digit', month: 'short', year: 'numeric',
    ...(withTime ? { hour: '2-digit', minute: '2-digit' } : {}),
  }).format(d);
};

const DELIVERY = {
  delivered: ['Delivered', 'ok'], sent: ['Sent', 'ok'], bounced: ['Bounced', 'bad'],
  complained: ['Complained', 'bad'], failed: ['Failed', 'bad'], stubbed: ['Stubbed', 'warn'],
  recorded: ['Number only', 'warn'],
};

export default function Certificates() {
  const [data, setData] = useState({ events: [], certificates: [], people: [], total: 0, summary: {} });
  const [eventKey, setEventKey] = useState('');
  const [query, setQuery] = useState('');
  const [typed, setTyped] = useState('');
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);
  // What the shown data was fetched for; "loading" is simply "not yet this".
  const [loaded, setLoaded] = useState(null);
  const want = `${eventKey}|${query}|${tick}`;
  const loading = loaded !== want;
  const load = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    let alive = true;
    getWebinarCertificates({ event_key: eventKey, q: query }).then((res) => {
      if (!alive) return;
      if (res?.error) setError(res.error);
      else { setError(''); setData({ events: [], certificates: [], people: [], total: 0, summary: {}, ...res }); }
      setLoaded(want);
    });
    return () => { alive = false; };
  }, [eventKey, query, want]);

  // Typing searches after a short pause — the list is small, the pause is
  // for the network, not the browser.
  useEffect(() => {
    const t = setTimeout(() => setQuery(typed.trim()), 350);
    return () => clearTimeout(t);
  }, [typed]);

  const events = useMemo(() => data.events.filter((e) => e.issued || e.registered), [data.events]);
  const selected = events.find((e) => e.key === eventKey) || null;
  const certs = data.certificates;

  const exportCsv = () => {
    const esc = (v) => '"' + String(v ?? '').replace(/"/g, '""') + '"';
    const lines = [['name', 'email', 'webinar', 'certificate_id', 'issued_on', 'mails', 'last_sent', 'delivery', 'attended', 'verify_url'].join(',')];
    certs.forEach((c) => lines.push([c.name, c.email, c.event_title, c.certificate_id, c.issued_on, c.mails, c.last_sent,
      c.delivery, c.attended == null ? '' : (c.attended ? 'yes' : 'no'), c.verify_url].map(esc).join(',')));
    const blob = new Blob([lines.join('\n')], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `certificates-${(selected?.key || 'all').slice(0, 40)}.csv`;
    a.click();
  };

  return (
    <div className="cw">
      <header className="cw-head">
        <div>
          <h1><Award size={22} /> Certificate warehouse</h1>
          <p>Every webinar certificate issued, with its number, who it went to and whether the mail landed. Search a name or email to see how many certificates one person holds.</p>
        </div>
        <div className="cw-head-actions">
          <button type="button" className="cw-btn" onClick={load} disabled={loading}><RefreshCw size={14} /> Refresh</button>
          <button type="button" className="cw-btn" onClick={exportCsv} disabled={!certs.length}><Download size={14} /> CSV</button>
        </div>
      </header>

      <div className="cw-stats">
        <div><strong>{data.summary.issued ?? 0}</strong><span>certificates issued</span></div>
        <div><strong>{data.summary.mailed ?? 0}</strong><span>delivered by mail</span></div>
        <div><strong>{data.summary.events_with_certificates ?? 0}</strong><span>webinars with certificates</span></div>
      </div>

      <div className="cw-events">
        <button type="button" className={`cw-event ${!eventKey ? 'is-on' : ''}`} onClick={() => setEventKey('')}>
          <strong>All webinars</strong>
          <span>{data.summary.issued ?? 0} certificates</span>
        </button>
        {events.map((e) => (
          <button type="button" key={e.key} className={`cw-event ${eventKey === e.key ? 'is-on' : ''}`} onClick={() => setEventKey(e.key)} title={e.title}>
            {e.cover_url ? <img src={e.cover_url} alt="" loading="lazy" /> : <span className="cw-event-noimg"><Award size={18} /></span>}
            <strong>{e.title}</strong>
            <span>{e.date || e.kind}</span>
            <em>
              <Users size={12} /> {e.registered} · <UserCheck size={12} /> {e.attended} · <Award size={12} /> {e.issued} · <Mail size={12} /> {e.mailed}
            </em>
          </button>
        ))}
      </div>

      <div className="cw-search">
        <Search size={16} />
        <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Search by name, email or certificate number — across every webinar" />
        {typed && <button type="button" onClick={() => setTyped('')}>Clear</button>}
      </div>

      {error && <p className="cw-error">{error}</p>}

      {query && data.people.length > 0 && (
        <div className="cw-people">
          {data.people.map((p) => (
            <div className="cw-person" key={p.email || p.name}>
              <strong>{p.name || '—'}</strong>
              <span>{p.email}</span>
              <b>{p.count} certificate{p.count === 1 ? '' : 's'}</b>
              <small>{p.events.join(' · ')}</small>
            </div>
          ))}
        </div>
      )}

      <div className="cw-table-wrap">
        {loading ? (
          <p className="cw-empty">Loading…</p>
        ) : certs.length === 0 ? (
          <p className="cw-empty">
            {query ? `Nothing matches “${query}”.` : selected ? `No certificates issued for “${selected.title}” yet. Send them from the Emails tab of the webinar with “Attach a certificate PDF” on.` : 'No webinar certificates on record yet.'}
          </p>
        ) : (
          <table className="cw-table">
            <thead>
              <tr>
                <th>Recipient</th>
                {!selected && <th>Webinar</th>}
                <th>Certificate number</th>
                <th>Issued</th>
                <th>Mail</th>
                {selected && <th>Attended</th>}
                <th />
              </tr>
            </thead>
            <tbody>
              {certs.map((c) => {
                const [label, tone] = DELIVERY[c.delivery] || [c.delivery || '—', ''];
                return (
                  <tr key={c.certificate_id}>
                    <td><strong>{c.name || '—'}</strong><br /><span className="cw-soft">{c.email}</span>{c.organization ? <><br /><span className="cw-soft">{c.organization}{c.role ? ` · ${c.role}` : ''}</span></> : null}</td>
                    {!selected && <td className="cw-event-cell">{c.event_title}{c.event_date ? <><br /><span className="cw-soft">{c.event_date}</span></> : null}</td>}
                    <td className="cw-mono">{c.certificate_id}</td>
                    <td>{fmt(c.issued_on)}</td>
                    <td>
                      <span className={`cw-pill ${tone}`}>{label}</span>
                      {c.mails > 0 && <><br /><span className="cw-soft">{c.mails}× · last {fmt(c.last_sent)}</span></>}
                    </td>
                    {selected && <td>{c.attended == null ? <span className="cw-soft">not registered</span> : c.attended ? <span className="cw-pill ok">Yes</span> : <span className="cw-pill warn">No</span>}</td>}
                    <td><a href={c.verify_url} target="_blank" rel="noreferrer" className="cw-link" title="Open on tiesverse.com/verify"><ExternalLink size={14} /></a></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        {!loading && data.total > certs.length && <p className="cw-empty">Showing {certs.length} of {data.total} — narrow it down with a webinar or a search.</p>}
      </div>
    </div>
  );
}
