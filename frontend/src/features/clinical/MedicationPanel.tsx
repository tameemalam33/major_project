import { useState, type FormEvent } from "react";
import { Pill } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { ClinicalEmpty, ClinicalResult, FactGrid, Feedback, Panel, useClinicalAction } from "./ClinicalUI";
import { encounterApi, type EncounterScope, type MedicationOrder, type MedicationStatus, type Prescription } from "./encounterData";

const administrationStatuses: Record<MedicationStatus, string> = {
  ADMINISTERED: "Administered", NOT_GIVEN: "Not given", REFUSED: "Refused", HELD: "Held",
};
const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
const timestampFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const currentOffsetMinutes = -new Date().getTimezoneOffset();
const offsetHours = String(Math.floor(Math.abs(currentOffsetMinutes) / 60)).padStart(2, "0");
const offsetMinutes = String(Math.abs(currentOffsetMinutes) % 60).padStart(2, "0");
const browserOffset = `${currentOffsetMinutes >= 0 ? "+" : "-"}${offsetHours}:${offsetMinutes}`;

function timestamp(value: string) {
  return `${timestampFormat.format(new Date(value))} (${browserZone})`;
}

function timestampFrom(offset: string, value: FormDataEntryValue | null) {
  if (!value) return undefined;
  const parsed = new Date(`${value}${offset}`);
  if (!Number.isFinite(parsed.getTime())) throw new Error("Enter a valid date, time and UTC offset.");
  return parsed.toISOString();
}

function DateTimeFields({ label, required = false }: { label: string; required?: boolean }) {
  return <div className="clinical-field-grid">
    <label>{label}<input className="ds-control" type="datetime-local" name="time" required={required} /></label>
    <label>UTC offset (for example +05:30)<input className="ds-control" name="offset"
      defaultValue={browserOffset} required pattern="[+\\-][0-9]{2}:[0-9]{2}" /></label>
  </div>;
}

