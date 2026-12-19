import { useState } from "react";
import type { Role } from "../../app/routes";
import { Button, Dialog } from "../../components/ui";
import { useProtectedResource } from "../../lib/protectedResource";
import { adminDate, adminPath, roleNames, roles, type Page } from "./adminData";
import { Badge, DecisionForm, Empty, FactGrid, Filters, focusHeading, Header, Pagination, ResourceState, Table, Toast, type Decision } from "./AdminUI";

interface Account {
  id: number;
  name: string;
  email: string;
  role: Role;
  phone_number: string;
  date_joined: string;
  is_active: boolean;
  can_manage_status: boolean;
  organizations: { id: number; name: string; role: Role; is_active: boolean }[];
}

const initialFilters = { search: "", role: "", status: "", page: 1 };
const status = (account: Account) => account.is_active ? "ACTIVE" : "INACTIVE";

export default function Accounts({ accountId }: { accountId: number }) {
  const [filters, setFilters] = useState(initialFilters);
  const [selected, setSelected] = useState<Account>();
  const [decision, setDecision] = useState<Decision>();
  const [message, setMessage] = useState("");
  const query = useProtectedResource<Page & { users: Account[] }>(adminPath("users", { ...filters, limit: 25 }));

  function refresh(message = "") {
    setMessage(message);
    setSelected(undefined);
    setDecision(undefined);
    query.reload();
    focusHeading();
  }

  function review(account: Account) {
    const disabling = account.is_active;
    setDecision({
      label: disabling ? "Deactivate account" : "Activate account",
      endpoint: `/superadmin/users/${account.id}/status/`,
      method: "PATCH",
      payload: { is_active: !disabling, expected_is_active: disabling },
      warning: disabling ? `${account.name} will lose access to Mediqo. Their organization affiliations and account history will be retained.`
        : `${account.name} will regain access to Mediqo, subject to the permissions of their role and memberships.`,
      destructive: disabling,
    });
  }

  return <div className="sa-stack">
    <Header title="User Management">Find Mediqo accounts, review organization affiliations and manage account access.</Header>
    <Filters onApply={values => setFilters({ search: String(values.get("search")), role: String(values.get("role")), status: String(values.get("status")), page: 1 })}>
      <label className="sa-field">Search accounts<input className="ds-control" type="search" name="search" maxLength={200} placeholder="Name or email" /></label>
      <label className="sa-field">Role<select className="ds-control" name="role"><option value="">All roles</option>
        {roles.map(role => <option value={role} key={role}>{roleNames[role]}</option>)}
      </select></label>
      <label className="sa-field">Account status<select className="ds-control" name="status"><option value="">All statuses</option>
        <option value="ACTIVE">Active</option><option value="INACTIVE">Inactive</option>
      </select></label>
    </Filters>
    <ResourceState {...query} label="Loading accounts…">{query.data && <>
      {query.data.users.length ? <Table label="User accounts" items={query.data.users} columns={[
        { id: "name", header: "Account", primary: true, cell: account => <>{account.name}<small>{account.email}</small></> },
        { id: "role", header: "Role", cell: account => roleNames[account.role] },
        { id: "status", header: "Status", cell: account => <Badge value={status(account)} /> },
        { id: "organizations", header: "Affiliations", cell: account => account.organizations.length ? `${account.organizations.length}` : "None" },
        { id: "action", header: "Details", cell: account => <Button variant="outline" onClick={() => setSelected(account)}>View account</Button> },
      ]} /> : <Empty title="No matching accounts">Try a different name, role or status.</Empty>}
      <Pagination page={filters.page} hasNext={query.data.has_next} onPage={page => setFilters(current => ({ ...current, page }))} />
    </>}</ResourceState>
    {decision ? <DecisionForm decision={decision} onBack={() => setDecision(undefined)} onSuccess={refresh} onConflict={() => refresh()} /> : selected &&
      <Dialog title={selected.name} onDismiss={() => setSelected(undefined)}>
        <div className="sa-stack sa-dialog-body">
          <FactGrid values={[
            ["Email", selected.email], ["Phone", selected.phone_number], ["Role", roleNames[selected.role]],
            ["Status", <Badge value={status(selected)} />], ["Joined", adminDate(selected.date_joined, true)],
          ]} />
          <div><h3>Organization affiliations</h3>
            {selected.organizations.length ? <ul className="sa-panel-list">{selected.organizations.map(org => <li key={org.id} className="sa-account-row">
              <span>{org.name} · {roleNames[org.role]}</span><Badge value={org.is_active ? "ACTIVE" : "INACTIVE"} />
            </li>)}</ul> : <p>No organization affiliations.</p>}
          </div>
          <div className="ds-dialog-actions"><Button variant="outline" onClick={() => setSelected(undefined)} autoFocus>Close</Button>
            {selected.id !== accountId && selected.can_manage_status && <Button variant={selected.is_active ? "destructive" : "primary"} onClick={() => review(selected)}>
              {selected.is_active ? "Deactivate account" : "Activate account"}
            </Button>}
          </div>
        </div>
      </Dialog>}
    <Toast message={message} onDismiss={() => setMessage("")} />
  </div>;
}
