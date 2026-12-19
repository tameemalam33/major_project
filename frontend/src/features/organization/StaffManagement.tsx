import { useState, type FormEvent } from "react";
import { Plus, UsersRound } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { ClinicalEmpty, ClinicalHeader, ClinicalResult, FactGrid, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { AdminStatus, ConfirmAction, OrganizationToast } from "./OrganizationUI";
import { organizationEndpoint, type Department, type StaffMember, type StaffRole } from "./organizationData";

type Member = StaffMember & { role: StaffRole };
type RoleFilter = StaffRole | "all";
type Editor = { role: StaffRole; member?: Member };
type Change = { member: Member; kind: "status" | "setup" };
const roleLabel: Record<StaffRole, string> = { doctor: "Doctor", nurse: "Nurse" };
const directory = (id: number, role: StaffRole) => organizationEndpoint(id, role + "s/");

function StaffEditor({ organizationId, editor, busy, error, onCancel, onSave }: {
  organizationId: number; editor: Editor; busy: boolean; error: string;
  onCancel: () => void; onSave: (data: Record<string, unknown>) => void;
}) {
  const { role, member } = editor;
  const doctor = role === "doctor";
  const identityLocked = member?.is_verified;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const payload = Object.fromEntries([...form].filter(([key]) => key !== "department_ids").map(([key, value]) => [key, String(value).trim()]));
    const departmentIds = form.getAll("department_ids").map(Number);
    onSave({ ...payload, ...(doctor && !member ? { department_ids: departmentIds } : {}) });
  }

  return <Dialog title={member ? "Edit " + role : "Add " + role} busy={busy} onDismiss={onCancel}>
    <form className="organization-dialog-form clinical-dialog-content" onSubmit={submit}>
      {!member && <p>New clinician profiles require platform credential verification before clinical operations.</p>}
      {identityLocked && <p>Verified identity and registration details require platform review before they can be changed.</p>}
      <fieldset className="clinical-field-grid" disabled={busy}>
        {!identityLocked && <label>Full name<input className="ds-control" name="full_name" maxLength={150} required defaultValue={member?.name} /></label>}
        {!member && <label>Email<input className="ds-control" name="email" type="email" maxLength={254} required /></label>}
        <label>Phone number<input className="ds-control" name="phone_number" type="tel" maxLength={20} required defaultValue={member?.phone_number} /></label>
        {!identityLocked && <>
          <label>Qualification<input className="ds-control" name="qualification" maxLength={200} required defaultValue={member?.qualification} /></label>
          <label>Registration or license number<input className="ds-control" name="license_number" maxLength={100} required defaultValue={member?.license_number} /></label>
          {doctor && <label>Specialization<input className="ds-control" name="specialization" maxLength={120} required defaultValue={member?.specialization} /></label>}
        </>}
        <label>Experience (years)<input className="ds-control" type="number" name="experience_years" min="0" max="100" required defaultValue={member?.experience_years ?? 0} /></label>
        {doctor && <>
          <label>Consultation fee (₹)<input className="ds-control" type="number" name="consultation_fee" min="0" max="99999999.99"
            step=".01" required defaultValue={member?.consultation_fee ?? "0"} /></label>
          <label className="clinical-wide">Biography<textarea className="ds-control" name="bio" rows={3} defaultValue={member?.bio} /></label>
        </>}
      </fieldset>
      {doctor && !member && <DoctorDepartmentFields organizationId={organizationId} busy={busy} />}
      <Feedback error={error} />
      <div className="ds-dialog-actions"><Button variant="outline" disabled={busy} onClick={onCancel}>Cancel</Button>
        <Button type="submit" busy={busy}>{member ? "Save profile" : "Add " + role}</Button></div>
    </form>
  </Dialog>;
}

function DoctorDepartmentFields({ organizationId, busy }: { organizationId: number; busy: boolean }) {
  const resource = useProtectedResource<{ departments: Department[] }>(organizationEndpoint(organizationId, "departments/"));
  const departments = resource.data?.departments.filter(item => item.is_active) ?? [];
  return <fieldset className="clinical-entry" disabled={busy}>
    <legend>Assign departments</legend>
    <ClinicalResult {...resource} label="Loading departments…">
      {departments.length ? departments.map(item => <label className="organization-check" key={item.id}>
        <input type="checkbox" name="department_ids" value={item.id} />{item.name}
      </label>) : <p>Add an active department before onboarding a doctor.</p>}
    </ClinicalResult>
  </fieldset>;
}

