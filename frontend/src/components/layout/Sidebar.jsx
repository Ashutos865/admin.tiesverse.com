import { useState, useEffect, useRef, useContext } from 'react';
import { NavLink, Link, useNavigate } from 'react-router-dom';
import {
  Award, BarChart3, Bell, BookOpen, BriefcaseBusiness, Building2, CalendarDays, CheckSquare, ChevronDown, ChevronLeft, ClipboardCheck, ClipboardList, Database, File, FileSpreadsheet, FileText, Fingerprint, FolderKanban, Globe, GraduationCap, History, Home, Image, Image as ImageIcon, Inbox, LayoutDashboard, LayoutGrid, ListTree, LogOut, Mail, Megaphone, MessageSquare, Mic, MonitorSmartphone, Moon, PackageOpen, Radar, Search, Server, Shield, ShieldCheck, Sun, Tag, TicketPercent, UserCheck, Users, Video, Wallet, X, QrCode, Star,} from 'lucide-react';
import { usePermissions } from '../../context/PermissionContext';
import { useMe } from '../../context/MeContext';
import { AuthContext } from '../../context/AuthContext';
import { ThemeContext } from '../../context/ThemeContext';

// The main dashboard "home" — where `/` redirects (see App.jsx).
export const HOME_PATH = '/tiesverse/dashboard';

