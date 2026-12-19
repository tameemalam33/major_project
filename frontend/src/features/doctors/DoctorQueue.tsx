import { useState } from "react";
import { ClipboardCheck } from "lucide-react";
import type { OrganizationSummary } from "../../app/useAccount";
import { Button } from "../../components/ui";
import { useProtectedResource } from "../../lib/protectedResource";
import { displayDate, displayTime } from "../patient/patientData";
import { ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, Panel } from "../clinical/ClinicalUI";
import { clinicalHref, scopedApi } from "../clinical/clinicalData";
import { QueueControls, type QueueRecord } from "../clinical/PatientQueue";

type Visit = QueueRecord & { patient_id: number; patient_name: string; start_time: string; appointment_status: string };
type Listing = { date: string; timezone: string; page: number; has_more: boolean; visits: Visit[] };

export default function DoctorQueue({ organization }: { organization: OrganizationSummary }) {
  const [date, setDate] = useState("");
  const [page, setPage] = useState(1);
  const query = useProtectedResource<Listing>(scopedApi("/doctor/queue/", organization.id, { ...(date ? { date } : {}), page }));
  const [updates, setUpdates] = useState<Record<number, QueueRecord>>({});
  function refresh() {
    setUpdates({});
    query.reload();
  }
  return <div className="clinical-stack">
    <ClinicalHeader title="Clinical queue" description={organization.name} />
    <Panel title="Visit queue" icon={ClipboardCheck}>
      <div className="clinical-filter">
        <label>Visit date<input type="date" className="ds-control" value={date || query.data?.date || ""}
          onChange={event => { setDate(event.target.value); setPage(1); setUpdates({}); }} /></label>
        <Button variant="outline" busy={query.loading} onClick={refresh}>Refresh queue</Button>
      </div>
      <ClinicalResult {...query} label="Loading the visit queue…">
        {query.data && <>
          <p>{displayDate(query.data.date)} · {query.data.timezone}</p>
          {query.data.visits.length ? <ul className="clinical-list clinical-cards">
            {query.data.visits.map(visit => {
              const record = updates[visit.appointment_id] ?? visit;
              return <li key={visit.appointment_id} className="ds-card clinical-item">
                <h3>{visit.patient_name}</h3><p>{displayTime(visit.start_time)}</p>
                <QueueControls record={record} organizationId={organization.id} onRefresh={refresh}
                  onApplied={value => setUpdates(previous => ({ ...previous, [visit.appointment_id]: value }))} />
                {record.state !== "NO_SHOW" && record.state !== "CANCELLED" &&
                  ["CONFIRMED", "COMPLETED"].includes(visit.appointment_status) &&
                  <ClinicalLink secondary href={clinicalHref("DOCTOR", "records", organization.id, {
                    appointment: visit.appointment_id, patient: visit.patient_id,
                  })}>Open consultation</ClinicalLink>}
              </li>;
            })}
          </ul> : <ClinicalEmpty title="No visits on this date" />}
          <div className="clinical-actions">
            {page > 1 && <Button variant="outline" onClick={() => { setPage(page - 1); setUpdates({}); }}>Previous page</Button>}
            {query.data.has_more && <Button variant="outline" onClick={() => { setPage(page + 1); setUpdates({}); }}>Next page</Button>}
          </div>
        </>}
      </ClinicalResult>
    </Panel>
  </div>;
}
