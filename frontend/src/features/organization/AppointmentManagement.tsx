import { useState, type FormEvent } from "react";
import { CalendarDays, Search } from "lucide-react";
import { Button } from "../../components/ui";
import { useProtectedResource } from "../../lib/protectedResource";
import { displayDate, displayTime } from "../patient/patientData";
import { ClinicalEmpty, ClinicalHeader, ClinicalResult, Panel } from "../clinical/ClinicalUI";
import { labelStatus } from "../clinical/clinicalData";
import { AdminStatus } from "./OrganizationUI";
import { organizationEndpoint } from "./organizationData";

type Appointment = {
  id: number; patient: { name: string }; doctor: { id: number; name: string; specialization: string };
  appointment_date: string; start_time: string; end_time: string; visit_type: string; status: string;
};

const statuses = ["PENDING", "CONFIRMED", "COMPLETED", "CANCELLED", "REJECTED"];
const emptyFilters = { search: "", status: "", date: "" };

export default function AppointmentManagement({ organizationId }: { organizationId: number }) {
  const [draft, setDraft] = useState(emptyFilters);
  const [filters, setFilters] = useState(emptyFilters);
  const [page, setPage] = useState(1);
  const query = new URLSearchParams({ view: "operations" });
  for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value);
  if (page > 1) query.set("page", String(page));
  const resource = useProtectedResource<{ appointments: Appointment[]; total: number; page: number; has_next: boolean }>(
    organizationEndpoint(organizationId, "appointments/?" + query),
  );

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPage(1);
    setFilters({ ...draft, search: draft.search.trim() });
  }

  function reset() {
    setDraft(emptyFilters);
    setFilters(emptyFilters);
    setPage(1);
  }

  return <>
    <ClinicalHeader title="Appointments" description="Review visits scheduled with doctors at this organization."
      actions={<Button variant="outline" busy={resource.loading} onClick={resource.reload}>Refresh</Button>} />
    <form className="ds-card clinical-filter" aria-label="Filter appointments" onSubmit={submit}>
      <label>Search by doctor or patient<input value={draft.search} onChange={event => setDraft({ ...draft, search: event.target.value })}
        className="ds-control" type="search" maxLength={120} /></label>
      <label>Status<select value={draft.status} onChange={event => setDraft({ ...draft, status: event.target.value })} className="ds-control">
        <option value="">All statuses</option>{statuses.map(status => <option value={status} key={status}>{labelStatus(status)}</option>)}
      </select></label>
      <label>Appointment date<input value={draft.date} onChange={event => setDraft({ ...draft, date: event.target.value })}
        className="ds-control" type="date" /></label>
      <Button type="submit"><Search size={16} aria-hidden />Apply filters</Button>
      {Object.values(draft).some(Boolean) && <Button variant="ghost" onClick={reset}>Clear filters</Button>}
    </form>
    <ClinicalResult {...resource} label="Loading appointments…">
      {resource.data && <Panel title="Scheduled visits" icon={CalendarDays}>
        {resource.data.appointments.length > 0 ? <div className="organization-table-container">
          <table className="organization-table" aria-label="Scheduled visits" role="table">
            <thead role="rowgroup"><tr role="row">
              {["Patient", "Doctor", "Date and time", "Visit type", "Status"].map(label => <th role="columnheader" scope="col" key={label}>{label}</th>)}
            </tr></thead>
            <tbody role="rowgroup">{resource.data.appointments.map(item => <tr key={item.id} role="row">
              <th scope="row" role="rowheader">{item.patient.name}</th>
              <td role="cell"><span className="organization-cell-label" aria-hidden>Doctor</span>{item.doctor.name}
                {item.doctor.specialization && <small>{item.doctor.specialization}</small>}</td>
              <td role="cell"><span className="organization-cell-label" aria-hidden>Date</span>{displayDate(item.appointment_date)}
                <small>{displayTime(item.start_time)}–{displayTime(item.end_time)}</small></td>
              <td role="cell"><span className="organization-cell-label" aria-hidden>Visit type</span>{item.visit_type === "HOME" ? "Home visit" : "Facility visit"}</td>
              <td role="cell"><span className="organization-cell-label" aria-hidden>Status</span><AdminStatus status={item.status} /></td>
            </tr>)}</tbody>
          </table>
        </div> : <ClinicalEmpty title="No matching appointments">Try clearing the filters or selecting another date.</ClinicalEmpty>}
        <div className="organization-pager">
          <p aria-live="polite">{resource.data.total} matching {resource.data.total === 1 ? "visit" : "visits"}</p>
          {(page > 1 || resource.data.has_next) && <div className="clinical-actions">
            <Button variant="outline" disabled={page <= 1} onClick={() => setPage(current => current - 1)}>Previous</Button>
            <span>Page {page}</span>
            <Button variant="outline" disabled={!resource.data.has_next} onClick={() => setPage(current => current + 1)}>Next</Button>
          </div>}
        </div>
      </Panel>}
    </ClinicalResult>
  </>;
}