export const portals = [
  {
    key: 'mywork',
    label: 'My Work',
    icon: ClipboardCheck,
    firstPath: '/me/attendance',
    memberOnly: true,
    links: [
      { name: 'My Attendance', path: '/me/attendance', icon: CalendarDays,      perms: [] },
      { name: 'My Leave',      path: '/me/leave',      icon: ClipboardList,     perms: [] },
      { name: 'Offboarding',   path: '/me/offboarding', icon: LogOut,           perms: [] },
      { name: 'My Tasks',      path: '/me/tasks',      icon: MonitorSmartphone, perms: [] },
      { name: 'My Assets',     path: '/me/assets',     icon: PackageOpen,       perms: [] },
      { name: 'My Profile',    path: '/me/profile',    icon: UserCheck,         perms: [] },
      { name: 'Policies',      path: '/me/policies',   icon: FileText,          perms: [] },
    ],
  },
  {
    key: 'learn',
    label: 'Learn Portal',
    icon: BookOpen,
    firstPath: '/learn/dashboard',
    everyone: true,                    // Learn Portal is open to every authenticated member
    // Kept out of the sidebar for now. The pages and their routes still work —
    // this only stops the portal being listed, so anyone holding a /learn link
    // (or reaching it from the palette) still gets there.
    hidden: true,
    links: [
      { name: 'Dashboard',       path: '/learn/dashboard',    icon: LayoutDashboard, perms: [] },
      { name: 'Program',         path: '/learn/program',      icon: CalendarDays,    perms: [] },
      { name: 'Courses',         path: '/learn/courses',      icon: LayoutGrid,      perms: [] },
      { name: 'Certificates',    path: '/learn/certificates', icon: Award,           perms: [] },
      { name: 'Leaderboard',     path: '/learn/leaderboard',  icon: BarChart3,       perms: [] },
      { name: 'Manage Learning', path: '/learn/manage',       icon: Video,           perms: ['add_course', 'change_course'] },
    ],
  },
  {
    key: 'docs',
    label: 'TIES Docs',
    icon: BookOpen,
    firstPath: '/docs',
    everyone: true,                    // knowledge base is readable by every member
    hidden: true,                      // see the note on Learn Portal above
    links: [
      { name: 'Knowledge Base', path: '/docs', icon: BookOpen, perms: [] },
    ],
  },
  {
    key: 'tiesverse',
    label: 'Tiesverse Portal',
    icon: Globe,
    firstPath: '/tiesverse/dashboard',
    perms: [
      'view_event', 'add_event', 'change_event', 'delete_event',
      'view_department', 'add_department', 'change_department', 'delete_department',
      'view_teammember', 'add_teammember', 'change_teammember', 'delete_teammember',
    ],
    links: [
      { name: 'Dashboard',          path: '/tiesverse/dashboard',    icon: LayoutDashboard, perms: [] },
      { name: 'Visitor Analytics',  path: '/tiesverse/visitor-analytics', icon: BarChart3, superuserOnly: true },
      { name: 'Team Members',       path: '/tiesverse/team_members', icon: Users,           perms: ['view_teammember', 'add_teammember', 'change_teammember', 'delete_teammember'] },
      { name: 'Media Showcase',     path: '/tiesverse/media-showcase', icon: ImageIcon,    perms: [] },
      { name: 'Research Page',      path: '/tiesverse/research-page', icon: BookOpen,      perms: [] },
      // Advisory members and admin-granted members only (blogAccess !== 'none').
      { name: 'Blogs',              path: '/tiesverse/blogs',         icon: BookOpen,      perms: [], blog: true },
      { name: 'Tech Products',      path: '/tiesverse/tech-products', icon: LayoutGrid,     perms: [] },
      { name: 'Brands / Mastheads', path: '/tiesverse/brands',       icon: LayoutGrid,     perms: [] },
      { name: 'Website Images',     path: '/tiesverse/website-images', icon: ImageIcon,     perms: [] },
      { name: 'Podcasts',           path: '/tiesverse/podcasts',       icon: Mic,           perms: [] },
      { name: 'Messages',           path: '/tiesverse/messages',       icon: Inbox,         perms: [] },
      { name: 'Subscribers',        path: '/tiesverse/subscribers',    icon: Users,         perms: [] },
      { name: 'Talent Pool',        path: '/tiesverse/talent-pool',    icon: GraduationCap, perms: [] },
      { name: 'Data API',           path: '/tiesverse/data-api',     icon: Database,        perms: [], advisoryOnly: true },
      { name: 'RSVP Guest List',   path: '/tiesverse/rsvp-guests',  icon: QrCode,          perms: [], advisoryOnly: true },
    ],
  },
  {
    key: 'career',
    label: 'Career Portal',
    icon: BriefcaseBusiness,
    firstPath: '/career/dashboard',
    perms: [
      'view_position', 'add_position', 'change_position', 'delete_position',
      'view_enrollment', 'add_enrollment', 'change_enrollment',
      'view_offerletter', 'add_offerletter', 'change_offerletter', 'delete_offerletter',
      'view_onboardingsubmission', 'add_onboardingsubmission', 'change_onboardingsubmission',
      'career_portal',   // put in the token for a Career Portal access grant (career_app/career_access.py)
    ],
    links: [
      { name: 'Dashboard',           path: '/career/dashboard',    icon: LayoutDashboard,   perms: [] },
      { name: 'Position Tracker',    path: '/career/positions',    icon: BriefcaseBusiness, perms: ['view_position'] },
      { name: 'Application Tracker', path: '/career/applications', icon: FileText,          perms: ['view_enrollment'] },
      { name: 'Offer Letters',       path: '/career/offers',       icon: Mail,              perms: ['view_offerletter'] },
      { name: 'Form Gates',          path: '/career/form_gates',   icon: CheckSquare,       perms: ['view_onboardingsubmission', 'change_onboardingsubmission', 'career_form_gates'] },
      { name: 'Onboarding',          path: '/career/onboarding',   icon: ClipboardCheck,    perms: ['view_onboardingsubmission', 'career_onboarding'] },
      // Superusers (and the Career lead, by URL) grant the capabilities above.
      { name: 'Portal Access',       path: '/career/access',       icon: ShieldCheck,       perms: [], superuserOnly: true },
    ],
  },
  {
    key: 'projects',
    label: 'Projects',
    icon: FolderKanban,
    firstPath: '/projects',
    perms: ['view_project'],   // Advisory/Team Leads/HR + members (row-scoped in the API)
    links: [
      { name: 'All Projects', path: '/projects', icon: FolderKanban, perms: ['view_project'] },
    ],
  },
  {
    key: 'hr',
    label: 'HR Portal',
    icon: UserCheck,
    firstPath: '/hr/team',
    perms: [
      // put in the token for an HR Portal access grant (career_app/hr_access.py)
      'hr_portal',
      'view_onboardingsubmission',
      'view_hrdepartment', 'add_hrdepartment', 'change_hrdepartment', 'delete_hrdepartment',
      'view_attendancerecord', 'add_attendancerecord', 'change_attendancerecord',
      'view_leaverequest', 'add_leaverequest', 'change_leaverequest',
      'view_offboardingrequest', 'can_review_offboarding',
      'view_asset', 'add_asset', 'change_asset', 'delete_asset',
      'view_task', 'add_task', 'change_task', 'delete_task',
      'view_recruitmentcandidate', 'view_internvolunteer',
      'view_hrcertificate', 'view_offertemplate', 'view_offerletterlog',
    ],
    links: [
      { name: 'People Operations', path: '/hr/operations', icon: UserCheck, perms: ['view_recruitmentcandidate', 'view_internvolunteer', 'view_hrcertificate', 'view_offertemplate', 'view_offerletterlog'] },
      { name: 'Recruitment Records', path: '/hr/operations/recruitment', icon: Users, perms: ['view_recruitmentcandidate'] },
      { name: 'Interns & Volunteers', path: '/hr/operations/internships', icon: Users, perms: ['view_internvolunteer'] },
      { name: 'Offer Records', path: '/hr/operations/offers', icon: FileText, perms: ['view_offerletterlog', 'view_offertemplate'] },
      { name: 'Certificate Registry', path: '/hr/operations/certificates', icon: Award, perms: ['view_hrcertificate'] },
      { name: 'HR Email Templates', path: '/hr/operations/mail-templates', icon: Mail, superuserOnly: true },
      { name: 'Master Directory', path: '/hr/directory',   icon: Database,          scopeAll: true },
      { name: 'Team Directory',  path: '/hr/team',        icon: Users,             perms: ['view_onboardingsubmission'] },
      { name: 'Crew Identity',   path: '/hr/crew-identity', icon: Fingerprint,     perms: ['change_onboardingsubmission'] },
      { name: 'HR Departments',  path: '/hr/departments', icon: Building2,         perms: ['add_hrdepartment', 'change_hrdepartment', 'delete_hrdepartment'] },
      { name: 'Certificates',    path: '/hr/certificates', icon: Award,            perms: ['view_onboardingsubmission'] },
      { name: 'Attendance',      path: '/hr/attendance',  icon: CalendarDays,      perms: ['view_attendancerecord', 'add_attendancerecord', 'change_attendancerecord'] },
      { name: 'Leave',           path: '/hr/leave',       icon: ClipboardList,     perms: ['view_leaverequest'] },
      { name: 'Offboarding',     path: '/hr/offboarding', icon: LogOut,            perms: ['view_offboardingrequest'] },
      { name: 'Probation & Terms', path: '/hr/tenure',    icon: CalendarDays,      perms: [] },
      { name: 'Tasks',           path: '/hr/tasks',       icon: MonitorSmartphone, perms: ['view_task'] },
      { name: 'New Signups',     path: '/hr/signups',     icon: Users,             perms: ['add_onboardingsubmission'] },
      { name: 'Policies',        path: '/hr/policies',    icon: FileText,          scopeAll: true },
      { name: 'Forms',           path: '/hr/forms',       icon: FileSpreadsheet,   scopeAll: true },
    ],
  },
  {
    key: 'advisory',
    label: 'Advisory',
    icon: ClipboardCheck,
    firstPath: '/advisory',
    advisoryOrLead: true,
    links: [
      { name: 'Oversight & Updates', path: '/advisory', icon: ClipboardCheck, advisoryOrLead: true },
      // Money. Gated on `financeAccess`, NOT `advisoryOrLead` — team leads share
      // this portal and must not see costs. Members and HR never reach it.
      { name: 'Finance', path: '/advisory/finance', icon: Wallet, financeAccess: true },
    ],
  },
  {
    key: 'webinar',
    label: 'Webinar Portal',
    icon: Video,
    firstPath: '/webinar/dashboard',
    // Gated on webinar capabilities, not Django model permissions — see
    // hasWebinarAccess below for why those two disagreed.
    webinarAccess: true,
    links: [
      { name: 'Dashboard',            path: '/webinar/dashboard',          icon: LayoutDashboard, perms: [] },
      { name: 'Webinars',            path: '/webinar/sessions',           icon: Video,           webinarAccess: true },
      { name: 'Task Tracker',        path: '/webinar/tasks',              icon: ClipboardCheck,  webinarAccess: true },
      { name: 'Speakers',             path: '/webinar/event_speakers',     icon: Users,           webinarAccess: true },
      { name: 'Registrations',        path: '/webinar/registrations',      icon: FileText,        webinarCapability: 'manage_registrations' },
      { name: 'Master Sheet',          path: '/webinar/master-sheet',       icon: Users,           webinarCapability: 'manage_registrations' },
      { name: 'Certificates',         path: '/webinar/certificates',       icon: Award,           webinarAccess: true },
      { name: 'Coupons',              path: '/webinar/coupons',            icon: TicketPercent,   webinarCapability: 'manage_registrations' },
      // Superadmins see the entry; portal leads reach it by URL and the page
      // checks can_grant itself, so nobody else can use it either way.
      { name: 'Portal Access',        path: '/webinar/access',             icon: ShieldCheck,     webinarGrant: true },
    ],
  },
  {
    key: 'event',
    label: 'Event Portal',
    icon: CalendarDays,
    firstPath: '/event/dashboard',
    eventAccess: true,
    links: [
      { name: 'Dashboard', path: '/event/dashboard', icon: LayoutDashboard, eventAccess: true },
      { name: 'Events', path: '/event/events', icon: CalendarDays, eventAccess: true },
      { name: 'Registrations', path: '/event/registrations', icon: FileText, eventCapability: 'manage_registrations' },
      { name: 'Master Sheet', path: '/event/master-sheet', icon: Users, eventCapability: 'manage_registrations' },
      { name: 'Certificates', path: '/event/certificates', icon: Award, eventAccess: true },
      { name: 'Coupons', path: '/event/coupons', icon: TicketPercent, eventCapability: 'manage_registrations' },
      { name: 'Portal Access', path: '/event/access', icon: ShieldCheck, eventGrant: true },
    ],
  },
  {
    key: 'workshop',
    label: 'Workshop Portal',
    icon: Mic,
    firstPath: '/workshop/dashboard',
    workshopAccess: true,
    links: [
      { name: 'Dashboard', path: '/workshop/dashboard', icon: LayoutDashboard, workshopAccess: true },
      { name: 'Workshops', path: '/workshop/sessions', icon: CalendarDays, workshopAccess: true },
      { name: 'Registrations', path: '/workshop/registrations', icon: FileText, workshopCapability: 'manage_registrations' },
      { name: 'Master Sheet', path: '/workshop/master-sheet', icon: Users, workshopCapability: 'manage_registrations' },
      { name: 'Certificates', path: '/workshop/certificates', icon: Award, workshopAccess: true },
      { name: 'Coupons', path: '/workshop/coupons', icon: TicketPercent, workshopCapability: 'manage_registrations' },
      { name: 'Portal Access', path: '/workshop/access', icon: ShieldCheck, workshopGrant: true },
    ],
  },
  {
    key: 'wordpress',
    label: 'Articles & Reports',
    icon: Globe,
    firstPath: '/wordpress/posts',
    contentAccess: true,   // superuser + content writers/leads (proxy enforces draft-only)
    links: [
      { name: 'Posts',              path: '/wordpress/posts',      icon: FileText,         articleCapability: 'view_own' },
      { name: 'Highlights',         path: '/wordpress/highlights', icon: Star,             articleCapability: 'highlights' },
      { name: 'Ads',                path: '/wordpress/ads',        icon: ImageIcon,       articleCapability: 'ads' },
      { name: 'Pages',              path: '/wordpress/pages',      icon: File,             articleCapability: 'pages' },
      { name: 'Media',              path: '/wordpress/media',      icon: Image,            articleCapability: 'media' },
      { name: 'Categories & Tags',  path: '/wordpress/taxonomies', icon: Tag,              articleCapability: 'taxonomies' },
      { name: 'Comments',           path: '/wordpress/comments',   icon: MessageSquare,    articleCapability: 'comments' },
      { name: 'Authors',            path: '/wordpress/users',      icon: Users,            articleCapability: 'authors' },
      { name: 'Website Navigation', path: '/wordpress/navigation', icon: LayoutGrid,       articleCapability: 'navigation' },
      { name: 'Blog Menu',          path: '/wordpress/blog-menu',  icon: ListTree,         articleCapability: 'blog_menu' },
      { name: 'Portal Access',      path: '/wordpress/access',     icon: ShieldCheck,      manageArticlesOnly: true },
    ],
  },
  {
    key: 'nimble',
    label: 'Watchdog',
    icon: Radar,
    firstPath: '/nimble/monitor',
    nimbleAccess: true,   // Nimble-department members + leads + org-wide staff + superusers
    links: [
      { name: 'Watchdog', path: '/nimble/monitor', icon: Radar, nimbleAccess: true },
    ],
  },
  {
    key: 'mail',
    label: 'TIES Mail',
    icon: Mail,
    firstPath: '/mail',
    mailAccess: true,     // anyone a superadmin has given a mailbox (+ superadmins)
    links: [
      { name: 'Mailbox', path: '/mail', icon: Mail, mailAccess: true },
      { name: 'Manage mailboxes', path: '/mail/admin', icon: Shield, superuserOnly: true },
    ],
  },
  {
    key: 'content-calendar',
    label: 'Content Calendar',
    icon: CalendarDays,
    firstPath: '/content/calendar',
    // NOTE: `calendarAccess`, not `contentAccess` — the latter already means
    // "may write WordPress articles" on the Articles portal above.
    calendarAccess: true,
    links: [
      { name: 'Calendar', path: '/content/calendar', icon: CalendarDays, calendarAccess: true },
      { name: 'Workload', path: '/content/calendar?view=workload', icon: BarChart3, calendarAccess: true },
      { name: 'Social Publishing', path: '/content/social', icon: Video, perms: [], superuserOnly: true },
      { name: 'Notifications', path: '/content/notifications', icon: Bell, perms: [], superuserOnly: true },
      // Superusers (and the Content lead, by URL) grant who may edit the board.
      { name: 'Portal Access', path: '/content/access', icon: ShieldCheck, perms: [], superuserOnly: true },
    ],
  },
  {
    key: 'certificates',
    label: 'Certificates & Email',
    icon: Award,
    firstPath: '/certificates/templates',
    perms: null,
    links: [
      { name: 'Certificate Templates', path: '/certificates/templates', icon: Award,   perms: [] },
      { name: 'Generated Files',       path: '/certificates/generated', icon: History, perms: [] },
      { name: 'Email Templates',       path: '/accounts/email-templates', icon: Mail,      perms: [], superuserOnly: true },
      { name: 'Mail Automation',       path: '/accounts/mail-automation', icon: Megaphone, perms: [], superuserOnly: true },
    ],
  },
  {
    key: 'technical',
    label: 'Technical',
    icon: Server,
    firstPath: '/technical',
    developerOnly: true,
    links: [
      { name: 'Infrastructure', path: '/technical', icon: Server, developerOnly: true },
    ],
  },
  {
    key: 'accounts',
    label: 'Users & Permissions',
    icon: Shield,
    firstPath: '/accounts/settings',
    // Visible to superusers OR anyone with delegation capability
    perms: ['can_delegate_permissions'],
    links: [
      { name: 'User Management', path: '/accounts/users',           icon: Users,     perms: [],                          superuserOnly: true },
      { name: 'Permissions',     path: '/accounts/permissions',     icon: Shield,    perms: ['can_delegate_permissions'] },
      { name: 'Email Templates', path: '/accounts/email-templates', icon: Mail,      perms: [],                          superuserOnly: true },
      // Which design every automatic document uses. Superadmin only: a
      // certificate lands in somebody's permanent professional record.
      { name: 'Certificate Automation', path: '/accounts/certificate-automation', icon: ShieldCheck, perms: [], superuserOnly: true },
      { name: 'Profile',         path: '/accounts/settings',       icon: UserCheck, perms: [] },
    ],
  },
];

