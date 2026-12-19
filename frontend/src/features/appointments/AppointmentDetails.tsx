import { Button, Dialog } from "../../components/ui";
import { appointmentStatus, displayDate, displayTime } from "../patient/patientData";
import { StatusBadge } from "../patient/PatientUI";
import PatientQueue from "../clinical/PatientQueue";
import { scheduleZoneLabel } from "./scheduleData";

export type AppointmentDetailData = {
  id: number;
  doctor: { id: number; name: string; specialization: string; qualification?: string };
  organization: { id: number; name: string; city: string; address: string; timezone?: string };
  appointment_date: string;
  start_time: string;
  end_time: string;
  visit_type: "HOSPITAL" | "HOME";
  patient_name: string;
  patient_age: number;
  patient_gender: string;
  patient_phone: string;
  reason_for_visit: string;
  existing_conditions?: string;
  home_address?: string;
  status: "PENDING" | "CONFIRMED" | "COMPLETED" | "CANCELLED" | "REJECTED";
  created_at?: string;
  timezone?: string;
  scheduled_start?: string | null;
  scheduled_end?: string | null;
};

export default function AppointmentDetails({ appointment, onClose, onCancel, onReschedule }: {
  appointment: AppointmentDetailData; onClose: () => void; onCancel?: () => void; onReschedule?: () => void;
}) {
  const { doctor, organization } = appointment;
  return <Dialog title="Appointment details" onDismiss={onClose}>
    <div className="patient-stack">
      <div><StatusBadge value={appointment.status} label={appointmentStatus(appointment.status)} />
        <h3>{doctor.name}</h3><p>{[doctor.specialization, doctor.qualification].filter(Boolean).join(" · ")}</p>
      </div>
      <dl className="patient-facts">{[
        ["Organization", organization.name], ["Visit type", appointment.visit_type === "HOME" ? "Home visit" : "Facility visit"],
        ["Address", appointment.visit_type === "HOME" ? appointment.home_address : [organization.address, organization.city].filter(Boolean).join(", ")],
        ["Appointment date", displayDate(appointment.appointment_date)],
        ["Facility time", `${displayTime(appointment.start_time)}–${displayTime(appointment.end_time)} · ${scheduleZoneLabel(appointment.timezone ?? organization.timezone)}`],
        ["Patient", appointment.patient_name], ["Contact phone", appointment.patient_phone],
        ["Reason for visit", appointment.reason_for_visit], ["Existing conditions", appointment.existing_conditions],
        ["Requested", appointment.created_at && displayDate(appointment.created_at, true)],
      ].filter(([, value]) => Boolean(value)).map(([label, value]) =>
        <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      {appointment.status === "CONFIRMED" && <PatientQueue appointmentId={appointment.id} />}
      <div className="ds-dialog-actions"><Button variant="outline" onClick={onClose}>Close</Button>
        {onReschedule && <Button variant="secondary" onClick={onReschedule}>Reschedule</Button>}
        {onCancel && <Button variant="destructive" onClick={onCancel}>Cancel appointment</Button>}</div>
    </div>
  </Dialog>;
}
