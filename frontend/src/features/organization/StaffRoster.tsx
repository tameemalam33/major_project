import { useState, type FormEvent } from "react";
import { CalendarDays, Clock3 } from "lucide-react";
import type { OrganizationSummary } from "../../app/useAccount";
import type { Role } from "../../app/routes";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { Badge, ClinicalEmpty, ClinicalHeader, ClinicalResult, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { displayDate, displayTime } from "../patient/patientData";

type Member = { id: number; name: string; role: string };
type Shift = {
  id: number; staff_id: number; staff_name: string; role: string; kind: string; date: string; end_date: string;
  start_time: string; end_time: string; handover?: string;
};
type Leave = { id: number; staff_name: string; date: string; end_date: string; status: string; reason?: string };
type Roster = {
  timezone: string; start_date: string; end_date: string; can_manage: boolean; staff: Member[]; shifts: Shift[];
};

const roles: Record<string, string> = { DOCTOR: "Doctor", NURSE: "Nurse", RECEPTIONIST: "Receptionist", ORGANIZATION_ADMIN: "Administrator" };
const shiftNames: Record<string, string> = { MORNING: "Morning", EVENING: "Evening", CUSTOM: "Custom", OFF_DUTY: "Off duty" };
const days = (start: string, end: string) => {
  const first = new Date(start + "T00:00:00Z");
  const last = new Date(end + "T00:00:00Z");
  const result: string[] = [];
  for (const day = first; day <= last; day.setUTCDate(day.getUTCDate() + 1)) result.push(day.toISOString().slice(0, 10));
  return result;
};

export default function StaffRoster({ organization, role }: { organization: OrganizationSummary; role: Role }) {
  const root = `/organizations/${organization.id}`;
  const [date, setDate] = useState("");
  const [view, setView] = useState("week");
  const [member, setMember] = useState("");
  const [editor, setEditor] = useState<Shift | "new">();
  const [cancel, setCancel] = useState<Shift>();
  const [message, setMessage] = useState("");
  const action = useClinicalAction();
  const query = useProtectedResource<Roster>(root + "/staff-roster/?" + new URLSearchParams({ view, ...(date ? { date } : {}) }));
  const data = query.data;
  const rosterDays = data ? days(data.start_date, data.end_date) : [];
  const shifts = data?.shifts.filter(shift => !member || String(shift.staff_id) === member) ?? [];

  return <div className="clinical-stack">
    <ClinicalHeader title={role === "RECEPTIONIST" ? "Staff availability" : "Staff roster"} description={organization.name}
      actions={data?.can_manage && <Button onClick={() => setEditor("new")}>Add shift</Button>} />
    <Feedback message={message} />
    <div className="ds-card clinical-filter">
      <label>Roster date<input className="ds-control" type="date" value={date || data?.start_date || ""}
        onChange={event => setDate(event.target.value)} /></label>
      <label>View<select className="ds-control" value={view} onChange={event => setView(event.target.value)}>
        <option value="week">Week</option><option value="day">Day</option>
      </select></label>
      <label>Staff member<select className="ds-control" value={member} onChange={event => setMember(event.target.value)}>
        <option value="">All staff</option>{data?.staff.map(row => <option key={row.id} value={row.id}>{row.name} · {roles[row.role] ?? row.role}</option>)}
      </select></label>
    </div>
    <Panel title="Shifts" icon={CalendarDays}>
      <ClinicalResult {...query} label="Loading staff shifts…">
        {data && <><p>Facility time · {data.timezone}</p>
          <div className="clinical-cards clinical-stack">{rosterDays.map(day => {
            const entries = shifts.filter(item => item.date <= day && (item.end_date === item.date || item.end_time !== "00:00" ?
              item.end_date >= day : item.end_date > day));
            return <section className="ds-card clinical-item" key={day}>
              <h3>{displayDate(day)}</h3>
              {entries.length ? <ul className="clinical-list clinical-history">{entries.map(row => <li key={row.id}>
                <div className="clinical-titlebar"><strong>{row.staff_name}</strong><span>{shiftNames[row.kind] ?? row.kind}</span></div>
                <p>{row.date < day ? "Continued" : displayTime(row.start_time)}–{row.end_date > day ? "Next day" : displayTime(row.end_time)}</p>
                {row.handover && <p className="clinical-observations">{row.handover}</p>}
                <div className="clinical-actions">
                  {(data.can_manage || row.handover !== undefined) && <Button variant="outline" onClick={() => setEditor(row)}>
                    {data.can_manage ? "Edit shift" : "Update handover"}
                  </Button>}
                  {data.can_manage && <Button variant="ghost" onClick={() => { action.setError(""); setCancel(row); }}>Cancel shift</Button>}
                </div>
              </li>)}</ul> : <p>No shifts scheduled.</p>}
            </section>;
          })}</div>
        </>}
      </ClinicalResult>
    </Panel>
    {role !== "RECEPTIONIST" && <LeavePanel path={root + "/staff-leave/"} onChanged={query.reload} />}
    {editor && data && <ShiftEditor path={root + "/staff-roster/"} edit={editor === "new" ? undefined : editor}
      roster={data} defaultDate={date || data.start_date} onClose={() => setEditor(undefined)} onSaved={() => {
        setEditor(undefined); setMessage("Shift saved."); query.reload();
      }} />}
    {cancel && <Dialog title="Cancel this shift?" busy={action.busy} onDismiss={() => setCancel(undefined)}>
      <p>{cancel.staff_name} · {displayDate(cancel.date)}</p><Feedback error={action.error} />
      <div className="ds-dialog-actions">
        <Button variant="outline" disabled={action.busy} onClick={() => setCancel(undefined)}>Keep shift</Button>
        <Button variant="destructive" busy={action.busy} onClick={() => void action.run(
          signal => protectedRequest(root + "/staff-roster/" + cancel.id + "/", { method: "DELETE", signal }),
          () => { setCancel(undefined); setMessage("Shift cancelled."); query.reload(); },
        )}>Confirm cancellation</Button>
      </div>
    </Dialog>}
  </div>;
}

function ShiftEditor({ path, edit, roster, defaultDate, onClose, onSaved }: {
  path: string; edit?: Shift; roster: Roster; defaultDate: string; onClose: () => void; onSaved: () => void;
}) {
  const action = useClinicalAction();
  const [kind, setKind] = useState(edit?.kind ?? "MORNING");
  const standardHours = kind === "EVENING" ? ["14:00", "20:00"] : kind === "MORNING" ? ["08:00", "14:00"] : ["", ""];

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = roster.can_manage ? {
      staff_id: Number(form.get("staff")), kind, date: form.get("date"), end_date: form.get("end_date") || undefined,
      start_time: form.get("start"), end_time: form.get("end"), handover: form.get("handover"),
    } : { handover: form.get("handover") };
    void action.run(signal => protectedRequest<{ shift: Shift }>(edit ? path + edit.id + "/" : path, {
      signal, method: edit ? "PATCH" : "POST", body: JSON.stringify(body),
    }), result => { if (result.shift?.id) onSaved(); else action.setError("The shift could not be confirmed."); });
  }

  return <Dialog title={edit ? roster.can_manage ? "Edit staff shift" : "Update shift handover" : "Add staff shift"}
    busy={action.busy} onDismiss={onClose}>
    <form className="ds-dialog-form" onSubmit={submit}>
      <p>Facility time · {roster.timezone}</p>
      <fieldset disabled={action.busy} className="clinical-field-grid">
        {roster.can_manage && <>
          <label>Staff member<select className="ds-control" name="staff" defaultValue={edit?.staff_id ?? ""} required>
            <option value="">Choose staff member</option>{roster.staff.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
          </select></label>
          <label>Shift type<select className="ds-control" value={kind} onChange={event => setKind(event.target.value)}>
            {Object.entries(shiftNames).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label>
          <label>Start date<input className="ds-control" name="date" type="date" defaultValue={edit?.date ?? defaultDate} required /></label>
          <label>End date (optional)<input className="ds-control" name="end_date" type="date" defaultValue={edit?.end_date} /></label>
          <label>Start time<input key={kind + "start"} className="ds-control" name="start" type="time"
            defaultValue={kind === edit?.kind ? edit.start_time.slice(0, 5) : standardHours[0]} required /></label>
          <label>End time<input key={kind + "end"} className="ds-control" name="end" type="time"
            defaultValue={kind === edit?.kind ? edit.end_time.slice(0, 5) : standardHours[1]} required /></label>
        </>}
        <label className="clinical-wide">Operational handover (optional)<textarea className="ds-control" name="handover"
          rows={3} maxLength={2000} defaultValue={edit?.handover} /></label>
      </fieldset>
      <Feedback error={action.error} />
      <div className="ds-dialog-actions"><Button variant="outline" onClick={onClose} disabled={action.busy}>Cancel</Button>
        <Button type="submit" busy={action.busy}>Save shift</Button></div>
    </form>
  </Dialog>;
}

function LeavePanel({ path, onChanged }: { path: string; onChanged: () => void }) {
  const [page, setPage] = useState(1);
  const [requesting, setRequesting] = useState(false);
  const [decision, setDecision] = useState<{ leave: Leave; status: string }>();
  const action = useClinicalAction();
  const query = useProtectedResource<{ leave: Leave[]; has_more: boolean; can_manage: boolean }>(path + "?page=" + page);

  function save(signal: AbortSignal, body: Record<string, unknown>) {
    return protectedRequest<{ leave: Leave }>(decision ? path + decision.leave.id + "/" : path, {
      signal, method: decision ? "PATCH" : "POST", body: JSON.stringify(body),
    });
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = decision ? { status: decision.status } : {
      date: form.get("date"), end_date: form.get("end_date") || form.get("date"), reason: form.get("reason"),
    };
    void action.run(signal => save(signal, body), result => {
      if (!result.leave?.id) { action.setError("The leave update could not be confirmed."); return; }
      close(); query.reload(); onChanged();
    });
  }

  function close() {
    action.setError(""); setRequesting(false); setDecision(undefined);
  }

  return <Panel title="Leave requests" icon={Clock3} action={<Button variant="outline" onClick={() => setRequesting(true)}>Request leave</Button>}>
    <ClinicalResult {...query} label="Loading leave requests…">
      {query.data?.leave.length ? <ul className="clinical-list clinical-history">{query.data.leave.map(row => <li key={row.id}>
        <div className="clinical-titlebar"><strong>{row.staff_name}</strong><Badge status={row.status} /></div>
        <p>{displayDate(row.date)}–{displayDate(row.end_date)}</p>
        {row.reason && <p className="clinical-observations">{row.reason}</p>}
        {row.status === "PENDING" && <div className="clinical-actions">
          {query.data?.can_manage && <>
            <Button variant="outline" onClick={() => setDecision({ leave: row, status: "APPROVED" })}>Approve</Button>
            <Button variant="outline" onClick={() => setDecision({ leave: row, status: "REJECTED" })}>Reject</Button>
          </>}
          {!query.data?.can_manage && <Button variant="outline" onClick={() => setDecision({ leave: row, status: "CANCELLED" })}>Cancel request</Button>}
        </div>}
      </li>)}</ul> : <ClinicalEmpty title="No leave requests" />}
      <div className="clinical-actions">
        {page > 1 && <Button variant="outline" onClick={() => setPage(page - 1)}>Previous page</Button>}
        {query.data?.has_more && <Button variant="outline" onClick={() => setPage(page + 1)}>Next page</Button>}
      </div>
    </ClinicalResult>
    {(requesting || decision) && <Dialog title={decision ? "Confirm leave decision" : "Request leave"} busy={action.busy} onDismiss={close}>
      <form className="ds-dialog-form" onSubmit={submit}>
        {decision ? <p>{decision.leave.staff_name} · {displayDate(decision.leave.date)}–{displayDate(decision.leave.end_date)} · {decision.status.toLowerCase()}</p>
          : <fieldset className="clinical-field-grid" disabled={action.busy}>
            <label>First day<input className="ds-control" name="date" type="date" required /></label>
            <label>Last day (optional)<input className="ds-control" name="end_date" type="date" /></label>
            <label className="clinical-wide">Reason (optional)<textarea className="ds-control" name="reason" rows={3} maxLength={2000} /></label>
          </fieldset>}
        <Feedback error={action.error} />
        <div className="ds-dialog-actions"><Button variant="outline" onClick={close} disabled={action.busy}>Close</Button>
          <Button type="submit" busy={action.busy}>{decision ? "Confirm decision" : "Submit leave request"}</Button></div>
      </form>
    </Dialog>}
  </Panel>;
}
