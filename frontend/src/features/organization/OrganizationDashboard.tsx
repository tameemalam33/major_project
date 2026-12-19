import { lazy } from "react";
import { Building2, CalendarCheck, CalendarDays, FileText, MapPin, ShieldCheck, Stethoscope, UsersRound } from "lucide-react";
import { workspacePath } from "../../app/routes";
import type { OrganizationSummary } from "../../app/useAccount";
import { Button } from "../../components/ui";
import { useProtectedResource } from "../../lib/protectedResource";
import { ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, Metrics, Panel } from "../clinical/ClinicalUI";
import { AdminStatus, CountRows } from "./OrganizationUI";
import type { OrganizationWorkspaceProps } from "./organizationData";
import "./organization.css";

const StaffManagement = lazy(() => import("./StaffManagement"));
const Departments = lazy(() => import("./Departments"));
const AvailabilityManagement = lazy(() => import("./AvailabilityManagement"));
const AppointmentManagement = lazy(() => import("./AppointmentManagement"));
const HospitalProfile = lazy(() => import("./HospitalProfile"));
const StoryManagement = lazy(() => import("./StoryManagement"));
const OrganizationSettings = lazy(() => import("./OrganizationSettings"));

type Overview = {
  organization: { name: string; type: string; city: string; state: string; verification_status: string };
  statistics: {
    total_departments: number; total_doctors: number; total_nurses: number; total_appointments: number;
    pending_appointments: number; confirmed_appointments: number; completed_appointments: number;
    cancelled_appointments: number; rejected_appointments: number;
  };
  publishing: { drafts: number; in_review: number; rejected: number; published: number };
};

function OrganizationOverview({ organization }: { organization: OrganizationSummary }) {
  const { id } = organization;
  const resource = useProtectedResource<Overview>("/organization/" + id + "/dashboard/");
  const home = (section: string) => workspacePath("ORGANIZATION_ADMIN", section, id);
  const data = resource.data;
  const stats = data?.statistics;

  return <>
    <section className="clinical-hero organization-hero">
      <div>
        <div className="organization-hero-meta">
          <span className="clinical-org"><Building2 size={17} aria-hidden />{(data?.organization.type ?? organization.type).toUpperCase() === "CLINIC" ? "Clinic" : "Hospital"}</span>
          <AdminStatus status={data?.organization.verification_status ?? organization.verification_status} />
        </div>
        <h1>{data?.organization.name ?? organization.name}</h1>
        <p className="organization-location"><MapPin size={16} aria-hidden />{[data?.organization.city ?? organization.city, data?.organization.state ?? organization.state].filter(Boolean).join(", ")}</p>
        <div className="clinical-actions">
          <ClinicalLink href={home("appointments")}><CalendarDays size={17} aria-hidden />View appointments</ClinicalLink>
          <ClinicalLink href={home("profile")} secondary>Manage public profile</ClinicalLink>
        </div>
      </div>
      <div className="clinical-hero-mark" aria-hidden><Building2 /></div>
    </section>
    <ClinicalResult {...resource} label="Loading organization activity…">
      {stats && data && <>
        <Metrics items={[
          { label: "Active doctors", value: stats.total_doctors, icon: Stethoscope },
          { label: "Active nurses", value: stats.total_nurses, icon: UsersRound },
          { label: "Active departments", value: stats.total_departments, icon: Building2 },
          { label: "Total appointments", value: stats.total_appointments, icon: CalendarCheck },
        ]} />
        <div className="organization-overview-grid">
          <Panel title="Appointment activity" icon={CalendarDays} action={<ClinicalLink href={home("appointments")} secondary>Open appointments</ClinicalLink>}>
            <CountRows entries={[
              ["Pending", stats.pending_appointments], ["Confirmed", stats.confirmed_appointments],
              ["Completed", stats.completed_appointments], ["Cancelled", stats.cancelled_appointments], ["Rejected", stats.rejected_appointments],
            ]} />
          </Panel>
          <div className="clinical-stack">
            <Panel title="Publishing activity" icon={FileText} action={<ClinicalLink href={home("stories")} secondary>Open stories</ClinicalLink>}>
              <CountRows entries={[
                ["Drafts", data.publishing.drafts], ["In review", data.publishing.in_review],
                ["Publicly visible", data.publishing.published], ["Rejected", data.publishing.rejected],
              ]} />
            </Panel>
            <Panel title="Staff memberships" icon={UsersRound}>
              <p>Manage facility access and review each clinician’s professional verification status.</p>
              <div className="organization-panel-actions"><ClinicalLink href={home("staff")} secondary>Manage staff</ClinicalLink></div>
            </Panel>
          </div>
        </div>
      </>}
    </ClinicalResult>
    <div className="organization-refresh"><Button variant="ghost" busy={resource.loading} onClick={resource.reload}>Refresh overview</Button></div>
  </>;
}

function OrganizationUnavailable({ organization, organizations, requestedId }: OrganizationWorkspaceProps) {
  const fallback = organizations.find(item => item.verification_status === "APPROVED");
  return <>
    <ClinicalHeader title={organization?.name ?? "Organization operations"} />
    <Panel title={organization ? "Organization status" : "Organization access"} icon={ShieldCheck}>
      {organization && <AdminStatus status={organization.verification_status} />}
      <ClinicalEmpty title={organization ? "Operational access is unavailable" : "No accessible organization"}>
        {organization?.verification_status === "PENDING" ? "This organization is awaiting platform review."
          : organization ? "An active, approved organization is required to manage operations."
          : requestedId ? "Your account does not have active administrator access to this organization."
          : "This account has no active organization administrator memberships."}
      </ClinicalEmpty>
      {fallback && <ClinicalLink href={workspacePath("ORGANIZATION_ADMIN", "overview", fallback.id)} secondary>Open {fallback.name}</ClinicalLink>}
    </Panel>
  </>;
}

export default function OrganizationDashboard(props: OrganizationWorkspaceProps) {
  const { organization, section } = props;
  let content;
  if (section === "settings") content = <OrganizationSettings {...props} />;
  else if (organization?.verification_status !== "APPROVED") content = <OrganizationUnavailable {...props} />;
  else if (section === "staff" || section === "doctors" || section === "nurses") {
    content = <StaffManagement organizationId={organization.id} initialRole={section === "doctors" ? "doctor" : section === "nurses" ? "nurse" : "all"} />;
  } else if (section === "departments") content = <Departments organizationId={organization.id} />;
  else if (section === "appointments") content = <AppointmentManagement organizationId={organization.id} />;
  else if (section === "availability") content = <AvailabilityManagement organizationId={organization.id} />;
  else if (section === "profile") content = <HospitalProfile organizationId={organization.id} />;
  else if (section === "stories") content = <StoryManagement organizationId={organization.id} />;
  else content = <OrganizationOverview organization={organization} />;

  return <section className="clinical organization-workspace clinical-stack">{content}</section>;
}
