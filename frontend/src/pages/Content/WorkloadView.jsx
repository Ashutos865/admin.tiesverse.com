import { useEffect, useMemo, useState } from 'react';
import {
  Loader2, PenLine, Pencil, Image as ImageIcon, Users, AlertTriangle,
  Search, X, ChevronRight, ExternalLink,
} from 'lucide-react';
import { getContentWorkload } from '../../apiClient';

const card = {
  border: '1px solid var(--outline-variant)', borderRadius: 12,
  background: 'var(--surface-container-lowest)',
};

/* One colour per track, used for bars, legend and the detail panel alike, so a
   colour always means the same job wherever it appears. */
const TRACKS = [
  { key: 'writing', label: 'Writing', colour: '#2f6fe4', Icon: PenLine },
  { key: 'editing', label: 'Editing', colour: '#7a4fd6', Icon: Pencil },
  { key: 'graphics', label: 'Graphics', colour: '#fe7a00', Icon: ImageIcon },
];
const TRACK = Object.fromEntries(TRACKS.map((t) => [t.key, t]));
const EMPTY_ROWS = [];

const RANGES = [
  ['all', 'All time'],
  ['year', 'This year'],
  ['90', '90 days'],
  ['30', '30 days'],
];

const initials = (name) => (name || '?')
  .split(/\s+/).filter(Boolean).slice(0, 2)
  .map((w) => w[0]).join('').toUpperCase();

const prettyDate = (iso) => {
  if (!iso) return null;
  const d = new Date(iso + 'T00:00:00');
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
};

/* A member's picture, or their initials when there is none. About a fifth of
   the team has no headshot, so the fallback is the normal case, not an edge. */
const Avatar = ({ name, url, size = 34 }) => (
  url ? (
    <img src={url} alt="" width={size} height={size} style={{
      width: size, height: size, borderRadius: '50%', objectFit: 'cover',
      flex: 'none', background: 'var(--surface-container-low)',
    }} />
  ) : (
    <span style={{
      width: size, height: size, borderRadius: '50%', flex: 'none',
      display: 'grid', placeItems: 'center',
      background: 'var(--surface-container-low)', color: 'var(--text-muted)',
      fontSize: size * 0.36, fontWeight: 800,
    }}>{initials(name)}</span>
  )
);

const Stat = ({ label, value, hint, tone }) => (
  <div style={{ ...card, padding: '14px 16px', minWidth: 0 }}>
    <div style={{
      fontSize: 10.5, fontWeight: 800, letterSpacing: '.1em',
      textTransform: 'uppercase', color: 'var(--text-muted)',
    }}>{label}</div>
    <div style={{
      fontSize: 26, fontWeight: 900, lineHeight: 1.15, marginTop: 3,
      color: tone || 'var(--text-main)',
    }}>{value}</div>
    {hint && <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 2 }}>{hint}</div>}
  </div>
);

