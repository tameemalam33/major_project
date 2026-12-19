import { useState } from "react";
import { Button, Dialog } from "../../components/ui";
import { useProtectedResource } from "../../lib/protectedResource";
import { adminPath, roleNames, type Page } from "./adminData";
import { Badge, DecisionForm, Empty, FactGrid, Filters, focusHeading, Header, Pagination, ResourceState, Table, Toast, type Decision } from "./AdminUI";

type ProfessionalRole = "DOCTOR" | "NURSE";
interface Professional {
  id: number;
  name: string;
  email: string;
  qualification: string;
  specialization: string;
  license_number: string;
  experience_years: number;
  is_verified: boolean;
  is_active: boolean;
}

const status = (professional: Professional) => professional.is_verified ? "VERIFIED" : "UNVERIFIED";

export default function ProfessionalVerification() {
  const [filters, setFilters] = useState({ role: "DOCTOR" as ProfessionalRole, status: "UNVERIFIED", search: "", page: 1 });
  const [selected, setSelected] = useState<Professional>();
  const [decision, setDecision] = useState<Decision>();
  const [message, setMessage] = useState("");
  const query = useProtectedResource<Page & { professionals: Professional[] }>(adminPath("professionals", { ...filters, limit: 25 }));

  function refresh(message = "") {
    setMessage(message);
    setDecision(undefined);
    setSelected(undefined);
    query.reload();
    focusHeading();
  }

  function review(profile: Professional) {
    setDecision({
      label: profile.is_verified ? "Remove verification" : "Verify credentials",
      endpoint: `/superadmin/${filters.role === "DOCTOR" ? "doctors" : "nurses"}/${profile.id}/verify/`,
      payload: { is_verified: !profile.is_verified, expected_is_verified: profile.is_verified },
      warning: profile.is_verified ? `Remove professional verification for ${profile.name}? This restricts verified clinician access.`
        : `Mark ${profile.name} as professionally verified after reviewing their registration and qualifications.`,
      destructive: profile.is_verified,
    });
  }

  return <div className="sa-stack">
    <Header title="Professional Verification">Review doctor and nurse registration details and manage professional verification.</Header>
    <Filters onApply={values => setFilters({ role: values.get("role") === "NURSE" ? "NURSE" : "DOCTOR", status: String(values.get("status")), search: String(values.get("search")), page: 1 })}>
      <label className="sa-field">Search professionals<input className="ds-control" name="search" type="search" maxLength={200} placeholder="Name, qualification or registration" /></label>
      <label className="sa-field">Profession<select className="ds-control" name="role"><option value="DOCTOR">Doctors</option><option value="NURSE">Nurses</option></select></label>
      <label className="sa-field">Verification status<select className="ds-control" name="status" defaultValue="UNVERIFIED">
        <option value="">All statuses</option><option value="UNVERIFIED">Unverified</option><option value="VERIFIED">Verified</option>
      </select></label>
    </Filters>
    <ResourceState {...query} label="Loading professional profiles…">{query.data && <>
      {query.data.professionals.length ? <Table label="Professional credentials" items={query.data.professionals} columns={[
        { id: "name", header: "Professional", primary: true, cell: profile => <>{profile.name}<small>{profile.email}</small></> },
        { id: "qualification", header: "Qualification", cell: profile => profile.qualification || "Unavailable" },
        { id: "registration", header: "Registration", cell: profile => profile.license_number || "Unavailable" },
        { id: "status", header: "Verification", cell: profile => <Badge value={status(profile)} /> },
        { id: "action", header: "Details", cell: profile => <Button variant="outline" onClick={() => setSelected(profile)}>Review credentials</Button> },
      ]} /> : <Empty title="No matching professionals">Change the profession, verification status or search terms.</Empty>}
      <Pagination page={filters.page} hasNext={query.data.has_next} onPage={page => setFilters(current => ({ ...current, page }))} />
    </>}</ResourceState>
    {decision ? <DecisionForm decision={decision} onBack={() => setDecision(undefined)} onSuccess={refresh} onConflict={() => refresh()} /> : selected &&
      <Dialog title={selected.name} onDismiss={() => setSelected(undefined)}>
        <div className="sa-stack sa-dialog-body">
          <FactGrid values={[
            ["Profession", roleNames[filters.role]], ["Email", selected.email], ["Qualification", selected.qualification],
            ["Specialization", selected.specialization], ["Registration number", selected.license_number],
            ["Experience", `${selected.experience_years} years`], ["Verification", <Badge value={status(selected)} />],
            ["Account status", <Badge value={selected.is_active ? "ACTIVE" : "INACTIVE"} />],
          ]} />
          <p className="sa-notice">The profile contains registration and qualification details. Supporting credential documents are unavailable in Mediqo.</p>
          <div className="ds-dialog-actions"><Button variant="outline" onClick={() => setSelected(undefined)} autoFocus>Close</Button>
            <Button variant={selected.is_verified ? "destructive" : "primary"} onClick={() => review(selected)}>
              {selected.is_verified ? "Remove verification" : "Verify credentials"}
            </Button>
          </div>
        </div>
      </Dialog>}
    <Toast message={message} onDismiss={() => setMessage("")} />
  </div>;
}
