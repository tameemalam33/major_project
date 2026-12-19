import { useState } from "react";
import { useProtectedResource } from "../../lib/protectedResource";
import { adminDate, adminPath, enumLabel, roleNames, type AuditEvent } from "./adminData";
import { Empty, Filters, Header, ResourceState, Table } from "./AdminUI";

interface AuditResponse {
  count: number;
  audit_logs: AuditEvent[];
  actions: { value: string; label: string }[];
}

const targets = [
  "Appointment", "ConsultationNote", "DoctorAccessPermission", "DoctorProfile", "HealthcareStory",
  "HealthTimeline", "HealthVault", "MedicalDocument", "NurseProfile", "Organization", "OrganizationApplication",
  "Patient", "PatientVitals", "Prescription", "User", "VaultStorageOperation",
];
const targetLabel = (value: string) => value.replace(/([a-z])([A-Z])/g, "$1 $2");

export default function Audit() {
  const [filters, setFilters] = useState({ action: "", target_model: "", limit: "50" });
  const [initialOptions, setInitialOptions] = useState<AuditResponse["actions"]>();
  const query = useProtectedResource<AuditResponse>(adminPath("audit-logs", filters));
  if (query.data?.actions && !initialOptions) setInitialOptions(query.data.actions);
  const actionOptions = initialOptions ?? [];

  return <div className="sa-stack">
    <Header title="Security and Audit">Inspect recent audit events for administrative actions and access to sensitive workflows.</Header>
    <Filters onApply={values => setFilters({ action: String(values.get("action")), target_model: String(values.get("target_model")), limit: String(values.get("limit")) })}>
      <label className="sa-field">Action<select className="ds-control" name="action"><option value="">All actions</option>
        {actionOptions.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select></label>
      <label className="sa-field">Record type<select className="ds-control" name="target_model"><option value="">All record types</option>
        {targets.map(target => <option value={target} key={target}>{targetLabel(target)}</option>)}
      </select></label>
      <label className="sa-field">Result limit<select className="ds-control" name="limit" defaultValue="50">
        {[25, 50, 100].map(limit => <option key={limit} value={limit}>{limit} most recent</option>)}
      </select></label>
    </Filters>
    <ResourceState {...query} label="Loading audit events…">{query.data && (query.data.audit_logs.length ? <>
      <p className="sa-muted" role="status">Showing {query.data.count} {query.data.count === 1 ? "event" : "events"}.</p>
      <Table label="Audit events" items={query.data.audit_logs} columns={[
        { id: "action", header: "Action", primary: true, cell: event => actionOptions.find(option => option.value === event.action)?.label ?? enumLabel(event.action) },
        { id: "actor", header: "Actor", cell: event => <>{event.actor_name}{event.actor_role && <small>{roleNames[event.actor_role]}</small>}</> },
        { id: "org", header: "Organization", cell: event => event.organization_name || "—" },
        { id: "target", header: "Record", cell: event => targets.includes(event.target_model) ? <>{targetLabel(event.target_model)}
          {/^[0-9]{1,19}$/.test(event.target_id) && <small>ID {event.target_id}</small>}</> : "—" },
        { id: "date", header: "Time", cell: event => <time dateTime={event.created_at}>{adminDate(event.created_at)}</time> },
      ]} />
    </> : <Empty title="No matching audit events">Change the action or record type to see more recent activity.</Empty>)}</ResourceState>
  </div>;
}
