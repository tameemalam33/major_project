import { useState, type FormEvent } from "react";
import { Pill } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { Badge, ClinicalEmpty, ClinicalHeader, ClinicalResult, FactGrid, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { displayDate } from "./patientData";
import "./patientSprint.css";

const plansPath = "/patient/medication-plans/";
const adherencePath = "/patient/medication-adherence/";
const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
type Medicine = { medicine_index: number; name: string; dosage: string; frequency: string; duration?: string; instructions?: string };
type Prescription = { id: number; doctor_name: string; prescribed_date: string; medicines: Medicine[] };
type Plan = { id: number; medicine: Medicine; timezone: string; start_date: string; end_date: string; times: string[]; enabled: boolean };
type Event = { id: number; medicine: Medicine; scheduled_at: string; reminder_at: string; status: string };
type Summary = { scheduled: number; taken: number; skipped: number; pending: number; snoozed: number; adherence_percentage: number | null };
type Adherence = { date: string; occurrences: Event[]; history: Event[]; daily_summary: Summary; weekly_summary: (Summary & { date: string })[] };

export default function MedicationReminders() {
  const plans = useProtectedResource<{ plans: Plan[]; prescriptions: Prescription[] }>(plansPath);
  const [date, setDate] = useState("");
  const [adding, setAdding] = useState(false);
  const [snooze, setSnooze] = useState<Event>();
  const [message, setMessage] = useState("");
  const query = useProtectedResource<Adherence>(adherencePath + "?" + new URLSearchParams({ timezone: browserZone, history_days: "30", ...(date ? { date } : {}) }));
  const action = useClinicalAction();

  function record(row: Event, status: string, minutes?: number) {
    void action.run(signal => protectedRequest<{ occurrence: Event }>(adherencePath + row.id + "/", {
      method: "PATCH", signal, body: JSON.stringify({ status, snooze_minutes: minutes }),
    }), result => {
      if (result.occurrence?.id !== row.id) { action.setError("The medication update could not be confirmed."); return; }
      setSnooze(undefined);
      setMessage(status === "SNOOZED" ? "Reminder snoozed." : "Medication history updated.");
      query.reload();
    });
  }

  return <div className="clinical clinical-stack">
    <ClinicalHeader title="Medication reminders" description="Set reminders for prescribed medicines and record what you took."
      actions={<Button onClick={() => setAdding(true)} disabled={!plans.data?.prescriptions.length}>Add reminder schedule</Button>} />
    <Feedback error={snooze ? undefined : action.error} message={message} />
    <Panel title="Daily medication" icon={Pill}>
      <div className="clinical-filter">
        <label>Medication date<input className="ds-control" type="date" value={date || query.data?.date || ""}
          onChange={event => setDate(event.target.value)} /></label>
        <Button variant="outline" onClick={query.reload}>Refresh</Button>
      </div>
      <ClinicalResult {...query} label="Loading medication reminders…">
        {query.data && <>
          <p>Times displayed in {browserZone}.</p>
          <SummaryValues summary={query.data.daily_summary} />
          {query.data.occurrences.length ? <ul className="clinical-list clinical-history">{query.data.occurrences.map(row => <li key={row.id}>
            <div className="clinical-titlebar"><strong>{row.medicine.name}</strong><Badge status={row.status} /></div>
            <p>{row.medicine.dosage} · {displayDate(row.scheduled_at, true)}</p>
            {row.status === "SNOOZED" && <p>Reminder rescheduled to {displayDate(row.reminder_at, true)}.</p>}
            <div className="clinical-actions">
              <Button variant="outline" disabled={action.busy || row.status === "TAKEN"} onClick={() => record(row, "TAKEN")}>Mark taken</Button>
              <Button variant="outline" disabled={action.busy || row.status === "SKIPPED"} onClick={() => record(row, "SKIPPED")}>Mark skipped</Button>
              {!["TAKEN", "SKIPPED"].includes(row.status) && <Button variant="ghost" disabled={action.busy} onClick={() => { action.setError(""); setSnooze(row); }}>Snooze</Button>}
            </div>
          </li>)}</ul> : <ClinicalEmpty title="No reminders scheduled for this date" />}
          <details><summary>Weekly adherence</summary><ul className="clinical-list clinical-history">{query.data.weekly_summary.map(row =>
            <li key={row.date}><strong>{displayDate(row.date)}</strong><SummaryValues summary={row} /></li>)}</ul></details>
          <details><summary>Medication history</summary>{query.data.history.length ? <ul className="clinical-list clinical-history">{query.data.history.map(row =>
            <li key={row.id}><strong>{row.medicine.name}</strong><p>{displayDate(row.scheduled_at, true)} · <Badge status={row.status} /></p></li>)}</ul>
            : <ClinicalEmpty title="No medication history in this period" />}</details>
        </>}
      </ClinicalResult>
    </Panel>
    <Panel title="Reminder schedules" icon={Pill}>
      <ClinicalResult {...plans} label="Loading prescription schedules…">
        {plans.data?.plans.length ? <ul className="clinical-list clinical-history">{plans.data.plans.map(plan => <li key={plan.id}>
          <div className="clinical-titlebar"><strong>{plan.medicine.name}</strong><Badge status={plan.enabled ? "Enabled" : "Disabled"} /></div>
          <p>{displayDate(plan.start_date)}–{displayDate(plan.end_date)} · {plan.timezone} · {plan.times.join(", ")}</p>
          {plan.medicine.duration && <p>Prescribed duration · {plan.medicine.duration}</p>}
          <Button variant="outline" disabled={action.busy} onClick={() => void action.run(signal => protectedRequest<{ plan: Plan }>(
            plansPath + plan.id + "/", { signal, method: "PATCH", body: JSON.stringify({ enabled: !plan.enabled }) },
          ), result => {
            if (result.plan?.id !== plan.id) { action.setError("The reminder state could not be confirmed."); return; }
            plans.reload(); query.reload(); setMessage(result.plan.enabled ? "Reminders enabled." : "Reminders paused.");
          })}>{plan.enabled ? "Pause reminders" : "Enable reminders"}</Button>
        </li>)}</ul> : <ClinicalEmpty title={plans.data?.prescriptions.length ? "No reminder schedules yet" : "An issued prescription is required to set reminders"} />}
      </ClinicalResult>
    </Panel>
    {adding && <ScheduleDialog prescriptions={plans.data?.prescriptions ?? []} onClose={() => setAdding(false)} onSaved={() => {
      setAdding(false); plans.reload(); query.reload(); setMessage("Reminder schedule saved.");
    }} />}
    {snooze && <Dialog title="Snooze medication reminder" busy={action.busy} onDismiss={() => setSnooze(undefined)}>
      <form className="ds-dialog-form" onSubmit={event => {
        event.preventDefault(); record(snooze, "SNOOZED", Number(new FormData(event.currentTarget).get("minutes")));
      }}>
        <p>{snooze.medicine.name}</p>
        <label>Remind me in (minutes)<input name="minutes" className="ds-control" type="number" min={5} max={180} defaultValue={15} required /></label>
        <Feedback error={action.error} />
        <div className="ds-dialog-actions"><Button variant="outline" disabled={action.busy} onClick={() => setSnooze(undefined)}>Cancel</Button>
          <Button type="submit" busy={action.busy}>Confirm snooze</Button></div>
      </form>
    </Dialog>}
  </div>;
}

function SummaryValues({ summary }: { summary: Summary }) {
  return <FactGrid values={[["Scheduled", summary.scheduled], ["Taken", summary.taken], ["Skipped", summary.skipped],
    ["Recorded adherence", summary.adherence_percentage == null ? "No taken or skipped entries" : `${summary.adherence_percentage}%`]]} />;
}

function ScheduleDialog({ prescriptions, onClose, onSaved }: { prescriptions: Prescription[]; onClose: () => void; onSaved: () => void }) {
  const [selected, setSelected] = useState("");
  const [times, setTimes] = useState([""]);
  const action = useClinicalAction();
  const options = prescriptions.flatMap(rx => rx.medicines.map(medicine => ({ key: `${rx.id}/${medicine.medicine_index}`, rx, medicine })));
  const item = options.find(option => option.key === selected);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!item) return;
    const form = new FormData(event.currentTarget);
    void action.run(signal => protectedRequest<{ plan: Plan }>(plansPath, {
      method: "POST", signal, body: JSON.stringify({
        prescription_id: item.rx.id, medicine_index: item.medicine.medicine_index, timezone: form.get("zone"),
        start_date: form.get("first"), end_date: form.get("last"), times,
        weekdays: form.getAll("weekdays").map(Number), schedule_confirmed: form.get("confirmed") === "on",
      }),
    }), result => { if (result.plan?.id) onSaved(); else action.setError("The reminder schedule could not be confirmed."); });
  }
  return <Dialog title="Add reminder schedule" busy={action.busy} onDismiss={onClose}>
    <form className="ds-dialog-form" onSubmit={submit}>
      <label>Prescribed medicine<select className="ds-control" value={selected} onChange={event => setSelected(event.target.value)} required>
        <option value="">Select a medicine</option>{options.map(({ key, rx, medicine }) =>
          <option key={key} value={key}>{medicine.name} · {rx.doctor_name} · {displayDate(rx.prescribed_date)}</option>)}
      </select></label>
      {item && <FactGrid values={[["Prescribed dose", item.medicine.dosage], ["Frequency", item.medicine.frequency],
        ["Duration", item.medicine.duration], ["Instructions", item.medicine.instructions]]} />}
      <div className="clinical-field-grid">
        <label>Start date<input className="ds-control" type="date" name="first" required /></label>
        <label>Last day of treatment<input className="ds-control" type="date" name="last" required /></label>
        <label className="clinical-wide">Schedule time zone<input className="ds-control" name="zone" defaultValue={browserZone} required /></label>
      </div>
      <fieldset className="clinical-field-grid"><legend>Days of the week</legend>
        {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((label, index) => <label className="clinical-checkbox" key={label}>
          <input type="checkbox" name="weekdays" defaultChecked value={index + 1} />{label}</label>)}
      </fieldset>
      <fieldset className="clinical-field-grid"><legend>Reminder times</legend>
        {times.map((time, index) => <label key={index}>Time {index + 1}<input className="ds-control" type="time" value={time} required
          onChange={event => setTimes(rows => rows.map((value, position) => position === index ? event.target.value : value))} /></label>)}
        <div className="clinical-actions"><Button variant="outline" disabled={times.length >= 12} onClick={() => setTimes(rows => [...rows, ""])}>Add time</Button>
          {times.length > 1 && <Button variant="ghost" onClick={() => setTimes(rows => rows.slice(0, -1))}>Remove last time</Button>}</div>
      </fieldset>
      <label className="clinical-checkbox"><input type="checkbox" name="confirmed" required />I confirm these times and dates follow the prescription or have been confirmed by my care team.</label>
      <Feedback error={action.error} />
      <div className="ds-dialog-actions"><Button variant="outline" disabled={action.busy} onClick={onClose}>Cancel</Button>
        <Button type="submit" busy={action.busy}>Save reminder schedule</Button></div>
    </form>
  </Dialog>;
}
