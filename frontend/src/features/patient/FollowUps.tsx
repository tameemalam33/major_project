import { useState, type FormEvent } from "react";
import { CalendarClock } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { Badge, ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { displayDate } from "./patientData";

type FollowUp = {
  id: number; doctor_id: number; doctor_name: string; organization_id: number; organization_name: string;
  recommended_date: string; instructions: string; status: "UPCOMING" | "OVERDUE" | "COMPLETED" | "DISMISSED";
  reminder_at: string | null; closed_at: string | null;
};

export default function FollowUps() {
  const path = "/patient/follow-ups/";
  const resource = useProtectedResource<{ follow_ups: FollowUp[] }>(path);
  const [showHistory, setShowHistory] = useState(false);
  const [edit, setEdit] = useState<{ item: FollowUp; mode: "reminder" | "COMPLETED" | "DISMISSED" }>();
  const [message, setMessage] = useState("");
  const action = useClinicalAction();
  const isClosed = (item: FollowUp) => item.status === "COMPLETED" || item.status === "DISMISSED";
  const rows = resource.data?.follow_ups.filter(item => showHistory === isClosed(item)) ?? [];
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;

  function close() { setEdit(undefined); action.setError(""); }
  function save(body: Record<string, unknown>) {
    if (!edit) return;
    void action.run(signal => protectedRequest<{ follow_up: FollowUp }>(path + edit.item.id + "/", {
      signal, method: "PATCH", body: JSON.stringify(body),
    }), result => {
      if (result.follow_up?.id !== edit.item.id) { action.setError("The follow-up update could not be confirmed."); return; }
      close(); resource.reload(); setMessage("Follow-up updated.");
    });
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!edit) return;
    if (edit.mode !== "reminder") { save({ status: edit.mode }); return; }
    const time = new Date(String(new FormData(event.currentTarget).get("time") ?? ""));
    if (!Number.isFinite(time.getTime())) { action.setError("Enter a valid reminder time."); return; }
    save({ reminder_at: time.toISOString() });
  }

  return <div className="clinical clinical-stack">
    <ClinicalHeader title="Follow-up recommendations" description="Book a visit when you’re ready to follow up with your care team." />
    <div className="clinical-actions">
      <Button variant="outline" aria-pressed={!showHistory} onClick={() => setShowHistory(false)}>Upcoming and overdue</Button>
      <Button variant="outline" aria-pressed={showHistory} onClick={() => setShowHistory(true)}>Follow-up history</Button>
    </div>
    <Feedback message={message} />
    <Panel title={showHistory ? "Follow-up history" : "Recommended visits"} icon={CalendarClock}>
      <ClinicalResult {...resource} label="Loading follow-up recommendations…">
        {rows.length ? <ul className="clinical-list clinical-cards">
          {rows.map(item => <li key={item.id} className="ds-card clinical-item">
            <div className="clinical-titlebar"><h3>{displayDate(item.recommended_date)}</h3><Badge status={item.status} /></div>
            <p>{item.doctor_name} · {item.organization_name}</p>
            {item.instructions && <p className="clinical-observations">{item.instructions}</p>}
            {item.closed_at && <p>{displayDate(item.closed_at, true)}</p>}
            {item.reminder_at && <p>Reminder · {displayDate(item.reminder_at, true)}</p>}
            {!showHistory && <div className="clinical-actions">
              <ClinicalLink secondary href={`/book/${item.doctor_id}?organization=${item.organization_id}&date=${item.recommended_date}`}>
                Find a follow-up appointment
              </ClinicalLink>
              <Button variant="outline" onClick={() => setEdit({ item, mode: "reminder" })}>{item.reminder_at ? "Edit reminder" : "Set reminder"}</Button>
              <Button variant="ghost" onClick={() => setEdit({ item, mode: "COMPLETED" })}>Mark completed</Button>
              <Button variant="ghost" onClick={() => setEdit({ item, mode: "DISMISSED" })}>Dismiss</Button>
            </div>}
          </li>)}
        </ul> : <ClinicalEmpty title="No follow-up recommendations" />}
      </ClinicalResult>
    </Panel>
    {edit && <Dialog title={edit.mode === "reminder" ? "Schedule follow-up reminder" : edit.mode === "COMPLETED" ? "Mark follow-up completed?" : "Dismiss follow-up?"}
      busy={action.busy} onDismiss={close}>
      <form className="ds-dialog-form" onSubmit={submit}>
        <p>{edit.item.doctor_name} · {displayDate(edit.item.recommended_date)}</p>
        {edit.mode === "reminder" && <label>Reminder date and time ({zone})<input className="ds-control" name="time" type="datetime-local" required /></label>}
        <Feedback error={action.error} />
        <div className="ds-dialog-actions"><Button variant="outline" disabled={action.busy} onClick={close}>Cancel</Button>
          {edit.mode === "reminder" && edit.item.reminder_at && <Button variant="ghost" disabled={action.busy} onClick={() => save({ reminder_at: null })}>Remove reminder</Button>}
          <Button type="submit" busy={action.busy}>{edit.mode === "reminder" ? "Save reminder" : "Confirm"}</Button></div>
      </form>
    </Dialog>}
  </div>;
}
