import { useCallback, useEffect, useState } from 'react';
import { Check, ExternalLink, ImagePlus, Loader2, Monitor, RefreshCw, Save, Smartphone } from 'lucide-react';
import { usePermissions } from '../../context/PermissionContext';
import { wpAdsGet, wpAdsSave, wpUploadMedia } from './wpApi';
import './Ads.css';

const PLACEMENTS = ['home_after_highlights', 'article_before', 'post_inside', 'article_after', 'post_after', 'archive_inside', 'archive_after', 'sidebar_after_instagram'];

function imageSize(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => { resolve([image.naturalWidth, image.naturalHeight]); URL.revokeObjectURL(url); };
    image.onerror = () => { reject(new Error('This image could not be opened.')); URL.revokeObjectURL(url); };
    image.src = url;
  });
}

function validDimensions(actual, required) {
  const ratio = required[0] / required[1];
  return actual[0] >= required[0] && actual[1] >= required[1]
    && Math.abs(actual[0] / actual[1] - ratio) / ratio <= 0.02;
}

function PlacementPreview({ placement, ad, device, spec, fallback }) {
  const campaignActive = Boolean(ad?.enabled && ad?.desktop_url && ad?.mobile_url);
  const image = campaignActive ? (device === 'desktop' ? ad.desktop_url : ad.mobile_url) : null;
  const sidebar = placement === 'sidebar_after_instagram';
  const archive = placement.startsWith('archive_');
  const article = placement !== 'home_after_highlights' && !archive && !sidebar;
  const narrow = ['article_before', 'post_inside', 'article_after'].includes(placement);
  const banner = <div className={`wp-ads__mock-ad ${narrow ? 'is-article' : ''} ${sidebar ? 'is-sidebar' : ''} ${campaignActive ? '' : 'is-house'}`} style={{ aspectRatio: `${spec[device][0]} / ${spec[device][1]}` }}>
    {image ? <img src={image} alt={ad.alt || ''} /> : device === 'desktop' && fallback?.image_url && !sidebar
      ? <img src={fallback.image_url} alt="TIES promotion" />
      : <span className="wp-ads__mock-house"><strong>.ties</strong><span>Research, media and tech.</span><span>Explore TIES</span></span>}
  </div>;
  return <div className={`wp-ads__preview is-${device}`}>
    <div className="wp-ads__mock-top">.ties <span>Home&nbsp;&nbsp; Perspectives&nbsp;&nbsp; Publications</span></div>
    <div className="wp-ads__mock-body">
      {sidebar ? <div className="wp-ads__mock-sidebar-layout">
        <div className="wp-ads__mock-story"><div className="wp-ads__mock-kicker">LATEST POSTS</div><h3>Reporting and analysis</h3>
          <p className="wp-ads__mock-lines" /><p className="wp-ads__mock-lines short" /><p className="wp-ads__mock-lines" /></div>
        <aside className="wp-ads__mock-sidebar"><div className="wp-ads__mock-instagram"><strong>@TIES.IN</strong><span>Follow on Instagram</span></div>
          <div className="wp-ads__mock-placement">{campaignActive && <small>ADVERTISEMENT</small>}{banner}</div></aside>
      </div> : archive ? <>
        <div className="wp-ads__mock-kicker">SCIENCE &amp; TECH</div>
        <h3>Latest reporting</h3>
        <div className="wp-ads__mock-stories"><span /><span /><span /></div>
        {placement === 'archive_inside' && <div className="wp-ads__mock-placement">{campaignActive && <small>ADVERTISEMENT</small>}{banner}</div>}
        <div className="wp-ads__mock-stories"><span /><span /><span /></div>
        {placement === 'archive_after' && <div className="wp-ads__mock-placement">{campaignActive && <small>ADVERTISEMENT</small>}{banner}</div>}
      </> : article ? <>
        <div className="wp-ads__mock-kicker">PERSPECTIVES</div>
        <h3>Reporting and analysis</h3>
        {placement === 'article_before' && <div className="wp-ads__mock-placement">{campaignActive && <small>ADVERTISEMENT</small>}{banner}</div>}
        <p className="wp-ads__mock-lines" /><p className="wp-ads__mock-lines short" /><p className="wp-ads__mock-lines" />
        {placement === 'post_inside' && <div className="wp-ads__mock-placement">{campaignActive && <small>ADVERTISEMENT</small>}{banner}</div>}
        <p className="wp-ads__mock-lines short" /><p className="wp-ads__mock-lines" />
        {placement === 'article_after' && <div className="wp-ads__mock-placement">{campaignActive && <small>ADVERTISEMENT</small>}{banner}</div>}
        {placement === 'post_after' && <div className="wp-ads__mock-placement is-after-story">{campaignActive && <small>ADVERTISEMENT</small>}{banner}</div>}
      </> : <>
        <div className="wp-ads__mock-lead">Top of the Week</div>
        <div className="wp-ads__mock-stories"><span /><span /><span /></div>
        <h3>Highlights</h3>
        <div className="wp-ads__mock-stories"><span /><span /><span /></div>
        <div className="wp-ads__mock-placement">{campaignActive && <small>ADVERTISEMENT</small>}{banner}</div>
        <h3>Topic of the Week</h3>
      </>}
    </div>
  </div>;
}