/* The brand lockup: ".ties" in the saffron gradient, a hairline rule, then "HQ".
   Kept local to the sidebar rather than folded into <Wordmark>, which is the
   full ".tiesverse" mark used on login and signup and must not change. */
function SidebarBrand() {
  return (
    <span className="pnav-brand" aria-label="Tiesverse HQ">
      <span className="pnav-brand-ties">.ties</span>
      <span className="pnav-brand-extra">
        <span className="pnav-brand-sep" aria-hidden="true" />
        <span className="pnav-brand-hq">HQ</span>
      </span>
    </span>
  );
}

/* Who is signed in, pinned to the bottom of the card.
   It lives here rather than in the topbar because this is the one place that
   never scrolls away, and because the topbar had it reduced to a bare avatar
   with no name — a row of unlabelled circles reads as decoration. */
function ProfileCard({ collapsed, onNavigate }) {
  const { user, profile, logoutUser } = useContext(AuthContext);
  const { theme, toggleTheme } = useContext(ThemeContext);
  const { member } = useMe();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState('');
  const box = useRef(null);

  // Any click elsewhere, or Escape, puts the menu away.
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (!box.current?.contains(e.target)) setOpen(false); };
    const key = (e) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', away);
    window.addEventListener('keydown', key);
    return () => {
      document.removeEventListener('mousedown', away);
      window.removeEventListener('keydown', key);
    };
  }, [open]);

  const displayName = profile?.display_name || user?.username || 'Admin';
  const role = (member?.role_offered || '').trim();
  const initials = displayName.split(/\s+/).filter(Boolean).slice(0, 2)
    .map((p) => p[0]?.toUpperCase()).join('') || 'TV';

  const go = (path) => { setOpen(false); onNavigate?.(); navigate(path); };
  const handleLogout = async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    setLogoutError('');
    if (!await logoutUser()) {
      setLogoutError('Could not end your session. Check your connection and try again.');
      setLoggingOut(false);
    }
  };

  return (
    <div className="pnav-profile-wrap" ref={box}>
      {open && (
        <div className="pnav-profile-pop" role="menu">
          <button type="button" onClick={() => go('/accounts/settings')}>
            <UserCheck size={15} /> Account settings
          </button>
          <button type="button" onClick={() => { toggleTheme(); setOpen(false); }}>
            {theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
            {theme === 'dark' ? 'Light appearance' : 'Dark appearance'}
          </button>
          <span className="pnav-pop-div" />
          {logoutError && <p role="alert" className="pnav-logout-error">{logoutError}</p>}
          <button type="button" className="is-danger" onClick={handleLogout} disabled={loggingOut}>
            <LogOut size={15} /> {loggingOut ? 'Signing out…' : 'Log out'}
          </button>
        </div>
      )}
      <button type="button" className={`pnav-profile ${open ? 'is-open' : ''}`}
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu" aria-expanded={open}
        title={collapsed ? `${displayName}${role ? ` · ${role}` : ''}` : 'Account'}>
        {profile?.avatar_url
          ? <img className="pnav-avatar" src={profile.avatar_url} alt="" />
          : <span className="pnav-avatar pnav-avatar-fallback">{initials}</span>}
        <span className="pnav-profile-info">
          <span className="pnav-profile-name">{displayName}</span>
          {role && <span className="pnav-profile-role">{role}</span>}
        </span>
        <ChevronDown size={15} className="pnav-profile-chev" />
      </button>
    </div>
  );
}

