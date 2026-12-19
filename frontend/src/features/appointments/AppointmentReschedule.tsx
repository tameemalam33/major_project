import { useRef, useState, type FormEvent } from "react";
import { Button, Dialog } from "../../components/ui";
import { ProtectedRequestError } from "../../lib/protectedResource";
import { displayDate, displayTime } from "../patient/patientData";
import { Feedback } from "../patient/PatientUI";
import { patientRequest, useActionSignal } from "../patient/patientRequest";
import type { AppointmentDetailData } from "./AppointmentDetails";
import AppointmentSlots from "./AppointmentSlots";
import { scheduleClock, scheduleZoneLabel, validScheduleDate, type AppointmentSlot } from "./scheduleData";

export default function AppointmentReschedule({ appointment, onDismiss, onSaved }: {
  appointment: AppointmentDetailData;
  onDismiss: () => void;
  onSaved: (message: string) => void;
}) {
  const timezone = appointment.timezone ?? appointment.organization.timezone;
  const today = scheduleClock(timezone).date;
  const [date, setDate] = useState(appointment.appointment_date >= today ? appointment.appointment_date : today);
  const [choice, setChoice] = useState<{ slot: AppointmentSlot; timezone?: string }>();
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const lock = useRef(false);
  const actionSignal = useActionSignal();
  const validDate = validScheduleDate(date) && date >= today;

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const signal = actionSignal();
    if (!signal || lock.current || !validDate || !choice?.slot.is_available) return;
    const { slot, timezone: slotTimezone } = choice;
    const reason = String(new FormData(event.currentTarget).get("reason") ?? "").trim();
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      const { appointment: saved } = await patientRequest<{ appointment?: Pick<AppointmentDetailData, "id" | "appointment_date" | "start_time"> }>(
        `/patient/appointments/${appointment.id}/reschedule/`, {
          method: "POST", signal, body: JSON.stringify({
            new_date: date, new_time: slot.start_time.slice(0, 5), reason, scheduled_start: slot.scheduled_start,
          }),
        },
      );
      if (saved?.id !== appointment.id || saved.appointment_date !== date || saved.start_time.slice(0, 5) !== slot.start_time.slice(0, 5)) {
        throw new Error("The new time could not be confirmed. Check Appointments before trying again.");
      }
      onSaved(`Appointment rescheduled to ${displayDate(date)} at ${displayTime(slot.start_time)} (${scheduleZoneLabel(slotTimezone ?? timezone)}).`);
    } catch (failure) {
      if (signal.aborted) return;
      if (failure instanceof ProtectedRequestError && failure.status === 409) {
        setChoice(undefined);
        setRevision(previous => previous + 1);
        setError(`${failure.message} Review the refreshed times or reopen the appointment to check its status.`);
      } else {
        setError(failure instanceof Error ? failure.message : "The new time could not be confirmed.");
      }
    } finally {
      lock.current = false;
      if (!signal.aborted) setBusy(false);
    }
  }

  return <Dialog title="Reschedule appointment" busy={busy} onDismiss={onDismiss}>
    <form className="ds-dialog-form" onSubmit={event => void save(event)}>
      <p>{appointment.doctor.name} · {appointment.organization.name}</p>
      <p>Current appointment: {displayDate(appointment.appointment_date)} at {displayTime(appointment.start_time)} ({scheduleZoneLabel(timezone)})</p>
      <label>New appointment date<input className="ds-control" type="date" value={date} min={today} required disabled={busy}
        onChange={event => { setDate(event.target.value); setChoice(undefined); setError(""); }} /></label>
      {validDate && <AppointmentSlots key={`${date}/${revision}`} doctorId={appointment.doctor.id}
        organizationId={appointment.organization.id} date={date} timezone={timezone} appointmentId={appointment.id}
        currentStart={date === appointment.appointment_date ? appointment.start_time : undefined}
        selected={choice?.slot} disabled={busy} onSelect={(slot, zone) => { setChoice({ slot, timezone: zone }); setError(""); }} />}
      <label>Reason (optional)<textarea className="ds-control" name="reason" rows={2} maxLength={500} disabled={busy} /></label>
      <Feedback error={error} />
      <div className="ds-dialog-actions">
        <Button variant="outline" disabled={busy} onClick={onDismiss}>Keep appointment</Button>
        <Button type="submit" busy={busy} disabled={!choice}>Confirm reschedule</Button>
      </div>
    </form>
  </Dialog>;
}
