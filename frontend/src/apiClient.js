export const API_URL = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

// In-memory token store — set by AuthContext on login/logout.
// The access token is restored from this tab's sessionStorage by AuthContext.
let _accessToken = null;
export const setApiToken = (token) => { _accessToken = token; };
const getToken = () => {
    // Lazy chunks can contain another API module instance. Read this tab's
    // token so a duplicate module never sends Bearer null and logs out HQ.
    try {
        const stored = JSON.parse(sessionStorage.getItem('tiesverseAuthTokens') || 'null');
        if (typeof stored?.access === 'string') return stored.access;
    } catch { /* Use the in-memory token below. */ }
    return _accessToken;
};
export const getApiToken = getToken;

const redirectToLogin = () => {
    const path = window.location.pathname + window.location.search + window.location.hash;
    if (path !== '/login' && !path.startsWith('/login?')) sessionStorage.setItem('returnAfterLogin', path);
    sessionStorage.removeItem('tiesverseAuthTokens');
    setApiToken(null);
    window.location.replace('/login');
};

// Add trailing slash to path portion only — never to query string
const withSlash = (path) => {
    const qi = path.indexOf('?');
    if (qi >= 0) {
        const p = path.slice(0, qi);
        return (p.endsWith('/') ? p : `${p}/`) + path.slice(qi);
    }
    return path.endsWith('/') ? path : `${path}/`;
};

const publicFetch = async (path) => {
    const res = await fetch(`${API_URL}${withSlash(path)}`);
    if (!res.ok) return { error: res.statusText };
    return res.json();
};

// Unauthenticated POST (password reset, etc.) — no bearer token.
const publicPost = async (path, body = {}) => {
    try {
        const res = await fetch(`${API_URL}${withSlash(path)}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        const text = await res.text();
        let data = {};
        try { data = text ? JSON.parse(text) : {}; } catch { data = { error: text.slice(0, 160) }; }
        if (!res.ok && !data.error) data.error = `Request failed (${res.status})`;
        return data;
    } catch {
        return { error: 'Network error. Please try again.' };
    }
};

// PASSWORD RESET (public)
export const requestPasswordReset = (identifier) =>
    publicPost('/api/accounts/password-reset/', { email: identifier });
export const confirmPasswordReset = ({ uid, token, password }) =>
    publicPost('/api/accounts/password-reset/confirm/', { uid, token, password });

const adminFetch = async (path, method = 'GET', body = null) => {
    const fetchPath = withSlash(path);
    const options = {
        method,
        headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${getToken()}`,
        },
    };
    if (body) options.body = JSON.stringify(body);
    const res = await fetch(`${API_URL}${fetchPath}`, options);

    if (res.status === 401) {
        setApiToken(null);
        redirectToLogin();
        return { error: 'Session expired. Please log in again.' };
    }

    // For DELETE or 204 No Content
    if (res.status === 403) {
        // Preserve the API's action-specific reason. A rejected POST should
        // not tell someone they lack permission to *view* the page.
        const detail = await res.json().catch(() => null);
        const message = detail?.error || detail?.detail;
        return { error: typeof message === 'string' ? message :
            `You do not have permission to ${method === 'GET' ? 'view this' : 'perform this action'}. Ask an admin to give your account access.` };
    }
    if (res.status === 204) return { success: true };

    const text = await res.text();
    try {
        return JSON.parse(text);
    } catch {
        return { error: `Server error (${res.status}). Response: ${text.slice(0, 120)}` };
    }
};

// MEDIA (Cloudinary image upload) — multipart, so no JSON Content-Type.
// Both nginx and the media view stop at 25 MB. Checking here means a too-big
// file is named and refused instantly instead of uploading for a minute and
// coming back as nginx's bare HTML 413, which the JSON parse below can only
// report as an opaque status code.
export const IMAGE_UPLOAD_MAX_MB = 25;

export const uploadImage = async (file) => {
    if (file && file.size > IMAGE_UPLOAD_MAX_MB * 1024 * 1024) {
        return {
            error: `That image is ${(file.size / 1024 / 1024).toFixed(1)} MB. `
                + `The limit is ${IMAGE_UPLOAD_MAX_MB} MB — please compress it or export at a smaller size.`,
        };
    }
    const form = new FormData();
    form.append('file', file);
    let res;
    try {
        res = await fetch(`${API_URL}/api/media/upload/`, {
            method: 'POST',
            headers: { 'Authorization': `Bearer ${getToken()}` },
            body: form,
        });
    } catch {
        return { error: 'Upload failed — check your connection and try again.' };
    }
    if (res.status === 401) {
        setApiToken(null);
        redirectToLogin();
        return { error: 'Session expired. Please log in again.' };
    }
    if (res.status === 413) {
        return { error: `That image is too large. The limit is ${IMAGE_UPLOAD_MAX_MB} MB.` };
    }
    const text = await res.text();
    try {
        return JSON.parse(text);
    } catch {
        return { error: `Upload failed (${res.status}). The image was not saved.` };
    }
};
// Upload a document/PDF (email attachment) — keeps the original file (no WebP
// conversion), returns { url, filename, bytes }.
export const uploadFile = async (file) => {
    const form = new FormData();
    form.append('file', file);
    const res = await fetch(`${API_URL}/api/media/upload-file/`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${getToken()}` },
        body: form,
    });
    if (res.status === 401) {
        setApiToken(null);
        redirectToLogin();
        return { error: 'Session expired. Please log in again.' };
    }
    const text = await res.text();
    try {
        return JSON.parse(text);
    } catch {
        return { error: `Upload failed (${res.status}).` };
    }
};
export const listCloudinaryImages = () =>
    adminFetch('/api/media/images').catch(() => ({ images: [] }));

// Fetch an authenticated document (photo/aadhaar/etc.) as a blob URL. The API
// needs the JWT in a header, so a plain <a href> to it 401s — use this instead.
export const fetchDocBlobUrl = async (path) => {
    const url = path.startsWith('http') ? path : `${API_URL}${path}`;
    try {
        const res = await fetch(url, { headers: { Authorization: `Bearer ${getToken()}` } });
        if (!res.ok) return null;
        const blob = await res.blob();
        return URL.createObjectURL(blob);
    } catch {
        return null;
    }
};

// Open an authenticated document in a new tab (fetches with the JWT first).
export const viewDoc = async (path) => {
    const blobUrl = await fetchDocBlobUrl(path);
    if (!blobUrl) return { error: 'Could not open document (are you still signed in?).' };
    window.open(blobUrl, '_blank', 'noopener');
    setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
    return { ok: true };
};

export const downloadFile = async (path, filename) => {
    const fetchPath = path.startsWith('http') ? path : `${API_URL}${path}`;
    const res = await fetch(fetchPath, {
        headers: {
            'Authorization': `Bearer ${getToken()}`
        }
    });
    if (!res.ok) throw new Error('Download failed');
    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename || 'download';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.URL.revokeObjectURL(url);
};

// EVENTS 
// RSVP guest list and the door. The pass image is a plain <img> src, so it is
// built from API_URL rather than fetched here.
export const getRsvpGuests = (store, q = '') =>
  adminFetch(`/api/rsvp/guests/?store=${encodeURIComponent(store)}&q=${encodeURIComponent(q)}`);
export const rsvpCheckIn = (pass, arrived = false) =>
  adminFetch('/api/rsvp/check-in/', 'POST', { pass, arrived });

export const getEvents = () => adminFetch('/api/landing/events');
export const createEvent = (data) => adminFetch('/api/landing/events', 'POST', data);
export const updateEvent = (id, data) => adminFetch(`/api/landing/events/${id}`, 'PATCH', data);
export const deleteEvent = (id) => adminFetch(`/api/landing/events/${id}`, 'DELETE');

// Website image slots (per-slot override / auto-manual). Uploads go to Cloudflare R2.
export const getSiteImages = () => adminFetch('/api/landing/site-images/').catch(() => ({ slots: [] }));
export const setSiteImage = (data) => adminFetch('/api/landing/site-images/', 'POST', data);
export const uploadSiteImage = async (key, file) => {
    const form = new FormData();
    form.append('key', key);
    form.append('file', file);
    const res = await fetch(`${API_URL}/api/landing/site-image-upload/`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${getToken()}` },
        body: form,
    });
    if (res.status === 401) { redirectToLogin(); return { error: 'Session expired.' }; }
    const text = await res.text();
    try { return JSON.parse(text); } catch { return { error: `Upload failed (${res.status}).` }; }
};

