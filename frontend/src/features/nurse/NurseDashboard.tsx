import { lazy } from "react";
import { Activity, Building2, CheckCircle2, ClipboardList, Clock3, HeartPulse, UsersRound } from "lucide-react";
import type { OrganizationSummary } from "../../app/useAccount";
import { useProtectedResource } from "../../lib/protectedResource";
import { Badge, ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, Metrics, Panel } from "../clinical/ClinicalUI";
import { clinicalHref, scopedApi, type ClinicianWorkspaceProps, type TaskStatus } from "../clinical/clinicalData";

const NurseTasks = lazy(() => import("./NurseTasks"));
const Account = lazy(() => import("../clinical/ClinicianAccount"));

type Overview = {
  stats: { pending_tasks: number; in_progress_tasks: number; completed_tasks: number; assigned_patients: number };
  recent_tasks: { id: number; patient_name: string; task_description: string; status: TaskStatus }[];
};

function NurseOverview({ organization, name }: { organization: OrganizationSummary; name: string }) {
  const resource = useProtectedResource<Overview>(scopedApi("/nurse/overview/", organization.id));
  const data = resource.data;
  const href = (section: string, params = {}) => clinicalHref("NURSE", section, organization.id, params);
  return <div className="clinical-stack">
    <section className="clinical-hero">
      <div><p className="clinical-org"><Building2 size={17} aria-hidden />{organization.name}</p>
        <h1>Welcome, {name}</h1><p>Review assigned care, record vitals, and track task progress.</p>
        <div className="clinical-actions">
          <ClinicalLink href={href("assignments")}><ClipboardList size={18} aria-hidden />View my tasks</ClinicalLink>
          <ClinicalLink secondary href={href("patient-care")}>Assigned patients</ClinicalLink>
        </div>
      </div>
      <span className="clinical-hero-mark" aria-hidden="true"><HeartPulse size={72} strokeWidth={1.45} /></span>
    </section>
    <ClinicalResult {...resource} label="Loading assigned care…">
      {data && <>
        <Metrics items={[
          { label: "Pending tasks", value: data.stats.pending_tasks, icon: Clock3 },
          { label: "In progress", value: data.stats.in_progress_tasks, icon: Activity },
          { label: "Completed tasks", value: data.stats.completed_tasks, icon: CheckCircle2 },
          { label: "Assigned patients", value: data.stats.assigned_patients, icon: UsersRound },
        ]} />
        <Panel title="Recent assigned tasks" icon={ClipboardList}>
          {data.recent_tasks.length ? <ul className="clinical-list clinical-cards">{data.recent_tasks.map(task =>
            <li className="ds-card clinical-item" key={task.id}>
              <div className="clinical-titlebar"><h3>{task.patient_name}</h3><Badge status={task.status} /></div>
              <p>{task.task_description}</p><div className="clinical-actions">
                <ClinicalLink secondary href={href("assignments", { task: task.id })}>Open task</ClinicalLink>
                <ClinicalLink secondary href={href("assignments", { task: task.id, view: "record-vitals" })}>Record vitals</ClinicalLink>
              </div>
            </li>)}</ul> : <ClinicalEmpty title="No assigned tasks at this organization" />}
        </Panel>
      </>}
    </ClinicalResult>
  </div>;
}

export default function NurseDashboard(props: ClinicianWorkspaceProps) {
  const { organization, section, requestedId } = props;
  let content;
  if (section === "profile" || section === "settings") content = <Account role="NURSE" props={props} />;
  else if (!organization) content = <><ClinicalHeader title="Organization access unavailable" />
    <ClinicalEmpty title="An approved nurse membership is required to open assigned care." />
    {requestedId !== null && props.organizations.length > 0 && <div><ClinicalLink href={clinicalHref("NURSE", section)}>Open my organization</ClinicalLink></div>}</>;
  else if (section === "assignments" || section === "patient-care") content = <NurseTasks key={section} organization={organization} section={section} />;
  else content = <NurseOverview name={props.name} organization={organization} />;
  return <div className="clinical clinical-stack">{content}</div>;
}
