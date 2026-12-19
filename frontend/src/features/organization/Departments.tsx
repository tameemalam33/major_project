import { useState, type FormEvent } from "react";
import { Building2, Plus } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { ClinicalEmpty, ClinicalHeader, ClinicalResult, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { AdminStatus, ConfirmAction, OrganizationToast } from "./OrganizationUI";
import { organizationEndpoint, type Department } from "./organizationData";

function DepartmentList({ departments, endpoint }: { departments: Department[]; endpoint: string }) {
  const [items, setItems] = useState(departments);
  const [editing, setEditing] = useState<Department | "new">();
  const [changing, setChanging] = useState<Department>();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [message, setMessage] = useState("");
  const action = useClinicalAction();
  const current = editing && editing !== "new" ? editing : undefined;
  const filtered = items.filter(item => (status === "" || item.is_active === (status === "active"))
    && [item.name, item.description].join(" ").toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));

  function save(values: { name: string; description: string } | { is_active: boolean }, target?: Department) {
    setMessage("");
    void action.run(signal => protectedRequest<{ department: Department; message: string }>(target ? endpoint + target.id + "/" : endpoint, {
      method: target ? "PATCH" : "POST", body: JSON.stringify(values), signal,
    }), result => {
      const department = result.department;
      if (!department?.id) { action.setError("The department update could not be confirmed."); return; }
      setItems(previous => [...previous.filter(item => item.id !== department.id), department].sort((a, b) => a.name.localeCompare(b.name)));
      setEditing(undefined); setChanging(undefined);
      setMessage(result.message);
    });
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    save({ name: String(form.get("name")).trim(), description: String(form.get("description")).trim() }, current);
  }

  return <>
    <ClinicalHeader title="Departments" description="Update your organization’s existing departments and their public descriptions." actions={
      <Button onClick={() => { action.setError(""); setEditing("new"); }}><Plus size={18} aria-hidden />Add department</Button>} />
    <div className="ds-card clinical-filter">
      <label>Search departments<input className="ds-control" type="search" value={search} onChange={event => setSearch(event.target.value)} /></label>
      <label>Status<select className="ds-control" value={status} onChange={event => setStatus(event.target.value)}>
        <option value="">All statuses</option><option value="active">Active</option><option value="inactive">Inactive</option>
      </select></label>
    </div>
    <Panel title="Department directory" icon={Building2}>
      {filtered.length > 0 ? <ul className="clinical-list clinical-cards">{filtered.map(item => <li className="ds-card clinical-item" key={item.id}>
        <div className="clinical-titlebar"><h3>{item.name}</h3><AdminStatus status={item.is_active ? "ACTIVE" : "INACTIVE"} /></div>
        {item.description && <p>{item.description}</p>}
        <div className="clinical-actions">
          <Button variant="outline" onClick={() => { action.setError(""); setEditing(item); }}>Edit</Button>
          <Button variant="ghost" onClick={() => { action.setError(""); setChanging(item); }}>{item.is_active ? "Deactivate" : "Reactivate"}</Button>
        </div>
      </li>)}</ul> : <ClinicalEmpty title={items.length ? "No matching departments" : "No departments yet"} />}
    </Panel>
    {editing && <Dialog title={current ? "Edit department" : "Add department"} busy={action.busy} onDismiss={() => setEditing(undefined)}>
      <form className="ds-dialog-form" onSubmit={onSubmit}>
        <label>Department name<input className="ds-control" name="name" required maxLength={120} defaultValue={current?.name} disabled={action.busy} /></label>
        <label>Description<textarea className="ds-control" name="description" rows={4} defaultValue={current?.description} disabled={action.busy} /></label>
        <Feedback error={action.error} />
        <div className="ds-dialog-actions"><Button variant="outline" disabled={action.busy} onClick={() => setEditing(undefined)}>Cancel</Button>
          <Button type="submit" busy={action.busy}>Save department</Button></div>
      </form>
    </Dialog>}
    {changing && <ConfirmAction title={changing.is_active ? "Deactivate department?" : "Reactivate department?"}
      label={changing.is_active ? "Deactivate" : "Reactivate"} destructive={changing.is_active}
      onCancel={() => setChanging(undefined)} onConfirm={() => save({ is_active: !changing.is_active }, changing)}
      busy={action.busy} error={action.error}>{changing.name} will {changing.is_active ? "be removed from the public profile" : "appear on the public profile"}.</ConfirmAction>}
    <OrganizationToast message={message} onDismiss={() => setMessage("")} />
  </>;
}

export default function Departments({ organizationId }: { organizationId: number }) {
  const endpoint = organizationEndpoint(organizationId, "departments/");
  const resource = useProtectedResource<{ departments: Department[] }>(endpoint);
  return <ClinicalResult {...resource} label="Loading departments…">
    {resource.data && <DepartmentList departments={resource.data.departments} endpoint={endpoint} />}
  </ClinicalResult>;
}
