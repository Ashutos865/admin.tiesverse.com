import { Suspense } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import { PermissionProvider } from './context/PermissionContext';
import { MeProvider, useMe } from './context/MeContext';
import { ThemeProvider } from './context/ThemeContext';
import ProtectedRoute from './components/layout/ProtectedRoute';
import DarkReaderGuard from './components/DarkReaderGuard';
import ChunkErrorBoundary from './components/ChunkErrorBoundary';
import PublicFormRedirect from './components/PublicFormRedirect';
// Use a resilient lazy(): if a route chunk 404s after a new deploy (stale
// index.html referencing an old hash), it retries once then hard-reloads so the
// user gets fresh chunks instead of a blank page. Aliased to `lazy` so the
// existing lazy(() => import(...)) calls below all get this behaviour.
import lazyWithReload from './lib/lazyWithReload';
const lazy = lazyWithReload;

// Route pages are lazy-loaded (code-split) so first-load pages like /login and
// /signup only download their own small chunk instead of the whole admin app.
// Each route renders the same component as before; it is just fetched on demand.
const AdminLayout = lazy(() => import('./components/layout/AdminLayout'));

// Auth & Accounts
const Login = lazy(() => import('./pages/Login'));
const ForgotPassword = lazy(() => import('./pages/ForgotPassword'));
const ResetPassword = lazy(() => import('./pages/ResetPassword'));
const UserManagement = lazy(() => import('./pages/Accounts/UserManagement'));
const PermissionsManagement = lazy(() => import('./pages/Accounts/PermissionsManagement'));
const CertificateAutomation = lazy(() => import('./pages/Accounts/CertificateAutomation'));
const ProfileSettings = lazy(() => import('./pages/Accounts/ProfileSettings'));
const EmailTemplates = lazy(() => import('./pages/Accounts/EmailTemplates'));
const MailAutomation = lazy(() => import('./pages/Accounts/MailAutomation'));

// Dashboards
const TiesverseDashboard = lazy(() => import('./pages/Tiesverse/TiesverseDashboard'));
const VisitorAnalytics = lazy(() => import('./pages/Tiesverse/VisitorAnalytics'));
const CareerDashboard = lazy(() => import('./pages/Career/CareerDashboard'));
const WebinarDashboard = lazy(() => import('./pages/Webinar/WebinarDashboard'));
const WebinarTaskTracker = lazy(() => import('./pages/Webinar/WebinarTaskTracker.jsx'));
const Registrations = lazy(() => import('./pages/Webinar/Registrations.jsx'));
const Coupons = lazy(() => import('./pages/Webinar/Coupons.jsx'));
const MasterSheet = lazy(() => import('./pages/Webinar/MasterSheet.jsx'));
const WebinarCertificates = lazy(() => import('./pages/Webinar/Certificates.jsx'));
const Subscribers = lazy(() => import('./pages/Tiesverse/Subscribers.jsx'));
const PortalAccess = lazy(() => import('./pages/Webinar/PortalAccess.jsx'));

// Tiesverse
const EventsManagement = lazy(() => import('./pages/Tiesverse/EventsManagement'));
const TiesverseAdminPanel = lazy(() => import('./pages/Tiesverse/Admin.jsx'));
const MediaPosts = lazy(() => import('./pages/Tiesverse/MediaPosts.jsx'));
const ResearchPageManager = lazy(() => import('./pages/Tiesverse/ResearchPage.jsx'));
const Blogs = lazy(() => import('./pages/Tiesverse/Blogs.jsx'));
const TechProducts = lazy(() => import('./pages/Tiesverse/TechProducts.jsx'));
const Brands = lazy(() => import('./pages/Tiesverse/Brands.jsx'));
const WebsiteImages = lazy(() => import('./pages/Tiesverse/WebsiteImages.jsx'));
const Podcasts = lazy(() => import('./pages/Tiesverse/Podcasts.jsx'));
const ContactMessages = lazy(() => import('./pages/Tiesverse/ContactMessages.jsx'));
const TalentPool = lazy(() => import('./pages/Tiesverse/TalentPool.jsx'));
const DataApi = lazy(() => import('./pages/Tiesverse/DataApi.jsx'));
const RsvpGuests = lazy(() => import('./pages/Tiesverse/RsvpGuests.jsx'));

