import { useRef, useState, type FormEvent } from "react";
import { CalendarClock, CalendarOff, Clock3 } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import type { OrganizationSummary } from "../../app/useAccount";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { scheduleZoneLabel, validateWorkingHours, type TimeWindow } from "../appointments/scheduleData";
import { displayDate, displayTime } from "../patient/patientData";
import { ClinicalEmpty, ClinicalHeader, ClinicalResult, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { scopedApi } from "../clinical/clinicalData";
import DoctorCalendar from "./DoctorCalendar";
import ScheduleExceptionForm, { type ScheduleException } from "./ScheduleExceptionForm";
import "./DoctorSchedule.css";

type Schedule = TimeWindow & {
  id: number; weekday: number; slot_duration_minutes: number; is_active: boolean; breaks?: TimeWindow[];
};
const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const exceptionPath = "/doctor/availability/exceptions/";
const timeRange = (start: string, end: string) => `${displayTime(start)}–${displayTime(end)}`;

export default function DoctorSchedule({ organization }: { organization: OrganizationSummary }) {
  return <OrganizationSchedule key={organization.id} organization={organization} />;
}

function OrganizationSchedule({ organization }: { organization: OrganizationSummary }) {
  const resource = useProtectedResource<{ schedules: Schedule[]; timezone?: string }>(scopedApi("/doctor/availability/", organization.id));
  const exceptions = useProtectedResource<{ exceptions: ScheduleException[]; timezone?: string }>(scopedApi(exceptionPath, organization.id));
  const [editing, setEditing] = useState<Schedule | "new">();
  const [breakRows, setBreakRows] = useState<(TimeWindow & { id: number })[]>([]);
  const nextBreakId = useRef(0);
  const [deactivating, setDeactivating] = useState<Schedule>();
  const [editingException, setEditingException] = useState<ScheduleException | "new">();
  const [removingException, setRemovingException] = useState<ScheduleException>();
  const [message, setMessage] = useState("");
  const action = useClinicalAction();
  const timezone = resource.data?.timezone ?? exceptions.data?.timezone;
  const facility = `${organization.name} · ${scheduleZoneLabel(timezone)}`;

  function edit(schedule: Schedule | "new") {
    action.setError("");
    setBreakRows(schedule === "new" ? [] : (schedule.breaks ?? []).map(entry => ({ ...entry, id: nextBreakId.current++ })));
    setEditing(schedule);
  }

  function finish(text: string) {
    setEditing(undefined); setDeactivating(undefined); setMessage(text); resource.reload();
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const hours = { start_time: String(data.get("start_time")), end_time: String(data.get("end_time")) };
    const slotDuration = Number(data.get("slot_duration_minutes"));
    const breaks = breakRows.map(({ id }) => ({
      start_time: String(data.get(`break_start_${id}`)),
      end_time: String(data.get(`break_end_${id}`)),
    }));
    const error = validateWorkingHours(hours, slotDuration, breaks);
    if (error) { action.setError(error); return; }
    const existing = editing && editing !== "new" ? editing : undefined;
    const endpoint = existing ? `/doctor/availability/${existing.id}/` : "/doctor/availability/";
    void action.run(signal => protectedRequest<{ schedule: Schedule }>(endpoint, {
      method: existing ? "PATCH" : "POST", signal,
      body: JSON.stringify({
        ...hours, weekday: Number(data.get("weekday")), slot_duration_minutes: slotDuration,
        organization_id: organization.id, is_active: data.has("active") || !existing, breaks,
      }),
    }), response => {
      if (response.schedule?.id && (!existing || response.schedule.id === existing.id)) finish("Availability saved.");
      else action.setError("The schedule change could not be confirmed.");
    });
  }

  function finishException(text: string) {
    setEditingException(undefined);
    setRemovingException(undefined);
    setMessage(text);
    exceptions.reload();
  }

  const current = editing && editing !== "new" ? editing : undefined;
  return <div className="clinical-stack">
    <ClinicalHeader title="Schedule" description={`Manage your booking availability at ${organization.name}.`} actions={
      <Button onClick={() => edit("new")}><CalendarClock size={18} aria-hidden />Add availability</Button>} />
    <Feedback message={message} />
    <DoctorCalendar organizationId={organization.id} timezone={timezone} />
    <ClinicalResult {...resource} label="Loading availability…">
      <Panel title="Weekly availability" icon={Clock3}>
        {resource.data?.schedules.length ? <ul className="clinical-list clinical-cards">{weekdays.map((day, index) => {
          const slots = resource.data?.schedules.filter(slot => slot.weekday === index) ?? [];
          return slots.length > 0 && <li className="ds-card clinical-item" key={day}><h3>{day}</h3>
            {slots.map(slot => <div className="clinical-night clinical-stack" key={slot.id}>
              <strong>{timeRange(slot.start_time, slot.end_time)}</strong>
              <p>{slot.slot_duration_minutes}-minute visits · {slot.is_active ? "Active" : "Inactive"}</p>
              {!!slot.breaks?.length && <ul className="schedule-breaks">{slot.breaks.map(entry =>
                <li key={entry.start_time}>Break {timeRange(entry.start_time, entry.end_time)}</li>)}</ul>}
              <div className="clinical-actions">
                <Button variant="outline" onClick={() => edit(slot)}>Edit</Button>
                {slot.is_active && <Button variant="ghost" onClick={() => { action.setError(""); setDeactivating(slot); }}>Deactivate</Button>}
              </div>
            </div>)}
          </li>;
        })}</ul> : <ClinicalEmpty title="No availability has been added for this organization" />}
      </Panel>
    </ClinicalResult>
    <Panel title="Availability exceptions" icon={CalendarOff} action={
      <Button variant="outline" onClick={() => setEditingException("new")}>Add exception</Button>}>
      <ClinicalResult {...exceptions} label="Loading availability exceptions…">
        {exceptions.data?.exceptions.length ? <ul className="clinical-list clinical-cards">{exceptions.data.exceptions.map(entry => <li key={entry.id} className="ds-card clinical-item">
          <h3>{entry.kind === "AVAILABLE" ? "Special hours" : entry.start_time ? "Unavailable hours" : "Unavailable or on leave"}</h3>
          <p>{displayDate(entry.date)}{entry.end_date !== entry.date && ` – ${displayDate(entry.end_date)}`}</p>
          {entry.start_time && entry.end_time && <p>{timeRange(entry.start_time, entry.end_time)}{entry.slot_duration_minutes && ` · ${entry.slot_duration_minutes}-minute visits`}</p>}
          {entry.reason && <p>{entry.reason}</p>}
          <div className="clinical-actions">
            <Button variant="outline" onClick={() => setEditingException(entry)}>Edit exception</Button>
            <Button variant="ghost" onClick={() => { action.setError(""); setRemovingException(entry); }}>Remove exception</Button>
          </div>
        </li>)}</ul> : <ClinicalEmpty title="No availability exceptions" />}
      </ClinicalResult>
    </Panel>
    {editing && <Dialog title={current ? "Edit availability" : "Add availability"} busy={action.busy} onDismiss={() => setEditing(undefined)}>
      <form className="ds-dialog-form" onSubmit={save}>
        <p>{facility}</p>
        <label>Day<select className="ds-control" name="weekday" defaultValue={current?.weekday} disabled={action.busy}>
          {weekdays.map((day, index) => <option value={index} key={day}>{day}</option>)}
        </select></label>
        <div className="schedule-form-times">
          <label>Start time<input className="ds-control" name="start_time" type="time" defaultValue={current?.start_time.slice(0, 5)} required disabled={action.busy} /></label>
          <label>End time<input className="ds-control" name="end_time" type="time" defaultValue={current?.end_time.slice(0, 5)} required disabled={action.busy} /></label>
        </div>
        <label>Slot length (minutes)<input className="ds-control" name="slot_duration_minutes" type="number" min={5} max={240}
          defaultValue={current?.slot_duration_minutes ?? 30} required disabled={action.busy} /></label>
        <fieldset className="clinical-entry" disabled={action.busy}>
          <legend>Breaks</legend>
          {breakRows.map((entry, index) => <div className="schedule-break-row" key={entry.id}>
            <div className="schedule-form-times">
              <label>Break {index + 1} start<input className="ds-control" type="time" name={`break_start_${entry.id}`} defaultValue={entry.start_time.slice(0, 5)} required /></label>
              <label>Break {index + 1} end<input className="ds-control" type="time" name={`break_end_${entry.id}`} defaultValue={entry.end_time.slice(0, 5)} required /></label>
            </div>
            <Button variant="ghost" aria-label={`Remove break ${index + 1}`} onClick={() => setBreakRows(rows => rows.filter(row => row.id !== entry.id))}>Remove break</Button>
          </div>)}
          <div><Button variant="outline" onClick={() => {
            const entry = { id: nextBreakId.current++, start_time: "", end_time: "" };
            setBreakRows(rows => [...rows, entry]);
          }}>Add break</Button></div>
        </fieldset>
        {current && <label>Availability active<input type="checkbox" name="active" defaultChecked={current.is_active} disabled={action.busy} /></label>}
        <Feedback error={action.error} />
        <div className="ds-dialog-actions"><Button variant="outline" disabled={action.busy} onClick={() => setEditing(undefined)}>Cancel</Button>
          <Button type="submit" busy={action.busy}>Save availability</Button></div>
      </form>
    </Dialog>}
    {editingException && <ScheduleExceptionForm organizationId={organization.id} facility={facility}
      exception={editingException === "new" ? undefined : editingException} onDismiss={() => setEditingException(undefined)} onSaved={finishException} />}
    {removingException && <Dialog title="Remove this availability exception?" busy={action.busy} onDismiss={() => setRemovingException(undefined)}>
      <div className="clinical-stack">
        <p>Regular availability applies again on the affected dates unless another exception covers them.</p>
        <Feedback error={action.error} />
        <div className="ds-dialog-actions">
          <Button variant="outline" autoFocus disabled={action.busy} onClick={() => setRemovingException(undefined)}>Keep exception</Button>
          <Button variant="destructive" busy={action.busy} onClick={() => {
            void action.run(signal => protectedRequest<{ id: number }>(`${exceptionPath}${removingException.id}/`, {
              method: "DELETE", signal, body: JSON.stringify({ organization_id: organization.id }),
            }), response => {
              if (response.id === removingException.id) finishException("Availability exception removed.");
              else action.setError("Exception removal could not be confirmed.");
            });
          }}>Confirm removal</Button>
        </div>
      </div>
    </Dialog>}
    {deactivating && <Dialog title="Deactivate availability?" busy={action.busy} onDismiss={() => setDeactivating(undefined)}>
      <div className="clinical-stack"><p>Confirmed appointments remain active.</p><Feedback error={action.error} />
        <div className="ds-dialog-actions"><Button variant="outline" autoFocus disabled={action.busy} onClick={() => setDeactivating(undefined)}>Keep active</Button>
          <Button variant="destructive" busy={action.busy} onClick={() => {
            void action.run(signal => protectedRequest<{ id: number; is_active: boolean }>(`/doctor/availability/${deactivating.id}/`, {
              method: "DELETE", signal, body: JSON.stringify({ organization_id: organization.id }),
            }), response => {
              if (response.id === deactivating.id && response.is_active === false) finish("Availability deactivated.");
              else action.setError("Deactivation could not be confirmed.");
            });
          }}>Confirm deactivation</Button>
        </div>
      </div>
    </Dialog>}
  </div>;
}