// Talent pool institutions (About page logo grid). Logos go to R2.
export const getTalentPool = () => adminFetch('/api/landing/talent-pool/').catch(() => ({ institutions: [] }));
export const createTalent = (data) => adminFetch('/api/landing/talent-pool/', 'POST', data);
export const updateTalent = (id, data) => adminFetch(`/api/landing/talent-pool/${id}/`, 'PATCH', data);
export const deleteTalent = (id) => adminFetch(`/api/landing/talent-pool/${id}/`, 'DELETE');
export const uploadTalentLogo = async (id, file) => {
    const form = new FormData();
    form.append('file', file);
    const res = await fetch(`${API_URL}/api/landing/talent-pool/${id}/logo/`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${getToken()}` },
        body: form,
    });
    if (res.status === 401) { redirectToLogin(); return { error: 'Session expired.' }; }
    const text = await res.text();
    try { return JSON.parse(text); } catch { return { error: `Upload failed (${res.status}).` }; }
};

// Contact-form messages from tiesverse.com.
export const getContactMessages = (params = '') => adminFetch(`/api/landing/contact-messages/${params}`).catch(() => ({ messages: [], new_count: 0 }));
export const updateContactMessage = (id, data) => adminFetch(`/api/landing/contact-messages/${id}/`, 'PATCH', data);
export const deleteContactMessage = (id) => adminFetch(`/api/landing/contact-messages/${id}/`, 'DELETE');

// Podcast episodes (website Insights - Audio). Audio uploads go to R2.
export const getPodcasts = () => adminFetch('/api/landing/podcasts/').catch(() => ({ episodes: [] }));
export const createPodcast = (data) => adminFetch('/api/landing/podcasts/', 'POST', data);
export const updatePodcast = (id, data) => adminFetch(`/api/landing/podcasts/${id}/`, 'PATCH', data);
export const deletePodcast = (id) => adminFetch(`/api/landing/podcasts/${id}/`, 'DELETE');

/* The browser already decodes the file to play it, so it knows the exact length
   for free — send it along rather than making someone type "48 min". */
export const uploadPodcastAudio = async (id, file, durationSeconds, onProgress) => {
    const form = new FormData();
    form.append('file', file);
    if (durationSeconds) form.append('duration_seconds', String(Math.round(durationSeconds)));
    // XHR rather than fetch: an episode is tens of megabytes and upload progress
    // is the difference between "working" and "frozen".
    return new Promise((resolve) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', `${API_URL}/api/landing/podcasts/${id}/audio/`);
        xhr.setRequestHeader('Authorization', `Bearer ${getToken()}`);
        xhr.upload.onprogress = (e) => {
            if (onProgress && e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
        };
        xhr.onload = () => {
            if (xhr.status === 401) { redirectToLogin(); return; }
            try { resolve(JSON.parse(xhr.responseText)); }
            catch { resolve({ error: `Upload failed (${xhr.status}).` }); }
        };
        xhr.onerror = () => resolve({ error: 'Upload failed — check your connection.' });
        xhr.send(form);
    });
};

// Tech products (website Technology section)
export const getTechProducts = () => adminFetch('/api/landing/tech-products/').catch(() => []);
export const createTechProduct = (data) => adminFetch('/api/landing/tech-products/', 'POST', data);
export const updateTechProduct = (id, data) => adminFetch(`/api/landing/tech-products/${id}/`, 'PATCH', data);
export const deleteTechProduct = (id) => adminFetch(`/api/landing/tech-products/${id}/`, 'DELETE');
export const getBrands = () => adminFetch('/api/landing/brands/').catch(() => []);
export const getRoadmapItems = () => adminFetch('/api/roadmap/items/');
export const createRoadmapItem = (data) => adminFetch('/api/roadmap/items/', 'POST', data);
export const updateRoadmapItem = (id, data) => adminFetch(`/api/roadmap/items/${id}/`, 'PATCH', data);
export const deleteRoadmapItem = (id) => adminFetch(`/api/roadmap/items/${id}/`, 'DELETE');
export const getRoadmapSettings = () => adminFetch('/api/roadmap/settings/');
export const updateRoadmapSettings = (data) => adminFetch('/api/roadmap/settings/', 'PUT', data);
export const importRoadmapExport = (rows) => adminFetch('/api/roadmap/import/', 'POST', rows);
export const createBrand = (data) => adminFetch('/api/landing/brands/', 'POST', data);
export const updateBrand = (id, data) => adminFetch(`/api/landing/brands/${id}/`, 'PATCH', data);
export const deleteBrand = (id) => adminFetch(`/api/landing/brands/${id}/`, 'DELETE');

// DEPARTMENTS
export const getDepartments = () => adminFetch('/api/landing/departments');
export const createDepartment = (data) => adminFetch('/api/landing/departments', 'POST', data);
export const updateDepartment = (id, data) => adminFetch(`/api/landing/departments/${id}`, 'PATCH', data);
export const deleteDepartment = (id) => adminFetch(`/api/landing/departments/${id}`, 'DELETE');

// TEAM MEMBERS
export const getTeamMembers = () => adminFetch('/api/landing/team_members');
export const createTeamMember = (data) => adminFetch('/api/landing/team_members', 'POST', data);
export const updateTeamMember = (id, data) => adminFetch(`/api/landing/team_members/${id}`, 'PATCH', data);
export const deleteTeamMember = (id) => adminFetch(`/api/landing/team_members/${id}`, 'DELETE');

// EVENT SPEAKERS
export const getEventSpeakers = () => adminFetch('/api/landing/event_speakers');
export const getEventGuests = (eventId) => adminFetch(`/api/landing/event_speakers?event=${eventId}`);
export const createEventSpeaker = (data) => adminFetch('/api/landing/event_speakers', 'POST', data);
export const updateEventSpeaker = (id, data) => adminFetch(`/api/landing/event_speakers/${id}`, 'PATCH', data);
export const deleteEventSpeaker = (id) => adminFetch(`/api/landing/event_speakers/${id}`, 'DELETE');

// MEDIA POSTS (tiesverse.com /media showcase)
export const getMediaPosts = () => adminFetch('/api/landing/media_posts');
export const createMediaPost = (data) => adminFetch('/api/landing/media_posts', 'POST', data);
export const updateMediaPost = (id, data) => adminFetch(`/api/landing/media_posts/${id}`, 'PATCH', data);
export const deleteMediaPost = (id) => adminFetch(`/api/landing/media_posts/${id}`, 'DELETE');

// RESEARCH PAGE (tiesverse.com /research content document)
export const getResearchPage = () => adminFetch('/api/landing/research-page');
export const saveResearchPage = (data) => adminFetch('/api/landing/research-page', 'PUT', { data });

// RESEARCH REPORTS (full documents imported from Google Docs)
export const getResearchReports = () => adminFetch('/api/landing/research-reports');
export const importResearchReport = (data) => adminFetch('/api/landing/research-reports', 'POST', data);
export const getResearchReport = (id) => adminFetch(`/api/landing/research-reports/${id}`);
export const updateResearchReport = (id, data) => adminFetch(`/api/landing/research-reports/${id}`, 'PATCH', data);
export const deleteResearchReport = (id) => adminFetch(`/api/landing/research-reports/${id}`, 'DELETE');

// Blogs — Advisory members and admin-granted members write; see blog_views.py.
export const getBlogAccess = () => adminFetch('/api/landing/blog/access/');
export const getBlogPosts = () => adminFetch('/api/landing/blog/posts/');
export const createBlogPost = (data) => adminFetch('/api/landing/blog/posts/', 'POST', data);
export const getBlogPost = (id) => adminFetch(`/api/landing/blog/posts/${id}/`);
export const updateBlogPost = (id, data) => adminFetch(`/api/landing/blog/posts/${id}/`, 'PATCH', data);
export const deleteBlogPost = (id) => adminFetch(`/api/landing/blog/posts/${id}/`, 'DELETE');
export const searchBlogAuthors = (q = '') => adminFetch(`/api/landing/blog/authors/${q ? `?q=${encodeURIComponent(q)}` : ''}`);
export const getBlogGrants = (q = '') => adminFetch(`/api/landing/blog/grants/${q ? `?q=${encodeURIComponent(q)}` : ''}`);
export const addBlogGrant = (member_id) => adminFetch('/api/landing/blog/grants/', 'POST', { member_id });
export const removeBlogGrant = (member_id) => adminFetch('/api/landing/blog/grants/', 'DELETE', { member_id });

// EVENT REGISTRATIONS
export const getEventRegistrations = () => adminFetch('/api/landing/event_registrations');
const eventRegistrationPayload = (data) => {
    const payload = { ...data };
    for (const field of ['start_date', 'end_date']) {
        if (payload[field] === '') payload[field] = null;
    }
    return payload;
};
export const eventRegistrationSaveError = (response) => {
    if (response?.error) return response.error;
    const fieldNames = { start_date: 'Starts on', end_date: 'Ends on' };
    const issue = response && typeof response === 'object' && !Array.isArray(response)
        ? Object.entries(response).find(([, value]) => typeof value === 'string' || Array.isArray(value))
        : null;
    if (!issue) return 'Save failed. Please try again.';
    const [field, details] = issue;
    const message = Array.isArray(details) ? details.join(' ') : details;
    return `${fieldNames[field] || field.replaceAll('_', ' ')}: ${message}`;
};
export const createEventRegistration = (data) => adminFetch('/api/landing/event_registrations', 'POST', eventRegistrationPayload(data));
export const updateEventRegistration = (id, data) => adminFetch(`/api/landing/event_registrations/${id}`, 'PATCH', eventRegistrationPayload(data));
export const deleteEventRegistration = (id) => adminFetch(`/api/landing/event_registrations/${id}`, 'DELETE');

// CAREER (Portal) — candidates sourced from the hosted ATS
export const getPositions = () => adminFetch('/api/career/positions').catch(() => []);
export const createPosition = (data) => adminFetch('/api/career/positions', 'POST', data);
export const updatePosition = (id, data) => adminFetch(`/api/career/positions/${id}`, 'PATCH', data);
export const deletePosition = (id) => adminFetch(`/api/career/positions/${id}`, 'DELETE');
// Applications are returned as a plain hosted-ATS array.
export const getCandidates = () => adminFetch('/api/career/enrollments').catch(() => []);
export const getEnrollments = getCandidates;
export const updateCandidateStatus = (id, data) => adminFetch(`/api/career/enrollments/${id}/update_status`, 'PATCH', data);
// Remarks on a candidate: one row each, with author + time, saved the moment
// they are posted. The tracker list already carries them (candidate.remarks).
export const getCandidateRemarks = (id) => adminFetch(`/api/career/enrollments/${id}/remarks`);
export const addCandidateRemark = (id, data) => adminFetch(`/api/career/enrollments/${id}/remarks`, 'POST', data);
export const updateCandidateRemark = (id, remarkId, data) => adminFetch(`/api/career/enrollments/${id}/remarks/${remarkId}`, 'PATCH', data);
export const deleteCandidateRemark = (id, remarkId) => adminFetch(`/api/career/enrollments/${id}/remarks/${remarkId}`, 'DELETE');
export const scheduleInterview = (id, data) => adminFetch(`/api/career/enrollments/${id}/schedule_interview`, 'POST', data);
export const joinInterviewAsHost = (id) => adminFetch(`/api/career/enrollments/${id}/join-interview-as-host`, 'POST', {});
/* Moves an interview KEEPING the same Meet link — the link a candidate already
   has stays valid. Scheduling again would mint a new one. */
export const rescheduleInterview = (id, data) => adminFetch(`/api/career/enrollments/${id}/reschedule-interview`, 'POST', data);
/* The joining link, sent separately and nearer the time. */
export const sendInterviewLink = (id, data = {}) => adminFetch(`/api/career/enrollments/${id}/send-interview-link`, 'POST', data);
export const updateEnrollment = updateCandidateStatus;
export const deleteEnrollment = (id) => adminFetch(`/api/career/enrollments/${id}`, 'DELETE');

export const getOfferLetters = () => adminFetch('/api/career/offer-letters').catch(() => []);
export const createOfferLetter = (data) => adminFetch('/api/career/offer-letters/generate/', 'POST', data);
export const updateOfferLetter = (id, data) => adminFetch(`/api/career/offer-letters/${id}`, 'PATCH', data);
export const deleteOfferLetter = (id) => adminFetch(`/api/career/offer-letters/${id}`, 'DELETE');

export const getCandidatesDetail = () => adminFetch('/api/career/candidates').catch(() => ({ data: [] }));
export const updateCandidate = (id, data) => adminFetch(`/api/career/candidates/${id}`, 'PUT', data);

export const getFormGates = () => adminFetch('/api/career/form-gates').catch(() => ({ gates: {} }));
export const updateFormGates = (data) => adminFetch('/api/career/form-gates', 'POST', data);

// WEBINAR (Portal) — registrations sourced from Turso
// One webinar team item can fan out to several linked HQ assignments.
export const getWebinarTeamTasks = () => adminFetch('/api/webinar/team-tasks/');
export const createWebinarTeamTask = (data) => adminFetch('/api/webinar/team-tasks/', 'POST', data);
export const updateWebinarTeamTask = (id, data) => adminFetch(`/api/webinar/team-tasks/${id}/`, 'PATCH', data);
export const deleteWebinarTeamTask = (id) => adminFetch(`/api/webinar/team-tasks/${id}/`, 'DELETE');
export const updateWebinarTaskAssignment = (id, memberId, data) =>
  adminFetch(`/api/webinar/team-tasks/${id}/assignees/${memberId}/`, 'PATCH', data);
export const getWebinarEvents = () => adminFetch('/api/webinar/events').catch(() => []);
// Paid-webinar revenue (advisory/admin only; 403 otherwise)
export const getWebinarRevenue = () => adminFetch('/api/webinar/revenue/');
export const reviewWebinarDescription = async (data) => {
    const result = await adminFetch('/api/webinar/description-review/', 'POST', data);
    return result?.detail && !result?.error ? { ...result, error: result.detail } : result;
};
export const createWebinarEvent = (data) => adminFetch('/api/webinar/events', 'POST', data);
export const getWebinarRegistrations = (portalKind = 'webinar') =>
  adminFetch(`/api/webinar/registrations/?portal_kind=${encodeURIComponent(portalKind)}`)
    .then(r => (r?.error ? r : ((r && r.rows) ? r.rows : (Array.isArray(r) ? r : []))))
    .catch(error => ({ error: error.message || 'Unable to load registrations.' }));
export const getCoupons = (portalKind = 'webinar') =>
  adminFetch(`/api/webinar/coupons/?portal_kind=${encodeURIComponent(portalKind)}`)
    .then(r => (r?.error ? r : (r?.rows || [])))
    .catch(error => ({ error: error.message || 'Unable to load coupons.' }));
export const createCoupon = (data) => adminFetch('/api/webinar/coupons', 'POST', data);
export const updateCoupon = (id, data) => adminFetch(`/api/webinar/coupons/${id}`, 'PATCH', data);
export const deleteCoupon = (id) => adminFetch(`/api/webinar/coupons/${id}`, 'DELETE');
export const validateCoupon = (data) => adminFetch('/api/webinar/validate-coupon', 'POST', data);

// Registration QR (PNG). Rendered in an <img>, so the token rides in the
// query string; the endpoint refuses unauthenticated requests.
const webinarRegistrationQrPath = (eventPk, size = 10) =>
    `/api/webinar/registration-qr/?event_pk=${encodeURIComponent(eventPk)}&size=${size}`;
export const fetchWebinarRegistrationQr = (eventPk, size = 6) =>
    fetchDocBlobUrl(webinarRegistrationQrPath(eventPk, size));
export const downloadWebinarRegistrationQr = (eventPk, title = 'registration') =>
    downloadFile(webinarRegistrationQrPath(eventPk, 20), `qr-${title.replace(/[^a-z0-9]+/gi, '-').slice(0, 50)}.png`);
export const openWebinarRegistrationQr = (eventPk) =>
    viewDoc(webinarRegistrationQrPath(eventPk, 20));

// WEBINAR — Google-Forms-style summary of the ANSWERS for one event
export const getAnswersSummary = (event_key) =>
  adminFetch(`/api/webinar/answers-summary/?event_key=${encodeURIComponent(event_key)}`)
    .catch(() => ({ error: 'Could not load summary' }));

// WEBINAR — Registrations (extended, with attended column)
export const getWebinarRegistrationsFull = (event_key = '', event_pk = '', portalKind = '') =>
  adminFetch(`/api/webinar/registrations-full/?${new URLSearchParams({
    ...(event_key ? { event_key } : {}),
    ...(event_pk ? { event_pk } : {}),
    ...(portalKind ? { portal_kind: portalKind } : {}),
  }).toString()}`)
    .then(r => (r?.error ? r : (r?.rows || [])))
    .catch(() => []);

// WEBINAR — Master sheet: the same registrations grouped one row per person.
// Announce one published item to newsletter subscribers; see accounts_app/announce.py.
export const announcePreview = (params) => {
  const qs = new URLSearchParams(params).toString();
  return adminFetch(`/api/mail/announce/?${qs}`);
};
export const announceSend = (body) => adminFetch('/api/mail/announce/', 'POST', body);

// Newsletter subscribers (website "Subscribe free"); see accounts_app/newsletter.py.
export const getSubscribers = (params = {}) => {
  const qs = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v)).toString();
  return adminFetch(`/api/mail/subscribers/${qs ? `?${qs}` : ''}`);
};
export const getWebinarMasterSheet = (params = {}) => {
  const qs = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v)).toString();
  return adminFetch(`/api/webinar/master-sheet/${qs ? `?${qs}` : ''}`)
    .then(r => (r?.error ? r : r))
    .catch(() => ({ rows: [], count: 0 }));
};

// WEBINAR — Ask Razorpay what was really paid and record anything missed.
export const syncWebinarPayments = (dryRun = false, portalKind = 'webinar') =>
  adminFetch('/api/webinar/sync-payments/', 'POST', { dry_run: dryRun, portal_kind: portalKind });

// WEBINAR — Which links bring sign-ups, and which bring paying customers.
export const getWebinarSourceAnalytics = (eventKey = '', portalKind = 'webinar') =>
  adminFetch(`/api/webinar/source-analytics/?${new URLSearchParams({
    ...(eventKey ? { event_key: eventKey } : {}), portal_kind: portalKind,
  }).toString()}`)
    .catch(() => ({ sources: [], totals: {} }));

// WEBINAR — How many people a master-sheet broadcast would actually reach.
export const getMasterSheetAudience = (eventKey = '', templateKey = '') => {
  const q = new URLSearchParams();
  if (eventKey) q.set('event_key', eventKey);
  // With a template the server also reports how many of this audience already
  // had this email FOR THIS EVENT, so an interrupted send can be resumed.
  if (templateKey) q.set('template_key', templateKey);
  const qs = q.toString();
  return adminFetch(`/api/webinar/master-sheet-audience/${qs ? `?${qs}` : ''}`).catch(() => ({}));
};

// MAIL — put someone back on the list, or mark them off it.
export const setMailContactStatus = (email, status) =>
  adminFetch('/api/mail/contact-status/', 'POST', { email, status });

// MAIL — correct a mistyped address and reactivate the contact.
export const fixMailContactEmail = (email, newEmail) =>
  adminFetch('/api/mail/fix-email/', 'POST', { email, new_email: newEmail });

// WEBINAR — Attendee tracking
export const markAttended = (ids, attended, eventKey = '', eventPk = '', portalKind = '') =>
  adminFetch('/api/webinar/mark-attended', 'POST', { ids, attended, event_key: eventKey, event_pk: eventPk, portal_kind: portalKind });

// WEBINAR — Form Questions (custom registration fields per event/webinar)
export const getFormQuestions = async (event_key, event_type) => {
  const data = await adminFetch(`/api/webinar/form-questions/?event_key=${encodeURIComponent(event_key)}&event_type=${encodeURIComponent(event_type)}`);
  if (!Array.isArray(data)) throw new Error(data?.error || 'Unable to load form questions.');
  return data;
};
export const createFormQuestion = (data) => adminFetch('/api/webinar/form-questions', 'POST', data);
export const updateFormQuestion = (id, data) => adminFetch(`/api/webinar/form-questions/${id}`, 'PATCH', data);
export const deleteFormQuestion = (id) => adminFetch(`/api/webinar/form-questions/${id}`, 'DELETE');
export const reorderFormQuestions = (items) => adminFetch('/api/webinar/form-questions/reorder', 'POST', { items });

// WEBINAR — Form sections (the steps of the registration form)
export const getFormSections = async (event_key, event_type) => {
  const data = await adminFetch(`/api/webinar/form-sections/?event_key=${encodeURIComponent(event_key)}&event_type=${encodeURIComponent(event_type)}`);
  if (!Array.isArray(data)) throw new Error(data?.error || 'Unable to load form steps.');
  return data;
};
export const getActiveCrewRegistrationPreview = (eventId) =>
  adminFetch(`/api/webinar/register-active-crew/?event_id=${encodeURIComponent(eventId)}`);
export const registerActiveCrewBatch = (eventId, afterId, maxMemberId) =>
  adminFetch('/api/webinar/register-active-crew/', 'POST', {
    event_id: eventId, after_id: afterId, max_member_id: maxMemberId,
  });
export const createFormSection = (data) => adminFetch('/api/webinar/form-sections/', 'POST', data);
export const updateFormSection = (id, data) => adminFetch(`/api/webinar/form-sections/${id}/`, 'PATCH', data);
export const deleteFormSection = (id) => adminFetch(`/api/webinar/form-sections/${id}/`, 'DELETE');
export const reorderFormSections = (items) => adminFetch('/api/webinar/form-sections/reorder/', 'POST', { items });

// WEBINAR — Certificate template assignment per event/webinar
export const getEventCertificateLink = (event_key, event_type) =>
  adminFetch(`/api/webinar/event-certificate/?event_key=${encodeURIComponent(event_key)}&event_type=${encodeURIComponent(event_type)}`)
    .catch(() => ({ template_id: '', template_name: '' }));
export const saveEventCertificateLink = (data) => adminFetch('/api/webinar/event-certificate', 'POST', data);
// Automatic certificates after the webinar ends (setting + where it stands).
export const getAutoCertificates = (event_key, event_pk) =>
  adminFetch(`/api/webinar/auto-certificates/?event_key=${encodeURIComponent(event_key)}&event_pk=${event_pk || ''}`).catch((e) => ({ error: e?.message || 'Could not load.' }));
export const saveAutoCertificates = (data) => adminFetch('/api/webinar/auto-certificates/', 'POST', data).catch((e) => ({ error: e?.message || 'Could not save.' }));
export const previewWebinarCertificate = async (data) => {
    const response = await fetch(`${API_URL}/api/webinar/certificate-preview/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
        body: JSON.stringify(data),
    });
    if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.error || `Certificate preview failed (${response.status}).`);
    }
    return {
        blob: await response.blob(),
        previewToken: response.headers.get('X-Certificate-Preview-Token') || '',
    };
};
export const saveCustomReminder = (data) => adminFetch('/api/webinar/custom-reminders/', 'POST', data).catch((e) => ({ error: e?.message || 'Could not save reminder.' }));

