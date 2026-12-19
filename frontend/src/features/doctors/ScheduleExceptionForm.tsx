import { useState, type FormEvent } from "react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest } from "../../lib/protectedResource";
import { validScheduleDate, validateWorkingHours } from "../appointments/scheduleData";
import { Feedback, useClinicalAction } from "../clinical/ClinicalUI";

export type ScheduleException = {
  id: number; kind: "AVAILABLE" | "UNAVAILABLE"; date: string; end_date: string;
  start_time: string | null; end_time: string | null; slot_duration_minutes: number | null; reason: string;
};

export default function ScheduleExceptionForm({ organizationId, facility, exception, onDismiss, onSaved }: {
  organizationId: number; facility: string; exception?: ScheduleException;
  onDismiss: () => void; onSaved: (message: string) => void;
}) {
  const [mode, setMode] = useState(exception?.kind === "AVAILABLE" ? "hours" : exception?.start_time ? "period" : "leave");
  const [date, setDate] = useState(exception?.date ?? "");
  const action = useClinicalAction();

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const lastDate = String(data.get("end_date") || date);
    if (!validScheduleDate(date) || !validScheduleDate(lastDate) || lastDate < date) {
      action.setError("Choose a valid date range."); return;
    }
    const start = String(data.get("start_time") ?? "");
    const end = String(data.get("end_time") ?? "");
    const duration = Number(data.get("slot_duration_minutes"));
    if (mode === "hours") {
      const error = validateWorkingHours({ start_time: start, end_time: end }, duration);
      if (error) { action.setError(error); return; }
    }
    if (mode === "period" && start >= end) {
      action.setError("End time must be later than start time."); return;
    }
    const endpoint = exception ? `/doctor/availability/exceptions/${exception.id}/` : "/doctor/availability/exceptions/";
    void action.run(signal => protectedRequest<{ exception?: ScheduleException }>(endpoint, {
      method: exception ? "PATCH" : "POST", signal, body: JSON.stringify({
        organization_id: organizationId,
        kind: mode === "hours" ? "AVAILABLE" : "UNAVAILABLE",
        date, end_date: mode === "leave" ? lastDate : date,
        start_time: mode === "leave" ? null : start, end_time: mode === "leave" ? null : end,
        slot_duration_minutes: mode === "hours" ? duration : null,
        reason: String(data.get("reason") ?? "").trim(),
      }),
    }), response => {
      if (!response.exception?.id || (exception && response.exception.id !== exception.id)) {
        action.setError("The exception change could not be confirmed.");
        return;
      }
      onSaved(exception ? "Availability exception updated." : "Availability exception added.");
    });
  }

  return <Dialog title={exception ? "Edit availability exception" : "Add availability exception"} busy={action.busy} onDismiss={onDismiss}>
    <form className="ds-dialog-form" onSubmit={save}>
      <p>{facility}</p>
      <label>Exception type<select className="ds-control" value={mode} disabled={action.busy}
        onChange={event => { setMode(event.target.value); action.setError(""); }}>
        <option value="leave">Full-day unavailability or leave</option>
        <option value="period">Unavailable during specific hours</option>
        <option value="hours">Special working hours</option>
      </select></label>
      <div className="schedule-form-times">
        <label>{mode === "leave" ? "First date" : "Date"}<input className="ds-control" type="date" required value={date} disabled={action.busy}
          onChange={event => setDate(event.target.value)} /></label>
        {mode === "leave" && <label>Last date (optional)<input className="ds-control" type="date" name="end_date"
          min={date} defaultValue={exception?.end_date === exception?.date ? undefined : exception?.end_date} disabled={action.busy} /></label>}
      </div>
      {mode !== "leave" && <div className="schedule-form-times">
        <label>Start time<input className="ds-control" type="time" name="start_time" required
          defaultValue={exception?.start_time?.slice(0, 5)} disabled={action.busy} /></label>
        <label>End time<input className="ds-control" type="time" name="end_time" required
          defaultValue={exception?.end_time?.slice(0, 5)} disabled={action.busy} /></label>
      </div>}
      {mode === "hours" && <label>Slot length (minutes)<input className="ds-control" type="number" name="slot_duration_minutes"
        required min={5} max={240} defaultValue={exception?.slot_duration_minutes ?? 30} disabled={action.busy} /></label>}
      <label>Reason (optional)<input className="ds-control" name="reason" maxLength={200}
        defaultValue={exception?.reason} disabled={action.busy} /></label>
      <Feedback error={action.error} />
      <div className="ds-dialog-actions">
        <Button variant="outline" disabled={action.busy} onClick={onDismiss}>Cancel</Button>
        <Button type="submit" busy={action.busy}>Save exception</Button>
      </div>
    </form>
  </Dialog>;
}