function DepartmentAssignment({ organizationId, member, onChange, onDismiss }: {
  organizationId: number; member: Member; onChange: (items: NonNullable<StaffMember["departments"]>, message: string) => void;
  onDismiss: () => void;
}) {
  const resource = useProtectedResource<{ departments: Department[] }>(organizationEndpoint(organizationId, "departments/"));
  const action = useClinicalAction();
  const [assigned, setAssigned] = useState(member.departments ?? []);
  const [selected, setSelected] = useState("");
  const endpoint = directory(organizationId, "doctor") + member.id + "/departments/";
  const available = resource.data?.departments.filter(item => item.is_active && !assigned.some(dept => dept.id === item.id)) ?? [];

  function attach(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    void action.run(signal => protectedRequest<{ departments: NonNullable<StaffMember["departments"]>; message: string }>(endpoint, {
      method: "POST", signal, body: JSON.stringify({ department_ids: [Number(selected)] }),
    }), result => {
      setAssigned(result.departments); setSelected(""); onChange(result.departments, "Department assigned.");
    });
  }

  function remove(id: number) {
    void action.run(signal => protectedRequest<{ department_id: number }>(endpoint + id + "/", { method: "DELETE", signal }), result => {
      const remaining = assigned.filter(item => item.id !== result.department_id);
      setAssigned(remaining); onChange(remaining, "Department assignment removed.");
    });
  }

  return <Dialog title="Manage department assignments" busy={action.busy} onDismiss={onDismiss}>
    <div className="organization-dialog-form clinical-dialog-content">
      <p>{member.name}</p>
      {assigned.length > 0 ? <ul className="clinical-list">{assigned.map(dept => <li className="clinical-row" key={dept.id}>
        <span>{dept.name}</span><Button variant="outline" disabled={action.busy} aria-label={"Remove " + dept.name}
          onClick={() => remove(dept.id)}>Remove</Button>
      </li>)}</ul> : <p>No departments assigned.</p>}
      <ClinicalResult {...resource} label="Loading departments…">
        {available.length > 0 && <form className="organization-dialog-form" onSubmit={attach}>
          <label>Department<select className="ds-control" required value={selected} disabled={action.busy} onChange={event => setSelected(event.target.value)}>
            <option value="">Select a department</option>{available.map(dept => <option value={dept.id} key={dept.id}>{dept.name}</option>)}
          </select></label>
          <div><Button type="submit" busy={action.busy}>Assign department</Button></div>
        </form>}
      </ClinicalResult>
      <Feedback error={action.error} />
      <div className="ds-dialog-actions"><Button variant="outline" disabled={action.busy} onClick={onDismiss}>Done</Button></div>
    </div>
  </Dialog>;
}

