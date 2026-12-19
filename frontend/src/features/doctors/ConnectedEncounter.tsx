import { lazy, Suspense, useState } from "react";
import { Activity, ClipboardList, Pill, UserRound } from "lucide-react";
import type { OrganizationSummary } from "../../app/useAccount";
import { Button, LoadingState } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { displayDate, displayTime } from "../patient/patientData";
import ClinicalMessages from "../clinical/ClinicalMessages";
import { Badge, ClinicalEmpty, ClinicalResult, FactGrid, Feedback, Panel, useClinicalAction, VitalHistory } from "../clinical/ClinicalUI";
import MedicationPanel from "../clinical/MedicationPanel";
import PatientQueue from "../clinical/PatientQueue";
import { encounterApi, type ClinicalNote, type EncounterWorkspace, type Prescription } from "../clinical/encounterData";
import ConsultationDraft from "./ConsultationDraft";
import DoctorClinicalEntry from "./DoctorClinicalEntry";
import { EncounterFollowUps, EncounterTasks } from "./EncounterCare";
import type { CarePatient, Encounter } from "./DoctorPeople";

const DoctorVault = lazy(() => import("./DoctorVault"));

type Props = { patient: CarePatient; appointment: Encounter; organization: OrganizationSummary };

export default function ConnectedEncounter(props: Props) {
  const { patient, appointment, organization } = props;
  const resource = useProtectedResource<EncounterWorkspace>(encounterApi(appointment.id, "workspace", organization.id));
  const data = resource.data;
  return <ClinicalResult {...resource} label="Loading the encounter workspace…">
    {data?.appointment.id === appointment.id && data.appointment.organization_id === organization.id &&
      data.patient.id === patient.patient_id
      ? <EncounterPanels {...props} initial={data} />
      : <Feedback error="This encounter could not be verified for the selected patient and organization." />}
  </ClinicalResult>;
}