/* The detail panel: what a person's number is actually made of. */
const PersonPanel = ({ person, onClose, onOpenItem }) => {
  useEffect(() => {
    const esc = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', esc);
    return () => window.removeEventListener('keydown', esc);
  }, [onClose]);

  if (!person) return null;

  return (
    <>
      <div onClick={onClose} style={{
        position: 'fixed', inset: 0, background: 'rgba(20,18,16,.4)', zIndex: 60,
      }} />
      <aside className="wl-panel" style={{
        position: 'fixed', top: 0, right: 0, bottom: 0, width: 'min(460px, 100%)',
        background: 'var(--surface-container-lowest)', zIndex: 61,
        borderLeft: '1px solid var(--outline-variant)',
        display: 'flex', flexDirection: 'column', boxShadow: '-18px 0 44px rgba(0,0,0,.18)',
      }}>
        <header style={{
          display: 'flex', alignItems: 'center', gap: 12, padding: '16px 18px',
          borderBottom: '1px solid var(--outline-variant)', flex: 'none',
        }}>
          <Avatar name={person.name} url={person.avatar} size={44} />
          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ fontSize: 15.5, fontWeight: 900, color: 'var(--text-main)' }}>
              {person.name}
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 1 }}>
              {[person.role, person.crew_id].filter(Boolean).join(' · ') || 'No department recorded'}
            </div>
          </div>
          <button onClick={onClose} aria-label="Close" style={{
            border: 'none', background: 'transparent', cursor: 'pointer',
            color: 'var(--text-muted)', padding: 4, display: 'inline-flex',
          }}><X size={18} /></button>
        </header>

        {/* their split */}
        <div style={{
          display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8,
          padding: '14px 18px', flex: 'none',
        }}>
          {TRACKS.map(({ key, label, colour }) => (
            <div key={key} style={{ ...card, padding: '9px 11px' }}>
              <div style={{
                fontSize: 9.5, fontWeight: 800, letterSpacing: '.1em',
                textTransform: 'uppercase', color: 'var(--text-muted)',
              }}>{label}</div>
              <div style={{ fontSize: 19, fontWeight: 900, color: colour, lineHeight: 1.2 }}>
                {person[key]}
              </div>
            </div>
          ))}
        </div>

        <div style={{
          padding: '0 18px 8px', fontSize: 11.5, color: 'var(--text-muted)', flex: 'none',
        }}>
          {person.total} {person.total === 1 ? 'assignment' : 'assignments'} across{' '}
          {person.items} {person.items === 1 ? 'piece' : 'pieces'}
        </div>

        {/* the pieces themselves */}
        <div style={{ overflowY: 'auto', padding: '0 18px 18px' }}>
          {(person.pieces || []).map((pc) => (
            <button
              key={pc.id}
              onClick={() => onOpenItem && onOpenItem(pc.id)}
              style={{
                ...card, width: '100%', textAlign: 'left', marginBottom: 8,
                padding: '11px 13px', cursor: onOpenItem ? 'pointer' : 'default',
                display: 'flex', alignItems: 'flex-start', gap: 10,
              }}
            >
              <span style={{ flex: 1, minWidth: 0 }}>
                <span style={{
                  display: 'block', fontSize: 13, fontWeight: 700,
                  color: 'var(--text-main)', lineHeight: 1.35,
                }}>{pc.title}</span>
                <span style={{
                  display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center', marginTop: 5,
                }}>
                  {pc.roles.map((r) => (
                    <span key={r} style={{
                      fontSize: 10, fontWeight: 800, letterSpacing: '.06em',
                      textTransform: 'uppercase', padding: '2px 7px', borderRadius: 20,
                      color: '#fff', background: TRACK[r]?.colour || 'var(--text-muted)',
                    }}>{TRACK[r]?.label || r}</span>
                  ))}
                  {pc.status && (
                    <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>{pc.status}</span>
                  )}
                  {prettyDate(pc.release_date) && (
                    <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                      · {prettyDate(pc.release_date)}
                    </span>
                  )}
                </span>
              </span>
              {onOpenItem && <ExternalLink size={13} style={{ color: 'var(--text-muted)', marginTop: 2 }} />}
            </button>
          ))}
          {(!person.pieces || person.pieces.length === 0) && (
            <div style={{ fontSize: 13, color: 'var(--text-muted)', padding: '10px 0' }}>
              No pieces in this period.
            </div>
          )}
        </div>
      </aside>
    </>
  );
};