export default function StaffManagement({ organizationId, initialRole }: { organizationId: number; initialRole: RoleFilter }) {
  const doctors = useProtectedResource<{ doctors: StaffMember[] }>(directory(organizationId, "doctor"));
  const nurses = useProtectedResource<{ nurses: StaffMember[] }>(directory(organizationId, "nurse"));
  const [role, setRole] = useState<RoleFilter>(initialRole);
  const [search, setSearch] = useState("");
  const [membership, setMembership] = useState("");
  const [verification, setVerification] = useState("");
  const [department, setDepartment] = useState("");
  const [editor, setEditor] = useState<Editor>();
  const [details, setDetails] = useState<Member>();
  const [assignment, setAssignment] = useState<Member>();
  const [change, setChange] = useState<Change>();
  const [patches, setPatches] = useState<Record<string, Partial<Member>>>({});
  const [message, setMessage] = useState("");
  const action = useClinicalAction();

  const key = (member: Member) => member.role + ":" + member.id;
  const all: Member[] = [
    ...(doctors.data?.doctors ?? []).map(item => ({ ...item, role: "doctor" as const })),
    ...(nurses.data?.nurses ?? []).map(item => ({ ...item, role: "nurse" as const })),
  ].map(item => ({ ...item, ...patches[key(item)] }));
  const departmentOptions = [...new Set(all.flatMap(item => item.departments?.map(dept => dept.name) ?? []))].sort();
  const visible = all.filter(item =>
    (role === "all" || item.role === role) &&
    (!membership || item.is_active === (membership === "active")) &&
    (!verification || item.is_verified === (verification === "verified")) &&
    (!department || item.departments?.some(dept => dept.name === department)) &&
    [item.name, item.email, item.specialization, item.qualification, item.license_number].join(" ").toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()),
  );

  function update(member: Member, details: Partial<Member>) {
    setPatches(previous => ({ ...previous, [key(member)]: { ...previous[key(member)], ...details } }));
  }

  function reload() {
    setPatches({});
    doctors.reload();
    nurses.reload();
  }

  function save(payload: Record<string, unknown>) {
    if (!editor) return;
    const { role, member } = editor;
    if (!member && role === "doctor" && !(payload.department_ids as number[])?.length) {
      action.setError("Select at least one active department.");
      return;
    }
    setMessage("");
    const base = directory(organizationId, role);
    void action.run(signal => protectedRequest<{ doctor?: StaffMember; nurse?: StaffMember; message: string; setup_email_requested?: boolean }>(
      member ? base + member.id + "/" : base, { method: member ? "PATCH" : "POST", signal, body: JSON.stringify(payload) },
    ), result => {
      const saved = result[role];
      if (!saved?.id) { action.setError("The profile update could not be confirmed."); return; }
      if (member) update(member, saved);
      else {
        setPatches(previous => {
          const next = { ...previous };
          delete next[role + ":" + saved.id];
          return next;
        });
        if (role === "doctor") doctors.reload();
        else nurses.reload();
      }
      setEditor(undefined);
      const emailResult = result.setup_email_requested === true ? " Setup email requested."
        : result.setup_email_requested === false ? " Setup email could not be confirmed. Use Send setup email to try again." : "";
      setMessage(result.message + emailResult);
    });
  }

  function confirm() {
    if (!change) return;
    setMessage("");
    const { member, kind } = change;
    const base = directory(organizationId, member.role) + member.id + "/";
    const path = kind === "status" ? "status/" : member.role === "doctor" ? "activation-link/" : "setup-email/";
    void action.run(signal => protectedRequest<{ message: string; is_active?: boolean }>(base + path, {
      method: kind === "status" ? "PATCH" : "POST", signal,
      ...(kind === "status" ? { body: JSON.stringify({ is_active: !member.is_active }) } : {}),
    }), result => {
      if (kind === "status") {
        if (result.is_active !== !member.is_active) { action.setError("The membership update could not be confirmed."); return; }
        update(member, { is_active: result.is_active });
      }
      setChange(undefined); setMessage(result.message);
    });
  }

  const loading = doctors.loading || nurses.loading;
  const error = doctors.error ?? nurses.error;
  const setEditing = (value: Editor) => { action.setError(""); setEditor(value); };
  const startChange = (value: Change) => { action.setError(""); setChange(value); };
  const changeLabel = change?.kind === "setup" ? "Send setup email" : change?.member.is_active ? "Suspend" : "Reactivate";

  return <>
    <ClinicalHeader title="Staff management" description="Manage facility memberships, department assignments and staff records."
      actions={<div className="clinical-actions"><Button variant="outline" busy={loading} onClick={reload}>Refresh</Button>
        <Button variant="secondary" onClick={() => setEditing({ role: "nurse" })}><Plus size={17} aria-hidden />Add nurse</Button>
        <Button onClick={() => setEditing({ role: "doctor" })}><Plus size={17} aria-hidden />Add doctor</Button></div>} />
    <div className="ds-card clinical-filter">
      <label>Search staff<input type="search" className="ds-control" value={search} onChange={event => setSearch(event.target.value)} /></label>
      <label>Role<select className="ds-control" value={role} onChange={event => setRole(event.target.value as RoleFilter)}>
        <option value="all">All roles</option><option value="doctor">Doctors</option><option value="nurse">Nurses</option>
      </select></label>
      <label>Membership<select className="ds-control" value={membership} onChange={event => setMembership(event.target.value)}>
        <option value="">All memberships</option><option value="active">Active</option><option value="inactive">Inactive</option>
      </select></label>
      <label>Credentials<select className="ds-control" value={verification} onChange={event => setVerification(event.target.value)}>
        <option value="">All verification statuses</option><option value="verified">Verified</option><option value="unverified">Unverified</option>
      </select></label>
      {departmentOptions.length > 0 && <label>Department<select className="ds-control" value={department} onChange={event => setDepartment(event.target.value)}>
        <option value="">All departments</option>{departmentOptions.map(item => <option key={item}>{item}</option>)}
      </select></label>}
    </div>
    <ClinicalResult loading={loading} error={error} reload={reload} label="Loading doctors and nurses…">
      <Panel title="Staff directory" icon={UsersRound}>
        <p>Membership controls facility access. The platform reviews and verifies professional credentials.</p>
        {visible.length ? <div className="organization-table-container">
          <table className="organization-table" aria-label="Staff directory" role="table">
            <thead role="rowgroup"><tr role="row">{["Clinician", "Department and qualifications", "Membership", "Professional verification", "Actions"].map(label =>
              <th key={label} scope="col" role="columnheader">{label}</th>)}</tr></thead>
            <tbody role="rowgroup">{visible.map(item => <tr key={key(item)} role="row">
              <th scope="row" role="rowheader">{item.name}<small>{roleLabel[item.role]}{item.specialization && " · " + item.specialization}</small></th>
              <td role="cell">{item.departments?.map(dept => dept.name).join(", ") || "—"}{item.qualification && <small>{item.qualification}</small>}</td>
              <td role="cell"><span className="organization-cell-label" aria-hidden>Membership</span><AdminStatus status={item.is_active ? "ACTIVE" : "INACTIVE"} />
                {item.account_active === false && <small>Platform account inactive</small>}</td>
              <td role="cell"><span className="organization-cell-label" aria-hidden>Credentials</span><AdminStatus status={item.is_verified ? "VERIFIED" : "UNVERIFIED"} /></td>
              <td role="cell"><div className="clinical-actions">
                <Button variant="outline" aria-label={"Details for " + item.name} onClick={() => setDetails(item)}>Details</Button>
                {(item.is_active || item.account_active !== false) && <Button variant="ghost" aria-label={(item.is_active ? "Suspend " : "Reactivate ") + item.name}
                  onClick={() => startChange({ member: item, kind: "status" })}>{item.is_active ? "Suspend" : "Reactivate"}</Button>}
              </div></td>
            </tr>)}</tbody>
          </table>
        </div> : <ClinicalEmpty title={all.length ? "No matching staff" : "No doctors or nurses on this roster"} />}
      </Panel>
    </ClinicalResult>
    {details && <Dialog title={details.name} onDismiss={() => setDetails(undefined)}>
      <div className="clinical-stack clinical-dialog-content">
        <FactGrid values={[
          ["Role", roleLabel[details.role]], ["Email", details.email], ["Phone", details.phone_number],
          ["Qualification", details.qualification], ["Specialization", details.specialization],
          ["Registration or license number", details.license_number], ["Experience", details.experience_years + " years"],
          ["Departments", details.departments?.map(dept => dept.name).join(", ")],
          ["Membership", <AdminStatus status={details.is_active ? "ACTIVE" : "INACTIVE"} />],
          ["Professional verification", <AdminStatus status={details.is_verified ? "VERIFIED" : "UNVERIFIED"} />],
        ]} />
        <div className="clinical-actions">
          {details.is_active && details.account_active !== false && <>
            <Button variant="outline" onClick={() => { setDetails(undefined); setEditing({ role: details.role, member: details }); }}>Edit staff profile</Button>
            {details.role === "doctor" && <Button variant="outline" onClick={() => { setDetails(undefined); setAssignment(details); }}>Manage departments</Button>}
            <Button variant="outline" onClick={() => { setDetails(undefined); startChange({ member: details, kind: "setup" }); }}>Send setup email</Button>
          </>}
          <Button variant="ghost" onClick={() => setDetails(undefined)}>Close</Button>
        </div>
      </div>
    </Dialog>}
    {editor && <StaffEditor organizationId={organizationId} editor={editor} error={action.error} busy={action.busy}
      onCancel={() => setEditor(undefined)} onSave={save} />}
    {assignment && <DepartmentAssignment organizationId={organizationId} member={assignment} onDismiss={() => setAssignment(undefined)}
      onChange={(departments, text) => { update(assignment, { departments }); setMessage(text); }} />}
    {change && <ConfirmAction title={changeLabel + "?"} label={changeLabel} busy={action.busy} error={action.error}
      destructive={change.kind === "status" && change.member.is_active} onCancel={() => setChange(undefined)} onConfirm={confirm}>
      {change.kind === "setup" ? "Supabase will send the link directly to " + change.member.email + "."
        : (change.member.is_active ? "Suspend " : "Restore ") + change.member.name + "’s access to this organization."}
    </ConfirmAction>}
    <OrganizationToast message={message} onDismiss={() => setMessage("")} />
  </>;
}
