import { useState, type FormEvent } from "react";
import { Button, Dialog } from "../../components/ui";
import type { OrganizationSummary } from "../../app/useAccount";
import { protectedRequest } from "../../lib/protectedResource";
import { displayDate, displayTime } from "../patient/patientData";
import { Feedback, useClinicalAction } from "../clinical/ClinicalUI";
import MedicineEditor, { blankMedicine } from "../clinical/MedicineEditor";
import type { Medicine } from "../clinical/encounterData";
import { TemplatePicker } from "./PrescriptionTemplates";
import type { CarePatient, Encounter } from "./DoctorPeople";

const requiredMedicineFields = ["name", "dosage", "frequency"] as const;

export default function DoctorClinicalEntry({ mode, patient, appointment, organization, onDismiss, onSaved }: {
  mode: "note" | "prescription"; patient: CarePatient; appointment: Encounter; organization: OrganizationSummary;
  onDismiss: () => void; onSaved: (message: string) => void;
}) {
  const action = useClinicalAction();
  const [medicines, setMedicines] = useState<Medicine[]>([blankMedicine]);
  const [instructions, setInstructions] = useState("");
  const note = mode === "note";

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const read = (name: string) => String(form.get(name) ?? "").trim();
    const context = { patient_id: patient.patient_id, appointment_id: appointment.id, organization_id: organization.id };
    const diagnosis = read("diagnosis");
    if (!diagnosis) { action.setError("Enter the recorded diagnosis."); return; }
    const endpoint = note ? "/doctor/consultations/" : "/doctor/prescriptions/";
    let data;
    if (note) {
      const symptoms = read("symptoms");
      const treatment_plan = read("treatment_plan");
      if (!symptoms || !treatment_plan) { action.setError("Enter symptoms and a treatment plan."); return; }
      data = { ...context, diagnosis, symptoms, treatment_plan, clinical_observations: read("observations"), follow_up_date: read("follow_up_date") || null };
    } else {
      if (medicines.some(medicine => requiredMedicineFields.some(field => !medicine[field].trim()))) {
        action.setError("Enter the name, dosage and frequency of every medicine."); return;
      }
      data = { ...context, diagnosis, medicines, instructions: instructions.trim() };
    }
    void action.run(signal => protectedRequest<{ note?: { id: number }; prescription?: { id: number } }>(endpoint, {
      method: "POST", signal, body: JSON.stringify(data),
    }), result => {
      if (note ? !result.note?.id : !result.prescription?.id) { action.setError("The clinical entry could not be confirmed."); return; }
      onSaved(note ? "Consultation note recorded." : "Digital prescription issued.");
    });
  }

  return <Dialog title={note ? "Record consultation note" : "Issue digital prescription"} busy={action.busy} onDismiss={onDismiss}>
    <form className="ds-dialog-form clinical-dialog-content" onSubmit={submit}>
      <div className="clinical-encounter"><strong>{patient.name}</strong><p>{organization.name} · {displayDate(appointment.date)} at {displayTime(appointment.time)}</p></div>
      <label>Diagnosis<input name="diagnosis" className="ds-control" required disabled={action.busy} /></label>
      {note ? <>
        <label>Symptoms<textarea name="symptoms" className="ds-control" rows={2} required disabled={action.busy} /></label>
        <label>Clinical observations (optional)<textarea name="observations" className="ds-control" rows={2} disabled={action.busy} /></label>
        <label>Treatment plan<textarea name="treatment_plan" className="ds-control" rows={2} required disabled={action.busy} /></label>
        <label>Follow-up date (optional)<input type="date" className="ds-control" name="follow_up_date" disabled={action.busy} /></label>
      </> : <>
        <TemplatePicker disabled={action.busy} onApply={template => {
          setMedicines(template.medicines); setInstructions(template.instructions);
        }} />
        <MedicineEditor medicines={medicines} onChange={setMedicines} disabled={action.busy} />
        <label>Prescription instructions (optional)<textarea className="ds-control" rows={2} disabled={action.busy}
          value={instructions} onChange={event => setInstructions(event.target.value)} /></label>
      </>}
      <Feedback error={action.error} />
      <div className="ds-dialog-actions">
        <Button variant="outline" disabled={action.busy} onClick={onDismiss}>Cancel</Button>
        <Button type="submit" busy={action.busy}>{note ? "Record note" : "Issue prescription"}</Button>
      </div>
    </form>
  </Dialog>;
}
