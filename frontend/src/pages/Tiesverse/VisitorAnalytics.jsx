import { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, CalendarDays, RefreshCw, Users, RotateCcw } from 'lucide-react';
import { Link } from 'react-router-dom';
import { API_URL, getApiToken } from '../../apiClient';
import './VisitorAnalytics.css';

const number = new Intl.NumberFormat('en-IN');
const pageSize = 25;
const actions = [
  ['page_view', 'Page views'],
  ['event_view', 'Event views'],
  ['registration_start', 'Registration starts'],
  ['checkout_start', 'Checkout starts'],
  ['checkout_failure', 'Checkout failures'],
  ['registration_complete', 'Registrations completed'],
  ['payment_complete', 'Payments completed'],
];
const filters = [
  ['all', 'All activity'],
  ['pages', 'Pages & events'],
  ['webinars', 'Webinars'],
  ['workshops', 'Workshops'],
];

function formatDay(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '')) return value || '—';
  const day = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(day.getTime()) ? value : day.toLocaleDateString('en-IN', {
    day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
  });
}

function category(path) {
  if (/^\/webinars(?:\/|$)/.test(path || '')) return 'webinars';
  if (/^\/workshops(?:\/|$)/.test(path || '')) return 'workshops';
  return 'pages';
}

function dailyCounts(summary) {
  const start = new Date(`${summary.from}T00:00:00Z`);
  const end = new Date(`${summary.through}T00:00:00Z`);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime()) || end < start) return [];
  const counts = new Map();
  (summary.daily || []).forEach((row) => counts.set(row.day, row.page_views || 0));
  const days = [];
  for (let date = start.getTime(); date <= end.getTime() && days.length < 366; date += 86400000) {
    const day = new Date(date).toISOString().slice(0, 10);
    days.push({ day, events: counts.get(day) || 0 });
  }
  return days;
}

function Metric({ icon: Icon, label, value, note }) {
  return (
    <article className="va-metric">
      <div className="va-metric-top"><span className="va-metric-icon"><Icon size={21} strokeWidth={1.9} /></span><span>{note}</span></div>
      <p>{label}</p><strong>{number.format(value)}</strong>
    </article>
  );
}