function EncounterPanels({ patient, appointment, organization, initial }: Props & { initial: EncounterWorkspace }) {
  const [data, setData] = useState(initial);
  const [vault, setVault] = useState(false);
  const [issuing, setIssuing] = useState(false);
  const [message, setMessage] = useState("");
  const [queueRevision, setQueueRevision] = useState(0);
  const refresh = useClinicalAction();
  const scope = { organizationId: organization.id, appointmentId: appointment.id };
  const active = data.appointment.status === "CONFIRMED";
  const assignedNurses = data.nurses.filter(nurse => data.tasks.some(task => task.nurse_id === nurse.id));

  function refreshClinicalRecords() {
    void refresh.run(signal => protectedRequest<EncounterWorkspace>(encounterApi(appointment.id, "workspace", organization.id), {
      signal,
    }), result => {
      if (result.appointment.id !== appointment.id || result.appointment.organization_id !== organization.id ||
          result.patient.id !== patient.patient_id) {
        refresh.setError("The refreshed records could not be verified.");
        return;
      }
      setData(previous => ({ ...previous, vitals: result.vitals, notes: result.notes, prescriptions: result.prescriptions }));
    });
  }

  function complete(note: ClinicalNote) {
    setData(current => ({
      ...current, appointment: { ...current.appointment, status: "COMPLETED" },
      notes: [note, ...current.notes.filter(row => row.id !== note.id)],
    }));
    setQueueRevision(current => current + 1);
  }

  return <div className="clinical-stack">
    <Panel title="Encounter workspace" icon={UserRound}>
      <div className="clinical-titlebar">
        <strong>{data.patient.name}</strong><Badge status={data.appointment.status} />
      </div>
      <FactGrid values={[
        ["Organization", organization.name], ["Visit", `${displayDate(appointment.date)} at ${displayTime(appointment.time)}`],
        ["Age at visit", data.patient.age], ["Gender", data.patient.gender], ["Reason for visit", appointment.reason],
      ]} />
      <div className="clinical-actions">
        <Button variant="outline" busy={refresh.busy} onClick={refreshClinicalRecords}>Refresh clinical records</Button>
        <Button variant="outline" onClick={() => setVault(current => !current)} aria-expanded={vault}>
          {vault ? "Hide Health Vault" : "Show Health Vault"}
        </Button>
      </div>
      <Feedback error={refresh.error} message={message} />
    </Panel>
    {vault && <Suspense fallback={<LoadingState label="Loading authorized Health Vault…" />}>
      <DoctorVault patient={patient} organization={organization} />
    </Suspense>}
    <PatientQueue key={queueRevision} {...scope} />
    <div className="clinical-columns">
      <ConsultationDraft {...scope} initial={initial.draft} completed={!active} onCompleted={complete} />
      <Panel title="Encounter vitals" icon={Activity}><VitalHistory readings={data.vitals} /></Panel>
    </div>
    <div className="clinical-columns">
      <Panel title="Consultation notes" icon={ClipboardList}><NoteList notes={data.notes} /></Panel>
      <Panel title="Encounter prescriptions" icon={Pill}>
        <div className="clinical-actions"><Button onClick={() => setIssuing(true)}>Issue prescription</Button></div>
        <PrescriptionList prescriptions={data.prescriptions} />
      </Panel>
    </div>
    <div className="clinical-columns">
      <EncounterTasks {...scope} active={active} tasks={data.tasks} nurses={data.nurses} onSaved={task =>
        setData(current => ({ ...current, tasks: [task, ...current.tasks.filter(row => row.id !== task.id)] }))} />
      <EncounterFollowUps {...scope} followUps={data.follow_ups} onSaved={followUp =>
        setData(current => ({ ...current, follow_ups: [followUp, ...current.follow_ups.filter(row => row.id !== followUp.id)] }))} />
    </div>
    <MedicationPanel {...scope} prescriptions={data.prescriptions} />
    <ClinicalMessages {...scope} nurses={assignedNurses} />
    <Panel title="Authorized medical history" icon={ClipboardList}>
      <div className="clinical-stack">
        <details><summary>Previous consultation notes</summary><NoteList notes={data.history?.notes ?? []} /></details>
        <details><summary>Previous vitals</summary><VitalHistory readings={data.history?.vitals ?? []} /></details>
        <details><summary>Previous prescriptions</summary><PrescriptionList prescriptions={data.history?.prescriptions ?? []} /></details>
      </div>
    </Panel>
    {issuing && <DoctorClinicalEntry mode="prescription" patient={patient} appointment={appointment} organization={organization}
      onDismiss={() => setIssuing(false)} onSaved={result => { setMessage(result); setIssuing(false); refreshClinicalRecords(); }} />}
  </div>;
}

function NoteList({ notes }: { notes: ClinicalNote[] }) {
  if (!notes.length) return <ClinicalEmpty title="No finalized consultation notes" />;
  return <ul className="clinical-list clinical-history">{notes.map(note => <li key={note.id}>
    <details>
      <summary><strong>{note.diagnosis}</strong> · {displayDate(note.created_at, true)}</summary>
      <FactGrid values={[
        ["Symptoms", note.symptoms], ["Clinical observations", note.clinical_observations],
        ["Treatment plan", note.treatment_plan], ["Follow-up date", note.follow_up_date && displayDate(note.follow_up_date)],
      ]} />
    </details>
  </li>)}</ul>;
}

function PrescriptionList({ prescriptions }: { prescriptions: Prescription[] }) {
  if (!prescriptions.length) return <ClinicalEmpty title="No prescriptions on record" />;
  return <ul className="clinical-list clinical-history">{prescriptions.map(prescription => <li key={prescription.id}>
    <details>
      <summary><strong>{prescription.diagnosis}</strong> · {displayDate(prescription.prescribed_date)}</summary>
      <ul className="clinical-list">{Array.isArray(prescription.medicines) && prescription.medicines.map((medicine, index) => medicine &&
        <li key={index}><strong>{medicine.name}</strong><FactGrid values={[
          ["Dosage", medicine.dosage], ["Frequency", medicine.frequency], ["Duration", medicine.duration], ["Instructions", medicine.instructions],
        ]} /></li>)}</ul>
      {prescription.instructions && <p>{prescription.instructions}</p>}
    </details>
  </li>)}</ul>;
}