const Sidebar = ({ activePortal, isOpen, onClose, onOpenPalette }) => {
  const { hasAnyPermission, isSuperuser } = usePermissions();
  const { isMember, isLead, isAdvisory, isDeveloper, scope, articleCapabilities, canManageArticles, nimbleAccess, mailAccess, contentAccess, financeAccess, blogAccess, webinarAccess, workshopAccess, eventAccess, webinarCanGrant, workshopCanGrant, eventCanGrant } = useMe();
  // Content writers/leads (or superusers) may see Articles & Reports.
  const hasArticleAccess = isSuperuser || articleCapabilities.length > 0 || canManageArticles;
  // Nimble-department members (or superusers/org-wide staff) may see Nimble Monitor.
  const hasNimbleAccess = isSuperuser || nimbleAccess === 'full';
  const hasMailAccess = isSuperuser || mailAccess === 'admin' || mailAccess === 'user';
  const hasCalendarAccess = isSuperuser || contentAccess === 'full' || contentAccess === 'member' || contentAccess === 'assignee';
  // Money: advisory, the Finance department, or a superadmin. Explicitly NOT
  // team leads, HR, or ordinary members.
  const hasFinanceAccess = isSuperuser || ['admin', 'finance', 'advisory'].includes(financeAccess);
  /* The webinar portal, decided by the same capabilities the webinar API
     enforces rather than by Django model permissions.
     Those are two different systems, and they disagreed: the webinar lead of
     the department had every capability the API recognises and still could not
     see the menu item, because nobody had separately ticked
     view_eventregistration for her. Anyone the API lets in now sees the menu. */
  const webinarCaps = Array.isArray(webinarAccess) ? webinarAccess : [];
  const hasWebinarAccess = isSuperuser || webinarCaps.length > 0;
  const hasWorkshopAccess = isSuperuser || (Array.isArray(workshopAccess) && workshopAccess.length > 0);
  const hasEventAccess = isSuperuser || (Array.isArray(eventAccess) && eventAccess.length > 0);

  // Which portal folder is expanded. Follows the current page by default, but the
  // user can freely open/collapse any folder by clicking its header.
  const [expandedKey, setExpandedKey] = useState(activePortal);
  // When navigation changes the active portal, open that folder.
  useEffect(() => { setExpandedKey(activePortal); }, [activePortal]);

  /* Collapsed to an icon rail. Remembered, because it is a workspace
     preference rather than a per-visit choice. Never applied on mobile, where
     the sidebar is a drawer and a rail would leave nothing to tap. */
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem('tv-sidebar-collapsed') === '1'; } catch { return false; }
  });
  useEffect(() => {
    try { localStorage.setItem('tv-sidebar-collapsed', collapsed ? '1' : '0'); } catch { /* private mode */ }
  }, [collapsed]);

  /* While collapsed a portal's links appear in a flyout on hover, since the
     inline tree has nowhere to live. Positioned in fixed coordinates from the
     hovered row so it cannot be clipped by the sidebar's own overflow. */
  const [flyout, setFlyout] = useState(null);   // { key, top }
  const closeTimer = useRef(null);
  const openFlyout = (key, el) => {
    if (!collapsed) return;
    clearTimeout(closeTimer.current);
    const r = el.getBoundingClientRect();
    setFlyout({ key, top: r.top });
  };
  const scheduleCloseFlyout = () => {
    clearTimeout(closeTimer.current);
    closeTimer.current = setTimeout(() => setFlyout(null), 140);
  };
  useEffect(() => () => clearTimeout(closeTimer.current), []);
  useEffect(() => { if (!collapsed) setFlyout(null); }, [collapsed]);

  const isPortalVisible = (portal) => {
    // `hidden` is a listing decision, not a permission one: the portal is simply
    // not shown in the nav. Access is unchanged — its routes and the command
    // palette still work for anyone who could reach them before.
    if (portal.hidden) return false;
    if (portal.everyone) return true;   // open to every authenticated member
    if (portal.developerOnly) return isDeveloper;
    if (portal.memberOnly) return isMember;
    if (portal.contentAccess) return hasArticleAccess;
    if (portal.nimbleAccess) return hasNimbleAccess;
    if (portal.mailAccess) return hasMailAccess;
    if (portal.calendarAccess) return hasCalendarAccess;
    if (portal.financeAccess) return hasFinanceAccess;
    if (portal.webinarAccess) return hasWebinarAccess;
    if (portal.workshopAccess) return hasWorkshopAccess;
    if (portal.eventAccess) return hasEventAccess;
    if (portal.advisoryOnly) return isSuperuser || isAdvisory;
    if (portal.advisoryOrLead) return isSuperuser || isAdvisory || isLead;
    if (portal.perms === null) return isSuperuser;
    return isSuperuser || hasAnyPermission(portal.perms);
  };

  const isLinkVisible = (link) => {
    if (link.articleCapability) return isSuperuser || articleCapabilities.includes(link.articleCapability) ||
      (link.articleCapability === 'view_own' && articleCapabilities.includes('view_all'));
    if (link.webinarCapability) return isSuperuser || webinarAccess?.includes(link.webinarCapability);
    if (link.workshopCapability) return isSuperuser || workshopAccess?.includes(link.workshopCapability);
    if (link.eventCapability) return isSuperuser || eventAccess?.includes(link.eventCapability);
    if (link.webinarGrant) return isSuperuser || webinarCanGrant;
    if (link.workshopGrant) return isSuperuser || workshopCanGrant;
    if (link.eventGrant) return isSuperuser || eventCanGrant;
    if (link.developerOnly) return isDeveloper;
    if (link.contentAccess) return hasArticleAccess;
    if (link.manageArticlesOnly) return canManageArticles;
    if (link.nimbleAccess) return hasNimbleAccess;
    if (link.mailAccess) return hasMailAccess;
    if (link.calendarAccess) return hasCalendarAccess;
    if (link.financeAccess) return hasFinanceAccess;
    if (link.webinarAccess) return hasWebinarAccess;
    if (link.workshopAccess) return hasWorkshopAccess;
    if (link.eventAccess) return hasEventAccess;
    if (link.superuserOnly) return isSuperuser;
    // Blogs: Advisory, or a member an admin has granted (server-decided tier).
    if (link.blog) return isSuperuser || (blogAccess && blogAccess !== 'none');
    if (link.advisoryOnly) return isSuperuser || isAdvisory;
    if (link.advisoryOrLead) return isSuperuser || isAdvisory || isLead;
    if (link.scopeAll) return isSuperuser || scope === 'all';
    return (link.perms || []).length === 0 || isSuperuser || hasAnyPermission(link.perms);
  };


  return (
    <>
      {isOpen && (
        <button
          type="button"
          aria-label="Close menu"
          className="portal-sidebar-backdrop"
          onClick={onClose}
        />
      )}
      <aside className={`portal-sidebar ${isOpen ? 'is-open' : ''} ${collapsed ? 'is-collapsed' : ''}`}>
        <div className="portal-sidebar-brand">
          <Link
            to={HOME_PATH}
            onClick={onClose}
            aria-label="Go to dashboard (home)"
            className="pnav-brand-link"
          >
            <SidebarBrand />
          </Link>
          {/* Collapse on desktop; the same corner closes the drawer on mobile,
              so one control does the job the layout calls for at that width. */}
          <button
            type="button"
            className="pnav-collapse"
            onClick={() => setCollapsed((v) => !v)}
            aria-label={collapsed ? 'Expand navigation' : 'Collapse navigation'}
            title={collapsed ? 'Expand' : 'Collapse'}
          >
            <ChevronLeft size={16} strokeWidth={2.2} />
          </button>
          <button
            type="button"
            className="portal-sidebar-close"
            onClick={onClose}
            aria-label="Close navigation"
          >
            <X size={20} />
          </button>
        </div>

        {/* Opens the ⌘K palette — the search that already exists, rather than a
            second one that would search the same pages differently. */}
        <button type="button" className="pnav-search" onClick={onOpenPalette}
          aria-label="Search (Command K)">
          <Search size={16} strokeWidth={2} />
          <span className="pnav-search-txt">Search</span>
          <span className="pnav-kbd">⌘</span>
          <span className="pnav-kbd">K</span>
        </button>

        <nav className="portal-sidebar-nav custom-scrollbar" aria-label="Main navigation">
          <span className="pnav-section-label">Main</span>
          {/* Persistent Home — always one click back to the main dashboard. */}
          <NavLink
            to={HOME_PATH}
            onClick={onClose}
            className={({ isActive }) => `portal-nav-header ${isActive ? 'is-active' : ''}`}
            title="Home"
          >
            <Home size={18} strokeWidth={1.9} />
            <span className="pnav-lbl">Home</span>
          </NavLink>

          {portals.filter(isPortalVisible).map((portal) => {
            const PortalIcon = portal.icon;
            const isOnPortal = activePortal === portal.key;   // current page belongs here
            const isExpanded = !collapsed && expandedKey === portal.key;
            const visibleLinks = portal.links.filter(isLinkVisible);
            // A portal with one link is a destination, not a folder — going
            // through a chevron to reach a single page is a wasted click.
            const single = visibleLinks.length === 1 ? visibleLinks[0] : null;

            return (
              <div key={portal.key} className="portal-nav-section"
                onMouseEnter={(e) => visibleLinks.length > 1
                  && openFlyout(portal.key, e.currentTarget)}
                onMouseLeave={scheduleCloseFlyout}>
                {single ? (
                  <NavLink
                    to={single.path}
                    onClick={onClose}
                    className={({ isActive }) => `portal-nav-header ${isActive || isOnPortal ? 'is-active' : ''}`}
                    title={portal.label}
                  >
                    <PortalIcon size={18} strokeWidth={1.9} />
                    <span className="pnav-lbl">{portal.label}</span>
                  </NavLink>
                ) : (
                  <button
                    type="button"
                    className={`portal-nav-header ${isOnPortal ? 'is-active' : ''} ${isExpanded ? 'is-expanded' : ''}`}
                    onClick={() => setExpandedKey((k) => (k === portal.key ? null : portal.key))}
                    aria-expanded={isExpanded}
                    title={portal.label}
                  >
                    <PortalIcon size={18} strokeWidth={1.9} />
                    <span className="pnav-lbl">{portal.label}</span>
                    <ChevronDown size={14} className="portal-nav-chevron" />
                  </button>
                )}

                {isExpanded && (
                  <div className="portal-nav-links">
                    {visibleLinks.map((link) => {
                      const LinkIcon = link.icon;
                      return (
                        <NavLink
                          to={link.path}
                          key={link.path}
                          onClick={onClose}
                          className={({ isActive: linkActive }) =>
                            `portal-sidebar-link ${linkActive ? 'is-active' : ''}`
                          }
                        >
                          <span className="pnav-link-inner">
                            <LinkIcon size={15} strokeWidth={1.8} />
                            <span>{link.name}</span>
                          </span>
                        </NavLink>
                      );
                    })}
                  </div>
                )}

                {/* Collapsed: the same links, hung beside the rail. */}
                {collapsed && flyout?.key === portal.key && visibleLinks.length > 1 && (
                  <div className="pnav-flyout" style={{ top: flyout.top }}
                    onMouseEnter={() => clearTimeout(closeTimer.current)}
                    onMouseLeave={scheduleCloseFlyout}>
                    <span className="pnav-flyout-head">{portal.label}</span>
                    {visibleLinks.map((link) => {
                      const LinkIcon = link.icon;
                      return (
                        <NavLink
                          to={link.path}
                          key={link.path}
                          onClick={() => { setFlyout(null); onClose?.(); }}
                          className={({ isActive: a }) => `pnav-flyout-item ${a ? 'is-active' : ''}`}
                        >
                          <LinkIcon size={15} strokeWidth={1.8} />
                          <span>{link.name}</span>
                        </NavLink>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </nav>

        <ProfileCard collapsed={collapsed} onNavigate={onClose} />
      </aside>
    </>
  );
};

export default Sidebar;