// Career
const CareerAdmin = lazy(() => import('./pages/Career/Admin.jsx'));
const CareerPortalAccess = lazy(() => import('./pages/Career/PortalAccess.jsx'));
const OnboardingManagement = lazy(() => import('./pages/Career/OnboardingManagement.jsx'));
const HRDepartments = lazy(() => import('./pages/Career/HRDepartments.jsx'));
const CertificatesMatrix = lazy(() => import('./pages/Career/CertificatesMatrix.jsx'));
const TeamDirectory = lazy(() => import('./pages/Career/TeamDirectory.jsx'));
const MasterDirectory = lazy(() => import('./pages/Career/MasterDirectory.jsx'));
const CrewIdentity = lazy(() => import('./pages/Career/CrewIdentity.jsx'));
const AttendancePage = lazy(() => import('./pages/Career/AttendancePage.jsx'));
const LeavePage = lazy(() => import('./pages/Career/LeavePage.jsx'));
const OffboardingPage = lazy(() => import('./pages/Career/OffboardingPage.jsx'));
const TenurePage = lazy(() => import('./pages/Career/TenurePage.jsx'));
const AssetsPage = lazy(() => import('./pages/Career/AssetsPage.jsx'));
const TasksPage = lazy(() => import('./pages/Career/TasksPage.jsx'));
const ProjectsPage = lazy(() => import('./pages/Career/ProjectsPage.jsx'));
const ProjectDetail = lazy(() => import('./pages/Career/ProjectDetail.jsx'));

// Learn Portal
const LearnDashboard = lazy(() => import('./pages/Learn/LearnDashboard.jsx'));
const LearnProgram = lazy(() => import('./pages/Learn/LearnProgram.jsx'));
const CourseCatalog = lazy(() => import('./pages/Learn/CourseCatalog.jsx'));
const CoursePlayer = lazy(() => import('./pages/Learn/CoursePlayer.jsx'));
const LearnCertificates = lazy(() => import('./pages/Learn/LearnCertificates.jsx'));
const LearnLeaderboard = lazy(() => import('./pages/Learn/LearnLeaderboard.jsx'));
const ManageLearning = lazy(() => import('./pages/Learn/ManageLearning.jsx'));

// TIES Docs
const TiesDocs = lazy(() => import('./pages/Docs/TiesDocs.jsx'));
// Nimble Monitor
const NimbleMonitor = lazy(() => import('./pages/Nimble/NimbleMonitor.jsx'));

// TIES Mail
const MailApp = lazy(() => import('./pages/Mail/MailApp.jsx'));
const MailAdmin = lazy(() => import('./pages/Mail/MailAdmin.jsx'));

// Content Calendar
const ContentCalendar = lazy(() => import('./pages/Content/ContentCalendar.jsx'));
const SocialPublishing = lazy(() => import('./pages/Content/SocialPublishing.jsx'));

// Finance (advisory / finance / superadmin only)
const FinancePage = lazy(() => import('./pages/Finance/FinancePage.jsx'));
const MyWork = lazy(() => import('./pages/MyWork/MyWork.jsx'));
const AdvisoryPanel = lazy(() => import('./pages/Advisory/AdvisoryPanel.jsx'));
const TechnicalDashboard = lazy(() => import('./pages/Technical/TechnicalDashboard.jsx'));
const PoliciesPage = lazy(() => import('./pages/Career/PoliciesPage.jsx'));
const HelpCenter = lazy(() => import('./pages/Help/HelpCenter.jsx'));
const SignupApprovals = lazy(() => import('./pages/Career/SignupApprovals.jsx'));
const PublicSignup = lazy(() => import('./pages/Signup/PublicSignup.jsx'));

// Forms (custom form builder)
const FormsListPage = lazy(() => import('./pages/Forms/FormsListPage.jsx'));
const FormBuilder = lazy(() => import('./pages/Forms/FormBuilder.jsx'));
const FormFillPage = lazy(() => import('./pages/Forms/FormFillPage.jsx'));
const FormResponsesPage = lazy(() => import('./pages/Forms/FormResponsesPage.jsx'));