// WEBINAR — Meeting (one Google Meet per event)
export const generateWebinarMeeting = (payload) => adminFetch('/api/webinar/generate-meeting/', 'POST', payload);
export const getWebinarMeetingGuests = (event_pk) =>
  adminFetch(`/api/webinar/meeting-guests/?event_pk=${encodeURIComponent(event_pk)}`)
    .catch(() => ({ attendees: [], guests_can_see_other_guests: false, has_meeting: false }));

// WEBINAR — Per-webinar mail automation (broadcast) + send analytics
export const webinarBroadcast = (payload) => adminFetch('/api/webinar/broadcast/', 'POST', payload);
// Rendered by the same code as the real send, so the preview cannot drift.
export const webinarEmailPreview = (payload) => adminFetch('/api/webinar/email-preview/', 'POST', payload);
// The certificate warehouse: every webinar certificate with its mail log,
// per event (event_key) or searched across events (q).
export const getWebinarCertificates = ({ event_key = '', q = '', limit = 1000, portalKind = '' } = {}) =>
  adminFetch(`/api/webinar/certificates/?event_key=${encodeURIComponent(event_key)}&q=${encodeURIComponent(q)}&limit=${limit}${portalKind ? `&portal_kind=${encodeURIComponent(portalKind)}` : ''}`)
    .catch((e) => ({ error: e?.message || 'Could not load certificates.', events: [], certificates: [], people: [], total: 0, summary: {} }));
