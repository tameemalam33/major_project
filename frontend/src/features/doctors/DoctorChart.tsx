import { lazy, Suspense, useState } from "react";
import { Activity, ClipboardList, Pill, UserRound } from "lucide-react";
import type { OrganizationSummary } from "../../app/useAccount";
import { Button, LoadingState } from "../../components/ui";
import { useProtectedResource } from "../../lib/protectedResource";
import { displayDate, displayTime } from "../patient/patientData";
import { ClinicalEmpty, ClinicalResult, FactGrid, Feedback, Panel, VitalHistory } from "../clinical/ClinicalUI";
import { scopedApi, type Vitals } from "../clinical/clinicalData";
import type { CarePatient, Encounter } from "./DoctorPeople";

const ClinicalEntryDialog = lazy(() => import("./DoctorClinicalEntry"));

type Note = {
  id: number; created_at: string; diagnosis: string; symptoms: string; clinical_observations?: string;
  treatment_plan: string; follow_up_date?: string; appointment: number | null;
};
type Medicine = { name: string; dosage?: string; frequency?: string; duration?: string; instructions?: string };
type Prescription = { id: number; prescribed_date: string; diagnosis: string; medicines: Medicine[]; instructions?: string };
type Chart = {
  patient: { id: number; name: string; email: string; phone_number: string };
  vitals: Vitals[]; consultation_notes: Note[]; prescriptions: Prescription[];
};

export default function DoctorChart({ patient, organization, appointmentId }: {
  patient: CarePatient; organization: OrganizationSummary; appointmentId?: number;
}) {
  const query = useProtectedResource<Chart>(scopedApi(`/doctor/patients/${patient.patient_id}/records/`, organization.id));
  const [message, setMessage] = useState("");
  const data = query.data?.patient.id === patient.patient_id ? query.data : undefined;
  const appointment = patient.appointments.find(item => item.id === appointmentId && item.organization_id === organization.id);
  const vitals = data?.vitals ?? [];
  return <ClinicalResult {...query} label="Loading the authorized chart…">
    {data ? <div className="clinical-stack">
      <Feedback message={message} />
      <Panel title="Patient details" icon={UserRound}>
        <FactGrid values={[
          ["Patient", data.patient.name], ["Age at latest visit", patient.age],
          ["Gender", patient.gender], ["Phone", data.patient.phone_number || patient.phone],
        ]} />
        {appointment ? <div className="clinical-stack clinical-encounter">
          <div><strong>Selected encounter</strong><p>{displayDate(appointment.date)} at {displayTime(appointment.time)} · {organization.name}</p>
            {appointment.reason && <p>{appointment.reason}</p>}</div>
          <EncounterActions key={appointment.id} patient={patient} appointment={appointment} organization={organization}
            onSaved={text => { setMessage(text); query.reload(); }} />
        </div> : <div className="clinical-encounter"><p>Select an authorized appointment to record a consultation note or issue a prescription.</p></div>}
      </Panel>
      <div className="clinical-columns">
        <div className="clinical-stack">
          <Panel title="Consultation history" icon={ClipboardList}>
            {data.consultation_notes.length ? <ul className="clinical-list clinical-history">{data.consultation_notes.map(note =>
              <li key={note.id}><details><summary><strong>{note.diagnosis}</strong> · {displayDate(note.created_at, true)}{note.appointment === appointment?.id ? " · Selected encounter" : ""}</summary>
                <FactGrid values={[
                  ["Symptoms", note.symptoms], ["Clinical observations", note.clinical_observations],
                  ["Treatment plan", note.treatment_plan], ["Follow-up date", note.follow_up_date && displayDate(note.follow_up_date)],
                ]} />
              </details></li>)}</ul> : <ClinicalEmpty title="No consultation notes at this organization" />}
          </Panel>
          <Panel title="Digital prescriptions" icon={Pill}>
            {data.prescriptions.length ? <ul className="clinical-list clinical-history">{data.prescriptions.map(prescription =>
              <li key={prescription.id}><details><summary><strong>{prescription.diagnosis}</strong> · {displayDate(prescription.prescribed_date)}</summary>
                <ul className="clinical-list">{Array.isArray(prescription.medicines) && prescription.medicines.map((medicine, index) => medicine &&
                  <li key={index}><strong>{medicine.name}</strong><FactGrid values={[
                    ["Dosage", medicine.dosage], ["Frequency", medicine.frequency], ["Duration", medicine.duration], ["Instructions", medicine.instructions],
                  ]} /></li>)}</ul>{prescription.instructions && <p>{prescription.instructions}</p>}
              </details></li>)}</ul> : <ClinicalEmpty title="No digital prescriptions at this organization" />}
          </Panel>
        </div>
        <Panel title="Recorded vitals" icon={Activity}><VitalHistory readings={vitals} /></Panel>
      </div>
    </div> : <p className="clinical-error" role="alert">This chart could not be verified for the selected patient.</p>}
  </ClinicalResult>;
}

function EncounterActions({ patient, appointment, organization, onSaved }: {
  patient: CarePatient; appointment: Encounter; organization: OrganizationSummary; onSaved: (message: string) => void;
}) {
  const [entry, setEntry] = useState<"note" | "prescription">();
  return <>
    <div className="clinical-actions">
      <Button onClick={() => setEntry("note")}>Write consultation note</Button>
      <Button variant="outline" onClick={() => setEntry("prescription")}>Issue prescription</Button>
    </div>
    {entry && <Suspense fallback={<LoadingState label="Loading clinical form…" />}>
      <ClinicalEntryDialog mode={entry} patient={patient} appointment={appointment} organization={organization}
        onDismiss={() => setEntry(undefined)} onSaved={message => { setEntry(undefined); onSaved(message); }} />
    </Suspense>}
  </>;
}
