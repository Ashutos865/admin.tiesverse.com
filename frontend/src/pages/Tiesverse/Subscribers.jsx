import { useCallback, useEffect, useState } from 'react';
import { Download, RefreshCw, Search, Users } from 'lucide-react';
import { getSubscribers } from '../../apiClient';

/**
 * The mailing list: every contact, however they arrived.
 *
 * There is one list, not two. Somebody who pressed Subscribe free, somebody
 * who registered for a webinar and somebody imported from a spreadsheet sit in
 * the same table, because they are the same kind of person to the mail that
 * goes out. "Came in through" says how each arrived, and a broadcast reaches
 * everyone here who can still be mailed.
 */
const card = { background: 'var(--surface-container-low)', border: '1px solid var(--outline-variant)', borderRadius: 12, padding: 18, marginBottom: 16 };
const input = { height: 36, padding: '0 10px', border: '1px solid var(--outline-variant)', borderRadius: 8, background: 'var(--surface)', color: 'var(--text-main)', font: 'inherit', fontSize: 13 };
const btn = { display: 'inline-flex', alignItems: 'center', gap: 6, height: 36, padding: '0 12px', border: '1px solid var(--outline-variant)', borderRadius: 8, background: 'var(--surface)', color: 'var(--text-main)', fontWeight: 700, fontSize: 12.5, cursor: 'pointer' };
const th = { textAlign: 'left', fontSize: 11, letterSpacing: '.06em', textTransform: 'uppercase', color: 'var(--text-muted)', padding: '10px 12px', borderBottom: '1px solid var(--outline-variant)' };
const td = { padding: '10px 12px', borderBottom: '1px solid var(--outline-variant)', fontSize: 13, verticalAlign: 'top' };

const when = (iso) => {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
};
const pill = (status) => ({
  display: 'inline-block', padding: '2px 9px', borderRadius: 20, fontSize: 11, fontWeight: 700,
  background: status === 'active' ? '#dcfce7' : '#fee2e2', color: status === 'active' ? '#166534' : '#991b1b',
});