// Certificate Generator
const PushNotifications = lazy(() => import('./pages/Content/PushNotifications.jsx'));
const ContentPortalAccess = lazy(() => import('./pages/Content/PortalAccess.jsx'));
const CertificateTemplates = lazy(() => import('./pages/Certificates/CertificateTemplates.jsx'));
const CertificateEditor = lazy(() => import('./pages/Certificates/CertificateEditor.jsx'));
const CertificateGenerate = lazy(() => import('./pages/Certificates/CertificateGenerate.jsx'));
const GeneratedCertificates = lazy(() => import('./pages/Certificates/GeneratedCertificates.jsx'));
const HROperations = lazy(() => import('./pages/HR/HRPortal.jsx'));
const CandidateDocuments = lazy(() => import('./pages/HR/CandidateDocuments.jsx'));

// Webinar (named exports need a small default-wrapper for React.lazy)
const ManagingList = lazy(() => import('./pages/Webinar/index.jsx').then(m => ({ default: m.ManagingList })));
const UserSubmissionsReview = lazy(() => import('./pages/Webinar/index.jsx').then(m => ({ default: m.UserSubmissionsReview })));
const WebinarsWorkshops = lazy(() => import('./pages/Webinar/WebinarsWorkshops.jsx'));
const Speakers = lazy(() => import('./pages/Webinar/Speakers.jsx'));

// Articles & Reports (WordPress) Portal
const WPPosts = lazy(() => import('./pages/WordPress/Posts.jsx'));
const WPPortalAccess = lazy(() => import('./pages/WordPress/PortalAccess.jsx'));
const SiteNavManager = lazy(() => import('./pages/WordPress/SiteNavManager.jsx'));
const SiteMenuManager = lazy(() => import('./pages/WordPress/SiteMenuManager.jsx'));
const WPMedia = lazy(() => import('./pages/WordPress/MediaLibrary.jsx'));
const WPTaxonomies = lazy(() => import('./pages/WordPress/Taxonomies.jsx'));
const WPComments = lazy(() => import('./pages/WordPress/CommentsManager.jsx'));
const WPAuthors = lazy(() => import('./pages/WordPress/Authors.jsx'));
const WPHighlights = lazy(() => import('./pages/WordPress/Highlights.jsx'));
const WPAds = lazy(() => import('./pages/WordPress/Ads.jsx'));

// Lightweight fallback shown while a route chunk is fetched.
const RouteFallback = () => (
  <div style={{ minHeight: '60vh', display: 'grid', placeItems: 'center', color: 'var(--text-muted)' }}>
    <div style={{ width: 26, height: 26, border: '3px solid var(--outline-variant)', borderTopColor: 'var(--primary)', borderRadius: '50%', animation: 'route-spin 0.7s linear infinite' }} />
    <style>{'@keyframes route-spin{to{transform:rotate(360deg)}}'}</style>
  </div>
);

function EventPortalGate({ kind, capability = 'view', children }) {
  const { me, loading } = useMe();
  if (loading || !me) return <RouteFallback />;
  const caps = kind === 'workshop' ? me.workshop_access : kind === 'event' ? me.event_access : me.webinar_access;
  if (!Array.isArray(caps) || !caps.includes(capability)) {
    return <div role="alert" style={{ padding: 32 }}>You do not have access to the {kind} portal.</div>;
  }
  return children;
}

