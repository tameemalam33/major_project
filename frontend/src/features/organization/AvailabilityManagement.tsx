import { useState, type FormEvent } from "react";
import { CalendarClock, Plus } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { ClinicalEmpty, ClinicalHeader, ClinicalResult, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { displayTime } from "../patient/patientData";
import { AdminStatus, ConfirmAction, OrganizationToast } from "./OrganizationUI";
import { organizationEndpoint } from "./organizationData";

type Schedule = {
  id: number; doctor_id: number; doctor_name: string; weekday: number; weekday_name: string;
  start_time: string; end_time: string; slot_duration_minutes: number; is_active: boolean;
};
type Data = { schedules: Schedule[]; doctors: { id: number; name: string }[] };
const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function AvailabilityList({ data, endpoint }: { data: Data; endpoint: string }) {
  const [items, setItems] = useState(data.schedules);
  const [doctor, setDoctor] = useState("");
  const [day, setDay] = useState("");
  const [active, setActive] = useState("");
  const [editor, setEditor] = useState<Schedule | "new">();
  const [confirming, setConfirming] = useState<Schedule>();
  const [message, setMessage] = useState("");
  const action = useClinicalAction();
  const current = editor === "new" ? undefined : editor;
  const doctors = [...new Map([...data.doctors, ...items.map(item => ({ id: item.doctor_id, name: item.doctor_name }))]
    .map(item => [item.id, item])).values()];
  const filtered = items.filter(item => (!doctor || item.doctor_id === Number(doctor))
    && (!day || item.weekday === Number(day)) && (!active || item.is_active === (active === "active")));

  function changeSchedule(updates: Record<string, unknown>, target?: Schedule) {
    const path = target ? endpoint + target.id + "/" : endpoint;
    setMessage("");
    void action.run(signal => protectedRequest<{ schedule: Schedule; message: string }>(path, {
      method: target ? "PATCH" : "POST", signal, body: JSON.stringify(updates),
    }), result => {
      if (!result.schedule?.id) { action.setError("The availability change could not be confirmed."); return; }
      setItems(previous => [...previous.filter(item => item.id !== result.schedule.id), result.schedule]
        .sort((a, b) => a.weekday - b.weekday || a.start_time.localeCompare(b.start_time)));
      setEditor(undefined); setConfirming(undefined); setMessage(result.message);
    });
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const start = String(form.get("start_time"));
    const end = String(form.get("end_time"));
    if (start >= end) { action.setError("End time must be later than start time."); return; }
    changeSchedule({
      ...(current ? {} : { doctor_id: Number(form.get("doctor_id")) }),
      weekday: Number(form.get("weekday")), start_time: start, end_time: end,
      slot_duration_minutes: Number(form.get("slot_duration_minutes")),
    }, current);
  }

  return <>
    <ClinicalHeader title="Doctor availability" description="Manage the facility’s weekly booking hours for verified doctors."
      actions={<Button disabled={!data.doctors.length} onClick={() => { action.setError(""); setEditor("new"); }}><Plus size={18} aria-hidden />Add availability</Button>} />
    <div className="ds-card clinical-filter">
      <label>Doctor<select className="ds-control" value={doctor} onChange={event => setDoctor(event.target.value)}>
        <option value="">All doctors</option>{doctors.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      <label>Weekday<select className="ds-control" value={day} onChange={event => setDay(event.target.value)}>
        <option value="">All days</option>{weekdays.map((label, index) => <option key={label} value={index}>{label}</option>)}
      </select></label>
      <label>Status<select className="ds-control" value={active} onChange={event => setActive(event.target.value)}>
        <option value="">All statuses</option><option value="active">Active</option><option value="inactive">Inactive</option>
      </select></label>
    </div>
    <Panel title="Weekly schedule" icon={CalendarClock}>
      {filtered.length ? <ul className="clinical-list clinical-cards">{filtered.map(item => <li className="ds-card clinical-item" key={item.id}>
        <div className="clinical-titlebar"><h3>{item.doctor_name}</h3><AdminStatus status={item.is_active ? "ACTIVE" : "INACTIVE"} /></div>
        <p>{item.weekday_name} · {displayTime(item.start_time)}–{displayTime(item.end_time)}</p>
        <p>{item.slot_duration_minutes}-minute appointment slots</p>
        <div className="clinical-actions">
          <Button variant="outline" onClick={() => { action.setError(""); setEditor(item); }}>Edit</Button>
          <Button variant="ghost" onClick={() => { action.setError(""); setConfirming(item); }}>{item.is_active ? "Deactivate" : "Reactivate"}</Button>
        </div>
      </li>)}</ul> : <ClinicalEmpty title={items.length ? "No matching availability" : "No availability scheduled"}>
        {!data.doctors.length && "An active doctor with platform-verified credentials is needed to add availability."}
      </ClinicalEmpty>}
    </Panel>
    {editor && <Dialog title={current ? "Edit availability" : "Add availability"} busy={action.busy} onDismiss={() => setEditor(undefined)}>
      <form className="organization-dialog-form clinical-dialog-content" onSubmit={save}>
        {current ? <p>{current.doctor_name}</p> : <label>Doctor<select className="ds-control" name="doctor_id" required disabled={action.busy} defaultValue="">
          <option value="">Select doctor</option>{data.doctors.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
        </select></label>}
        <label>Weekday<select className="ds-control" name="weekday" defaultValue={current?.weekday ?? 0} disabled={action.busy}>
          {weekdays.map((name, index) => <option key={name} value={index}>{name}</option>)}
        </select></label>
        <label>Start time<input type="time" className="ds-control" name="start_time" defaultValue={current?.start_time} required disabled={action.busy} /></label>
        <label>End time<input type="time" className="ds-control" name="end_time" defaultValue={current?.end_time} required disabled={action.busy} /></label>
        <label>Slot length<select className="ds-control" name="slot_duration_minutes" defaultValue={current?.slot_duration_minutes ?? 30} disabled={action.busy}>
          {[...new Set([15, 30, 60, ...(current ? [current.slot_duration_minutes] : [])])].sort((a, b) => a - b)
            .map(value => <option value={value} key={value}>{value} minutes</option>)}
        </select></label>
        <Feedback error={action.error} />
        <div className="ds-dialog-actions"><Button variant="outline" onClick={() => setEditor(undefined)} disabled={action.busy}>Cancel</Button>
          <Button type="submit" busy={action.busy}>Save availability</Button></div>
      </form>
    </Dialog>}
    {confirming && <ConfirmAction title={confirming.is_active ? "Deactivate availability?" : "Reactivate availability?"}
      label={confirming.is_active ? "Deactivate" : "Reactivate"} destructive={confirming.is_active}
      onCancel={() => setConfirming(undefined)} onConfirm={() => changeSchedule({ is_active: !confirming.is_active }, confirming)}
      busy={action.busy} error={action.error}>
      {confirming.is_active ? "Patients will no longer be able to book new visits during these hours." : "These hours will be available for new bookings."}
    </ConfirmAction>}
    <OrganizationToast message={message} onDismiss={() => setMessage("")} />
  </>;
}

export default function AvailabilityManagement({ organizationId }: { organizationId: number }) {
  const endpoint = organizationEndpoint(organizationId, "availability/");
  const resource = useProtectedResource<Data>(endpoint + "?include=doctors");
  return <ClinicalResult {...resource} label="Loading doctor availability…">
    {resource.data && <AvailabilityList endpoint={endpoint} data={resource.data} />}
  </ClinicalResult>;
}