export default function VisitorAnalytics() {
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [updated, setUpdated] = useState(null);
  const [filter, setFilter] = useState('all');
  const [page, setPage] = useState(1);

  const load = useCallback(async (signal) => {
    setLoading(true);
    setError('');
    try {
      const response = await fetch(`${API_URL}/api/visitor-analytics/summary/`, {
        headers: { Authorization: `Bearer ${getApiToken()}` }, signal,
      });
      if (!response.ok) {
        if (response.status === 401) throw new Error('Your session has expired. Please sign in again.');
        if (response.status === 403) throw new Error('Visitor analytics is available to superusers only.');
        throw new Error('Visitor analytics could not be loaded. Please try again.');
      }
      const data = await response.json();
      if (!data || !Array.isArray(data.breakdown) || !data.funnel || !data.from || !data.through) {
        throw new Error('The analytics response was incomplete. Please try again.');
      }
      if (signal?.aborted) return;
      setSummary(data);
      setUpdated(new Date());
    } catch (loadError) {
      if (loadError.name !== 'AbortError') setError(loadError.message || 'Visitor analytics could not be loaded.');
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    Promise.resolve().then(() => {
      if (!controller.signal.aborted) load(controller.signal);
    });
    return () => controller.abort();
  }, [load]);

  const days = useMemo(() => summary ? dailyCounts(summary) : [], [summary]);
  const maxDay = Math.max(1, ...days.map((day) => day.events));
  const rows = useMemo(() => summary ? [...summary.breakdown]
    .filter((row) => filter === 'all' || category(row.path) === filter)
    .sort((a, b) => b.day.localeCompare(a.day) || b.events - a.events || a.path.localeCompare(b.path)) : [], [summary, filter]);
  const pageCount = Math.max(1, Math.ceil(rows.length / pageSize));
  const shownRows = rows.slice((page - 1) * pageSize, page * pageSize);
  const maxAction = Math.max(1, ...actions.map(([key]) => summary?.funnel[key] || 0));

  return (
    <main className="va-page">
      <header className="va-heading">
        <div><span className="va-eyebrow">Tiesverse overview</span><h1>Visitor analytics</h1>
          <p>Consented visits across public pages, webinars and workshops.</p></div>
        <button type="button" className="va-refresh" onClick={() => load()} disabled={loading}>
          <RefreshCw size={17} className={loading ? 'va-spin' : ''} /> {loading ? 'Loading…' : 'Refresh stats'}
        </button>
      </header>

      {error && <div className="va-alert" role="alert">{error}</div>}
      {loading && !summary && <div className="va-state" role="status">Loading visitor analytics…</div>}
      {!loading && !summary && !error && <div className="va-state">No analytics data is available.</div>}

      {summary && <>
        <div className="va-span"><CalendarDays size={16} /><span>{formatDay(summary.from)} – {formatDay(summary.through)}</span>
          <span className="va-span-note">Report date span · UTC</span>
          {updated && <span className="va-updated">Updated {updated.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>}
        </div>
        {summary.total_events === 0 ? <div className="va-state">No visitor activity was recorded in this date span.</div> : <>
          <section className="va-metrics" aria-label="Visitor statistics">
            <Metric icon={Activity} label="Page views" value={summary.page_views || 0} note="Consented visits" />
            <Metric icon={CalendarDays} label="Sessions" value={summary.sessions || 0} note="Browser visits" />
            <Metric icon={Users} label="Unique browsers" value={summary.unique_visitors} note="Distinct visitor IDs" />
            <Metric icon={RotateCcw} label="Returning browsers" value={summary.returning_visitors} note="Seen on another day" />
          </section>

          <div className="va-insights">
            <section className="va-panel" aria-labelledby="va-activity-title">
              <div className="va-panel-heading"><h2 id="va-activity-title">Daily page views</h2><p>Recorded page views by day</p></div>
              <div className="va-chart" role="img" aria-label={`Daily page views from ${formatDay(summary.from)} to ${formatDay(summary.through)}`}>
                {days.map(({ day, events }) => <div className="va-chart-column" key={day} title={`${formatDay(day)}: ${number.format(events)} page views`}>
                  <div className="va-chart-track"><span style={{ height: `${events ? Math.max(3, events / maxDay * 100) : 0}%` }} /></div>
                  <small>{formatDay(day).replace(/ \d{4}$/, '')}</small>
                </div>)}
              </div>
              <p className="va-chart-caption">Each bar is one calendar day. The table below gives exact counts by day, page and action.</p>
            </section>
            <section className="va-panel" aria-labelledby="va-actions-title">
              <div className="va-panel-heading"><h2 id="va-actions-title">Actions</h2><p>Distinct browsers per action. The current website release records page and event views; registration and checkout steps are not yet instrumented.</p></div>
              <div className="va-actions">
                {actions.map(([key, label]) => <div className="va-action" key={key}>
                  <div><span>{label}</span><strong>{['page_view', 'event_view'].includes(key) ? number.format(summary.funnel[key] || 0) : '—'}</strong></div>
                  <div className="va-action-track"><span style={{ width: `${(summary.funnel[key] || 0) / maxAction * 100}%` }} /></div>
                </div>)}
              </div>
            </section>
          </div>

          <section className="va-panel va-breakdown" aria-labelledby="va-breakdown-title">
            <div className="va-panel-heading"><h2 id="va-breakdown-title">Activity breakdown</h2><p>Daily counts by page and action</p></div>
            <div className="va-filters" aria-label="Filter activity">
              {filters.map(([key, label]) => <button type="button" key={key} className={filter === key ? 'is-active' : ''}
                aria-pressed={filter === key} onClick={() => { setFilter(key); setPage(1); }}>{label}</button>)}
            </div>
            {rows.length ? <>
              <div className="va-table-scroll"><table>
                <thead><tr><th scope="col">Day</th><th scope="col">Page</th><th scope="col">Action</th><th scope="col">Events</th><th scope="col">Unique browsers</th><th scope="col">Returning</th></tr></thead>
                <tbody>{shownRows.map((row) => <tr key={`${row.day}:${row.path}:${row.event}`}>
                  <td>{formatDay(row.day)}</td><td className="va-path">{row.path}</td><td>{actions.find(([key]) => key === row.event)?.[1] || row.event.replaceAll('_', ' ')}</td>
                  <td>{number.format(row.events)}</td><td>{number.format(row.unique_visitors)}</td><td>{number.format(row.returning_visitors)}</td>
                </tr>)}</tbody>
              </table></div>
              <div className="va-pagination"><span>Showing {(page - 1) * pageSize + 1}–{Math.min(page * pageSize, rows.length)} of {number.format(rows.length)} rows</span>
                <div><button type="button" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button><span>Page {page} of {pageCount}</span><button type="button" disabled={page === pageCount} onClick={() => setPage(page + 1)}>Next</button></div>
              </div>
            </> : <p className="va-filter-empty">No activity in this category for the selected date span.</p>}
            <p className="va-table-note">These counts include only visitors who accepted analytics. Visitor counts are distinct within each row; adding rows can count the same browser more than once. The browser ID does not identify a person. See <Link to="/webinar/registrations">event registrations</Link> for details people submitted.</p>
          </section>
        </>}
      </>}
    </main>
  );
}
