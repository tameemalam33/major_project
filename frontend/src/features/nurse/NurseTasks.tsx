import { lazy, useState } from "react";
import { ClipboardList, UsersRound } from "lucide-react";
import { useLocation } from "../../app/navigation";
import type { OrganizationSummary } from "../../app/useAccount";
import { useProtectedResource } from "../../lib/protectedResource";
import { displayDate, displayTime } from "../patient/patientData";
import { Badge, ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, Panel } from "../clinical/ClinicalUI";
import { clinicalHref, idFromQuery, scopedApi, type CareTask } from "../clinical/clinicalData";

const NurseTaskDetail = lazy(() => import("./NurseTaskDetail"));

export default function NurseTasks({ organization, section }: { organization: OrganizationSummary; section: string }) {
  const location = useLocation();
  const params = new URL(location, window.location.origin).searchParams;
  const taskParam = params.get("task");
  const patientParam = params.get("patient");
  const patientId = idFromQuery(patientParam);
  const taskId = idFromQuery(taskParam);
  const patientView = section === "patient-care";
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [updates, setUpdates] = useState<Record<number, Partial<CareTask>>>({});
  const resource = useProtectedResource<{ assignments: CareTask[] }>(scopedApi("/nurse/assignments/", organization.id));
  const assignments = (resource.data?.assignments ?? []).filter(task => task.organization_id === organization.id)
    .map(task => ({ ...task, ...updates[task.id] }));
  const selected = assignments.find(task => task.id === taskId && (!patientParam || task.patient_id === patientId));
  const patientTasks = patientParam === null ? assignments : assignments.filter(task => task.patient_id === patientId);
  const term = search.trim().toLowerCase();
  const visible = patientTasks.filter(task => (!status || task.status === status)
    && (!term || [task.patient_name, task.task_description].some(value => value.toLowerCase().includes(term))));
  const patients = new Map<number, CareTask[]>();
  for (const task of visible) {
    const group = patients.get(task.patient_id) ?? [];
    group.push(task);
    patients.set(task.patient_id, group);
  }
  const href = (filters: Record<string, string | number> = {}) => clinicalHref("NURSE", section, organization.id, filters);

  return <div className="clinical-stack">
    <ClinicalHeader title={selected?.patient_name ?? (patientView ? "Assigned Patients" : "My Tasks")}
      description={selected ? organization.name : patientView
        ? "Patient information from your authorized care assignments." : "Review assigned work and record encounter vitals."}
      actions={(taskParam !== null || patientParam !== null) && <ClinicalLink href={href()} secondary>Back to {patientView ? "assigned patients" : "my tasks"}</ClinicalLink>} />
    <ClinicalResult {...resource} label="Loading assigned care tasks…">
      {taskParam !== null ? selected ? <NurseTaskDetail key={selected.id} task={selected} organization={organization}
        openVitals={params.get("view") === "record-vitals"}
        onTaskUpdated={updated => setUpdates(previous => ({ ...previous, [selected.id]: updated }))} />
        : <p className="clinical-error" role="alert">This task is unavailable for your assignments in the selected organization.</p>
        : patientParam !== null && patientTasks.length === 0
          ? <p className="clinical-error" role="alert">This patient is unavailable for your assignments in the selected organization.</p>
          : <>
            <div className="ds-card clinical-filter">
              <label>Search assigned care<input className="ds-control" type="search" value={search} onChange={event => setSearch(event.target.value)} /></label>
              <label>Task status<select className="ds-control" value={status} onChange={event => setStatus(event.target.value)}>
                <option value="">All statuses</option><option value="PENDING">Pending</option>
                <option value="IN_PROGRESS">In progress</option><option value="COMPLETED">Completed</option>
              </select></label>
            </div>
            {patientView && patientParam === null ? <Panel title="Patients in your assignments" icon={UsersRound}>
              {patients.size ? <ul className="clinical-list clinical-cards">{[...patients].map(([id, tasks]) => <li className="ds-card clinical-item" key={id}>
                <h3>{tasks[0].patient_name}</h3><p>{tasks.length} {tasks.length === 1 ? "task" : "tasks"}</p>
                <div><ClinicalLink href={href({ patient: id })} secondary>View assigned care</ClinicalLink></div>
              </li>)}</ul> : <ClinicalEmpty title="No assigned patients match this view" />}
            </Panel> : <Panel title={patientParam ? `${patientTasks[0].patient_name}’s assigned tasks` : "Task list"} icon={ClipboardList}>
              {visible.length ? <ul className="clinical-list clinical-cards">{visible.map(task => <li className="ds-card clinical-item" key={task.id}>
                <div className="clinical-titlebar"><h3>{task.patient_name}</h3><Badge status={task.status} /></div>
                <p>{task.task_description}</p>
                <p>{displayDate(task.appointment_date)} at {displayTime(task.appointment_time)} · {task.organization_name}</p>
                <div className="clinical-actions">
                  <ClinicalLink href={href({ task: task.id, ...(patientId ? { patient: patientId } : {}) })} secondary>Open task</ClinicalLink>
                  <ClinicalLink href={href({ task: task.id, ...(patientId ? { patient: patientId } : {}), view: "record-vitals" })} secondary>Record vitals</ClinicalLink>
                </div>
              </li>)}</ul> : <ClinicalEmpty title="No assigned tasks match this view" />}
            </Panel>}
          </>}
    </ClinicalResult>
  </div>;
}