export const getWebinarSendHistory = (event_key, limit = 300, event_pk = '') =>
  adminFetch(`/api/webinar/send-history/?event_key=${encodeURIComponent(event_key)}&event_pk=${encodeURIComponent(event_pk)}&limit=${limit}`)
    .catch(() => ({ summary: {}, recipients: [], log: [] }));
// key/name/subject only — the pickers never need 109 KB of template bodies.
export const getEmailTemplatesSlim = () => adminFetch('/api/accounts/email-templates?slim=1');

// Refunds (Razorpay). The server re-reads the payment before refunding, so
// the browser never decides how much money moves.
export const refundRegistration = (payload) => adminFetch(`/api/webinar/refund/`, 'POST', payload);
export const syncRegistrationPayment = (payload) => adminFetch(`/api/webinar/sync-payment/`, 'POST', payload);

// Meeting guest list: add or remove one person, or sweep in every paid
// registrant who is missing (action: 'add' | 'remove' | 'sync').
export const manageMeetingGuest = (payload) =>
  adminFetch('/api/webinar/meeting-guests/manage/', 'POST', payload);

// Webinar granular access control
// Career Portal access (capabilities; see career_app/career_access.py)
export const getCareerMyAccess = () => adminFetch('/api/career/my-access/').catch(() => ({ capabilities: [], can_grant: false, all_capabilities: [] }));
export const getCareerAccessGrants = () => adminFetch('/api/career/access/').catch(() => ({ members: [], all_capabilities: [] }));
export const setCareerAccess = (member_id, capabilities) => adminFetch('/api/career/access/', 'POST', { member_id, capabilities }).catch((e) => ({ error: e?.message || 'Failed.' }));
export const getWebinarMyAccess = (portalKind = 'webinar') =>
  adminFetch(`/api/webinar/my-access/?portal_kind=${encodeURIComponent(portalKind)}`).catch(() => ({ capabilities: [], can_grant: false, all_capabilities: [] }));
export const getWebinarAccessGrants = (portalKind = 'webinar') =>
  adminFetch(`/api/webinar/access/?portal_kind=${encodeURIComponent(portalKind)}`).catch(() => ({ grants: [], all_capabilities: [] }));
export const setWebinarAccess = (member_id, capabilities, portalKind = 'webinar') =>
  adminFetch('/api/webinar/access/', 'POST', { member_id, capabilities, portal_kind: portalKind });

// SITE SETTINGS
export const getSettings = () => adminFetch('/api/settings').catch(() => []);
export const updateSetting = (key, data) => adminFetch(`/api/settings/${key}`, 'PATCH', data).catch(() => ({}));

// PROFILE SETTINGS
export const getProfile = () => adminFetch('/api/accounts/profile');
export const updateProfile = (data) => adminFetch('/api/accounts/profile', 'PUT', data);
export const requestPasswordChange = () => adminFetch('/api/accounts/password-change/request/', 'POST', {});
export const confirmPasswordChange = (otp, new_password) => adminFetch('/api/accounts/password-change/confirm/', 'POST', { otp, new_password });
export const requestEmailChange = (new_email, current_password) =>
    adminFetch('/api/accounts/email-change/request/', 'POST', { new_email, current_password });
export const getEmailChangeStatus = () => adminFetch('/api/accounts/email-change/request/');
export const cancelEmailChange = () => adminFetch('/api/accounts/email-change/request/', 'DELETE');
export const confirmEmailChange = (old_code, new_code, current_password) =>
    adminFetch('/api/accounts/email-change/confirm/', 'POST', { old_code, new_code, current_password });

// DELEGATED PERMISSIONS (team leads + superusers)
export const getDelegatablePermissions = () =>
    adminFetch('/api/accounts/delegatable-permissions').catch(() => []);
export const getTeamMembersForDelegation = () =>
    adminFetch('/api/accounts/team-members-for-delegation').catch(() => []);
export const delegatePermissions = (userId, perms) =>
    adminFetch(`/api/accounts/users/${userId}/delegate`, 'PATCH', { permissions: perms });

// Career page aliases used by older pages
export const getApplicants = getCandidates;
export const updateApplicant = updateCandidateStatus;
export const getOffers = getOfferLetters;
export const createOffer = createOfferLetter;
export const updateOffer = (id, data) => updateOfferLetter(id, data);
// Email an offer-letter PDF (base64) to a candidate. Sending is stubbed
// server-side until careers@tiesverse.com is SES-verified.
export const sendOffer = (payload) => adminFetch('/api/career/send-offer', 'POST', payload);

// Team member aliases
export const getTeam = getTeamMembers;
export const createMember = createTeamMember;
export const updateMember = (id, data) => updateTeamMember(id, data);
export const deleteMember = (id) => deleteTeamMember(id);

// OLD-NAME ALIASES — keep pages that reference previous model names working
// Articles = Departments
export const getArticles = getDepartments;
export const createArticle = createDepartment;
export const updateArticle = (id, data) => updateDepartment(id, data);
export const deleteArticle = (id) => deleteDepartment(id);
// YouTube Videos = TeamMemberSocials
export const getYoutubeVideos = () => adminFetch('/api/landing/team_member_socials');
export const createYoutubeVideo = (data) => adminFetch('/api/landing/team_member_socials', 'POST', data);
export const updateYoutubeVideo = (id, data) => adminFetch(`/api/landing/team_member_socials/${id}`, 'PATCH', data);
export const deleteYoutubeVideo = (id) => adminFetch(`/api/landing/team_member_socials/${id}`, 'DELETE');
// Workshops = EventRegistrations
export const getWorkshops = getEventRegistrations;
export const createWorkshop = createEventRegistration;
export const updateWorkshop = (id, data) => updateEventRegistration(id, data);
export const deleteWorkshop = (id) => deleteEventRegistration(id);
// Guests = EventSpeakers
export const getGuests = getEventSpeakers;
export const createGuest = createEventSpeaker;
export const updateGuest = (id, data) => updateEventSpeaker(id, data);
export const deleteGuest = (id) => deleteEventSpeaker(id);
// Webinar Events = Webinar listings
export const getWebinarListings = () => adminFetch('/api/landing/webinars').catch(() => []);
export const updateWebinarEvent = (id, data) => adminFetch(`/api/landing/webinars/${id}`, 'PATCH', data);
export const deleteWebinarEvent = (id) => adminFetch(`/api/landing/webinars/${id}`, 'DELETE');

// HR DEPARTMENTS
export const getHRDepartments = () => adminFetch('/api/career/hr-departments').catch(() => []);
export const createHRDepartment = (data) => adminFetch('/api/career/hr-departments', 'POST', data);
export const updateHRDepartment = (id, data) => adminFetch(`/api/career/hr-departments/${id}`, 'PATCH', data);
export const deleteHRDepartment = (id) => adminFetch(`/api/career/hr-departments/${id}`, 'DELETE');

// ONBOARDING
export const initiateOnboarding = (data) => adminFetch('/api/career/onboarding/initiate', 'POST', data);
export const getOnboardingList = () => adminFetch('/api/career/onboarding').catch(() => []);
// Everyone who can be picked as an interviewer (org-wide, names + emails only).
export const getInterviewers = () => adminFetch('/api/career/interviewers/').catch(() => ({ interviewers: [] }));
export const getOnboardingDetail = (id) => adminFetch(`/api/career/onboarding/${id}`);
export const verifyOnboarding = (id, data) => adminFetch(`/api/career/onboarding/${id}/verify`, 'PATCH', data);
export const getOnboardingDocUrl = (id, docType) => `${API_URL}/api/career/onboarding/${id}/doc/${docType}/`;
export const addTeamMember = (data) => adminFetch('/api/career/onboarding/manual-add', 'POST', data);

// CURRENT MEMBER — who am I + my access scope (drives self-service + role-aware nav)
export const getMe = () => adminFetch('/api/career/me');

// Manage who in the Content team may publish articles (Content lead / admin only).
export const getArticleAccess = () => adminFetch('/api/career/article-access/');
export const setArticleAccess = (payload) => adminFetch('/api/career/article-access/', 'POST', payload);

// Crew ID identity management (HR/admin)
export const setMemberIdentityClass = (id, cls) => adminFetch(`/api/career/members/${id}/identity-class/`, 'POST', { class: cls });
export const setMemberAccountStatus = (id, status, reason = '') => adminFetch(`/api/career/members/${id}/account-status/`, 'POST', { status, reason });
export const getMemberIdentityHistory = (id) => adminFetch(`/api/career/members/${id}/identity-history/`);
export const getCrewReporting = () => adminFetch('/api/career/crew-reporting/');
// Superadmin-only manual Crew ID edit/assign with automatic swap.
export const previewMemberCrewId = (id, crewId) => adminFetch(`/api/career/members/${id}/crew-id/?crew_id=${encodeURIComponent(crewId)}`);
export const setMemberCrewId = (id, crewId) => adminFetch(`/api/career/members/${id}/crew-id/`, 'POST', { crew_id: crewId });