export default function Subscribers() {
  const [rows, setRows] = useState([]);
  const [meta, setMeta] = useState({ total: 0, active: 0, opted_in: 0, count: 0, pages: 1 });
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('all');
  const [via, setVia] = useState('all');
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true); setError('');
    const res = await getSubscribers({
      q: query, page, per_page: 100,
      ...(status !== 'all' ? { status } : {}),
      ...(via !== 'all' ? { via } : {}),
    });
    if (res?.error) { setError(res.error); setRows([]); }
    else {
      setRows(res?.rows || []);
      setMeta({ total: res?.total || 0, active: res?.active || 0, opted_in: res?.opted_in || 0,
                count: res?.count || 0, pages: res?.pages || 1 });
    }
    setLoading(false);
  }, [query, page, status, via]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { const t = setTimeout(() => { setQuery(q.trim()); setPage(1); }, 250); return () => clearTimeout(t); }, [q]);
  useEffect(() => { setPage(1); }, [status, via]);

  const exportCsv = async () => {
    const res = await getSubscribers({
      q: query, all: 1,
      ...(status !== 'all' ? { status } : {}),
      ...(via !== 'all' ? { via } : {}),
    });
    const all = res?.rows || [];
    const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const csv = ['Name,Email,Status,Came in through,Asked for the newsletter,Joined,Last mailed,Source']
      .concat(all.map((r) => [r.name, r.email, r.status, r.via, r.opted_in ? 'yes' : 'no',
                              r.subscribed_at, r.last_mailed_at, r.source].map(esc).join(',')))
      .join('\n');
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const a = document.createElement('a'); a.href = url; a.download = `subscribers-${new Date().toISOString().slice(0, 10)}.csv`; a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div style={{ padding: 4 }}>
      <div style={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', marginBottom: 16 }}>
        <div>
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 800, color: 'var(--text-main)', display: 'flex', alignItems: 'center', gap: 8 }}><Users size={20} /> Subscribers</h1>
          <p style={{ margin: '6px 0 0', fontSize: 13, color: 'var(--text-muted)' }}>
            One list. Everybody here can be reached when you broadcast a post or report: people who pressed “Subscribe free”, webinar and Dialogue registrants, and imported contacts alike. This is the same master sheet the webinar tools use.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button style={btn} onClick={exportCsv} disabled={!meta.total}><Download size={14} /> Export CSV</button>
          <button style={btn} onClick={load} disabled={loading}><RefreshCw size={14} className={loading ? 'is-spinning' : ''} /> Refresh</button>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 12, marginBottom: 16 }}>
        {[['On the list', meta.total], ['Can be mailed', meta.active],
          ['Asked for the newsletter', meta.opted_in], ['Unsubscribed or bounced', meta.total - meta.active]].map(([l, v]) => (
          <div key={l} style={{ ...card, marginBottom: 0 }}>
            <div style={{ fontSize: 11.5, color: 'var(--text-muted)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.05em' }}>{l}</div>
            <div style={{ fontSize: 26, fontWeight: 800, color: 'var(--text-main)', marginTop: 4 }}>{v}</div>
          </div>
        ))}
      </div>

      <div style={card}>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 12 }}>
          <div style={{ position: 'relative', flex: '1 1 260px', maxWidth: 420 }}>
            <Search size={14} style={{ position: 'absolute', left: 10, top: 11, color: 'var(--text-muted)' }} />
            <input style={{ ...input, width: '100%', paddingLeft: 30 }} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or email" />
          </div>
          <select style={input} value={via} onChange={(e) => setVia(e.target.value)} aria-label="How they arrived">
            <option value="all">Everyone</option>
            <option value="newsletter">Subscribed on the website</option>
            <option value="webinar">Webinar registrants</option>
            <option value="iwt">IWT Dialogue</option>
          </select>
          <select style={input} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
            <option value="all">Any status</option>
            <option value="active">Can be mailed</option>
            <option value="unsubscribed">Unsubscribed</option>
            <option value="bounced">Bounced</option>
            <option value="junk">Junk</option>
          </select>
          <span style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>{loading ? 'Loading…' : `${meta.count} shown`}</span>
        </div>
        {error && <p style={{ color: '#b91c1c', fontSize: 13 }}>{error}</p>}
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead><tr><th style={th}>Name</th><th style={th}>Email</th><th style={th}>Came in through</th><th style={th}>Joined</th><th style={th}>Status</th><th style={th}>Last mailed</th></tr></thead>
            <tbody>
              {!loading && rows.length === 0 && (
                <tr><td style={td} colSpan={6}>
                  {meta.total ? 'Nobody matches that search.'
                              : 'The list is empty. It fills from the Subscribe free button and from event registrations.'}
                </td></tr>
              )}
              {rows.map((r) => (
                <tr key={r.email}>
                  <td style={{ ...td, fontWeight: 700, color: 'var(--text-main)' }}>{r.name || '—'}</td>
                  <td style={td}><a href={`mailto:${r.email}`} style={{ color: 'var(--text-main)' }}>{r.email}</a></td>
                  <td style={td}>
                    {r.via}
                    {r.opted_in && (
                      <span style={{ marginLeft: 6, fontSize: 10.5, fontWeight: 700, color: '#166534',
                                     background: '#dcfce7', padding: '2px 7px', borderRadius: 20 }}>
                        OPTED IN
                      </span>
                    )}
                  </td>
                  <td style={td}>{when(r.subscribed_at)}</td>
                  <td style={td}><span style={pill(r.status)} title={r.status_reason}>{r.status}</span></td>
                  <td style={td}>{when(r.last_mailed_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {meta.pages > 1 && (
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 12, fontSize: 12.5 }}>
            <button style={btn} disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</button>
            <span style={{ color: 'var(--text-muted)' }}>Page {page} of {meta.pages}</span>
            <button style={btn} disabled={page >= meta.pages} onClick={() => setPage((p) => p + 1)}>Next</button>
          </div>
        )}
      </div>
    </div>
  );
}
