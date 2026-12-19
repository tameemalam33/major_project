import { lazy, Suspense, useEffect, useState } from "react";
import LandingPage, { type Doctor } from "../LandingPage";
import { Button, LoadingState, StatusPanel } from "../components/ui";
import { API_URL } from "../lib/api";
import { navigate, useRoute } from "./navigation";
import { hasOrganizationContext, workspacePath } from "./routes";
import { useAccount } from "./useAccount";
import { PublicLayout, PublicLoading } from "../features/public/PublicLayout";
import "../App.css";

const AuthPage = lazy(() => import("../features/auth/AuthPage"));
const StaffInvitation = lazy(() => import("../features/auth/StaffInvitation"));
const Directory = lazy(() => import("../features/public/Directory"));
const PublicProfile = lazy(() => import("../features/public/PublicProfile"));
const OrganizationApplication = lazy(() => import("../features/public/OrganizationApplication"));
const BookingPage = lazy(() => import("../features/appointments/BookingPage"));
const PatientDashboard = lazy(() => import("../features/patient/PatientDashboard"));
const DoctorDashboard = lazy(() => import("../features/doctors/DoctorDashboard"));
const NurseDashboard = lazy(() => import("../features/nurse/NurseDashboard"));
const ReceptionDashboard = lazy(() => import("../features/reception/ReceptionDashboard"));
const OrganizationDashboard = lazy(() => import("../features/organization/OrganizationDashboard"));
const SuperAdminDashboard = lazy(() => import("../features/superadmin/SuperAdminDashboard"));
const Notifications = lazy(() => import("../features/clinical/Notifications"));
const loadWorkspace = () => import("./Workspace");
const Workspace = lazy(loadWorkspace);

type Theme = "light" | "dark";

function BookingRoute({ doctorId, initialDoctor }: {
  doctorId: number;
  initialDoctor?: Doctor;
}) {
  const [doctor, setDoctor] = useState(initialDoctor);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (initialDoctor) return;
    const controller = new AbortController();
    async function loadDoctor() {
      try {
        const response = await fetch(API_URL + "/public/doctors/" + doctorId + "/", { signal: controller.signal });
        if (!response.ok) throw new Error("This doctor is unavailable for booking.");
        const record = await response.json();
        if (!controller.signal.aborted) setDoctor(record);
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Could not load the doctor.");
      }
    }
    void loadDoctor();
    return () => controller.abort();
  }, [doctorId, attempt, initialDoctor]);

  if (error) return <StatusPanel title="Booking unavailable" error actions={
    <Button variant="outline" onClick={() => { setError(""); setAttempt(previous => previous + 1); }}>Try again</Button>
  }>{error}</StatusPanel>;
  if (!doctor) return <LoadingState label="Loading appointment booking…" />;
  return <BookingPage doctor={doctor}
    onBack={() => navigate(workspacePath("PATIENT", "doctors"))}
    onBookingSuccess={() => navigate(workspacePath("PATIENT", "appointments"), true)} />;
}