// ─────────────────────────────────────────────────────────────────────────────
// TIES MAIL (mail_app) — portal mailboxes on @mail.tiesverse.com.
// Mailboxes are assigned by a superadmin; PERSONAL boxes belong to one member,
// SHARED boxes (e.g. nimble@) can be granted to several people.
// ─────────────────────────────────────────────────────────────────────────────
export const getMyMailboxes   = ()            => adminFetch('/api/mail/me');
export const listMailMessages = (mailbox, folder = 'inbox', search = '') =>
    adminFetch(`/api/mail/messages?mailbox=${mailbox}&folder=${folder}${search ? `&search=${encodeURIComponent(search)}` : ''}`);
export const getMailMessage   = (id)          => adminFetch(`/api/mail/messages/${id}`);
export const deleteMailMessage = (id)         => adminFetch(`/api/mail/messages/${id}`, 'DELETE');
export const restoreMailMessage = (id)        => adminFetch(`/api/mail/messages/${id}`, 'POST');
export const sendMailMessage  = (data)        => adminFetch('/api/mail/send', 'POST', data);
export const updateMailboxAvatar = (id, data) => adminFetch(`/api/mail/mailboxes/${id}/avatar`, 'PATCH', data);
// superadmin only
export const adminListMailboxes  = ()         => adminFetch('/api/mail/admin/mailboxes');
export const adminCreateMailbox  = (data)     => adminFetch('/api/mail/admin/mailboxes', 'POST', data);
export const adminUpdateMailbox  = (id, data) => adminFetch(`/api/mail/admin/mailboxes/${id}`, 'PATCH', data);
export const adminArchiveMailbox = (id)       => adminFetch(`/api/mail/admin/mailboxes/${id}`, 'DELETE');
export const adminSetMailboxPassword = (id, password) => adminFetch(`/api/mail/admin/mailboxes/${id}/password`, 'POST', { password });
export const adminListMailboxGrants  = (id)   => adminFetch(`/api/mail/admin/mailboxes/${id}/grants`);
export const adminGrantMailbox   = (id, user) => adminFetch(`/api/mail/admin/mailboxes/${id}/grants`, 'POST', { user });
export const adminRevokeMailbox  = (id, user) => adminFetch(`/api/mail/admin/mailboxes/${id}/grants?user=${user}`, 'DELETE');
export const adminMailAudit      = (mailbox)  => adminFetch(`/api/mail/admin/audit${mailbox ? `?mailbox=${mailbox}` : ''}`);
// Portal accounts, used to pick who owns / may open a mailbox.
export const listPortalUsers     = ()         => adminFetch('/api/accounts/users');

// Advisory oversight + weekly team-lead updates
export const getAdvisoryTaskOversight = () => adminFetch('/api/career/advisory/task-oversight/');
export const getAdvisoryDailyUpdates = () => adminFetch('/api/career/advisory/daily-updates/');
export const getWeeklyUpdates = () => adminFetch('/api/career/weekly-updates/');
export const submitWeeklyUpdate = (data) => adminFetch('/api/career/weekly-updates/', 'POST', data);
export const addWeeklyUpdateComment = (id, text) => adminFetch(`/api/career/weekly-updates/${id}/comments/`, 'POST', { text });

// Self-service signup — public (no auth) submit + OTP; HR (authed) review
export const publicSignup = (linkHash, formData) =>
  fetch(`${API_URL}/api/career/signup/${linkHash}/`, { method: 'POST', body: formData }).then(r => r.json());
export const verifySignupOtp = (linkHash, email, otp) =>
  fetch(`${API_URL}/api/career/signup/${linkHash}/verify/`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email, otp }),
  }).then(r => r.json());
export const getSignups = () => adminFetch('/api/career/signups/');
export const approveSignup = (id, data) => adminFetch(`/api/career/signups/${id}/approve/`, 'POST', data);
export const rejectSignup = (id) => adminFetch(`/api/career/signups/${id}/reject/`, 'POST', {});
export const resendCredentials = (body) => adminFetch('/api/career/signups/resend-credentials/', 'POST', body);
// Unified data sources (connect variables to a system table)
export const getTechnicalStats = (fresh) => adminFetch(`/api/technical/stats/${fresh ? '?fresh=1' : ''}`);
export const getDataSources = () => adminFetch('/api/data-sources/');
export const getDataSourceRows = (id, params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return adminFetch(`/api/data-sources/${id}/rows/${qs ? `?${qs}` : ''}`);
};
export const getProvisionedMembers = () => adminFetch('/api/career/signups/resend-credentials/');
// Policies (HR publishes; everyone reads)
export const getPolicies = () => adminFetch('/api/career/policies');
export const createPolicy = (data) => adminFetch('/api/career/policies', 'POST', data);
export const updatePolicy = (id, data) => adminFetch(`/api/career/policies/${id}`, 'PATCH', data);
export const deletePolicy = (id) => adminFetch(`/api/career/policies/${id}`, 'DELETE');
// MASTER DIRECTORY — unified people search across members, registrations, certificates
export const searchDirectory = (q) => adminFetch(`/api/career/directory?q=${encodeURIComponent(q || '')}`);

// FORMS (custom form builder — HR/Advisory build; members + public fill)
export const getForms = () => adminFetch('/api/career/forms');
// forms.tiesverse.com portal management (panel side)
export const getPortalAccess = () => adminFetch('/api/career/form-portal-access/');
export const addPortalAccess = (email, can_create = true) => adminFetch('/api/career/form-portal-access/', 'POST', { email, can_create });
export const updatePortalAccess = (id, data) => adminFetch(`/api/career/form-portal-access/${id}/`, 'PATCH', data);
export const removePortalAccess = (id) => adminFetch(`/api/career/form-portal-access/${id}/`, 'DELETE');
export const setFormResponseStage = (id, data) =>
    adminFetch(`/api/career/form-responses/${id}/stage/`, 'POST', data);
export const scheduleFormResponseInterview = (id, data) =>
    adminFetch(`/api/career/form-responses/${id}/interview/`, 'POST', data);
export const joinFormResponseInterviewAsHost = (id) =>
    adminFetch(`/api/career/form-responses/${id}/interview/host/`, 'POST', {});
export const getFormPortalShares = (id) => adminFetch(`/api/career/forms/${id}/portal-shares/`);
export const addFormPortalShare = (id, email) => adminFetch(`/api/career/forms/${id}/portal-shares/`, 'POST', { email });
export const removeFormPortalShare = (id, email) => adminFetch(`/api/career/forms/${id}/portal-shares/`, 'DELETE', { email });
export const getForm = (id) => adminFetch(`/api/career/forms/${id}`);
export const createForm = (data) => adminFetch('/api/career/forms', 'POST', data);
export const updateForm = (id, data) => adminFetch(`/api/career/forms/${id}`, 'PATCH', data);
export const deleteForm = (id) => adminFetch(`/api/career/forms/${id}`, 'DELETE');
export const submitForm = (id, data) => adminFetch(`/api/career/forms/${id}/submit`, 'POST', data);
export const getFormResponses = (id, page = 1) => adminFetch(`/api/career/forms/${id}/responses/?page=${page}`);
export const getFormSummary = (id) => adminFetch(`/api/career/forms/${id}/summary/`).catch(() => ({ error: 'Could not load summary' }));
// Google Sheets mirror for one form.
export const connectFormSheet = (id, data) => adminFetch(`/api/career/forms/${id}/sheet-connect`, 'POST', data);
export const syncFormSheet = (id) => adminFetch(`/api/career/forms/${id}/sheet-sync`, 'POST', {});
export const disconnectFormSheet = (id) => adminFetch(`/api/career/forms/${id}/sheet-disconnect`, 'POST', {});
export const getFormSenders = () => adminFetch('/api/career/forms/senders').catch(() => ({ emails: [], domains: [], default: '' }));
export const exportFormResponsesCsv = (id, filename) =>
  downloadFile(`/api/career/forms/${id}/responses-csv/`, filename || 'form-responses.csv');
// Public (no auth) — fill a form via its hashed link
export const getPublicForm = (token) => publicFetch(`/api/career/forms/public/${token}`);
export const submitPublicForm = (token, data) => publicPost(`/api/career/forms/public/${token}/submit`, data);
// Reopen one response from the private link in its receipt email.
export const getPublicFormResponse = (token, editToken) => publicFetch(`/api/career/forms/public/${token}/edit/${editToken}`);
export const updatePublicFormResponse = (token, editToken, data) => publicPost(`/api/career/forms/public/${token}/edit/${editToken}/save`, data);

// DATA API (Advisory only) — standalone data stores + origin-locked keys (/api/data/v1/)
export const getDataStores = () => adminFetch('/api/landing/data-stores/');
export const createDataStore = (data) => adminFetch('/api/landing/data-stores/', 'POST', data);
export const getDataStore = (id) => adminFetch(`/api/landing/data-stores/${id}/`);
export const updateDataStore = (id, data) => adminFetch(`/api/landing/data-stores/${id}/`, 'PATCH', data);
export const deleteDataStore = (id, password) => adminFetch(`/api/landing/data-stores/${id}/`, 'DELETE', { password });
export const getStoreRecords = (id, page = 1) => adminFetch(`/api/landing/data-stores/${id}/records/?page=${page}`);
export const getDataKeys = (id) => adminFetch(`/api/landing/data-stores/${id}/keys/`);
export const createDataKey = (id, data) => adminFetch(`/api/landing/data-stores/${id}/keys/`, 'POST', data);
export const revokeDataKey = (id, keyId, password) => adminFetch(`/api/landing/data-stores/${id}/keys/${keyId}/`, 'POST', { password });
export const deleteDataKey = (id, keyId, password) => adminFetch(`/api/landing/data-stores/${id}/keys/${keyId}/`, 'DELETE', { password });

