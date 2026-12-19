import { useState } from "react";
import { ExternalLink } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { useProtectedResource } from "../../lib/protectedResource";
import { safeImageUrl } from "../public/data";
import { adminDate, adminPath, enumLabel, type Page } from "./adminData";
import { Badge, DecisionForm, Empty, FactGrid, Filters, focusHeading, Header, Pagination, ResourceState, Table, Toast, type Decision } from "./AdminUI";

type ApplicationStatus = "PENDING" | "APPROVED" | "REJECTED";
type OrganizationStatus = ApplicationStatus | "SUSPENDED";
interface OrganizationDetails {
  id: number;
  organization_type: string;
  registration_number: string;
  address_line: string;
  city: string;
  state: string;
  postal_code: string;
  verification_document_url: string;
  reviewed_at: string | null;
  reviewed_by: string | null;
}
interface Application extends OrganizationDetails {
  organization_name: string;
  organization_email: string;
  organization_phone: string;
  admin_full_name: string;
  admin_email: string;
  admin_phone: string;
  status: ApplicationStatus;
  organization_status: OrganizationStatus | null;
  rejection_reason: string;
  created_at: string;
}
interface Organization extends OrganizationDetails {
  name: string;
  email: string;
  phone_number: string;
  verification_status: OrganizationStatus;
}

const address = (org: OrganizationDetails) => [org.address_line, org.city, org.state, org.postal_code].filter(Boolean).join(", ");
const location = (org: OrganizationDetails) => [org.city, org.state].filter(Boolean).join(", ");
const applicationStatuses: ApplicationStatus[] = ["PENDING", "APPROVED", "REJECTED"];
const organizationStatuses: OrganizationStatus[] = [...applicationStatuses, "SUSPENDED"];

function Evidence({ url }: { url: string }) {
  const link = safeImageUrl(url);
  return <div>
    <h3>Verification evidence</h3>
    {link ? <a className="ds-button secondary" href={link} target="_blank" rel="noreferrer">Open submitted document <ExternalLink size={16} aria-hidden /></a>
      : <p>{url ? "The submitted document link cannot be opened securely." : "No verification document is on file."}</p>}
  </div>;
}

function Applications() {
  const [filters, setFilters] = useState({ status: "PENDING", search: "", page: 1 });
  const [selected, setSelected] = useState<Application>();
  const [decision, setDecision] = useState<Decision>();
  const [message, setMessage] = useState("");
  const query = useProtectedResource<Page & { applications: Application[] }>(adminPath("organizations", { ...filters, limit: 25 }));

  function refresh(message = "") {
    setMessage(message);
    setDecision(undefined);
    setSelected(undefined);
    query.reload();
    focusHeading();
  }

  function review(application: Application, action: "APPROVE" | "REJECT") {
    setDecision({
      label: action === "APPROVE" ? "Approve application" : "Reject application",
      endpoint: `/superadmin/organizations/${application.id}/review/`,
      payload: { action },
      warning: action === "APPROVE" ? `Approve ${application.organization_name} and create its Mediqo organization record?`
        : `Record a rejection for ${application.organization_name}.`,
      destructive: action === "REJECT",
      reason: action === "REJECT" ? { field: "rejection_reason", required: true } : undefined,
    });
  }

  function invite(application: Application) {
    setDecision({
      label: "Request setup email",
      endpoint: `/superadmin/organizations/${application.id}/invite-admin/`,
      payload: {},
      warning: `Request account setup instructions for ${application.admin_full_name} at ${application.admin_email}.`,
    });
  }

  return <>
    <Filters onApply={values => setFilters({ status: String(values.get("status")), search: String(values.get("search")), page: 1 })}>
      <label className="sa-field">Search applications<input className="ds-control" name="search" type="search" maxLength={200} placeholder="Organization, city or registration" /></label>
      <label className="sa-field">Application status<select className="ds-control" name="status" defaultValue="PENDING">
        {applicationStatuses.map(value => <option key={value} value={value}>{enumLabel(value)}</option>)}
      </select></label>
    </Filters>
    <ResourceState {...query} label="Loading organization applications…">{query.data && <>
      {query.data.applications.length ? <Table label="Organization applications" items={query.data.applications} columns={[
        { id: "name", header: "Organization", primary: true, cell: app => <>{app.organization_name}<small>{location(app)}</small></> },
        { id: "type", header: "Type", cell: app => enumLabel(app.organization_type) },
        { id: "date", header: "Submitted", cell: app => adminDate(app.created_at) },
        { id: "status", header: "Status", cell: app => <Badge value={app.status} /> },
        { id: "action", header: "Details", cell: app => <Button variant="outline" onClick={() => setSelected(app)}>Review application</Button> },
      ]} /> : <Empty title="No matching applications">Select another application status or change the search terms.</Empty>}
      <Pagination page={filters.page} hasNext={query.data.has_next} onPage={page => setFilters(current => ({ ...current, page }))} />
    </>}</ResourceState>
    {decision ? <DecisionForm decision={decision} onBack={() => setDecision(undefined)} onSuccess={refresh} onConflict={() => refresh()} /> : selected &&
      <Dialog title={selected.organization_name} onDismiss={() => setSelected(undefined)}>
        <div className="sa-stack sa-dialog-body">
          <FactGrid values={[
            ["Application status", <Badge value={selected.status} />], ["Submitted", adminDate(selected.created_at)],
            ["Organization type", enumLabel(selected.organization_type)], ["Registration number", selected.registration_number],
            ["Email", selected.organization_email], ["Phone", selected.organization_phone], ["Address", address(selected)],
            ["Proposed administrator", selected.admin_full_name], ["Administrator email", selected.admin_email], ["Administrator phone", selected.admin_phone],
            ["Reviewed by", selected.reviewed_by], ["Reviewed", selected.reviewed_at ? adminDate(selected.reviewed_at) : null],
          ]} />
          {selected.rejection_reason && <div><h3>Rejection reason</h3><p className="sa-story-content">{selected.rejection_reason}</p></div>}
          <Evidence url={selected.verification_document_url} />
          <div className="ds-dialog-actions">
            <Button variant="outline" onClick={() => setSelected(undefined)} autoFocus>Close</Button>
            {selected.status === "PENDING" && <>
              <Button variant="destructive" onClick={() => review(selected, "REJECT")}>Reject application</Button>
              <Button onClick={() => review(selected, "APPROVE")}>Approve application</Button>
            </>}
            {selected.status === "APPROVED" && selected.organization_status === "APPROVED" &&
              <Button onClick={() => invite(selected)}>Request setup email</Button>}
          </div>
        </div>
      </Dialog>}
    <Toast message={message} onDismiss={() => setMessage("")} />
  </>;
}

