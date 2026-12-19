import { useState } from "react";
import { CalendarDays } from "lucide-react";
import { navigate, useLocation } from "../../app/navigation";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { displayDate, displayTime } from "../patient/patientData";
import { scheduleZoneLabel } from "../appointments/scheduleData";
import { Badge, ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, FactGrid, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import {
  appointmentActions, clinicalHref, hasCareEncounter, idFromQuery, labelStatus, scopedApi, type Appointment,
} from "../clinical/clinicalData";

type Action = ReturnType<typeof appointmentActions>[number];
type ScheduledAppointment = Appointment & { timezone?: string };
const actionNames: Record<Action, string> = {
  ACCEPT: "Accept request", REJECT: "Decline request", COMPLETE: "Mark completed", CANCEL: "Cancel appointment",
};
const filters = [
  ["", "All statuses"], ["PENDING", "Pending"], ["CONFIRMED", "Confirmed"], ["COMPLETED", "Completed"],
  ["CANCELLED", "Cancelled"], ["REJECTED", "Declined"],
];

export default function DoctorAppointments({ organizationId }: { organizationId: number }) {
  const location = useLocation();
  const params = new URLSearchParams(location.split("?")[1]?.split("#")[0]);
  const selectedId = idFromQuery(params.get("appointment"));
  const todayOnly = params.get("view") === "today";
  const query = useProtectedResource<{ appointments: ScheduledAppointment[] }>(todayOnly
    ? scopedApi("/doctor/calendar/", organizationId, { range: "day" })
    : scopedApi("/doctor/appointments/", organizationId));
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [message, setMessage] = useState("");
  const [actionTarget, setActionTarget] = useState<{ id: number; action: Action }>();
  const action = useClinicalAction();
  const base = clinicalHref("DOCTOR", "appointments", organizationId, todayOnly ? { view: "today" } : {});
  const all = query.data?.appointments ?? [];
  const selected = all.find(item => item.id === selectedId);
  const decision = actionTarget?.id === selected?.id ? actionTarget?.action : undefined;
  const filter = search.trim().toLowerCase();
  const visible = all.filter(item => (!status || item.status === status) && (!filter || item.patient.name.toLowerCase().includes(filter)));

  function update(appointment: Appointment, requestAction: Action) {
    void action.run(signal => protectedRequest<{ appointment: { id: number; status: string } }>(
      `/doctor/appointments/${appointment.id}/decision/`, {
        method: "POST", signal, body: JSON.stringify({ action: requestAction, organization_id: organizationId }),
      },
    ), result => {
      if (result.appointment?.id !== appointment.id) { action.setError("The appointment change could not be confirmed."); return; }
      setMessage(`Appointment status updated to ${labelStatus(result.appointment.status).toLowerCase()}.`);
      setActionTarget(undefined);
      navigate(base, true);
      query.reload();
    });
  }

  return <div className="clinical-stack">
    <ClinicalHeader title={todayOnly ? "Today’s appointments" : "Appointments"} description="Review requests and manage the appointment status." actions={todayOnly &&
      <ClinicalLink secondary href={clinicalHref("DOCTOR", "appointments", organizationId)}>All dates</ClinicalLink>} />
    <div className="ds-card clinical-filter">
      <label>Search by patient<input className="ds-control" type="search" value={search} onChange={event => setSearch(event.target.value)} /></label>
      <label>Appointment status<select className="ds-control" value={status} onChange={event => setStatus(event.target.value)}>
        {filters.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
    </div>
    <Feedback message={message} />
    <ClinicalResult {...query} label="Loading appointments…">
      {selectedId && !selected && <Feedback error="This appointment is unavailable in the selected organization." />}
      <Panel title="Appointment list" icon={CalendarDays}>
        {visible.length ? <ul className="clinical-list clinical-cards">{visible.map(item =>
          <li key={item.id} className="ds-card clinical-item"><div className="clinical-titlebar"><h3>{item.patient.name}</h3><Badge status={item.status} /></div>
            <p>{displayDate(item.appointment_date)} · {displayTime(item.start_time)}–{displayTime(item.end_time)} · {scheduleZoneLabel(item.timezone)}</p>
            <p>{item.organization.name}</p>
            <div className="clinical-actions"><ClinicalLink secondary href={clinicalHref("DOCTOR", "appointments", organizationId,
              { ...(todayOnly ? { view: "today" } : {}), appointment: item.id })}>View appointment</ClinicalLink></div>
          </li>)}</ul> : <ClinicalEmpty title="No appointments match this view" />}
      </Panel>
      {selected && <Dialog title={decision ? actionNames[decision] : "Appointment details"} busy={action.busy}
        onDismiss={() => { setActionTarget(undefined); action.setError(""); navigate(base, true); }}>
        <div className="clinical-stack">
          <div><strong>{selected.patient.name}</strong><p>{selected.organization.name} · {displayDate(selected.appointment_date)} at {displayTime(selected.start_time)} ({scheduleZoneLabel(selected.timezone)})</p></div>
          {!decision && <><Badge status={selected.status} /><FactGrid values={[
            ["Visit type", selected.visit_type === "HOME" ? "Home visit" : "Facility visit"],
            ["Age", selected.patient.age], ["Gender", selected.patient.gender], ["Phone", selected.patient.phone],
            ["Reason for visit", selected.reason_for_visit], ["Existing conditions", selected.existing_conditions], ["Address", selected.home_address],
          ]} /></>}
          <Feedback error={action.error} />
          {decision ? <div className="ds-dialog-actions">
            <Button variant="outline" disabled={action.busy} onClick={() => { setActionTarget(undefined); action.setError(""); }}>Go back</Button>
            <Button busy={action.busy} variant={decision === "REJECT" || decision === "CANCEL" ? "destructive" : "primary"}
              onClick={() => update(selected, decision)}>Confirm {decision === "COMPLETE" ? "completion" : actionNames[decision].toLowerCase()}</Button>
          </div> : <div className="clinical-actions">
            {hasCareEncounter(selected.status) && <ClinicalLink href={clinicalHref("DOCTOR", "records", organizationId,
              { patient: selected.patient.id, appointment: selected.id })}>Open consultation</ClinicalLink>}
            {appointmentActions(selected.status).map(next => <Button key={next} variant="outline"
              onClick={() => { action.setError(""); setActionTarget({ id: selected.id, action: next }); }}>{actionNames[next]}</Button>)}
            <Button variant="ghost" onClick={() => navigate(base, true)}>Close</Button>
          </div>}
        </div>
      </Dialog>}
    </ClinicalResult>
  </div>;
}
