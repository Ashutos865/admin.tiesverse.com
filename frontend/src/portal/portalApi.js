/* form.tiesverse.com data layer — the scoped portal token, nothing else.
   Served same-origin (nginx proxies /api/ to the backend), so no CORS. */

const KEY = 'fp_token';
export const getToken = () => { try { return localStorage.getItem(KEY) || ''; } catch { return ''; } };
export const setToken = (t) => { try { t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY); } catch { /* private mode */ } };

async function call(path, method = 'GET', body = null) {
  const res = await fetch(path, {
    method,
    headers: {
      'Content-Type': 'application/json',
      ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  let data = {};
  try { data = await res.json(); } catch { /* empty body */ }
  if (res.status === 401 || res.status === 403) {
    data._auth = res.status;                    // the app routes back to login
  }
  data._status = res.status;
  return data;
}

// login doors
export const loginGoogle = (credential) => call('/api/form-portal/login/google/', 'POST', { credential });
export const loginAdmin = (username, password) => call('/api/form-portal/login/admin/', 'POST', { username, password });
export const me = () => call('/api/form-portal/me/');

// forms
export const listForms = () => call('/api/form-portal/forms/');
export const createForm = (data) => call('/api/form-portal/forms/', 'POST', data);
export const getForm = (id) => call(`/api/form-portal/forms/${id}/`);
export const updateForm = (id, data) => call(`/api/form-portal/forms/${id}/`, 'PATCH', data);
export const deleteForm = (id) => call(`/api/form-portal/forms/${id}/`, 'DELETE');

// single-form keys
export const listShares = (id) => call(`/api/form-portal/forms/${id}/shares/`);
export const addShare = (id, email) => call(`/api/form-portal/forms/${id}/shares/`, 'POST', { email });
export const removeShare = (id, email) => call(`/api/form-portal/forms/${id}/shares/`, 'DELETE', { email });

// results
export const getResponses = (id, page = 1) => call(`/api/form-portal/forms/${id}/responses/?page=${page}`);
export const getSummary = (id) => call(`/api/form-portal/forms/${id}/summary/`);

// public fill (token-based, no auth — the same endpoints the panel uses)
export const getPublicForm = (token) => call(`/api/career/forms/public/${token}/`);
export const submitPublicForm = (token, data) => call(`/api/career/forms/public/${token}/submit/`, 'POST', data);

// the builder's api adapter (FormBuilder({api}) contract)
export const builderApi = {
  portal: true,
  exitPath: '/',
  getForm,
  updateForm,
  uploadImage: async () => ({ error: 'Image upload is not available on the portal yet.' }),
  getFormSenders: async () => ({ emails: [], domains: [], default: '' }),
};