// EMAIL TEMPLATES (superuser) — manage every send point's design/subject/sender
export const getEmailTemplates = () => adminFetch('/api/accounts/email-templates');
export const createEmailTemplate = (data) => adminFetch('/api/accounts/email-templates', 'POST', data);
export const updateEmailTemplate = (id, data) => adminFetch(`/api/accounts/email-templates/${id}`, 'PATCH', data);
export const deleteEmailTemplate = (id) => adminFetch(`/api/accounts/email-templates/${id}`, 'DELETE');
export const testEmailTemplate = (id, to) => adminFetch(`/api/accounts/email-templates/${id}/test`, 'POST', { to });
// Bulk mail-merge campaigns
export const sendCampaign = (templateId, payload) => adminFetch(`/api/accounts/email-templates/${templateId}/send-campaign`, 'POST', payload);
// Certificate campaigns: backend generates + sends in the background; poll status.
export const sendCampaignAsync = (templateId, payload) => adminFetch(`/api/accounts/email-templates/${templateId}/send-campaign-async`, 'POST', payload);
// Website navigation categories (which WordPress categories appear in the site nav)
export const getNavCategories = () => adminFetch('/api/accounts/nav-categories');
export const createNavCategory = (b) => adminFetch('/api/accounts/nav-categories', 'POST', b);
export const updateNavCategory = (id, b) => adminFetch(`/api/accounts/nav-categories/${id}`, 'PATCH', b);
export const deleteNavCategory = (id) => adminFetch(`/api/accounts/nav-categories/${id}`, 'DELETE');

export const getCampaignStatus = (id) => adminFetch(`/api/accounts/email-campaigns/${id}/status`);
// Ask the worker to stop a queued/running campaign (already-sent stay sent).
export const cancelCampaign = (id) => adminFetch(`/api/accounts/email-campaigns/${id}/cancel`, 'POST', {});
export const getCampaigns = () => adminFetch('/api/accounts/email-campaigns');
export const getCampaignRecipients = (id) => adminFetch(`/api/accounts/email-campaigns/${id}/recipients`);
export const getSESSenders = () => adminFetch('/api/accounts/ses-senders');
// Mail Automation drafts (save/resume an unsent campaign)
export const getEmailDrafts = () => adminFetch('/api/accounts/email-drafts').catch(() => []);
export const createEmailDraft = (data) => adminFetch('/api/accounts/email-drafts', 'POST', data);
export const updateEmailDraft = (id, data) => adminFetch(`/api/accounts/email-drafts/${id}`, 'PATCH', data);
export const deleteEmailDraft = (id) => adminFetch(`/api/accounts/email-drafts/${id}`, 'DELETE');

// FEATURED CONTENT — homepage cards shown on the public website
export const getFeatured = () => adminFetch('/api/accounts/featured');
export const createFeatured = (data) => adminFetch('/api/accounts/featured', 'POST', data);
export const updateFeatured = (id, data) => adminFetch(`/api/accounts/featured/${id}`, 'PATCH', data);
export const deleteFeatured = (id) => adminFetch(`/api/accounts/featured/${id}`, 'DELETE');

// CERTIFICATES & AUDIT LOG
export const issueCertificate = (memberId, data) =>
    adminFetch(`/api/career/onboarding/${memberId}/certificate`, 'PATCH', data);
export const generateCertificateNumber = (memberId, cert_key) =>
    adminFetch(`/api/career/onboarding/${memberId}/certificate-number`, 'POST', { cert_key });
export const sendCertificateEmail = (memberId, data) =>
    adminFetch(`/api/career/onboarding/${memberId}/send-certificate`, 'POST', data);
export const getDocumentAuditLog = (memberId) =>
    adminFetch(`/api/career/onboarding/${memberId}/audit-log`).catch(() => []);

// ATTENDANCE
export const getAttendanceList = (params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return adminFetch(`/api/career/attendance${qs ? '?' + qs : ''}`).catch(() => []);
};
// Attendance rows: one row per work SESSION while a day is live, collapsing to
// one row per DAY once finalized. This backs the Attendance page.
export const getAttendanceRows = (params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return adminFetch(`/api/career/attendance/rows${qs ? '?' + qs : ''}`).catch(() => []);
};
export const approveSession = (id, data) => adminFetch(`/api/career/work-sessions/${id}/approve`, 'PATCH', data);
export const sessionCheckout = (data) => adminFetch('/api/career/work-sessions/checkout/', 'POST', data);
export const createAttendanceRecord = (data) => adminFetch('/api/career/attendance', 'POST', data);
export const getAttendanceDetail = (id) => adminFetch(`/api/career/attendance/${id}`);
export const updateAttendanceRecord = (id, data) => adminFetch(`/api/career/attendance/${id}`, 'PATCH', data);
export const checkIn = (memberId) => adminFetch(`/api/career/attendance/member/${memberId}/checkin`, 'POST');
export const checkOut = (memberId, data) => adminFetch(`/api/career/attendance/member/${memberId}/checkout`, 'PATCH', data);
export const approveAttendance = (id, data) => adminFetch(`/api/career/attendance/${id}/approve`, 'PATCH', data);

// Work sessions (multi check-in/out per day) + weekly leaderboard
export const getActiveSession = (member) => adminFetch(`/api/career/work-sessions/active/${member ? `?member=${member}` : ''}`).catch(() => null);
export const workCheckIn = (data) => adminFetch('/api/career/work-sessions/checkin/', 'POST', data);
export const workCheckOut = (data) => adminFetch('/api/career/work-sessions/checkout/', 'POST', data);
export const getWorkSessions = (params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return adminFetch(`/api/career/work-sessions/${qs ? '?' + qs : ''}`).catch(() => ({ sessions: [], daily: [] }));
};
export const getWorkLeaderboard = () => adminFetch('/api/career/work-leaderboard/').catch(() => ({ leaderboard: [] }));

// LEAVE MANAGEMENT
export const getLeaveList = (params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return adminFetch(`/api/career/leave${qs ? '?' + qs : ''}`).catch(() => []);
};
export const createLeaveRequest = (data) => adminFetch('/api/career/leave', 'POST', data);
export const getLeaveDetail = (id) => adminFetch(`/api/career/leave/${id}`);
export const updateLeaveRequest = (id, data) => adminFetch(`/api/career/leave/${id}`, 'PATCH', data);
export const reviewLeaveRequest = (id, data) => adminFetch(`/api/career/leave/${id}/review`, 'PATCH', data);

// OFFBOARDING
export const getOffboardingList = (params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return adminFetch(`/api/career/offboarding${qs ? '?' + qs : ''}`).catch(() => []);
};
export const createOffboardingRequest = (data) => adminFetch('/api/career/offboarding', 'POST', data);
export const getOffboardingDetail = (id) => adminFetch(`/api/career/offboarding/${id}`);
export const updateOffboardingRequest = (id, data) => adminFetch(`/api/career/offboarding/${id}`, 'PATCH', data);
export const reviewOffboardingRequest = (id, data) => adminFetch(`/api/career/offboarding/${id}/review`, 'PATCH', data);
export const sendOffboardingCertificate = (id, data = {}) => adminFetch(`/api/career/offboarding/${id}/certificate`, 'POST', data);
export const revokeOffboardingAccess = (id) => adminFetch(`/api/career/offboarding/${id}/revoke`, 'POST', {});
export const reactivateOffboardedMember = (id) => adminFetch(`/api/career/offboarding/${id}/reactivate`, 'POST', {});
/* HR-initiated removal: creates the request, approves it and revokes access in
   one server-side transaction, so a member can never end up half offboarded. */
export const terminateMember = (data) => adminFetch('/api/career/offboarding/terminate', 'POST', data);
// Probation & internship terms
export const getTenure = () => adminFetch('/api/career/tenure/').catch((e) => ({ error: e?.message || 'Could not load.', members: [] }));
export const tenureAction = (id, data) => adminFetch(`/api/career/tenure/${id}/`, 'POST', data).catch((e) => ({ error: e?.message || 'Failed.' }));

// ASSET MANAGEMENT
export const getAssets = (params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return adminFetch(`/api/career/assets${qs ? '?' + qs : ''}`).catch(() => []);
};
export const createAsset = (data) => adminFetch('/api/career/assets', 'POST', data);
export const getAssetDetail = (id) => adminFetch(`/api/career/assets/${id}`);
export const updateAsset = (id, data) => adminFetch(`/api/career/assets/${id}`, 'PATCH', data);
export const deleteAsset = (id) => adminFetch(`/api/career/assets/${id}`, 'DELETE');
export const assignAsset = (id, data) => adminFetch(`/api/career/assets/${id}/assign`, 'PATCH', data);

// TASK MANAGEMENT
export const getTasks = (params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return adminFetch(`/api/career/tasks${qs ? '?' + qs : ''}`).catch(() => []);
};
export const createTask = (data) => adminFetch('/api/career/tasks', 'POST', data);
export const getTaskDetail = (id) => adminFetch(`/api/career/tasks/${id}`);
export const updateTask = (id, data) => adminFetch(`/api/career/tasks/${id}`, 'PATCH', data);
export const deleteTask = (id) => adminFetch(`/api/career/tasks/${id}`, 'DELETE');

// Personal sticky notes (each user's own)
export const getMyNotes = () => adminFetch('/api/career/my-notes/').catch(() => []);
export const createNote = (data) => adminFetch('/api/career/my-notes/', 'POST', data);
export const updateNote = (id, data) => adminFetch(`/api/career/my-notes/${id}/`, 'PATCH', data);
export const deleteNote = (id) => adminFetch(`/api/career/my-notes/${id}/`, 'DELETE');

// Projects (Phase 1)
export const getProjects = () => adminFetch('/api/career/projects/').catch(() => []);
export const getProject = (id) => adminFetch(`/api/career/projects/${id}/`);
export const createProject = (data) => adminFetch('/api/career/projects/', 'POST', data);
export const updateProject = (id, data) => adminFetch(`/api/career/projects/${id}/`, 'PATCH', data);
export const deleteProject = (id) => adminFetch(`/api/career/projects/${id}/`, 'DELETE');
export const extendProjectDeadline = (id, data) => adminFetch(`/api/career/projects/${id}/extend-deadline/`, 'POST', data);
export const setProjectStatus = (id, statusValue) => adminFetch(`/api/career/projects/${id}/set-status/`, 'POST', { status: statusValue });
export const addProjectMember = (id, data) => adminFetch(`/api/career/projects/${id}/add-member/`, 'POST', data);
export const removeProjectMember = (id, memberId) => adminFetch(`/api/career/projects/${id}/remove-member/`, 'POST', { member: memberId });
export const getProjectDeadlineChanges = (id) => adminFetch(`/api/career/projects/${id}/deadline-changes/`).catch(() => []);
export const addProjectDepartment = (id, departments) => adminFetch(`/api/career/projects/${id}/add-department/`, 'POST', { departments });

