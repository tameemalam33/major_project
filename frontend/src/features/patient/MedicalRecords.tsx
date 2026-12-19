import { ClipboardList, HeartPulse } from "lucide-react";
import { EmptyState, PatientHeader, PatientLink, PatientResult } from "./PatientUI";
import { displayDate } from "./patientData";
import { usePatientResource } from "./patientRequest";
import type { Prescription } from "./Prescriptions";

type Note = {
  id: number; doctor_name: string; doctor_specialization: string; organization_name: string;
  appointment: number | null; symptoms: string; diagnosis: string; clinical_observations: string;
  treatment_plan: string; follow_up_date: string | null; created_at: string;
};
type Vitals = {
  id: number; organization_name: string; recorded_by_name: string; appointment: number | null;
  blood_pressure: string | null; heart_rate: number | null; oxygen_saturation: number | null;
  temperature: string | null; weight: string | null; height: string | null; notes: string; recorded_at: string;
};
type Records = { consultation_notes: Note[]; vitals: Vitals[]; prescriptions: Prescription[] };

function ConsultationDetails({ note }: { note: Note }) {
  return <dl className="patient-facts">{[
    ["Symptoms", note.symptoms], ["Diagnosis", note.diagnosis], ["Clinical observations", note.clinical_observations],
    ["Treatment plan", note.treatment_plan], ["Follow-up date", note.follow_up_date && displayDate(note.follow_up_date)],
  ].filter(([, value]) => Boolean(value)).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}

function VitalsDetails({ vitals }: { vitals: Vitals }) {
  const entries = [
    ["Blood pressure", vitals.blood_pressure, "mmHg"], ["Heart rate", vitals.heart_rate, "bpm"],
    ["Temperature", vitals.temperature, "°C"], ["Oxygen saturation", vitals.oxygen_saturation, "%"],
    ["Height", vitals.height, "cm"], ["Weight", vitals.weight, "kg"],
  ].filter(([, value]) => value != null && value !== "");
  return <><dl className="patient-vital-grid">{entries.map(([label, value, unit]) =>
    <div key={label}><dt>{label}</dt><dd>{value}{unit === "%" ? unit : " " + unit}</dd></div>)}</dl>
    {vitals.notes && <div><h3>Recording notes</h3><p>{vitals.notes}</p></div>}</>;
}

export default function MedicalRecords() {
  const query = usePatientResource<Records>("/patient/records/");
  const details = query.data;
  const entries = [
    ...(details?.consultation_notes ?? []).map(note => ({ date: note.created_at, note })),
    ...(details?.vitals ?? []).map(vitals => ({ date: vitals.recorded_at, vitals })),
  ].sort((first, second) => Date.parse(second.date) - Date.parse(first.date));

  return <div className="patient-stack">
    <PatientHeader title="Medical records" description="Consultation notes and vitals recorded by your care team." actions={
      <PatientLink className="ds-button outline" section="vault">Open patient-uploaded files</PatientLink>} />
    <PatientResult {...query} label="Loading your medical records…">
      {entries.length ? entries.map((entry, index) => {
        const note = "note" in entry ? entry.note : undefined;
        const vitals = "vitals" in entry ? entry.vitals : undefined;
        const record = note ?? vitals;
        if (!record) return null;
        const availablePrescriptions = record.appointment
          ? details?.prescriptions.filter(rx => rx.appointment === record.appointment) : [];
        const Icon = note ? ClipboardList : HeartPulse;
        return <details className="ds-card patient-disclosure" key={(note ? "note" : "vitals") + record.id} open={index === 0}>
          <summary><span className="patient-icon"><Icon size={20} aria-hidden /></span>
            <span><strong>{note ? "Consultation" : "Recorded vitals"}</strong>
              <small>{[note?.doctor_name ?? vitals?.recorded_by_name, record.organization_name].filter(Boolean).join(" · ")}</small></span>
            <time dateTime={entry.date}>{displayDate(entry.date, true)}</time>
          </summary>
          <div className="patient-disclosure-body patient-stack">
            {note && <ConsultationDetails note={note} />}
            {vitals && <VitalsDetails vitals={vitals} />}
            {(record.appointment || !!availablePrescriptions?.length) && <div className="patient-actions">
              {record.appointment && <PatientLink section="appointments" query={`?appointment=${record.appointment}`}>Related appointment</PatientLink>}
              {availablePrescriptions?.map(rx => <PatientLink key={rx.id} section="prescriptions" query={`?prescription=${rx.id}`}>
                Prescription · {displayDate(rx.prescribed_date)}</PatientLink>)}
            </div>}
          </div>
        </details>;
      }) : <div className="ds-card patient-panel"><EmptyState icon={ClipboardList} title="No clinician records yet">
        Consultations and vitals entered by your care team will be listed here.
      </EmptyState></div>}
      {!!details?.prescriptions.length && <PatientLink section="prescriptions">View all digital prescriptions</PatientLink>}
    </PatientResult>
  </div>;
}
