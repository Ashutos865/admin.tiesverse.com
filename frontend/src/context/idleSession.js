export const DEFAULT_SESSION_TIMEOUT_MIN = 10;
export const SESSION_ACTIVITY_KEY = 'tiesverseSessionActivity';
export const SHARED_SESSION_ACTIVITY_KEY = 'tiesverseSharedSessionActivity';

export const idleTimeoutMs = (minutes) => {
  const value = Number(minutes);
  return (Number.isInteger(value) && value >= 5 && value <= 1440
    ? value : DEFAULT_SESSION_TIMEOUT_MIN) * 60 * 1000;
};

export const recordSessionActivity = (storage, sessionId, at = Date.now()) => {
  storage.setItem(SESSION_ACTIVITY_KEY, JSON.stringify({ sessionId, at }));
  return at;
};

export const readSessionActivity = (storage, sessionId, now = Date.now()) => {
  try {
    const value = JSON.parse(storage.getItem(SESSION_ACTIVITY_KEY));
    if (value?.sessionId === sessionId && Number.isFinite(value.at) && value.at > 0 && value.at <= now) {
      return value.at;
    }
  } catch {
    // A missing or malformed timestamp starts a fresh window for existing sessions.
  }
  return recordSessionActivity(storage, sessionId, now);
};

export const remainingIdleMs = (lastActivity, minutes, now = Date.now()) =>
  Math.max(0, idleTimeoutMs(minutes) - (now - lastActivity));

// Tabs for the same HQ session share only the last activity time. The access
// token remains in sessionStorage; a different browser never receives it.
export const recordSharedSessionActivity = (tabStorage, browserStorage, sessionId, at = Date.now()) => {
  recordSessionActivity(tabStorage, sessionId, at);
  browserStorage.setItem(SHARED_SESSION_ACTIVITY_KEY, JSON.stringify({ sessionId, at }));
  return at;
};

export const readSharedSessionActivity = (tabStorage, browserStorage, sessionId, now = Date.now()) => {
  const tabAt = readSessionActivity(tabStorage, sessionId, now);
  try {
    const shared = JSON.parse(browserStorage.getItem(SHARED_SESSION_ACTIVITY_KEY));
    if (shared?.sessionId === sessionId && Number.isFinite(shared.at)
      && shared.at > 0 && shared.at <= now) return Math.max(tabAt, shared.at);
  } catch {
    // Missing or malformed shared activity cannot extend the session.
  }
  return tabAt;
};