export default function Ads() {
  const { isSuperuser } = usePermissions();
  const [inventory, setInventory] = useState(null);
  const [placement, setPlacement] = useState(PLACEMENTS[0]);
  const [device, setDevice] = useState('desktop');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [dirty, setDirty] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const { data } = await wpAdsGet();
      setInventory(data);
      setDirty(false);
    } catch (e) { setError(e.message); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => {
    if (!isSuperuser) return undefined;
    const timer = window.setTimeout(() => { void load(); }, 0);
    return () => window.clearTimeout(timer);
  }, [isSuperuser, load]);

  const update = (change, key = placement) => {
    setInventory((current) => ({ ...current, placements: { ...current.placements,
      [key]: { ...current.placements[key], ...change } } }));
    setDirty(true);
    setNotice('');
  };

  const upload = async (file, target) => {
    if (!file) return;
    setError('');
    setNotice('');
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 5 * 1024 * 1024) {
      setError('Choose a JPG, PNG or WebP image under 5 MB.');
      return;
    }
    const selectedPlacement = placement;
    const spec = inventory.specs[selectedPlacement][target];
    try {
      const dimensions = await imageSize(file);
      if (!validDimensions(dimensions, spec)) {
        setError(`${target === 'desktop' ? 'Desktop' : 'Phone'} image must be at least ${spec[0]} x ${spec[1]} px and match that ratio (within 2%).`);
        return;
      }
      setUploading(target);
      const { data } = await wpUploadMedia(file);
      if (!data?.id || !data?.source_url) throw new Error('Upload did not return an image.');
      update({ [`${target}_id`]: data.id, [`${target}_url`]: data.source_url }, selectedPlacement);
    } catch (e) { setError(e.message); }
    finally { setUploading(''); }
  };

  const save = async () => {
    setError('');
    setNotice('');
    setSaving(true);
    try {
      const placements = Object.fromEntries(PLACEMENTS.map((key) => {
        const ad = inventory.placements[key];
        return [key, { enabled: ad.enabled, name: ad.name, destination: ad.destination,
          alt: ad.alt, desktop_id: ad.desktop_id, mobile_id: ad.mobile_id }];
      }));
      const { data } = await wpAdsSave({ version: inventory.version, placements });
      setInventory(data);
      setDirty(false);
      setNotice('Ad placements saved. The newsroom cache is refreshing.');
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  };

  if (!isSuperuser) return <main className="wp-ads"><p>Only a portal superadmin can manage ads.</p></main>;
  const ad = inventory?.placements?.[placement];
  const spec = inventory?.specs?.[placement];
  return <main className="wp-ads">
    <header className="wp-ads__header"><div><h1>Ad Placements</h1><p>Newsroom display inventory</p></div>
      <a href="https://ties.tiesverse.com/" target="_blank" rel="noreferrer"><ExternalLink size={16} /> View site</a>
    </header>
    {error && <p className="wp-ads__alert is-error" role="alert">{error}</p>}
    {notice && <p className="wp-ads__alert is-success" role="status"><Check size={16} /> {notice}</p>}
    {loading ? <p className="wp-ads__loading"><Loader2 size={18} className="ma-spin" /> Loading ads...</p> : inventory && <>
      <div className="wp-ads__workspace">
        <nav className="wp-ads__slots" aria-label="Ad placements">
          {PLACEMENTS.map((key) => <button key={key} type="button" className={placement === key ? 'is-selected' : ''}
            onClick={() => setPlacement(key)} aria-current={placement === key ? 'page' : undefined}>
            <span>{inventory.specs[key].label}</span><small>{inventory.placements[key].enabled && inventory.placements[key].desktop_url && inventory.placements[key].mobile_url ? 'Active' : 'TIES fallback'}</small>
          </button>)}
        </nav>
        <div className="wp-ads__editor">
          <div className="wp-ads__section-heading"><h2>{spec.label}</h2><label className="wp-ads__switch"><input type="checkbox" checked={Boolean(ad.enabled)} onChange={(e) => update({ enabled: e.target.checked })} /><span>Active</span></label></div>
          <div className="wp-ads__fields">
            <label>Campaign name<input value={ad.name} maxLength={100} onChange={(e) => update({ name: e.target.value })} placeholder="Campaign name" /></label>
            <label>Destination URL<input type="url" value={ad.destination} onChange={(e) => update({ destination: e.target.value })} placeholder="https://example.com/" /></label>
            <label>Image description<input value={ad.alt} maxLength={160} onChange={(e) => update({ alt: e.target.value })} placeholder="Describe the banner" /></label>
          </div>
          <div className="wp-ads__assets">{['desktop', 'mobile'].map((target) => <div className="wp-ads__asset" key={target}>
            <div><strong>{target === 'desktop' ? 'Desktop' : 'Phone'}</strong><small>{spec[target].join(' x ')} px minimum, {spec[target][0] / spec[target][1]}:1 ratio</small></div>
            <div className="wp-ads__asset-preview" style={{ aspectRatio: `${spec[target][0]} / ${spec[target][1]}` }}>
              {ad[`${target}_url`] ? <img src={ad[`${target}_url`]} alt="" /> : <ImagePlus size={25} aria-hidden="true" />}
            </div>
            <label className="wp-ads__upload">{uploading === target ? <Loader2 size={15} className="ma-spin" /> : <ImagePlus size={15} />}{ad[`${target}_id`] ? 'Replace image' : 'Upload image'}
              <input type="file" accept="image/jpeg,image/png,image/webp" disabled={Boolean(uploading)} onChange={(e) => { void upload(e.target.files?.[0], target); e.target.value = ''; }} />
            </label>
          </div>)}</div>
        </div>
        <section className="wp-ads__preview-pane" aria-label="Placement preview">
          <div className="wp-ads__section-heading"><h2>Page preview</h2><div className="wp-ads__segments" role="group" aria-label="Preview screen size">
            <button type="button" className={device === 'desktop' ? 'is-selected' : ''} onClick={() => setDevice('desktop')} title="Desktop preview" aria-label="Desktop preview"><Monitor size={17} /></button>
            <button type="button" className={device === 'mobile' ? 'is-selected' : ''} onClick={() => setDevice('mobile')} title="Phone preview" aria-label="Phone preview"><Smartphone size={17} /></button>
          </div></div>
          <PlacementPreview placement={placement} ad={ad} device={device} spec={spec} fallback={inventory.fallback} />
        </section>
      </div>
      <footer className="wp-ads__actions"><button type="button" className="wp-ads__refresh" onClick={() => { if (!dirty || window.confirm('Discard unsaved ad changes?')) void load(); }} disabled={saving || Boolean(uploading)} title="Reload ads"><RefreshCw size={16} /> Refresh</button>
        <button type="button" className="wp-ads__save" onClick={save} disabled={!dirty || saving || Boolean(uploading)}>{saving ? <Loader2 size={16} className="ma-spin" /> : <Save size={16} />} Save placements</button>
      </footer>
    </>}
  </main>;
}
