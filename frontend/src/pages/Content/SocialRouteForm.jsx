import { useState } from 'react';
import { Save } from 'lucide-react';
import { localDateTime, localTimeZone, utcDateTime } from './socialDates';

export default function SocialRouteForm({ route, busy, publicAllowed, onSave }) {
  const [draft, setDraft] = useState({
    ...route, timing: Boolean(route.starts_at || route.ends_at || route.interval_minutes),
    starts_at: localDateTime(route.starts_at), ends_at: localDateTime(route.ends_at),
    gap: route.interval_minutes / 60, delay: '', delay_unit: 'days', reschedule_pending: false,
  });
  const update = (values) => setDraft((current) => ({ ...current, ...values }));
  const submit = (event) => {
    event.preventDefault();
    const delayMinutes = Number(draft.delay) * ({ minutes: 1, hours: 60, days: 1440 }[draft.delay_unit]);
    const startsAt = draft.delay !== '' ? new Date(Date.now() + delayMinutes * 60000).toISOString() : utcDateTime(draft.starts_at);
    onSave(route.id, {
      starts_at: draft.timing ? startsAt : null, ends_at: draft.timing ? utcDateTime(draft.ends_at) : null,
      interval_minutes: draft.timing ? Math.round(Number(draft.gap) * 60) : 0,
      rewrite_metadata: draft.rewrite_metadata, editorial_context: draft.editorial_context,
      auto_approve: draft.auto_approve, rights_confirmed: draft.rights_confirmed,
      keep_original_audio: draft.keep_original_audio, youtube_privacy: draft.youtube_privacy,
      made_for_kids: draft.made_for_kids, post_first_comment: draft.post_first_comment,
      reschedule_pending: draft.reschedule_pending,
    });
  };
  return <form className="social-route-editor" onSubmit={submit}>
    <div className="social-settings-grid">
      <label>Approval<select value={draft.auto_approve ? 'auto' : 'review'} onChange={(event) => update({ auto_approve: event.target.value === 'auto' })}>
        <option value="review">Review each post</option><option value="auto">Automatic</option>
      </select></label>
      <label>YouTube visibility<select value={draft.youtube_privacy} onChange={(event) => update({ youtube_privacy: event.target.value })}>
        <option value="private">Private</option><option value="unlisted">Unlisted</option><option value="public" disabled={!publicAllowed}>Public</option>
      </select></label>
    </div>
    <label className="social-check"><input type="checkbox" checked={draft.rewrite_metadata} onChange={(event) => update({ rewrite_metadata: event.target.checked })} />AI metadata</label>
    <label className="social-field">Niche and voice<textarea rows={3} maxLength={2000} value={draft.editorial_context} onChange={(event) => update({ editorial_context: event.target.value })} /></label>
    <label className="social-check"><input type="checkbox" checked={draft.rights_confirmed} onChange={(event) => update({ rights_confirmed: event.target.checked })} />I confirm media, publishing, and any retained audio rights for this route</label>
    <label className="social-check"><input type="checkbox" checked={draft.keep_original_audio} onChange={(event) => update({ keep_original_audio: event.target.checked })} />Keep original audio</label>
    <label className="social-check"><input type="checkbox" checked={draft.made_for_kids} onChange={(event) => update({ made_for_kids: event.target.checked })} />Made for kids</label>
    <label className="social-check"><input type="checkbox" checked={draft.post_first_comment} disabled={!route.comment_access} onChange={(event) => update({ post_first_comment: event.target.checked })} />Post generated first comment</label>
    <label className="social-check"><input type="checkbox" checked={draft.timing} onChange={(event) => update({ timing: event.target.checked })} />Custom timing</label>
    {draft.timing && <>
      <div className="social-settings-grid">
        <label>Start at, {localTimeZone}<input type="datetime-local" value={draft.starts_at} disabled={draft.delay !== ''} onChange={(event) => update({ starts_at: event.target.value })} /></label>
        <label>Or start after<input type="number" min="0" max="365" step="0.1" value={draft.delay} onChange={(event) => update({ delay: event.target.value })} /></label>
        <label>Delay unit<select value={draft.delay_unit} onChange={(event) => update({ delay_unit: event.target.value })}><option value="minutes">Minutes</option><option value="hours">Hours</option><option value="days">Days</option></select></label>
        <label>Upload gap, hours<input type="number" min="0" max="8760" step="0.25" required value={draft.gap} onChange={(event) => update({ gap: event.target.value })} /></label>
        <label>End at, optional<input type="datetime-local" value={draft.ends_at} onChange={(event) => update({ ends_at: event.target.value })} /></label>
      </div>
    </>}
    <label className="social-check"><input type="checkbox" checked={draft.reschedule_pending} onChange={(event) => update({ reschedule_pending: event.target.checked })} />Recalculate times for queued posts</label>
    <div className="social-actions"><button type="submit" className="social-button primary" disabled={busy}><Save size={16} />Save route</button></div>
  </form>;
}
