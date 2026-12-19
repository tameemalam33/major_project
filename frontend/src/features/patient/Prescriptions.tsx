import { Pill } from "lucide-react";
import { useLocation } from "../../app/navigation";
import { EmptyState, PatientHeader, PatientLink, PatientResult } from "./PatientUI";
import { displayDate } from "./patientData";
import { usePatientResource } from "./patientRequest";

type Medicine = { name?: string; dosage?: string; frequency?: string; duration?: string; instructions?: string };

export type Prescription = {
  id: number; doctor_name: string; doctor_specialization: string; organization_name: string; prescribed_date: string;
  diagnosis: string; instructions: string; medicines: Medicine[]; appointment?: number | null;
};

export default function Prescriptions() {
  const location = useLocation();
  const selected = new URL(location, window.location.origin).searchParams.get("prescription");
  const query = usePatientResource<{ prescriptions: Prescription[] }>("/patient/prescriptions/");
  const prescriptions = query.data?.prescriptions ?? [];
  const requested = prescriptions.find(rx => String(rx.id) === selected);

  return <div className="patient-stack">
    <PatientHeader title="Prescriptions" description="Digital prescriptions issued by your care team." actions={
      <PatientLink section="vault" className="ds-button outline">Open uploaded files</PatientLink>} />
    <PatientResult {...query} label="Loading your prescriptions…">
      {selected && !requested && <p className="patient-alert" role="status">This prescription is unavailable.</p>}
      {prescriptions.length ? (requested ? [requested, ...prescriptions.filter(rx => rx !== requested)] : prescriptions).map(rx =>
        <details className="ds-card patient-disclosure" key={`${selected}:${rx.id}`} open={rx === (requested ?? prescriptions[0])}>
          <summary><span className="patient-icon"><Pill size={20} aria-hidden /></span>
            <span><strong>{rx.doctor_name}</strong><small>{[rx.doctor_specialization, rx.organization_name].filter(Boolean).join(" · ")}</small></span>
            <time dateTime={rx.prescribed_date}>{displayDate(rx.prescribed_date)}</time>
          </summary>
          <div className="patient-disclosure-body patient-stack">
            {rx.diagnosis && <div><h3>Diagnosis</h3><p>{rx.diagnosis}</p></div>}
            <div><h3>Medicines</h3>
              {Array.isArray(rx.medicines) && rx.medicines.length ? <ul className="patient-medicine-list">
                {rx.medicines.map((medicine, index) => medicine && typeof medicine === "object" && <li key={index}>
                  <h4>{medicine.name || "Medicine"}</h4>
                  <dl className="patient-facts">{[
                    ["Dosage", medicine.dosage], ["Frequency", medicine.frequency],
                    ["Duration", medicine.duration], ["Instructions", medicine.instructions],
                  ].filter(([, value]) => typeof value === "string" && value.trim()).map(([label, value]) =>
                    <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
                </li>)}</ul> : <p>No medicine details were recorded.</p>}
            </div>
            {rx.instructions && <div><h3>Care team instructions</h3><p>{rx.instructions}</p></div>}
            {rx.appointment && <PatientLink section="appointments" query={`?appointment=${rx.appointment}`}>Related appointment</PatientLink>}
          </div>
        </details>) : <div className="ds-card patient-panel"><EmptyState icon={Pill} title="No digital prescriptions yet">
          Prescriptions will appear here when your care team issues them through Mediqo.
        </EmptyState></div>}
    </PatientResult>
  </div>;
}