export default function MedicationPanel({ appointmentId, organizationId, prescriptions }: EncounterScope & {
  prescriptions?: Prescription[];
}) {
  const path = encounterApi(appointmentId, "medication-orders", organizationId);
  const resource = useProtectedResource<{ medications: MedicationOrder[] }>(path);
  const action = useClinicalAction();
  const [patientOrder, setPatientOrder] = useState<MedicationOrder>();
  const [adding, setAdding] = useState(false);
  const [selection, setSelection] = useState("");
  const [status, setStatus] = useState<MedicationStatus>("ADMINISTERED");
  const [message, setMessage] = useState("");
  const items = prescriptions?.flatMap(prescription => (Array.isArray(prescription.medicines) ? prescription.medicines : []).flatMap((medicine, index) =>
    medicine?.name && medicine.dosage ? [{ key: `${prescription.id}:${index}`, prescriptionId: prescription.id, index, medicine }] : [],
  )) ?? [];
  const item = items.find(row => row.key === selection);

  function close() {
    action.setError("");
    setAdding(false);
    setSelection("");
    setPatientOrder(undefined);
    setStatus("ADMINISTERED");
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const offset = String(form.get("offset") ?? "");
    let time: string | undefined;
    try { time = timestampFrom(offset, form.get("time")); }
    catch (error) { action.setError(error instanceof Error ? error.message : "Enter a valid timestamp."); return; }
    setMessage("");
    if (patientOrder) {
      const endpoint = encounterApi(appointmentId, `medication-orders/${patientOrder.id}/administrations`, organizationId);
      void action.run(signal => protectedRequest<{ administration: NonNullable<MedicationOrder["administration"]> }>(endpoint, {
        signal, method: "POST", body: JSON.stringify({ status, administered_at: time, observations: form.get("observations") }),
      }), result => {
        if (!result.administration?.id) { action.setError("Recording could not be verified. Refresh medication orders."); return; }
        close();
        setMessage("Administration recorded.");
        resource.reload();
      });
    } else if (item) {
      void action.run(signal => protectedRequest<{ medication: MedicationOrder }>(path, {
        signal, method: "POST", body: JSON.stringify({
          prescription_id: item.prescriptionId, medicine_index: item.index, dose: item.medicine.dosage,
          route: String(form.get("route") ?? "").trim(), scheduled_at: time,
        }),
      }), result => {
        if (!result.medication?.id) { action.setError("Authorization could not be verified. Refresh medication orders."); return; }
        close();
        setMessage("Administration order authorized.");
        resource.reload();
      });
    }
  }

  return <Panel title="Medication administration" icon={Pill}>
    <div className="clinical-stack">
      <Feedback message={message} />
      <div className="clinical-actions">
        {items.length > 0 && <Button disabled={resource.loading || !!resource.error} onClick={() => setAdding(true)}>Authorize prescribed medication</Button>}
        <Button variant="outline" onClick={resource.reload}>Refresh medication orders</Button>
      </div>
      <ClinicalResult {...resource} label="Loading medication orders…">
        {resource.data?.medications.length ? <ul className="clinical-list clinical-history">
          {resource.data.medications.map(order => <li key={order.id}>
            <strong>{order.medicine_name}</strong>
            <FactGrid values={[
              ["Prescription", `#${order.prescription_id}`], ["Authorized dose", order.dose], ["Route", order.route],
              ["Scheduled time", order.scheduled_at && timestamp(order.scheduled_at)],
              ["Status", order.administration ? administrationStatuses[order.administration.status] : "Awaiting record"],
              ["Administered at", order.administration?.administered_at && timestamp(order.administration.administered_at)],
              ["Recorded by", order.administration?.recorded_by_name],
              ["Recorded at", order.administration && timestamp(order.administration.recorded_at)],
              ["Observations", order.administration?.observations],
            ]} />
            {!order.administration && <Button variant="outline" onClick={() => setPatientOrder(order)}>Record administration</Button>}
          </li>)}
        </ul> : <ClinicalEmpty title="No medication administration orders for this encounter" />}
      </ClinicalResult>
    </div>
    {(adding || patientOrder) && <Dialog title={patientOrder ? "Record medication administration" : "Authorize prescribed medication"}
      busy={action.busy} onDismiss={close}>
      <form className="ds-dialog-form" onSubmit={submit}>
        <fieldset className="clinical-stack" disabled={action.busy}>
          {patientOrder ? <>
            <p>{patientOrder.medicine_name} · {patientOrder.dose} · {patientOrder.route}</p>
            <label>Administration status<select className="ds-control" value={status}
              onChange={event => setStatus(event.target.value as MedicationStatus)}>
              {Object.entries(administrationStatuses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select></label>
            {status === "ADMINISTERED" && <DateTimeFields label="Actual administration time" required />}
            <label>Observations (optional)<textarea className="ds-control" name="observations" rows={3} maxLength={4000} /></label>
          </> : <>
            <label>Issued prescription item<select className="ds-control" value={selection} required
              onChange={event => setSelection(event.target.value)}>
              <option value="">Choose a prescribed item</option>
              {items.map(row => <option key={row.key} value={row.key}>#{row.prescriptionId} · {row.medicine.name}</option>)}
            </select></label>
            {item && <FactGrid values={[["Prescribed dose", item.medicine.dosage], ["Prescribed frequency", item.medicine.frequency]]} />}
            <label>Authorized route<input className="ds-control" name="route" maxLength={120} required /></label>
            <DateTimeFields label="Scheduled time, if prescribed" />
          </>}
        </fieldset>
        <Feedback error={action.error} />
        <div className="ds-dialog-actions">
          <Button variant="outline" disabled={action.busy} onClick={close}>Cancel</Button>
          <Button type="submit" busy={action.busy}>{patientOrder ? "Confirm administration record" : "Confirm medication order"}</Button>
        </div>
      </form>
    </Dialog>}
  </Panel>;
}