// Projects — Phase 2 collaboration
export const getChecklist = (projectId) => adminFetch(`/api/career/project-checklist/?project=${projectId}`).catch(() => []);
export const createChecklistItem = (data) => adminFetch('/api/career/project-checklist/', 'POST', data);
export const updateChecklistItem = (id, data) => adminFetch(`/api/career/project-checklist/${id}/`, 'PATCH', data);
export const deleteChecklistItem = (id) => adminFetch(`/api/career/project-checklist/${id}/`, 'DELETE');

export const getMessages = (projectId, after = 0, team = null) => adminFetch(`/api/career/project-messages/?project=${projectId}${team ? `&team=${team}` : ''}${after ? `&after=${after}` : ''}`).catch(() => []);
export const sendMessage = (data) => adminFetch('/api/career/project-messages/', 'POST', data);
export const pinMessage = (id, pinned) => adminFetch(`/api/career/project-messages/${id}/`, 'PATCH', { pinned });
export const deleteMessage = (id) => adminFetch(`/api/career/project-messages/${id}/`, 'DELETE');

export const getDmPeople = (projectId) => adminFetch(`/api/career/projects/${projectId}/dm-people/`).catch(() => ({ people: [] }));
export const getDMs = (projectId, withKey, after = 0) => adminFetch(`/api/career/project-dms/?project=${projectId}&with=${withKey}${after ? `&after=${after}` : ''}`).catch(() => []);
export const sendDM = (data) => adminFetch('/api/career/project-dms/', 'POST', data);

export const getTaskSteps = (taskId) => adminFetch(`/api/career/task-steps/?task=${taskId}`).catch(() => []);
export const createTaskStep = (data) => adminFetch('/api/career/task-steps/', 'POST', data);
export const updateTaskStep = (id, data) => adminFetch(`/api/career/task-steps/${id}/`, 'PATCH', data);
export const deleteTaskStep = (id) => adminFetch(`/api/career/task-steps/${id}/`, 'DELETE');

export const getProjectNotifications = () => adminFetch('/api/career/project-notifications/').catch(() => []);
// Conditional variant for the bell: presents the last ETag so the server can
// answer an empty 304 when nothing changed, which is the common case.
export const getProjectNotificationsFresh = async (etag) => {
    try {
        const res = await fetch(`${API_URL}/api/career/project-notifications/`, {
            headers: {
                'Authorization': `Bearer ${getToken()}`,
                ...(etag ? { 'If-None-Match': etag } : {}),
            },
        });
        if (res.status === 304) return { changed: false, etag };
        if (!res.ok) return { changed: false, etag };
        const rows = await res.json();
        return { changed: true, etag: res.headers.get('ETag') || '', rows };
    } catch { return { changed: false, etag }; }
};
export const markProjectNotificationsRead = (ids) => adminFetch('/api/career/project-notifications/mark-read/', 'POST', ids ? { ids } : {});

// Projects — teams, milestones, attachments, assign-team, export
export const getProjectTeams = (projectId) => adminFetch(`/api/career/project-teams/?project=${projectId}`).catch(() => []);
export const createProjectTeam = (data) => adminFetch('/api/career/project-teams/', 'POST', data);
export const updateProjectTeam = (id, data) => adminFetch(`/api/career/project-teams/${id}/`, 'PATCH', data);
export const deleteProjectTeam = (id) => adminFetch(`/api/career/project-teams/${id}/`, 'DELETE');
export const assignMemberTeam = (projectId, member, teams) => adminFetch(`/api/career/projects/${projectId}/assign-team/`, 'POST', { member, teams });

export const getMilestones = (projectId) => adminFetch(`/api/career/project-milestones/?project=${projectId}`).catch(() => []);
export const createMilestone = (data) => adminFetch('/api/career/project-milestones/', 'POST', data);
export const updateMilestone = (id, data) => adminFetch(`/api/career/project-milestones/${id}/`, 'PATCH', data);
export const deleteMilestone = (id) => adminFetch(`/api/career/project-milestones/${id}/`, 'DELETE');

export const getAttachments = (projectId) => adminFetch(`/api/career/project-attachments/?project=${projectId}`).catch(() => []);
export const createAttachment = (data) => adminFetch('/api/career/project-attachments/', 'POST', data);
export const deleteAttachment = (id) => adminFetch(`/api/career/project-attachments/${id}/`, 'DELETE');

// CSV export — fetch with auth and trigger a browser download.
export const exportProjectCsv = async (projectId, title = 'project') => {
    const res = await fetch(`${API_URL}/api/career/projects/${projectId}/export/`, {
        headers: { Authorization: `Bearer ${getToken()}` },
    });
    if (!res.ok) throw new Error('Export failed');
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = `${title.replace(/[^a-z0-9]+/gi, '-').slice(0, 40) || 'project'}.csv`;
    document.body.appendChild(a); a.click(); a.remove();
    URL.revokeObjectURL(url);
};

// ─────────────────────────────────────────────────────────────────────────────
// LEARN PORTAL (learn_app) — uses the same adminFetch helper as every other portal
// ─────────────────────────────────────────────────────────────────────────────
export const getDomains         = ()         => adminFetch('/api/learn/domains').catch(() => []);
export const getCourses         = (q = '')   => adminFetch(`/api/learn/courses${q ? `?${q}` : ''}`).catch(() => []);
export const getCourse          = (id)       => adminFetch(`/api/learn/courses/${id}`);
export const createCourse       = (data)     => adminFetch('/api/learn/courses', 'POST', data);
export const updateCourse       = (id, data) => adminFetch(`/api/learn/courses/${id}`, 'PATCH', data);
export const deleteCourse       = (id)       => adminFetch(`/api/learn/courses/${id}`, 'DELETE');
export const getLessons         = (cid)      => adminFetch(`/api/learn/courses/${cid}/lessons`).catch(() => []);
export const createLesson       = (cid, d)   => adminFetch(`/api/learn/courses/${cid}/lessons`, 'POST', d);
export const enroll             = (cid)      => adminFetch(`/api/learn/courses/${cid}/enroll`, 'POST');
export const markLessonProgress = (lid, seconds, done) =>
  adminFetch(`/api/learn/lessons/${lid}/progress`, 'POST', { seconds, completed: !!done });
export const getMyLearning      = ()         => adminFetch('/api/learn/me').catch(() => ({ courses: [] }));
export const getQuiz            = (lid)      => adminFetch(`/api/learn/lessons/${lid}/quiz`).catch(() => ({ questions: [] }));
export const submitQuiz         = (lid, answers) => adminFetch(`/api/learn/lessons/${lid}/quiz/submit`, 'POST', { answers });
export const getLeaderboard     = ()         => adminFetch('/api/learn/leaderboard').catch(() => []);

// ─────────────────────────────────────────────────────────────────────────────
// TIES DOCS (docs_app) — internal knowledge base; same adminFetch helper
// ─────────────────────────────────────────────────────────────────────────────
export const getDocsTree    = ()      => adminFetch('/api/docs/tree').catch(() => []);
export const getDocSpaces   = ()      => adminFetch('/api/docs/spaces').catch(() => []);
export const getDocPage     = (id)    => adminFetch(`/api/docs/pages/${id}`);
export const createDocPage  = (data)  => adminFetch('/api/docs/pages', 'POST', data);
export const updateDocPage  = (id, d) => adminFetch(`/api/docs/pages/${id}`, 'PATCH', d);
export const deleteDocPage  = (id)    => adminFetch(`/api/docs/pages/${id}`, 'DELETE');
export const createDocSpace = (data)  => adminFetch('/api/docs/spaces', 'POST', data);
export const searchDocs     = (q)     => adminFetch(`/api/docs/pages?search=${encodeURIComponent(q)}`).catch(() => []);

// ─────────────────────────────────────────────────────────────────────────────
// WATCHDOG / NIMBLE MONITOR (nimble_app) — competitor tracker for the Nimble team.
// Platforms come from /platforms (YouTube + X; Instagram off until it stops 429ing).
// ─────────────────────────────────────────────────────────────────────────────
export const getMonitorPlatforms  = ()        => adminFetch('/api/nimble/platforms');
export const getMonitorState      = (source)  => adminFetch(`/api/nimble/state${source ? `?source=${encodeURIComponent(source)}` : ''}`);
export const addMonitorChannel    = (data)     => adminFetch('/api/nimble/channels', 'POST', data);
export const toggleMonitorChannel = (id, active) => adminFetch(`/api/nimble/channels/${id}`, 'PATCH', { active });
export const deleteMonitorChannel = (id)        => adminFetch(`/api/nimble/channels/${id}`, 'DELETE');
export const patchMonitorAlert    = (id, d)     => adminFetch(`/api/nimble/alerts/${id}`, 'PATCH', d);
export const addMonitorOwnPost    = (data)      => adminFetch('/api/nimble/own-posts', 'POST', data);
export const deleteMonitorOwnPost = (id)        => adminFetch(`/api/nimble/own-posts/${id}`, 'DELETE');
export const pollMonitorNow       = (source)    => adminFetch('/api/nimble/poll-now', 'POST', source ? { source } : {});
export const getMonitorWeeklyReport = ()        => adminFetch('/api/nimble/weekly-report');
export const sendMonitorWeeklyReport = ()       => adminFetch('/api/nimble/weekly-report/send', 'POST');
export const monitorCsvUrl        = ()          => `${API_URL}/api/nimble/export/csv/`;

