import { lazy, useState, type FormEvent } from "react";
import { CalendarDays, ClipboardCheck, Clock3, ShieldCheck } from "lucide-react";
import type { OrganizationSummary } from "../../app/useAccount";
import { workspacePath } from "../../app/routes";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import AppointmentSlots from "../appointments/AppointmentSlots";
import { scheduleClock, validScheduleDate, type AppointmentSlot } from "../appointments/scheduleData";
import { Badge, ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, FactGrid, Feedback, Metrics, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { QueueControls, type QueueRecord } from "../clinical/PatientQueue";
import { displayDate, displayTime } from "../patient/patientData";

const StaffRoster = lazy(() => import("../organization/StaffRoster"));
const Announcements = lazy(() => import("../organization/Announcements"));

type Visit = {
  id: number; patient_name: string; doctor_id: number; doctor_name: string; status: string;
  appointment_date: string; start_time: string; end_time: string; scheduled_start: string | null; timezone: string;
  queue: QueueRecord;
};
type Visits = { date: string; timezone: string; counts: Record<string, number>; appointments: Visit[]; has_more: boolean };

export default function ReceptionDashboard({ organization, section, email, theme, onToggleTheme, onLogout }: {
  organization?: OrganizationSummary; section: string; email: string; theme: "light" | "dark";
  onToggleTheme: () => void; onLogout: () => void;
}) {
  let content;
  if (section === "settings") {
    content = <><ClinicalHeader title="Settings" /><Panel title="Workspace preferences" icon={ShieldCheck}>
      <FactGrid values={[["Email address", email], ["Role", "Receptionist"], ["Organization", organization?.name]]} />
      <div className="clinical-actions"><Button variant="outline" onClick={onToggleTheme}>Use {theme === "light" ? "dark" : "light"} theme</Button>
        <Button variant="outline" onClick={onLogout}>Sign out</Button></div>
    </Panel></>;
  } else if (!organization) {
    content = <><ClinicalHeader title="Reception access unavailable" />
      <ClinicalEmpty title="An active receptionist membership at an approved organization is required." /></>;
  } else if (section === "staff-roster") content = <StaffRoster organization={organization} role="RECEPTIONIST" />;
  else if (section === "announcements") content = <Announcements organization={organization} />;
  else content = <ReceptionVisits key={section} organization={organization} section={section} />;
  return <div className="clinical clinical-stack">{content}</div>;
}

function ReceptionVisits({ organization, section }: { organization: OrganizationSummary; section: string }) {
  const [date, setDate] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Visit | "new">();
  const [message, setMessage] = useState("");
  const [updates, setUpdates] = useState<Record<number, QueueRecord>>({});
  const desk = `/reception/${organization.id}`;
  const params = new URLSearchParams({ page: String(page) });
  if (date) params.set("date", date);
  const isQueue = section === "check-in";
  if (isQueue) params.set("status", "CONFIRMED");
  const query = useProtectedResource<Visits>(desk + "/appointments/?" + params);
  const data = query.data;
  const overview = section === "overview";

  function refresh() {
    setUpdates({});
    query.reload();
  }

  return <div className="clinical-stack">
    <ClinicalHeader title={overview ? "Reception overview" : isQueue ? "Patient check-in" : "Appointments"} description={organization.name}
      actions={!isQueue && <Button onClick={() => { setEditing("new"); setMessage(""); }}>Book appointment</Button>} />
    <Feedback message={message} />
    <div className="ds-card clinical-filter">
      <label>Visit date<input className="ds-control" type="date" value={date || data?.date || ""}
        onChange={event => { setDate(event.target.value); setPage(1); setUpdates({}); }} /></label>
      <Button variant="outline" onClick={refresh}>Refresh {isQueue ? "queue" : "appointments"}</Button>
    </div>
    <ClinicalResult {...query} label="Loading facility appointments…">
      {data && <>
        {overview && <Metrics items={[
          { label: "Pending", value: data.counts.PENDING ?? 0, icon: Clock3 },
          { label: "Confirmed", value: data.counts.CONFIRMED ?? 0, icon: CalendarDays },
          { label: "Completed", value: data.counts.COMPLETED ?? 0, icon: ClipboardCheck },
        ]} />}
        <Panel title={isQueue ? "Confirmed arrivals" : "Facility visits"} icon={CalendarDays}
          action={overview && <ClinicalLink href={workspacePath("RECEPTIONIST", "check-in", organization.id)} secondary>Open check-in</ClinicalLink>}>
          <p>{displayDate(data.date)} · {data.timezone}</p>
          {data.appointments.length ? <ul className="clinical-list clinical-cards">{data.appointments.map(visit => <li key={visit.id} className="ds-card clinical-item">
            <div className="clinical-titlebar"><h3>{visit.patient_name}</h3><Badge status={visit.status} /></div>
            <p>{visit.doctor_name} · {displayTime(visit.start_time)}–{displayTime(visit.end_time)}</p>
            {isQueue ? <QueueControls record={updates[visit.id] ?? visit.queue} organizationId={organization.id}
              onApplied={record => setUpdates(previous => ({ ...previous, [visit.id]: record }))} onRefresh={refresh} />
              : ["PENDING", "CONFIRMED"].includes(visit.status) && visit.queue.state !== "IN_CONSULTATION" &&
                <div><Button variant="outline" onClick={() => { setEditing(visit); setMessage(""); }}>Reschedule</Button></div>}
          </li>)}</ul> : <ClinicalEmpty title={isQueue ? "No confirmed visits on this date" : "No visits on this date"} />}
          <div className="clinical-actions">
            {page > 1 && <Button variant="outline" onClick={() => setPage(page - 1)}>Previous page</Button>}
            {data.has_more && <Button variant="outline" onClick={() => setPage(page + 1)}>Next page</Button>}
          </div>
        </Panel>
      </>}
    </ClinicalResult>
    {editing && <DeskBooking desk={desk} organization={organization} visit={editing === "new" ? undefined : editing}
      onDismiss={() => setEditing(undefined)} onSaved={(savedDate, feedback) => {
        setDate(savedDate); setPage(1); setEditing(undefined); setMessage(feedback); refresh();
      }} />}
  </div>;
}

function DeskBooking({ desk, organization, visit, onDismiss, onSaved }: {
  desk: string; organization: OrganizationSummary; visit?: Visit; onDismiss: () => void;
  onSaved: (date: string, feedback: string) => void;
}) {
  const doctors = useProtectedResource<{ doctors: { id: number; name: string }[] }>(desk + "/doctors/");
  const today = scheduleClock(visit?.timezone).date;
  const [doctor, setDoctor] = useState(visit?.doctor_id ?? 0);
  const [date, setDate] = useState(visit?.appointment_date ?? today);
  const [slot, setSlot] = useState<AppointmentSlot>();
  const [revision, setRevision] = useState(0);
  const action = useClinicalAction();
  const ready = doctor && validScheduleDate(date) && date >= today;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!ready || !slot?.is_available) return;
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    const time = slot.start_time.slice(0, 5);
    const body = visit ? { organization_id: organization.id, new_date: date, new_time: time, scheduled_start: slot.scheduled_start }
      : { ...fields, doctor_id: doctor, appointment_date: date, start_time: time, scheduled_start: slot.scheduled_start };
    const path = visit ? `/appointments/${visit.id}/reschedule/` : desk + "/appointments/";
    void action.run(async signal => {
      try {
        return await protectedRequest<{ appointment: { id: number; appointment_date: string; start_time: string } }>(path, {
          method: "POST", signal, body: JSON.stringify(body),
        });
      } catch (failure) {
        if (!signal.aborted) { setSlot(undefined); setRevision(value => value + 1); }
        throw failure;
      }
    }, result => {
      const confirmed = result.appointment;
      if (!confirmed?.id || confirmed.appointment_date !== date || confirmed.start_time.slice(0, 5) !== time) {
        action.setError("The visit could not be confirmed. Refresh appointments before retrying.");
        return;
      }
      onSaved(date, visit ? "Appointment rescheduled." : "Appointment requested. Awaiting doctor confirmation.");
    });
  }

  return <Dialog title={visit ? "Reschedule facility visit" : "Book a facility visit"} busy={action.busy} onDismiss={onDismiss}>
    <form className="ds-dialog-form" onSubmit={submit}>
      {visit ? <p>{visit.patient_name} · {visit.doctor_name}</p> : <ClinicalResult {...doctors} label="Loading verified doctors…">
        <label>Doctor<select className="ds-control" value={doctor || ""} required disabled={action.busy}
          onChange={event => { setDoctor(Number(event.target.value)); setSlot(undefined); }}>
          <option value="">Choose a doctor</option>{doctors.data?.doctors.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
        </select></label>
      </ClinicalResult>}
      <label>Appointment date<input className="ds-control" type="date" value={date} min={today} required disabled={action.busy}
        onChange={event => { setDate(event.target.value); setSlot(undefined); }} /></label>
      {!!ready && <AppointmentSlots key={`${doctor}/${date}/${revision}`} doctorId={doctor} organizationId={organization.id}
        date={date} appointmentId={visit?.id} currentStart={visit?.appointment_date === date ? visit.start_time : undefined}
        selected={slot} onSelect={setSlot} disabled={action.busy} endpoint={desk + "/availability/"} />}
      {!visit && <div className="clinical-field-grid">
        <label>Patient account email<input className="ds-control" name="patient_email" type="email" required disabled={action.busy} /></label>
        <label>Patient account phone<input className="ds-control" name="patient_phone" type="tel" required maxLength={20} disabled={action.busy} /></label>
        <label>Patient name<input className="ds-control" name="patient_name" required maxLength={150} disabled={action.busy} /></label>
        <label>Patient age<input className="ds-control" name="patient_age" type="number" min={0} max={120} required disabled={action.busy} /></label>
        <label>Patient gender<select className="ds-control" name="patient_gender" required disabled={action.busy} defaultValue="">
          <option value="">Select</option><option>Female</option><option>Male</option><option>Other</option><option>Prefer not to say</option>
        </select></label>
      </div>}
      <Feedback error={action.error} />
      <div className="ds-dialog-actions"><Button variant="outline" onClick={onDismiss} disabled={action.busy}>Cancel</Button>
        <Button type="submit" busy={action.busy} disabled={!slot}>{visit ? "Confirm reschedule" : "Request appointment"}</Button></div>
    </form>
  </Dialog>;
}