export default function App() {
  const route = useRoute();
  const account = useAccount(route.page !== "staff-invitation");
  const [selectedDoctor, setSelectedDoctor] = useState<Doctor>();
  const [passwordUpdated, setPasswordUpdated] = useState(false);
  const [theme, setTheme] = useState<Theme>(() => {
    try { return localStorage.getItem("mediqo-theme") === "dark" ? "dark" : "light"; }
    catch { return "light"; }
  });

  const profile = account.profile;
  const authMode = new URLSearchParams(window.location.search).get("mode");
  const shouldOpenWorkspace = profile && route.page === "sign-in" && authMode !== "reset" && !account.recoveryRequired;
  const defaultPath = profile ? workspacePath(profile.role) : "/";
  const publicDirectoryTitle = route.page === "directory" ? {
    doctors: "Find doctors", hospitals: "Hospitals and clinics", stories: "Healthcare stories",
  }[route.kind] : null;

  useEffect(() => {
    if (route.page === "workspace" || route.page === "book") void loadWorkspace().catch(() => {});
  }, [route.page]);

  useEffect(() => {
    if (account.recovering) {
      document.title = "Reset your password · Mediqo";
      navigate("/sign-in?mode=reset", true);
    } else if (shouldOpenWorkspace) navigate(defaultPath, true);
    else if (route.page === "home") document.title = "Mediqo · Find healthcare";
    else if (route.page === "sign-in") document.title = "Sign in · Mediqo";
    else if (publicDirectoryTitle) document.title = publicDirectoryTitle + " · Mediqo";
    else if (route.page === "organization-apply") document.title = "Organization application · Mediqo";
  }, [shouldOpenWorkspace, defaultPath, account.recovering, route.page, publicDirectoryTitle]);

  function toggleTheme() {
    const next = theme === "light" ? "dark" : "light";
    setTheme(next);
    try { localStorage.setItem("mediqo-theme", next); } catch { /* Preference remains in memory. */ }
  }

  async function handleLogout() {
    setSelectedDoctor(undefined);
    setPasswordUpdated(false);
    if (await account.signOut()) navigate("/", true);
  }

  function bookDoctor(doctor: Doctor | number) {
    setSelectedDoctor(typeof doctor === "number" ? undefined : doctor);
    navigate("/book/" + (typeof doctor === "number" ? doctor : doctor.id));
  }

  const gate = (content: React.ReactNode) => <main className="workspace-gate" data-theme={theme}>{content}</main>;
  const auth = () => (
    <Suspense fallback={gate(<LoadingState label="Loading sign-in…" />)}>
      <AuthPage theme={theme} recovering={account.recovering} recoveryRequired={account.recoveryRequired}
        passwordUpdated={passwordUpdated} onCancelRecovery={() => {
          void account.signOut().then(ok => { if (ok) navigate("/sign-in?mode=recover", true); });
        }} onPasswordUpdated={async () => {
        if (await account.signOut()) {
          setPasswordUpdated(true);
          navigate("/sign-in", true);
        }
      }} />
    </Suspense>
  );
  if (account.logout === "pending") return gate(<LoadingState label="Signing out securely…" />);
  if (account.logout === "failed") return gate(<StatusPanel title="Sign-out could not be confirmed" error actions={
    <Button onClick={() => void handleLogout()}>Retry sign-out</Button>
  }>Reconnect and retry to end your Supabase session.</StatusPanel>);

  if (account.recoveryRequired) return auth();
  if (route.page === "staff-invitation") return gate(<Suspense fallback={<LoadingState label="Opening staff invitation…" />}>
    <StaffInvitation />
  </Suspense>);

  if (route.page === "home" || route.page === "directory" || route.page === "public-profile" || route.page === "organization-apply") {
    return <PublicLayout theme={theme} role={profile?.role} onToggleTheme={toggleTheme}>
      <Suspense fallback={<div className="public-container public-section"><PublicLoading label="Loading page…" /></div>}>
        {route.page === "home" ? <LandingPage role={profile?.role} onBookDoctor={bookDoctor} />
          : route.page === "directory" ? <Directory key={route.kind} kind={route.kind} onBookDoctor={bookDoctor} />
          : route.page === "public-profile" ? <PublicProfile key={route.kind + route.id} kind={route.kind} id={route.id} onBookDoctor={bookDoctor} />
          : <OrganizationApplication />}
      </Suspense>
    </PublicLayout>;
  }

  if (account.signedIn && account.error) return gate(<StatusPanel title="Unable to verify your account" error actions={<>
    <Button onClick={account.retry}>Try again</Button>
    <Button variant="outline" onClick={() => void handleLogout()}>Log out</Button>
  </>}>{account.error}</StatusPanel>);

  if (route.page === "missing") return gate(<StatusPanel title="Page unavailable" actions={
    <Button onClick={() => navigate(defaultPath)}>Continue to Mediqo</Button>
  }>This address does not match an available page.</StatusPanel>);

  if (account.loading || shouldOpenWorkspace) return gate(<LoadingState label="Verifying your account…" />);

  if (!profile || route.page === "sign-in" && authMode === "reset") return auth();

  const role = profile.role;
  if ((route.page === "workspace" && route.role !== role) || (route.page === "book" && role !== "PATIENT")) {
    return gate(<StatusPanel title="Access unavailable" actions={
      <Button onClick={() => navigate(defaultPath, true)}>Open my workspace</Button>
    }>Your account does not have access to this workspace.</StatusPanel>);
  }

  const section = route.page === "workspace" ? route.section : route.page === "book" ? "booking" : "overview";
  const organizations = hasOrganizationContext(role) ? (profile.organizations ?? []).filter(org =>
    org.is_active && org.role === role &&
    (role === "ORGANIZATION_ADMIN" || org.verification_status === "APPROVED")) : [];
  const requestedId = route.page === "workspace" ? route.organizationId : null;
  const organization = requestedId === null
    ? (organizations.find(org => org.verification_status === "APPROVED") ?? organizations[0])
    : organizations.find(org => org.id === requestedId);
  const organizationControl = organizations.length > 1 ? (
    <select className="ds-control workspace-org" aria-label="Select organization" value={organization?.id ?? ""}
      onChange={event => navigate(workspacePath(role, section, Number(event.target.value)))}>
      {!organization && <option value="" disabled>Select organization</option>}
      {organizations.map(org => <option key={org.id} value={org.id}>{org.name}</option>)}
    </select>
  ) : organization && <span className="workspace-organization-name">{organization.name}</span>;

  const name = profile.full_name || profile.email;
  const common = { theme, onToggleTheme: toggleTheme, onLogout: () => void handleLogout() };

  let content;
  if (route.page === "book") {
    content = <BookingRoute key={route.doctorId + window.location.search} doctorId={route.doctorId}
      initialDoctor={selectedDoctor?.id === route.doctorId ? selectedDoctor : undefined} />;
  } else if (section === "notifications") {
    content = <Notifications role={role} organizationId={organization?.id} />;
  } else if (role === "ORGANIZATION_ADMIN") {
    content = <OrganizationDashboard key={organization?.id ?? requestedId ?? "none"} {...common} name={name}
      email={profile.email} organization={organization} organizations={organizations} requestedId={requestedId} section={section} />;
  } else if (role === "PATIENT") {
    content = <PatientDashboard {...common} patientName={name} email={profile.email} section={section}
      profileId={route.page === "workspace" ? route.profileId : undefined} onNameChange={account.updateName}
      onBookDoctor={bookDoctor} />;
  } else if (role === "DOCTOR") {
    content = <DoctorDashboard key={organization?.id ?? requestedId ?? "none"} {...common} name={name} email={profile.email}
      organization={organization} organizations={organizations} requestedId={requestedId} section={section} onNameChange={account.updateName} />;
  } else if (role === "NURSE") {
    content = <NurseDashboard key={organization?.id ?? requestedId ?? "none"} {...common} name={name} email={profile.email}
      organization={organization} organizations={organizations} requestedId={requestedId} section={section} />;
  } else if (role === "RECEPTIONIST") {
    content = <ReceptionDashboard key={organization?.id ?? requestedId ?? "none"} {...common}
      organization={organization} section={section} email={profile.email} />;
  } else {
    content = <SuperAdminDashboard {...common} section={section} name={name} email={profile.email} accountId={profile.id} />;
  }

  return <Suspense fallback={gate(<LoadingState />)}>
    <Workspace key={account.subject + ":" + role} {...common} role={role} section={section} name={name}
      organizationId={organization?.id} organizationControl={organizationControl}
      detailKey={route.page === "workspace" ? route.profileId : route.page === "book" ? route.doctorId : undefined}>
      <Suspense fallback={<LoadingState />}>{content}</Suspense>
    </Workspace>
  </Suspense>;
}
