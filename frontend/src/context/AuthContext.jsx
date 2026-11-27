import React, { useCallback, useState, useEffect } from 'react';
import { jwtDecode } from 'jwt-decode';
import axios from 'axios';
import { setApiToken } from '../apiClient';
import { AuthContext } from './contextValues';
import { ThemeContext } from './ThemeContext';
export { AuthContext } from './contextValues';
import { loginFailureMessage } from './loginFailure';
import { readSharedSessionActivity, recordSharedSessionActivity, remainingIdleMs, SESSION_ACTIVITY_KEY, SHARED_SESSION_ACTIVITY_KEY } from './idleSession';

const API_URL = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';
// Login and logout use HQ's own host so the HttpOnly same-browser marker
// survives closing every tab without cross-origin cookie permissions.
const AUTH_API_URL = /^hq(?:-test)?\.tiesverse\.com$/.test(window.location.hostname)
  ? window.location.origin : API_URL;
const TAB_HANDOFF_BLOCK_KEY = 'tiesverseTabHandoffBlocked';

const decodeTokens = (tokens) => {
  if (typeof tokens?.access !== 'string') return null;
  try {
    const decoded = jwtDecode(tokens.access);
    return decoded.exp && decoded.exp * 1000 > Date.now() ? decoded : null;
  } catch {
    return null;
  }
};

const readStoredTokens = () => {
  if (typeof sessionStorage === 'undefined') return null;
  try {
    const stored = sessionStorage.getItem('tiesverseAuthTokens');
    if (!stored) return null;
    const tokens = JSON.parse(stored);
    if (decodeTokens(tokens)) return { access: tokens.access };
  } catch {
    // Invalid storage is handled by the same cleanup below.
  }
  sessionStorage.removeItem('tiesverseAuthTokens');
  return null;
};

const initialTokens = readStoredTokens();
setApiToken(initialTokens?.access || null);

// Idle auto-logout window (minutes) used until the user's profile loads.
// The real value comes from profile.session_timeout, the inactivity sign-out setting.