function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <PermissionProvider>
          <MeProvider>
          <Router>
          <DarkReaderGuard />
          <ChunkErrorBoundary>
          <Suspense fallback={<RouteFallback />}>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route path="/signup/:hash" element={<PublicSignup />} />
            {/* The public form RENDERERS are deliberately not imported here
                any more — the admin bundle should not be able to draw a public
                form at all, only point at the host that does.

                Public forms belong on forms.tiesverse.com. On the ADMIN host
                these sit behind login: an applicant must never end up filling
                a form here, and a signed-in reviewer opening the link should
                land on the real thing rather than a copy served from the
                wrong domain. ProtectedRoute sends anyone else to /login
                first, and the redirect runs once they are through. */}
            <Route path="/f/:token"
                   element={<ProtectedRoute><PublicFormRedirect /></ProtectedRoute>} />
            <Route path="/f/:token/edit/:editToken"
                   element={<ProtectedRoute><PublicFormRedirect edit /></ProtectedRoute>} />
            <Route path="/forgot-password" element={<ForgotPassword />} />
            <Route path="/reset-password" element={<ResetPassword />} />
            <Route path="/candidate-documents/:token" element={<CandidateDocuments />} />
            <Route path="/" element={<Navigate to="/tiesverse/dashboard" replace />} />

            <Route element={
              <ProtectedRoute>
                <AdminLayout />
              </ProtectedRoute>
            }>
              {/* My Work — member self-service */}
              <Route path="/me/attendance" element={<MyWork tab="attendance" />} />
              <Route path="/me/leave" element={<MyWork tab="leave" />} />
              <Route path="/me/offboarding" element={<MyWork tab="offboarding" />} />
              <Route path="/me/tasks" element={<MyWork tab="tasks" />} />
              <Route path="/me/assets" element={<MyWork tab="assets" />} />
              <Route path="/me/profile" element={<MyWork tab="profile" />} />

              {/* Learn Portal Routes */}
              <Route path="/learn/dashboard" element={<LearnDashboard />} />
              <Route path="/learn/program" element={<LearnProgram />} />
              <Route path="/learn/courses" element={<CourseCatalog />} />
              <Route path="/learn/courses/:id" element={<CoursePlayer />} />
              <Route path="/learn/certificates" element={<LearnCertificates />} />
              <Route path="/learn/leaderboard" element={<LearnLeaderboard />} />
              <Route path="/learn/manage" element={<ManageLearning />} />

              {/* TIES Docs Route */}
              <Route path="/docs" element={<TiesDocs />} />
              <Route path="/nimble/monitor" element={<NimbleMonitor />} />
              <Route path="/mail" element={<MailApp />} />
              <Route path="/mail/admin" element={<MailAdmin />} />
              <Route path="/content/calendar" element={<ContentCalendar />} />
              <Route path="/content/social" element={<SocialPublishing />} />
              <Route path="/advisory/finance" element={<FinancePage />} />

              {/* Accounts Routes */}
              <Route path="/accounts/users" element={<UserManagement />} />
              <Route path="/accounts/permissions" element={<PermissionsManagement />} />
              <Route path="/accounts/certificate-automation" element={<CertificateAutomation />} />
              <Route path="/accounts/email-templates" element={<EmailTemplates />} />
              <Route path="/accounts/mail-automation" element={<MailAutomation />} />
              <Route path="/accounts/settings" element={<ProfileSettings />} />

              {/* Dashboard Routes */}
              <Route path="/tiesverse/dashboard" element={<TiesverseDashboard />} />
              <Route path="/tiesverse/visitor-analytics" element={<VisitorAnalytics />} />
              <Route path="/career/dashboard" element={<CareerDashboard />} />
              <Route path="/webinar/dashboard" element={<EventPortalGate kind="webinar"><WebinarDashboard /></EventPortalGate>} />
              <Route path="/workshop/dashboard" element={<EventPortalGate kind="workshop"><WebinarDashboard portalKind="workshop" /></EventPortalGate>} />
              <Route path="/event/dashboard" element={<EventPortalGate kind="event"><WebinarDashboard portalKind="event" /></EventPortalGate>} />

              {/* Tiesverse Routes */}
              <Route path="/tiesverse/events" element={<Navigate to="/event/events" replace />} />
              <Route path="/tiesverse/articles" element={<TiesverseAdminPanel tab="departments" />} />
              <Route path="/tiesverse/departments" element={<Navigate to="/tiesverse/articles" replace />} />
              <Route path="/tiesverse/team_members" element={<TiesverseAdminPanel tab="team_members" />} />
              <Route path="/tiesverse/homepage" element={<Navigate to="/tiesverse/website-images" replace />} />
              <Route path="/tiesverse/media-showcase" element={<MediaPosts />} />
              <Route path="/tiesverse/research-page" element={<ResearchPageManager />} />
              <Route path="/tiesverse/blogs" element={<Blogs />} />
              <Route path="/tiesverse/tech-products" element={<TechProducts />} />
              <Route path="/tiesverse/brands" element={<Brands />} />
              <Route path="/tiesverse/website-images" element={<WebsiteImages />} />
              <Route path="/tiesverse/podcasts" element={<Podcasts />} />
              <Route path="/tiesverse/messages" element={<ContactMessages />} />
              <Route path="/tiesverse/talent-pool" element={<TalentPool />} />
              <Route path="/tiesverse/data-api" element={<DataApi />} />
              <Route path="/tiesverse/rsvp-guests" element={<RsvpGuests />} />

              {/* Career Routes */}
              <Route path="/career/positions" element={<CareerAdmin tab="positions" />} />
              <Route path="/career/applications" element={<CareerAdmin tab="applications" />} />
              <Route path="/career/enrollments" element={<Navigate to="/career/applications" replace />} />
              <Route path="/career/offers" element={<CareerAdmin tab="offers" />} />
              <Route path="/career/candidates" element={<Navigate to="/career/applications" replace />} />
              <Route path="/career/form_gates" element={<CareerAdmin tab="form_gates" />} />
              <Route path="/career/onboarding" element={<OnboardingManagement />} />
              <Route path="/career/access" element={<CareerPortalAccess />} />
              {/* Backward-compat redirects → HR Portal */}
              <Route path="/career/team" element={<Navigate to="/hr/team" replace />} />
              <Route path="/career/hr-departments" element={<Navigate to="/hr/departments" replace />} />
              <Route path="/career/attendance" element={<Navigate to="/hr/attendance" replace />} />
              <Route path="/career/leave" element={<Navigate to="/hr/leave" replace />} />
              <Route path="/career/assets" element={<Navigate to="/hr/assets" replace />} />
              <Route path="/career/tasks" element={<Navigate to="/hr/tasks" replace />} />

              {/* HR Portal Routes */}
              <Route path="/hr/operations" element={<HROperations section="dashboard" />} />
              <Route path="/hr/operations/recruitment" element={<HROperations section="recruitment" />} />
              <Route path="/hr/operations/internships" element={<HROperations section="internships" />} />
              <Route path="/hr/operations/certificates" element={<HROperations section="certificates" />} />
              <Route path="/hr/operations/offers" element={<HROperations section="offers" />} />
              <Route path="/hr/operations/policies" element={<HROperations section="policies" />} />
              <Route path="/hr/operations/mail-templates" element={<HROperations section="mail-templates" />} />
              <Route path="/hr/directory" element={<MasterDirectory />} />
              <Route path="/hr/team" element={<TeamDirectory />} />
              <Route path="/hr/crew-identity" element={<CrewIdentity />} />
              <Route path="/hr/departments" element={<HRDepartments />} />
              <Route path="/hr/certificates" element={<CertificatesMatrix />} />
              <Route path="/hr/attendance" element={<AttendancePage />} />
              <Route path="/hr/leave" element={<LeavePage />} />
              <Route path="/hr/offboarding" element={<OffboardingPage />} />
              <Route path="/hr/tenure" element={<TenurePage />} />
              <Route path="/hr/assets" element={<AssetsPage />} />
              <Route path="/hr/tasks" element={<TasksPage />} />
              <Route path="/projects" element={<ProjectsPage />} />
              <Route path="/projects/:id" element={<ProjectDetail />} />
              <Route path="/hr/signups" element={<SignupApprovals />} />

              {/* Advisory oversight + weekly updates */}
              <Route path="/advisory" element={<AdvisoryPanel />} />

              {/* Developer / infrastructure dashboard */}
              <Route path="/technical" element={<TechnicalDashboard />} />

              {/* Policies — HR manages at /hr, members read at /me */}
              <Route path="/hr/policies" element={<PoliciesPage />} />
              <Route path="/me/policies" element={<PoliciesPage />} />

              {/* Built-in Help Center (everyone) */}
              <Route path="/help" element={<HelpCenter />} />

              {/* Forms — HR/Advisory build & manage; members fill internal forms */}
              <Route path="/hr/forms" element={<FormsListPage />} />
              <Route path="/hr/forms/:id/edit" element={<FormBuilder />} />
              <Route path="/hr/forms/:id/responses" element={<FormResponsesPage />} />
              <Route path="/forms/:id" element={<FormFillPage />} />

              {/* Certificate Generator Routes */}
              <Route path="/content/notifications" element={<PushNotifications />} />
              <Route path="/content/access" element={<ContentPortalAccess />} />
              <Route path="/certificates/templates" element={<CertificateTemplates />} />
              <Route path="/certificates/templates/:id/editor" element={<CertificateEditor />} />
              <Route path="/certificates/templates/:id/generate" element={<CertificateGenerate />} />
              <Route path="/certificates/generated" element={<GeneratedCertificates />} />

              {/* Webinar Routes */}
              <Route path="/webinar/submissions" element={<ManagingList />} />
              <Route path="/webinar/events" element={<Navigate to="/event/events" replace />} />
              <Route path="/event/events" element={<EventPortalGate kind="event"><EventsManagement /></EventPortalGate>} />
              <Route path="/event/registrations" element={<EventPortalGate kind="event" capability="manage_registrations"><Registrations portalKind="event" /></EventPortalGate>} />
              <Route path="/event/master-sheet" element={<EventPortalGate kind="event" capability="manage_registrations"><MasterSheet portalKind="event" /></EventPortalGate>} />
              <Route path="/event/certificates" element={<EventPortalGate kind="event"><WebinarCertificates portalKind="event" /></EventPortalGate>} />
              <Route path="/event/coupons" element={<EventPortalGate kind="event" capability="manage_registrations"><Coupons portalKind="event" /></EventPortalGate>} />
              <Route path="/event/access" element={<EventPortalGate kind="event"><PortalAccess portalKind="event" /></EventPortalGate>} />
              <Route path="/webinar/calendar" element={<UserSubmissionsReview />} />
              <Route path="/webinar/event_speakers" element={<Speakers />} />
              <Route path="/webinar/webinars-workshops" element={<Navigate to="/webinar/sessions" replace />} />
              <Route path="/webinar/sessions" element={<EventPortalGate kind="webinar"><WebinarsWorkshops portalKind="webinar" /></EventPortalGate>} />
              <Route path="/webinar/tasks" element={<EventPortalGate kind="webinar"><WebinarTaskTracker /></EventPortalGate>} />
              <Route path="/workshop/sessions" element={<EventPortalGate kind="workshop"><WebinarsWorkshops portalKind="workshop" /></EventPortalGate>} />
              <Route path="/workshop/registrations" element={<EventPortalGate kind="workshop" capability="manage_registrations"><Registrations portalKind="workshop" /></EventPortalGate>} />
              <Route path="/workshop/master-sheet" element={<EventPortalGate kind="workshop" capability="manage_registrations"><MasterSheet portalKind="workshop" /></EventPortalGate>} />
              <Route path="/workshop/certificates" element={<EventPortalGate kind="workshop"><WebinarCertificates portalKind="workshop" /></EventPortalGate>} />
              <Route path="/workshop/coupons" element={<EventPortalGate kind="workshop" capability="manage_registrations"><Coupons portalKind="workshop" /></EventPortalGate>} />
              <Route path="/webinar/registrations" element={<EventPortalGate kind="webinar" capability="manage_registrations"><Registrations /></EventPortalGate>} />
              <Route path="/webinar/coupons" element={<EventPortalGate kind="webinar" capability="manage_registrations"><Coupons /></EventPortalGate>} />
              <Route path="/webinar/master-sheet" element={<EventPortalGate kind="webinar" capability="manage_registrations"><MasterSheet /></EventPortalGate>} />
              <Route path="/webinar/certificates" element={<EventPortalGate kind="webinar"><WebinarCertificates /></EventPortalGate>} />
              <Route path="/tiesverse/subscribers" element={<Subscribers />} />
              <Route path="/webinar/subscribers" element={<Subscribers />} />
              <Route path="/webinar/access" element={<EventPortalGate kind="webinar"><PortalAccess /></EventPortalGate>} />
              <Route path="/workshop/access" element={<EventPortalGate kind="workshop"><PortalAccess portalKind="workshop" /></EventPortalGate>} />
              <Route path="/webinar/event_registrations" element={<Navigate to="/webinar/sessions" replace />} />

              {/* Articles & Reports (WordPress) Portal */}
              <Route path="/wordpress" element={<Navigate to="/wordpress/posts" replace />} />
              <Route path="/wordpress/posts" element={<WPPosts type="posts" label="Posts" />} />
              <Route path="/wordpress/access" element={<WPPortalAccess />} />
              <Route path="/wordpress/pages" element={<WPPosts type="pages" label="Pages" />} />
              <Route path="/wordpress/media" element={<WPMedia />} />
              <Route path="/wordpress/taxonomies" element={<WPTaxonomies />} />
              <Route path="/wordpress/comments" element={<WPComments />} />
              <Route path="/wordpress/users" element={<WPAuthors />} />
              <Route path="/wordpress/highlights" element={<WPHighlights />} />
              <Route path="/wordpress/ads" element={<WPAds />} />
              <Route path="/wordpress/navigation" element={<SiteNavManager />} />
              <Route path="/wordpress/blog-menu" element={<SiteMenuManager />} />
            </Route>
          </Routes>
          </Suspense>
          </ChunkErrorBoundary>
        </Router>
          </MeProvider>
      </PermissionProvider>
    </AuthProvider>
    </ThemeProvider>
  );
}

export default App;
