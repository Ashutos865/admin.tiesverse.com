import { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { AuthContext } from './AuthContext';
import { getMe } from '../apiClient';

export const MeContext = createContext();

/**
 * MeProvider fetches /api/career/me — the logged-in user's member profile and
 * access scope — and exposes it to the app. This is what tells the UI whether
 * to show the member self-service ("My Work") area and who the current member is.
 */
export const MeProvider = ({ children }) => {
  const { authTokens } = useContext(AuthContext);
  const [me, setMe] = useState(null);
  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {
    if (!authTokens) { setMe(null); return; }
    setLoading(true);
    const data = await getMe();
    setMe(data && !data.error ? data : null);
    setLoading(false);
  }, [authTokens]);

  useEffect(() => { refresh(); }, [refresh]);

  const value = {
    me,
    loading,
    refresh,
    isMember: Boolean(me?.is_member),
    isLead: Boolean(me?.is_lead),
    isAdvisory: Boolean(me?.is_advisory),
    isDeveloper: Boolean(me?.is_developer),
    scope: me?.scope || null,
    memberId: me?.member?.id || null,
    member: me?.member || null,
    // Articles/Reports (WordPress) access tier: 'full' | 'draft' | 'none'.
    articleAccess: me?.article_access || 'none',
    articleCapabilities: me?.article_capabilities || [],
    // Nimble Monitor portal access tier: 'full' | 'none'.
    nimbleAccess: me?.nimble_access || 'none',
    blogAccess: me?.blog_access || 'none',        // 'admin' | 'advisory' | 'granted' | 'none'
    mailAccess: me?.mail_access || 'none',        // 'admin' | 'user' | 'none'
    contentAccess: me?.content_access || 'none',  // 'full' | 'member' | 'none'
    financeAccess: me?.finance_access || 'none',  // 'admin' | 'finance' | 'advisory' | 'none'
    // What this user may do in the webinar portal, as decided by the server —
    // the same capabilities the webinar API itself enforces, so the menu and
    // the API cannot disagree about who is allowed in.
    webinarAccess: me?.webinar_access || [],
    workshopAccess: me?.workshop_access || [],
    eventAccess: me?.event_access || [],
    webinarCanGrant: Boolean(me?.webinar_can_grant),
    workshopCanGrant: Boolean(me?.workshop_can_grant),
    eventCanGrant: Boolean(me?.event_can_grant),
    mailAddresses: me?.mail_addresses || [],
    // Can this user manage others' article publishing access?
    canManageArticles: Boolean(me?.can_manage_articles),
  };

  return <MeContext.Provider value={value}>{children}</MeContext.Provider>;
};

export const useMe = () => useContext(MeContext);