export const AuthProvider = ({ children }) => {
  const { setTheme } = React.useContext(ThemeContext);
  const [authTokens, setAuthTokens] = useState(initialTokens);
  const [profileRecord, setProfileRecord] = useState({ session: null, profile: null });
  const user = decodeTokens(authTokens);
  const profile = profileRecord.session === authTokens ? profileRecord.profile : null;

  const applyThemeAndColor = useCallback((profileData) => {
    if (!profileData) return;
    if (profileData.theme === 'light' || profileData.theme === 'dark') {
      setTheme(profileData.theme);
      localStorage.setItem('theme', profileData.theme);
    }
    // Accent colour is fixed to the brand orange defined in CSS (--primary).
    // Custom per-user accent colours are no longer applied.
  }, [setTheme]);

  const loginUser = async (username, password, turnstileToken = '', takeOver = false) => {
    try {
      const response = await axios.post(`${AUTH_API_URL}/api/token/`, {
        username,
        password,
        cf_turnstile_token: turnstileToken,
        take_over: takeOver,
      });
      if (response.status === 200) {
        const tokens = { access: response.data.access }; // HQ does not use refresh tokens.
        const decoded = decodeTokens(tokens);
        if (!decoded) return { success: false, error: 'Unable to sign in. Please try again.' };
        recordSharedSessionActivity(sessionStorage, localStorage, decoded.portal_sid || decoded.jti);
        sessionStorage.removeItem(TAB_HANDOFF_BLOCK_KEY);
        setAuthTokens(tokens);
        sessionStorage.setItem('tiesverseAuthTokens', JSON.stringify(tokens));
        setApiToken(tokens.access);
        localStorage.setItem('portalSessionEvent', JSON.stringify({ type: 'login', sid: decoded.portal_sid, at: Date.now() }));
        return { success: true };
      }
    } catch (error) {
      if (error?.response?.status === 409 && error.response.data?.requires_takeover) {
        return { success: false, requiresTakeover: true };
      }
      return { success: false, error: loginFailureMessage(error) };
    }
  };

  const logoutUser = useCallback(async (notifyServer = true) => {
    const access = authTokens?.access;
    const sid = decodeTokens(authTokens)?.portal_sid;
    if (notifyServer && access && sid) {
      try {
        const result = await axios.post(`${AUTH_API_URL}/api/session/logout/`, {}, {
          headers: { Authorization: `Bearer ${access}` }, timeout: 8000,
        });
        if (result.data?.signed_out !== true) return false;
      } catch (error) {
        if (![401, 403].includes(error?.response?.status)) return false;
      }
    }
    if (notifyServer && sid) localStorage.setItem('portalSessionEvent', JSON.stringify({ type: 'logout', sid, at: Date.now() }));
    setAuthTokens(null);
    sessionStorage.setItem(TAB_HANDOFF_BLOCK_KEY, '1');
    sessionStorage.removeItem('tiesverseAuthTokens');
    sessionStorage.removeItem(SESSION_ACTIVITY_KEY);
    try {
      if (JSON.parse(localStorage.getItem(SHARED_SESSION_ACTIVITY_KEY))?.sessionId === sid) {
        localStorage.removeItem(SHARED_SESSION_ACTIVITY_KEY);
      }
    } catch { /* Malformed activity cannot keep a session alive. */ }
    setApiToken(null);
    
    // Reset to defaults
    const root = document.documentElement;
    setTheme('light');
    localStorage.removeItem('theme');
    root.style.removeProperty('--primary');
    root.style.removeProperty('--primary-hover');
    return true;
  }, [authTokens, setTheme]);

  const updateProfileState = (updatedProfile) => {
    setProfileRecord({ session: authTokens, profile: updatedProfile });
    applyThemeAndColor(updatedProfile);
  };

  useEffect(() => {
    if (authTokens) {
      sessionStorage.setItem('tiesverseAuthTokens', JSON.stringify(authTokens));
      setApiToken(authTokens.access);
      let active = true;
      axios.get(`${API_URL}/api/accounts/profile/`, {
        headers: { Authorization: `Bearer ${authTokens.access}` },
      }).then((response) => {
        if (!active || response.status !== 200 || readStoredTokens()?.access !== authTokens.access) return;
        setProfileRecord({ session: authTokens, profile: response.data.profile });
        applyThemeAndColor(response.data.profile);
      }).catch((error) => {
        if (active && error?.response?.status === 401) logoutUser(false);
        else if (active) console.error('Error fetching user profile:', error);
      });
      return () => { active = false; };
    } else {
      sessionStorage.removeItem('tiesverseAuthTokens');
      setApiToken(null);
      const root = document.documentElement;
      root.style.removeProperty('--primary');
      root.style.removeProperty('--primary-hover');
    }
  }, [authTokens, applyThemeAndColor, logoutUser]);

  useEffect(() => {
    if (!authTokens) return;
    const sid = decodeTokens(authTokens)?.portal_sid;
    const onStorage = (event) => {
      if (event.key !== 'portalSessionEvent' || !event.newValue) return;
      try {
        const signal = JSON.parse(event.newValue);
        if ((signal.type === 'logout' && signal.sid === sid)
          || (signal.type === 'login' && signal.sid !== sid)) logoutUser(false);
      } catch { /* Ignore unrelated storage changes. */ }
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, [authTokens, logoutUser]);

  // A newly opened tab has its own sessionStorage. Reuse an active HQ session
  // from another tab of this browser without persisting the access token in
  // localStorage or creating a second server-side login.
  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return;
    const channel = new BroadcastChannel('tiesversePortalTabs');
    if (authTokens) {
      channel.onmessage = ({ data }) => {
        if (data?.type !== 'request-session' || typeof data.nonce !== 'string') return;
        const decoded = decodeTokens(authTokens);
        if (!decoded?.portal_sid || readStoredTokens()?.access !== authTokens.access) return;
        const last = readSharedSessionActivity(sessionStorage, localStorage, decoded.portal_sid);
        if (remainingIdleMs(last, profile?.session_timeout) === 0) return;
        channel.postMessage({ type: 'share-session', for: data.nonce, access: authTokens.access });
      };
    } else if (!sessionStorage.getItem(TAB_HANDOFF_BLOCK_KEY)) {
      const nonce = crypto.randomUUID();
      channel.onmessage = ({ data }) => {
        if (data?.type !== 'share-session' || data.for !== nonce
          || authTokens || sessionStorage.getItem(TAB_HANDOFF_BLOCK_KEY)) return;
        const next = { access: data.access };
        const decoded = decodeTokens(next);
        if (!decoded?.portal_sid) return;
        recordSharedSessionActivity(sessionStorage, localStorage, decoded.portal_sid);
        sessionStorage.setItem('tiesverseAuthTokens', JSON.stringify(next));
        setApiToken(next.access);
        setAuthTokens(next);
      };
      channel.postMessage({ type: 'request-session', nonce });
    }
    return () => channel.close();
  }, [authTokens, profile?.session_timeout]);

  // ── Idle auto-logout ──────────────────────────────────────────────
  // While signed in, sign the user out after the user's configured
  // inactivity sign-out setting (profile.session_timeout, in minutes) with
  // no activity. Any activity resets the countdown to zero. Re-arms whenever
  // the setting changes (saved in ProfileSettings → updateProfileState).
  useEffect(() => {
    if (!authTokens) return; // only run while signed in

    const sid = decodeTokens(authTokens)?.portal_sid;
    const sessionId = sid || decodeTokens(authTokens)?.jti;
    const minutes = profile?.session_timeout;
    let lastActivity = readSharedSessionActivity(sessionStorage, localStorage, sessionId);
    let timerId;
    let lastReset = 0;
    let expired = false;
    let lastServerActivity = 0;

    const checkServer = () => {
      if (!sid || expired || document.visibilityState !== 'visible') return;
      void axios.get(`${API_URL}/api/accounts/profile/`, {
        headers: { Authorization: `Bearer ${authTokens.access}` },
      }).catch((error) => {
        if (error?.response?.status === 401) logoutUser(false);
      });
    };

    const sendActivity = (now) => {
      if (!sid || now - lastServerActivity < 45000) return;
      lastServerActivity = now;
      void axios.post(`${API_URL}/api/session/activity/`, {}, {
        headers: { Authorization: `Bearer ${authTokens.access}` },
      }).catch((error) => {
        if (error?.response?.status === 401) logoutUser(false);
      });
    };

    const handleIdle = () => {
      if (expired) return;
      expired = true;
      // Flag read by the Login page to explain the redirect.
      sessionStorage.setItem('sessionExpired', 'idle');
      void logoutUser(false);
    };

    const checkIdle = () => {
      lastActivity = readSharedSessionActivity(sessionStorage, localStorage, sessionId);
      const remaining = remainingIdleMs(lastActivity, minutes);
      if (remaining === 0) {
        handleIdle();
        return false;
      }
      clearTimeout(timerId);
      timerId = setTimeout(checkIdle, remaining);
      return true;
    };

    // Throttle: a stream of mousemove events shouldn't reset the timer on
    // every fire — once per second is plenty for a multi-minute window.
    const onActivity = () => {
      const now = Date.now();
      lastActivity = readSharedSessionActivity(sessionStorage, localStorage, sessionId, now);
      if (remainingIdleMs(lastActivity, minutes, now) === 0) {
        handleIdle();
        return;
      }
      if (now - lastReset < 1000) return;
      lastReset = now;
      lastActivity = recordSharedSessionActivity(sessionStorage, localStorage, sessionId, now);
      sendActivity(now);
      checkIdle();
    };

    const events = ['mousemove', 'mousedown', 'keydown', 'scroll', 'touchstart', 'click', 'wheel'];
    events.forEach((e) => window.addEventListener(e, onActivity, { passive: true }));
    const onSharedActivity = (event) => {
      if (event.key === SHARED_SESSION_ACTIVITY_KEY) checkIdle();
    };
    window.addEventListener('storage', onSharedActivity);
    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible' && checkIdle()) checkServer();
    };
    document.addEventListener('visibilitychange', onVisibilityChange);
    const onReturn = () => { if (checkIdle()) checkServer(); };
    window.addEventListener('focus', onReturn);
    window.addEventListener('pageshow', onReturn);
    checkIdle();

    return () => {
      clearTimeout(timerId);
      events.forEach((e) => window.removeEventListener(e, onActivity));
      window.removeEventListener('storage', onSharedActivity);
      document.removeEventListener('visibilitychange', onVisibilityChange);
      window.removeEventListener('focus', onReturn);
      window.removeEventListener('pageshow', onReturn);
    };
  }, [authTokens, profile?.session_timeout, logoutUser]);


  const contextData = {
    user,
    profile,
    authTokens,
    loginUser,
    logoutUser,
    updateProfileState,
    applyThemeAndColor,
  };

  return (
    <AuthContext.Provider value={contextData}>
      {children}
    </AuthContext.Provider>
  );
};
