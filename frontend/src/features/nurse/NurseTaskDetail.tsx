import { useState, type FormEvent } from "react";
import { ClipboardCheck, HeartPulse, PencilLine } from "lucide-react";
import { navigate, useLocation } from "../../app/navigation";
import type { OrganizationSummary } from "../../app/useAccount";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { displayDate, displayTime } from "../patient/patientData";
import { Badge, ClinicalEmpty, ClinicalResult, FactGrid, Feedback, Panel, useClinicalAction, VitalHistory } from "../clinical/ClinicalUI";
import ClinicalMessages from "../clinical/ClinicalMessages";
import MedicationPanel from "../clinical/MedicationPanel";
import PatientQueue from "../clinical/PatientQueue";
import { labelStatus, scopedApi, vitalFields, vitalMeasurements, type CareTask, type TaskStatus, type Vitals } from "../clinical/clinicalData";

export default function NurseTaskDetail({ task, organization, openVitals, onTaskUpdated }: {
  task: CareTask; organization: OrganizationSummary; openVitals: boolean; onTaskUpdated: (task: Partial<CareTask>) => void;
}) {
  const location = useLocation();
  const [mode, setMode] = useState<"vitals" | "task">();
  const [showCare, setShowCare] = useState(false);
  const [message, setMessage] = useState("");
  const action = useClinicalAction();
  const context = { patient_id: task.patient_id, appointment_id: task.appointment_id, care_task_id: task.id };
  const history = useProtectedResource<{ patient_id: number; vitals: Vitals[] }>(scopedApi("/vitals/", organization.id, context));

  function close() {
    setMode(undefined);
    action.setError("");
    if (openVitals) {
      const url = new URL(location, window.location.origin);
      url.searchParams.delete("view");
      navigate(url.pathname + url.search + url.hash, true);
    }
  }

  function record(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    let readings;
    let recordedAt: string | undefined;
    try {
      readings = vitalMeasurements(form);
      const measured = String(form.get("measured_at") ?? "");
      if (measured) recordedAt = new Date(measured).toISOString();
    }
    catch (failure) {
      action.setError(failure instanceof Error ? failure.message : "Enter valid measurements."); return;
    }
    void action.run(signal => protectedRequest<{ vitals: { id: number } }>("/vitals/", {
      method: "POST", signal, body: JSON.stringify({
        ...context, ...readings, recorded_at: recordedAt, organization_id: organization.id, notes: String(form.get("notes") ?? "").trim(),
      }),
    }), result => {
      if (!result.vitals?.id) { action.setError("These readings could not be confirmed."); return; }
      close(); setMessage("Vitals recorded."); history.reload();
    });
  }

  function update(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void action.run(signal => protectedRequest<{ task: { id: number; status: TaskStatus; notes: string; vitals: Record<string, unknown> } }>(
      `/nurse/tasks/${task.id}/update/`, {
        method: "POST", signal, body: JSON.stringify({
          organization_id: organization.id, status: form.get("status"), notes: String(form.get("note") ?? "").trim(),
        }),
      },
    ), result => {
      if (result.task?.id !== task.id) { action.setError("Task update could not be confirmed."); return; }
      onTaskUpdated(result.task);
      close();
      setMessage(result.task.status === "COMPLETED" ? "Task completed." : "Task updated.");
    });
  }

  const dialogue = mode ?? (openVitals ? "vitals" : undefined);
  const recent = history.data?.patient_id === task.patient_id ? history.data.vitals : [];
  const legacy = (key: string) => typeof task.vitals?.[key] === "number" || typeof task.vitals?.[key] === "string"
    ? String(task.vitals[key]) : undefined;

  return <div className="clinical-stack">
    <Feedback message={message} />
    <div className="clinical-columns">
      <div className="clinical-stack">
        <Panel title="Assigned care task" icon={ClipboardCheck}>
          <Badge status={task.status} />
          <p className="clinical-form clinical-observations">{task.instructions || task.task_description}</p>
          <FactGrid values={[
            ["Appointment", `${displayDate(task.appointment_date)} at ${displayTime(task.appointment_time)}`],
            ["Organization", organization.name], ["Encounter doctor", task.doctor_name], ["Department", task.department_name],
            ["Priority", task.priority && (task.priority === "URGENT" ? "Urgent" : "Routine")],
            ["Doctor reviewed", task.reviewed_at && displayDate(task.reviewed_at, true)], ["Review notes", task.review_notes],
          ]} />
          <div className="clinical-actions">
            <Button onClick={() => { action.setError(""); setMessage(""); setMode("vitals"); }}><HeartPulse size={18} aria-hidden />Record vitals</Button>
            <Button variant="outline" onClick={() => { action.setError(""); setMessage(""); setMode("task"); }}><PencilLine size={17} aria-hidden />Update task</Button>
          </div>
        </Panel>
        <Panel title="Care observations" icon={PencilLine}>
          {task.notes ? <p className="clinical-observations">{task.notes}</p> : <ClinicalEmpty title="No observations recorded on this task" />}
        </Panel>
      </div>
      <Panel title="Encounter vitals" icon={HeartPulse}>
        <ClinicalResult {...history} label="Loading the assigned encounter’s vitals…">
          {recent.length ? <VitalHistory readings={recent} /> : <>
            <ClinicalEmpty title="No structured vitals recorded for this encounter" />
            <FactGrid values={[
              ["Task blood pressure", legacy("bp")], ["Task pulse", legacy("pulse")],
              ["Task temperature", legacy("temp")], ["Task oxygen saturation", legacy("spo2")],
            ]} />
          </>}
        </ClinicalResult>
      </Panel>
    </div>
    <div className="clinical-actions"><Button variant="outline" aria-expanded={showCare} onClick={() => setShowCare(current => !current)}>
      {showCare ? "Hide encounter care" : "Show encounter care"}
    </Button></div>
    {showCare && <div className="clinical-stack">
      <PatientQueue appointmentId={task.appointment_id} organizationId={organization.id} />
      <MedicationPanel appointmentId={task.appointment_id} organizationId={organization.id} />
      <ClinicalMessages appointmentId={task.appointment_id} organizationId={organization.id} />
    </div>}
    {dialogue && <Dialog title={dialogue === "vitals" ? "Record vitals" : "Update care task"} busy={action.busy} onDismiss={close}>
      <form className="ds-dialog-form clinical-dialog-content" onSubmit={dialogue === "vitals" ? record : update}
        onChange={() => { if (action.error) action.setError(""); }}>
        <div className="clinical-encounter"><strong>{task.patient_name}</strong>
          <p>{organization.name} · {displayDate(task.appointment_date)} at {displayTime(task.appointment_time)}</p><p>{task.task_description}</p></div>
        {dialogue === "vitals" ? <>
          <fieldset className="clinical-field-grid clinical-vitals-fields" disabled={action.busy}>
            {vitalFields.map(field => <label key={field.name}>{field.label} ({field.unit})
              <input className="ds-control" name={field.name} type="number" min={field.min} max={field.max} step={field.step} inputMode="decimal" />
            </label>)}
          </fieldset>
          <label>Measurement time (optional, {Intl.DateTimeFormat().resolvedOptions().timeZone})
            <input className="ds-control" name="measured_at" type="datetime-local" disabled={action.busy} />
          </label>
          <label>Recording notes (optional)<textarea className="ds-control" name="notes" rows={2} disabled={action.busy} /></label>
        </> : <>
          <label>Task status<select className="ds-control" name="status" defaultValue={task.status} disabled={action.busy}>
            {(["PENDING", "IN_PROGRESS", "COMPLETED"] as const).map(status => <option value={status} key={status}>{labelStatus(status)}</option>)}
          </select></label>
          <label>Add a care observation (optional)<textarea className="ds-control" name="note" rows={3} disabled={action.busy} /></label>
        </>}
        <Feedback error={action.error} />
        <div className="ds-dialog-actions"><Button variant="outline" disabled={action.busy} onClick={close}>Cancel</Button>
          <Button type="submit" busy={action.busy}>{dialogue === "vitals" ? "Save vitals" : "Save task update"}</Button></div>
      </form>
    </Dialog>}
  </div>;
}