function Directory() {
  const [filters, setFilters] = useState({ status: "", search: "", page: 1 });
  const [selected, setSelected] = useState<Organization>();
  const [decision, setDecision] = useState<Decision>();
  const [message, setMessage] = useState("");
  const query = useProtectedResource<Page & { organizations: Organization[] }>(adminPath("organization-directory", { ...filters, limit: 25 }));

  function refresh(message = "") {
    setMessage(message);
    setDecision(undefined);
    setSelected(undefined);
    query.reload();
    focusHeading();
  }

  function review(org: Organization) {
    const suspending = org.verification_status === "APPROVED";
    setDecision({
      label: suspending ? "Suspend organization" : "Reactivate organization",
      endpoint: `/superadmin/organizations/${org.id}/status/`,
      method: "PATCH",
      payload: { action: suspending ? "SUSPEND" : "ACTIVATE", expected_status: org.verification_status },
      warning: suspending ? `${org.name} will lose access to its workspace and be removed from public discovery while suspended.`
        : `${org.name} will return to approved status and become eligible for public discovery.`,
      destructive: suspending,
    });
  }

  return <>
    <Filters onApply={values => setFilters({ status: String(values.get("status")), search: String(values.get("search")), page: 1 })}>
      <label className="sa-field">Search organizations<input className="ds-control" name="search" type="search" maxLength={200} placeholder="Organization, city or registration" /></label>
      <label className="sa-field">Organization status<select className="ds-control" name="status">
        <option value="">All statuses</option>
        {organizationStatuses.map(value => <option key={value} value={value}>{enumLabel(value)}</option>)}
      </select></label>
    </Filters>
    <ResourceState {...query} label="Loading organizations…">{query.data && <>
      {query.data.organizations.length ? <Table label="Organization directory" items={query.data.organizations} columns={[
        { id: "name", header: "Organization", primary: true, cell: org => <>{org.name}<small>{location(org)}</small></> },
        { id: "type", header: "Type", cell: org => enumLabel(org.organization_type) },
        { id: "registration", header: "Registration", cell: org => org.registration_number },
        { id: "status", header: "Status", cell: org => <Badge value={org.verification_status} /> },
        { id: "action", header: "Details", cell: org => <Button variant="outline" onClick={() => setSelected(org)}>View organization</Button> },
      ]} /> : <Empty title="No matching organizations">Try a different search or change the organization status.</Empty>}
      <Pagination page={filters.page} hasNext={query.data.has_next} onPage={page => setFilters(current => ({ ...current, page }))} />
    </>}</ResourceState>
    {decision ? <DecisionForm decision={decision} onBack={() => setDecision(undefined)} onSuccess={refresh} onConflict={() => refresh()} /> : selected &&
      <Dialog title={selected.name} onDismiss={() => setSelected(undefined)}>
        <div className="sa-stack sa-dialog-body">
          <FactGrid values={[
            ["Organization status", <Badge value={selected.verification_status} />], ["Type", enumLabel(selected.organization_type)],
            ["Registration number", selected.registration_number], ["Email", selected.email], ["Phone", selected.phone_number], ["Address", address(selected)],
            ["Reviewed by", selected.reviewed_by], ["Reviewed", selected.reviewed_at ? adminDate(selected.reviewed_at) : null],
          ]} />
          <Evidence url={selected.verification_document_url} />
          <div className="ds-dialog-actions"><Button variant="outline" onClick={() => setSelected(undefined)} autoFocus>Close</Button>
            {selected.verification_status === "APPROVED" && <Button variant="destructive" onClick={() => review(selected)}>Suspend organization</Button>}
            {selected.verification_status === "SUSPENDED" && <Button onClick={() => review(selected)}>Reactivate organization</Button>}
          </div>
        </div>
      </Dialog>}
    <Toast message={message} onDismiss={() => setMessage("")} />
  </>;
}

export default function Organizations() {
  const [directory, setDirectory] = useState(false);
  return <div className="sa-stack">
    <Header title="Organizations">Review new applications and manage the status of healthcare organizations.</Header>
    <div className="sa-actions" role="group" aria-label="Organization views">
      <Button className="sa-toggle" variant="ghost" aria-pressed={!directory} onClick={() => setDirectory(false)}>Applications</Button>
      <Button className="sa-toggle" variant="ghost" aria-pressed={directory} onClick={() => setDirectory(true)}>Organization directory</Button>
    </div>
    {directory ? <Directory /> : <Applications />}
  </div>;
}