const WorkloadView = ({ onOpenItem }) => {
  const [mode, setMode] = useState('total');
  const [range, setRange] = useState('all');
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [q, setQ] = useState('');
  const [openId, setOpenId] = useState(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    getContentWorkload(mode === 'current' ? 'current' : range)
      .then((res) => {
        if (cancelled) return;
        if (!res || res.error) setError(res?.error || 'Could not load the figures.');
        else setData(res);
      })
      .catch(() => { if (!cancelled) setError('Could not load the figures.'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [range, mode]);

  const allRows = data?.rows || EMPTY_ROWS;
  const totals = data?.totals || {};

  /* Search matches a name, a department or a piece title, so "instagram" or
     "graphics" finds people as readily as a name does. */
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    if (!needle) return allRows;
    return allRows.filter((r) =>
      (r.name || '').toLowerCase().includes(needle)
      || (r.role || '').toLowerCase().includes(needle)
      || (r.crew_id || '').toLowerCase().includes(needle)
      || (r.pieces || []).some((p) => (p.title || '').toLowerCase().includes(needle)));
  }, [allRows, q]);

  /* Bars scale against the busiest person in the FULL set, not the filtered
     one, so searching never silently rescales the comparison. */
  const busiest = useMemo(
    () => allRows.reduce((m, r) => Math.max(m, r.total), 0) || 1,
    [allRows],
  );

  const open = openId != null ? allRows.find((r) => r.id === openId) : null;

  if (loading && !data) {
    return (
      <div style={{ ...card, padding: 50, textAlign: 'center', color: 'var(--text-muted)' }}>
        <Loader2 size={22} className="nm-spin" /> Loading…
      </div>
    );
  }

  if (error) {
    return (
      <div style={{ ...card, padding: 30, textAlign: 'center', color: 'var(--error, #b4231d)' }}>
        {error}
      </div>
    );
  }

  return (
    <div style={{ display: 'grid', gap: 14 }}>
      {/* ── controls ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
        <div role="group" aria-label="Workload type" style={{
          display: 'flex', gap: 3, background: 'var(--surface-container-low)',
          padding: 3, borderRadius: 9,
        }}>
          {([['total', 'Total workload'], ['current', 'Current workload']]).map(([key, label]) => (
            <button key={key} type="button" aria-pressed={mode === key}
              onClick={() => { if (key !== mode) { setLoading(true); setData(null); setError(null); setOpenId(null); setMode(key); } }}
              style={{
                padding: '6px 11px', borderRadius: 7, border: 'none', cursor: 'pointer',
                fontSize: 12, fontWeight: 700,
                background: mode === key ? 'var(--surface-container-lowest)' : 'transparent',
                color: mode === key ? 'var(--text-main)' : 'var(--text-muted)',
                boxShadow: mode === key ? '0 1px 3px rgba(0,0,0,.1)' : 'none',
              }}>{label}</button>
          ))}
        </div>
        <div style={{ position: 'relative', flex: 1, minWidth: 190, maxWidth: 320 }}>
          <Search size={14} style={{
            position: 'absolute', left: 10, top: 10, color: 'var(--text-muted)',
          }} />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search a person, team or piece"
            style={{
              width: '100%', padding: '8px 28px 8px 30px', fontSize: 13,
              borderRadius: 9, border: '1px solid var(--outline-variant)',
              background: 'var(--surface-container-lowest)', color: 'var(--text-main)',
            }}
          />
          {q && (
            <button onClick={() => setQ('')} aria-label="Clear search" style={{
              position: 'absolute', right: 7, top: 7, border: 'none', background: 'transparent',
              cursor: 'pointer', color: 'var(--text-muted)', padding: 2, display: 'inline-flex',
            }}><X size={14} /></button>
          )}
        </div>

        {mode === 'total' && <div style={{
          display: 'flex', gap: 3, background: 'var(--surface-container-low)',
          padding: 3, borderRadius: 9, flexWrap: 'wrap',
        }}>
          {RANGES.map(([k, label]) => (
            <button key={k} onClick={() => { if (k !== range) { setLoading(true); setData(null); setError(null); setOpenId(null); setRange(k); } }} style={{
              padding: '6px 11px', borderRadius: 7, border: 'none', cursor: 'pointer',
              fontSize: 12, fontWeight: 700,
              background: range === k ? 'var(--surface-container-lowest)' : 'transparent',
              color: range === k ? 'var(--text-main)' : 'var(--text-muted)',
              boxShadow: range === k ? '0 1px 3px rgba(0,0,0,.1)' : 'none',
            }}>{label}</button>
          ))}
        </div>}

        <div style={{ flex: 1 }} />
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          {q ? `${rows.length} of ${allRows.length}` : mode === 'current' ? 'Started, unfinished assignments' : 'One unit per assignment'}
        </span>
      </div>

      {/* ── totals ── */}
      <div style={{
        display: 'grid', gap: 10,
        gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))',
      }}>
        <Stat label="People" value={totals.people ?? 0} hint="with at least one job" />
        <Stat label={mode === 'current' ? 'Current assignments' : 'Assignments'} value={totals.assignments ?? 0}
          hint={`across ${totals.items ?? 0} pieces`} />
        {TRACKS.map(({ key, label, colour }) => (
          <Stat key={key} label={label} value={totals[key] ?? 0} tone={colour} />
        ))}
      </div>

      {data?.unassigned > 0 && (
        <div style={{
          ...card, padding: '12px 15px', display: 'flex', alignItems: 'center', gap: 10,
          borderColor: 'rgba(180,35,29,.35)', background: 'rgba(180,35,29,.05)',
        }}>
          <AlertTriangle size={17} style={{ color: '#b4231d', flex: 'none' }} />
          <span style={{ fontSize: 13.5 }}>
            <b>{data.unassigned}</b> {data.unassigned === 1 ? 'piece has' : 'pieces have'} nobody
            assigned to any track.
          </span>
        </div>
      )}

      {/* ── legend ── */}
      <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'center' }}>
        {TRACKS.map(({ key, label, colour, Icon }) => (
          <span key={key} style={{
            display: 'inline-flex', alignItems: 'center', gap: 6,
            fontSize: 12, fontWeight: 700, color: 'var(--text-muted)',
          }}>
            <Icon size={13} style={{ color: colour }} />
            <span style={{
              width: 10, height: 10, borderRadius: 3, background: colour, display: 'inline-block',
            }} />
            {label}
          </span>
        ))}
      </div>

      {/* ── the people ── */}
      {rows.length === 0 ? (
        <div style={{ ...card, padding: 44, textAlign: 'center', color: 'var(--text-muted)' }}>
          <Users size={22} style={{ opacity: 0.6 }} />
          <div style={{ marginTop: 8, fontSize: 13.5 }}>
            {q ? `Nobody matches “${q}”.` : mode === 'current' ? 'No started, unfinished assignments.' : 'Nobody is assigned to anything in this period.'}
          </div>
        </div>
      ) : (
        <div style={{ ...card, overflow: 'hidden' }}>
          {rows.map((r, i) => (
            <button
              key={r.id}
              onClick={() => setOpenId(r.id)}
              style={{
                width: '100%', textAlign: 'left', border: 'none', cursor: 'pointer',
                background: 'transparent',
                display: 'grid',
                gridTemplateColumns: 'minmax(150px, 1.5fr) minmax(110px, 3fr) auto auto',
                gap: 12, alignItems: 'center', padding: '11px 14px',
                borderTop: i === 0 ? 'none' : '1px solid var(--outline-variant)',
              }}
            >
              <span style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
                <Avatar name={r.name} url={r.avatar} />
                <span style={{ minWidth: 0 }}>
                  <span style={{
                    display: 'block', fontSize: 13.5, fontWeight: 800, color: 'var(--text-main)',
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                  }} title={r.name}>{r.name}</span>
                  <span style={{
                    display: 'block', fontSize: 11.5, color: 'var(--text-muted)', marginTop: 1,
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                  }}>{r.role || `${r.items} ${r.items === 1 ? 'piece' : 'pieces'}`}</span>
                </span>
              </span>

              <span style={{ display: 'flex', height: 22, borderRadius: 6, overflow: 'hidden' }}>
                {TRACKS.map(({ key, colour, label }) => (
                  r[key] > 0 ? (
                    <span key={key} title={`${label}: ${r[key]}`} style={{
                      width: `${(r[key] / busiest) * 100}%`, background: colour,
                      display: 'grid', placeItems: 'center',
                      color: '#fff', fontSize: 11, fontWeight: 800,
                    }}>{r[key] >= 2 ? r[key] : ''}</span>
                  ) : null
                ))}
                <span style={{ flex: 1, background: 'var(--surface-container-low)' }} />
              </span>

              <span style={{
                fontSize: 16, fontWeight: 900, color: 'var(--text-main)',
                minWidth: 26, textAlign: 'right',
              }}>{r.total}</span>

              <ChevronRight size={15} style={{ color: 'var(--text-muted)' }} />
            </button>
          ))}
        </div>
      )}

      <PersonPanel person={open} onClose={() => setOpenId(null)} onOpenItem={onOpenItem} />
    </div>
  );
};

export default WorkloadView;
