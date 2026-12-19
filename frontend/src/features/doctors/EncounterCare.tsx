import { useState, type FormEvent } from "react";
import { CalendarPlus, ClipboardList } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest } from "../../lib/protectedResource";
import { displayDate } from "../patient/patientData";
import { Badge, ClinicalEmpty, FactGrid, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { encounterApi, type EncounterScope, type EncounterTask, type FollowUp, type NurseChoice } from "../clinical/encounterData";

type TaskEdit = { type: "assign" } | { type: "review" | "reassign"; task: EncounterTask };

export function EncounterTasks({ appointmentId, organizationId, tasks, nurses, active, onSaved }: EncounterScope & {
  tasks: EncounterTask[]; nurses: NurseChoice[]; active: boolean; onSaved: (task: EncounterTask) => void;
}) {
  const [edit, setEdit] = useState<TaskEdit>();
  const [feedback, setFeedback] = useState("");
  const action = useClinicalAction();
  const task = edit && "task" in edit ? edit.task : undefined;

  function close() {
    action.setError("");
    setEdit(undefined);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!edit) return;
    const values = new FormData(event.currentTarget);
    const fields = {
      nurse_id: Number(values.get("nurse")), priority: values.get("priority"), instructions: values.get("instructions"),
    };
    const body = edit.type === "review" ? { action: "REVIEW", review_notes: values.get("review_notes") }
      : edit.type === "reassign" ? { action: "REASSIGN", ...fields } : fields;
    const path = encounterApi(appointmentId, task ? `tasks/${task.id}` : "tasks", organizationId);
    void action.run(signal => protectedRequest<{ task: EncounterTask }>(path, {
      method: task ? "PATCH" : "POST", signal, body: JSON.stringify(body),
    }), result => {
      if (!result.task?.id || (task && result.task.id !== task.id)) {
        action.setError("The saved task could not be verified.");
        return;
      }
      onSaved(result.task);
      setFeedback(edit.type === "review" ? "Task review recorded." : edit.type === "reassign" ? "Task reassigned." : "Task assigned.");
      close();
    });
  }

  const editLabel = edit?.type === "review" ? "Review completed task" : edit?.type === "reassign" ? "Reassign nurse task" : "Assign nurse task";
  return <Panel title="Nurse tasks" icon={ClipboardList}>
    <div className="clinical-stack">
      <Feedback message={feedback} />
      {active && (nurses.length ? <div><Button onClick={() => { setFeedback(""); setEdit({ type: "assign" }); }}>Assign nurse task</Button></div>
        : <p>No eligible nurses are available at this organization.</p>)}
      {tasks.length ? <ul className="clinical-list clinical-history">{tasks.map(row => <li key={row.id}>
        <div className="clinical-titlebar"><strong>{row.nurse_name ?? "Unassigned"}</strong><Badge status={row.status} /></div>
        <FactGrid values={[
          ["Priority", row.priority === "URGENT" ? "Urgent" : "Routine"], ["Instructions", row.instructions],
          ["Nurse observations", row.notes], ["Reviewed", row.reviewed_at && displayDate(row.reviewed_at, true)], ["Review notes", row.review_notes],
        ]} />
        {active && row.status !== "COMPLETED" && nurses.some(nurse => nurse.id !== row.nurse_id) &&
          <Button variant="outline" onClick={() => { setFeedback(""); setEdit({ type: "reassign", task: row }); }}>Reassign task</Button>}
        {row.status === "COMPLETED" && !row.reviewed_at &&
          <Button variant="outline" onClick={() => { setFeedback(""); setEdit({ type: "review", task: row }); }}>Review task</Button>}
      </li>)}</ul> : <ClinicalEmpty title="No nurse tasks assigned for this encounter" />}
    </div>
    {edit && <Dialog title={editLabel} busy={action.busy} onDismiss={close}>
      <form className="ds-dialog-form" onSubmit={submit}>
        <fieldset className="clinical-stack" disabled={action.busy}>
          {edit.type === "review" ? <>
            {task?.notes && <p className="clinical-observations">{task.notes}</p>}
            <label>Review notes (optional)<textarea className="ds-control" name="review_notes" rows={4} maxLength={4000} /></label>
          </> : <>
            <label>Assigned nurse<select className="ds-control" name="nurse" defaultValue="" required>
              <option value="">Choose a nurse</option>
              {nurses.filter(nurse => nurse.id !== task?.nurse_id).map(nurse => <option key={nurse.id} value={nurse.id}>{nurse.name}</option>)}
            </select></label>
            <label>Priority<select className="ds-control" name="priority" defaultValue={task?.priority ?? "ROUTINE"}>
              <option value="ROUTINE">Routine</option><option value="URGENT">Urgent</option>
            </select></label>
            <label>Instructions<textarea className="ds-control" name="instructions" rows={4}
              maxLength={4000} defaultValue={task?.instructions} required /></label>
          </>}
        </fieldset>
        <Feedback error={action.error} />
        <div className="ds-dialog-actions">
          <Button variant="outline" disabled={action.busy} onClick={close}>Cancel</Button>
          <Button type="submit" busy={action.busy}>{editLabel}</Button>
        </div>
      </form>
    </Dialog>}
  </Panel>;
}

export function EncounterFollowUps({ appointmentId, organizationId, followUps, onSaved }: EncounterScope & {
  followUps: FollowUp[]; onSaved: (followUp: FollowUp) => void;
}) {
  const [feedback, setFeedback] = useState("");
  const action = useClinicalAction();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    setFeedback("");
    void action.run(signal => protectedRequest<{ follow_up: FollowUp }>(encounterApi(appointmentId, "follow-ups", organizationId), {
      signal, method: "POST", body: JSON.stringify({ recommended_date: values.get("date"), instructions: values.get("instructions") }),
    }), result => {
      if (!result.follow_up?.id) { action.setError("The follow-up could not be verified."); return; }
      onSaved(result.follow_up);
      form.reset();
      setFeedback("Follow-up recommendation saved for the patient.");
    });
  }

  return <Panel title="Follow-up recommendations" icon={CalendarPlus}>
    <div className="clinical-stack">
      {followUps.length ? <ul className="clinical-list clinical-history">{followUps.map(row => <li key={row.id}>
        <strong>{displayDate(row.recommended_date)}</strong>
        {row.instructions && <p className="clinical-observations">{row.instructions}</p>}
      </li>)}</ul> : <ClinicalEmpty title="No follow-up recommended for this encounter" />}
      <form className="clinical-stack" onSubmit={submit}>
        <label>Recommended date<input className="ds-control" type="date" name="date" required disabled={action.busy} /></label>
        <label>Follow-up instructions (optional)<textarea className="ds-control" name="instructions" rows={3}
          maxLength={4000} disabled={action.busy} /></label>
        <Feedback error={action.error} message={feedback} />
        <div><Button type="submit" busy={action.busy}>Save recommendation</Button></div>
      </form>
    </div>
  </Panel>;
}
