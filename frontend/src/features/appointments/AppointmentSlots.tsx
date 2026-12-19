import { usePatientResource } from "../patient/patientRequest";
import { PatientResult } from "../patient/PatientUI";
import { displayTime } from "../patient/patientData";
import { scheduleZoneLabel, type AppointmentSlot } from "./scheduleData";
import "./BookingPage.css";

const unavailableLabels: Record<string, string> = { PAST: "Passed", BOOKED: "Booked", PATIENT_CONFLICT: "Overlaps a visit" };

export default function AppointmentSlots({ doctorId, organizationId, date, timezone, appointmentId, currentStart, selected, onSelect, disabled,
  endpoint = "/patient/availability/" }: {
  doctorId: number;
  organizationId: number;
  date: string;
  timezone?: string;
  appointmentId?: number;
  currentStart?: string;
  selected?: AppointmentSlot;
  onSelect: (slot: AppointmentSlot, timezone?: string) => void;
  disabled: boolean;
  endpoint?: string;
}) {
  const params = new URLSearchParams({ doctor_id: String(doctorId), organization_id: String(organizationId), date });
  if (appointmentId !== undefined) params.set("appointment_id", String(appointmentId));
  const query = usePatientResource<{ slots: AppointmentSlot[]; timezone?: string }>(endpoint + "?" + params);
  const slots = query.data?.slots ?? [];
  const zone = query.data?.timezone || timezone;
  const isCurrent = (slot: AppointmentSlot) => slot.start_time.slice(0, 5) === currentStart?.slice(0, 5);
  const canChoose = (slot: AppointmentSlot) => slot.is_available && !isCurrent(slot);
  return <PatientResult {...query} label="Checking appointment availability…">
    <fieldset className="patient-time-slots" disabled={disabled}>
      <legend>Appointment time</legend>
      <p className="patient-muted">Facility time · {scheduleZoneLabel(zone)}</p>
      {slots.length > 0 ? <div>{slots.map(slot => (
        <label key={slot.scheduled_start ?? `${slot.start_time}-${slot.end_time}`} data-unavailable={!canChoose(slot)}>
          <input type="radio" name="slot" value={slot.start_time} disabled={!canChoose(slot)}
            checked={slot.scheduled_start
              ? selected?.scheduled_start === slot.scheduled_start
              : selected?.start_time === slot.start_time && selected.end_time === slot.end_time}
            onChange={() => onSelect(slot, zone)} />
          <span>{displayTime(slot.start_time)}{!canChoose(slot) && <small>{isCurrent(slot)
            ? "Current time" : unavailableLabels[slot.status] ?? "Unavailable"}</small>}</span>
        </label>
      ))}</div> : null}
      {!slots.some(canChoose) && <p className="patient-muted" role="status">No available times for this date. Try a different date.</p>}
    </fieldset>
  </PatientResult>;
}
