import { useState } from "react";
import { Building2, CalendarDays, Clock3, Stethoscope } from "lucide-react";
import { useLocation } from "../../app/navigation";
import { Button, Dialog } from "../../components/ui";
import { appointmentStatus, displayDate, displayTime } from "../patient/patientData";
import { EmptyState, Feedback, PatientHeader, PatientLink, PatientResult, StatusBadge } from "../patient/PatientUI";
import { patientRequest, useActionSignal, usePatientResource } from "../patient/patientRequest";
import AppointmentDetails, { type AppointmentDetailData } from "./AppointmentDetails";
import AppointmentReschedule from "./AppointmentReschedule";
import { isFutureVisit, scheduleZoneLabel } from "./scheduleData";

const views = [
  ["upcoming", "Upcoming"], ["pending", "Pending"], ["confirmed", "Confirmed"], ["completed", "Completed"],
  ["previous", "Previous"], ["cancelled", "Cancelled"], ["all", "All appointments"],
] as const;

export default function AppointmentHistory() {
  const location = useLocation();
  const params = new URL(location, window.location.origin).searchParams;
  const view = params.get("view") ?? "upcoming";
  const requested = params.get("appointment");
  const query = usePatientResource<{ appointments: AppointmentDetailData[] }>("/patient/appointments/");
  const [selected, setSelected] = useState<number | null>(null);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState<AppointmentDetailData>();
  const [rescheduling, setRescheduling] = useState<AppointmentDetailData>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const actionSignal = useActionSignal();
  const appointments = query.data?.appointments ?? [];
  const detail = appointments.find(appointment =>
    appointment.id === selected || (selected === null && requested !== dismissed && String(appointment.id) === requested));
  const now = new Date();
  const upcoming = (appointment: AppointmentDetailData) =>
    isFutureVisit({ ...appointment, timezone: appointment.timezone ?? appointment.organization.timezone }, now);
  const visible = appointments.filter(appointment => {
    switch (view) {
      case "upcoming": return upcoming(appointment);
      case "previous": return !upcoming(appointment);
      case "pending": return appointment.status === "PENDING";
      case "confirmed": return appointment.status === "CONFIRMED";
      case "completed": return appointment.status === "COMPLETED";
      case "cancelled": return appointment.status === "CANCELLED" || appointment.status === "REJECTED";
      default: return true;
    }
  });
  if (view === "upcoming") visible.sort((left, right) => {
    if (left.scheduled_start && right.scheduled_start) return Date.parse(left.scheduled_start) - Date.parse(right.scheduled_start);
    return left.appointment_date.localeCompare(right.appointment_date) || left.start_time.localeCompare(right.start_time);
  });

  function dismiss() {
    setSelected(null);
    setDismissed(requested);
  }

  async function cancel() {
    const signal = actionSignal();
    if (!signal || !cancelling || busy) return;
    setBusy(true); setError(""); setMessage("");
    try {
      await patientRequest(`/patient/appointments/${cancelling.id}/cancel/`, { method: "POST", signal });
      if (!signal.aborted) {
        dismiss(); setCancelling(undefined);
        setMessage("Your appointment was cancelled.");
        query.reload();
      }
    } catch (failure) {
      if (!signal.aborted) setError(failure instanceof Error ? failure.message : "Could not cancel this appointment.");
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  function confirmCancellation(appointment: AppointmentDetailData) {
    setError("");
    setCancelling(appointment);
  }

  return <div className="patient-stack">
    <PatientHeader title="Appointments" description="Track your requests, see upcoming visits, and review your appointment history." actions={
      <PatientLink section="doctors" className="ds-button primary"><Stethoscope size={18} aria-hidden />Find a doctor</PatientLink>} />
    <nav className="patient-filter-tabs" aria-label="Appointment views">{views.map(([id, label]) =>
      <PatientLink key={id} section="appointments" query={`?view=${id}`} current={view === id}
        className={view === id ? "ds-button secondary" : "ds-button ghost"}>{label}</PatientLink>)}</nav>
    <Feedback message={message} />
    <PatientResult {...query} label="Loading your appointments…">
      {requested && dismissed !== requested && !appointments.some(appointment => String(appointment.id) === requested) &&
        <p className="patient-alert" role="status">This appointment is unavailable.</p>}
      {visible.length ? <ul className="patient-appointment-list">{visible.map(appointment => <li key={appointment.id} className="ds-card patient-appointment">
        <span className="patient-icon"><CalendarDays size={23} aria-hidden /></span>
        <div className="patient-appointment-identity">
          <h2>{appointment.doctor.name}</h2><p>{appointment.doctor.specialization}</p>
          <p><Building2 size={15} aria-hidden />{appointment.organization.name}</p>
        </div>
        <div className="patient-appointment-time"><strong>{displayDate(appointment.appointment_date)}</strong>
          <span><Clock3 size={15} aria-hidden />{displayTime(appointment.start_time)}–{displayTime(appointment.end_time)}</span>
          <small>{scheduleZoneLabel(appointment.timezone ?? appointment.organization.timezone)}</small>
        </div>
        <div className="patient-appointment-actions">
          <StatusBadge value={appointment.status} label={appointmentStatus(appointment.status)} />
          <Button variant="outline" onClick={() => setSelected(appointment.id)} aria-label={`View appointment with ${appointment.doctor.name} on ${displayDate(appointment.appointment_date)}`}>View details</Button>
        </div>
      </li>)}</ul> : <div className="ds-card patient-panel"><EmptyState icon={CalendarDays} title="No appointments in this view">
        {view === "upcoming" ? "Find a doctor to request your next visit." : "Choose another view to see your other appointments."}
      </EmptyState></div>}
    </PatientResult>
    {detail && !cancelling && !rescheduling && <AppointmentDetails appointment={detail} onClose={dismiss}
      onCancel={upcoming(detail) ? () => confirmCancellation(detail) : undefined}
      onReschedule={upcoming(detail) ? () => setRescheduling(detail) : undefined} />}
    {rescheduling && <AppointmentReschedule appointment={rescheduling} onDismiss={() => setRescheduling(undefined)}
      onSaved={text => {
        dismiss(); setRescheduling(undefined);
        setMessage(text); query.reload();
      }} />}
    {cancelling && <Dialog title="Cancel this appointment?" busy={busy} onDismiss={() => setCancelling(undefined)}>
      <div className="patient-stack"><p>{cancelling.doctor.name} · {displayDate(cancelling.appointment_date)} at {displayTime(cancelling.start_time)}</p>
        <Feedback error={error} />
        <div className="ds-dialog-actions"><Button variant="outline" autoFocus disabled={busy} onClick={() => setCancelling(undefined)}>Keep appointment</Button>
          <Button variant="destructive" busy={busy} onClick={() => void cancel()}>{busy ? "Cancelling…" : "Confirm cancellation"}</Button></div>
      </div>
    </Dialog>}
  </div>;
}