// ─────────────────────────────────────────────────────────────────────────────
// CONTENT CALENDAR (content_app) — the Content team's planning workspace.
// ─────────────────────────────────────────────────────────────────────────────
// The phone app, offered to signed-in crew (content_app/app_download.py).
export const getAppInfo = () => adminFetch('/api/content/app/info/').catch((e) => ({ error: e?.message || 'Could not check.' }));
export const downloadApp = () => downloadFile('/api/content/app/download/', 'tiesverse-content.apk');
// Sending a notification by hand. Superadmin only — the server checks, so a
// non-superadmin gets a 403 here rather than a hidden button being the guard.
export const getPushRecipients = () => adminFetch('/api/content/push/recipients/');
export const getPushBroadcasts = () => adminFetch('/api/content/push/broadcast/');
export const sendPushBroadcast = (data) => adminFetch('/api/content/push/broadcast/', 'POST', data);
// The notification sound. Uploading is superadmin only (the server checks);
// the download is signed-in, so the panel can play it before anybody's phone
// receives it.
export const getNotificationTones = () => adminFetch('/api/content/push/tone/');
export const uploadNotificationTone = async (file) => {
    const form = new FormData();
    form.append('audio', file);
    const res = await fetch(`${API_URL}/api/content/push/tone/`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${getToken()}` },
        body: form,
    });
    const text = await res.text();
    try { return JSON.parse(text); }
    catch { return { error: `Upload failed (${res.status}).` }; }
};
export const notificationToneUrl = () => `${API_URL}/api/content/push/tone/download/`;
export const fetchNotificationTone = () => fetchDocBlobUrl('/api/content/push/tone/download/');

export const getContentBoard = (mine = false, archived = false) =>
    adminFetch('/api/content/board/?' + new URLSearchParams({ ...(mine ? { mine: '1' } : {}), ...(archived ? { archived: 'true' } : {}) }));
export const getContentSheet = () => adminFetch('/api/content/sheet/');
export const connectContentSheet = (data) => adminFetch('/api/content/sheet/', 'POST', data);
export const syncContentSheet = () => adminFetch('/api/content/sheet/', 'PUT', {});
export const disconnectContentSheet = () => adminFetch('/api/content/sheet/', 'DELETE');
export const getContentWorkload = (range = 'all') =>
    adminFetch('/api/content/workload/?' + new URLSearchParams({ range }));
export const listContentItems      = (params = '') => adminFetch(`/api/content/items${params ? `?${params}` : ''}`);

// CONTENT CALENDAR ACCESS — who may edit the board. my-access/ is what the
// board itself reads; the other two drive the Content Portal Access page.
export const getContentMyAccess = () =>
    adminFetch('/api/content/my-access/').catch(() => ({ tier: 'none', capabilities: [], can_grant: false }));
export const getContentAccessGrants = () =>
    adminFetch('/api/content/access/').catch(() => ({ members: [], all_capabilities: [] }));
export const setContentAccess = (member_id, capabilities) =>
    adminFetch('/api/content/access/', 'POST', { member_id, capabilities })
        .catch((e) => ({ error: e?.message || 'Failed.' }));

// CONTENT CATEGORIES (brands / projects) + archive + publish-to-media
export const getContentCategories  = ()         => adminFetch('/api/content/categories');
export const createContentCategory = (data)     => adminFetch('/api/content/categories', 'POST', data);
export const deleteContentCategory = (id)       => adminFetch('/api/content/categories/' + id, 'DELETE');
export const archiveContentItem    = (id, restore = false) => adminFetch('/api/content/items/' + id + '/archive/', 'POST', { restore });
export const publishContentToMedia = (id)       => adminFetch('/api/content/items/' + id + '/publish-media/', 'POST', {});
export const createContentItem     = (data)       => adminFetch('/api/content/items', 'POST', data);
export const updateContentItem     = (id, data)   => adminFetch(`/api/content/items/${id}`, 'PATCH', data);
export const deleteContentItem     = (id)         => adminFetch(`/api/content/items/${id}`, 'DELETE');
export const moveContentItem       = (id, data)   => adminFetch(`/api/content/items/${id}/move`, 'POST', data);
export const rescheduleContentItem = (id, date)   => adminFetch(`/api/content/items/${id}/reschedule`, 'POST', { release_date: date });
export const getContentActivity    = (id)         => adminFetch(`/api/content/items/${id}/activity`);
export const getSocialQueue        = (status = 'review', page = 1) => adminFetch(`/api/content/social/?status=${encodeURIComponent(status)}&page=${page}`);
export const syncSocialQueue       = ()           => adminFetch('/api/content/social/sync/', 'POST', {});
export const getSocialConnections  = ()           => adminFetch('/api/content/social/connections/');
export const saveSocialApp         = (provider, data) => adminFetch(`/api/content/social/apps/${provider}/`, 'POST', data);
export const startSocialOAuth      = (provider, data = {}) => adminFetch(`/api/content/social/oauth/${provider}/start/`, 'POST', data);
export const getSocialSettings     = () => adminFetch('/api/content/social/settings/');
export const saveSocialSettings    = (data) => adminFetch('/api/content/social/settings/', 'PATCH', data);
export const addPublicSocialAccount = (profile) => adminFetch('/api/content/social/public-accounts/', 'POST', { profile });
export const createSocialRoute     = (data)       => adminFetch('/api/content/social/routes/', 'POST', data);
export const updateSocialRoute     = (id, data)   => adminFetch(`/api/content/social/routes/${id}/`, 'PATCH', data);
export const deleteSocialRoute     = (id)         => adminFetch(`/api/content/social/routes/${id}/`, 'DELETE');
export const disconnectSocialAccount = (id)       => adminFetch(`/api/content/social/accounts/${id}/disconnect/`, 'POST', {});
export const socialItemAction      = (id, action, body = {}) =>
    adminFetch(`/api/content/social/${id}/${action}/`, 'POST', body);
export const addContentComment     = (id, text)   => adminFetch(`/api/content/items/${id}/activity/`, 'POST', { text }).catch((e) => ({ error: e?.message || 'Could not post the comment.' }));
export const getMyNotificationPrefs    = ()      => adminFetch('/api/career/me/notifications');
export const updateMyNotificationPrefs = (data)  => adminFetch('/api/career/me/notifications', 'PATCH', data);
export const getWhatsAppStatus         = ()      => adminFetch('/api/content/whatsapp');
export const sendWhatsAppTest          = (to)    => adminFetch('/api/content/whatsapp', 'POST', { to });

// ─────────────────────────────────────────────────────────────────────────────
// ASSETS & FINANCE (finance_app) — confidential: advisory / finance / superadmin.
// ─────────────────────────────────────────────────────────────────────────────
export const getFinanceBoard      = ()          => adminFetch('/api/finance/board');
export const getFinanceSummary    = (year)      => adminFetch(`/api/finance/summary${year ? `?year=${year}` : ''}`);
export const listFinanceAssets    = (q = '')    => adminFetch(`/api/finance/assets${q ? `?${q}` : ''}`);
export const createFinanceAsset   = (d)         => adminFetch('/api/finance/assets', 'POST', d);
export const updateFinanceAsset   = (id, d)     => adminFetch(`/api/finance/assets/${id}`, 'PATCH', d);
export const deleteFinanceAsset   = (id)        => adminFetch(`/api/finance/assets/${id}`, 'DELETE');
export const createSubscription   = (d)         => adminFetch('/api/finance/subscriptions', 'POST', d);
export const updateSubscription   = (id, d)     => adminFetch(`/api/finance/subscriptions/${id}`, 'PATCH', d);
export const deleteSubscription   = (id)        => adminFetch(`/api/finance/subscriptions/${id}`, 'DELETE');
export const createFinanceRequest = (d)         => adminFetch('/api/finance/requests', 'POST', d);
export const updateFinanceRequest = (id, d)     => adminFetch(`/api/finance/requests/${id}`, 'PATCH', d);
export const approveFinanceRequest= (id, d)     => adminFetch(`/api/finance/requests/${id}/approve`, 'POST', d);
export const rejectFinanceRequest = (id, d)     => adminFetch(`/api/finance/requests/${id}/reject`, 'POST', d);
export const payFinanceRequest    = (id, d)     => adminFetch(`/api/finance/requests/${id}/paid`, 'POST', d);
/* Correcting the invoice and payment details after the fact. Separate from
   /paid because it changes no status: these details usually arrive later than
   the payment, and every change is written to the finance audit log. */
export const updateFinancePayment = (id, d)     => adminFetch(`/api/finance/requests/${id}/payment`, 'POST', d);
/* The invoice file itself. Sent as multipart to the Tiesverse Google Drive;
   the saved request, with its new link, comes back. adminFetch is not used
   here because it sets a JSON content type, and multipart must set its own
   boundary — so this mirrors its auth handling and nothing else. */
export const uploadFinanceInvoice = async (id, file) => {
  const body = new FormData();
  body.append('file', file);
  const res = await fetch(`${API_URL}/api/finance/requests/${id}/invoice/upload/`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${getToken()}` },  // no Content-Type: the browser sets the boundary
    body,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `The upload failed (${res.status}).`);
  return data;
};
/* An uploaded invoice, fetched as a blob so it can be opened.
   The endpoint needs the JWT in a header, so a plain link to it would 401 —
   the same reason fetchDocBlobUrl exists for onboarding documents. */
export const fetchFinanceInvoiceUrl = (id) =>
  fetchDocBlobUrl(`/api/finance/requests/${id}/invoice/`);
export const getExchangeRates     = ()          => adminFetch('/api/finance/rates');
export const setExchangeRate      = (d)         => adminFetch('/api/finance/rates', 'POST', d);
export const getFinanceAudit      = ()          => adminFetch('/api/finance/audit');

/* Certificate automation — which design each automatic document uses.
   Superadmin only; the server enforces it. */
export const getCertificateSlots  = ()          => adminFetch('/api/career/cert-slots');
export const setCertificateSlot   = (key, d)    => adminFetch(`/api/career/cert-slots/${key}`, 'POST', d);
export const checkCertificateSlot = (key, d)    => adminFetch(`/api/career/cert-slots/${key}/check`, 'POST', d);
export const listFinanceCategories  = ()       => adminFetch('/api/finance/categories');
export const createFinanceCategory  = (d)      => adminFetch('/api/finance/categories', 'POST', d);
export const updateFinanceCategory  = (id, d)  => adminFetch(`/api/finance/categories/${id}`, 'PATCH', d);
export const deleteFinanceCategory  = (id)     => adminFetch(`/api/finance/categories/${id}`, 'DELETE');
export const getFinanceTeam         = ()       => adminFetch('/api/finance/team');
export const setFinanceTeam         = (member, action) => adminFetch('/api/finance/team', 'POST', { member, action });
// The finance record mirrored into a Google Sheet: read the link, connect one
// (new or existing by URL), rewrite it, or forget it.
export const getFinanceSheet        = ()       => adminFetch('/api/finance/sheet');
export const connectFinanceSheet    = (body)   => adminFetch('/api/finance/sheet', 'POST', body || {});
export const syncFinanceSheet       = ()       => adminFetch('/api/finance/sheet', 'PUT', {});
export const disconnectFinanceSheet = ()       => adminFetch('/api/finance/sheet', 'DELETE');
export const getCertDocTypes = () => adminFetch('/api/accounts/cert-doc-types');
export const saveCertDocType = (d) => adminFetch('/api/accounts/cert-doc-types', 'POST', d);
export const mailSsoTicket = () => adminFetch('/api/mail/sso-ticket', 'POST', {});
