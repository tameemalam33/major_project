import { useState, type FormEvent } from "react";
import { Activity } from "lucide-react";
import { Button } from "../../components/ui";
import { useProtectedResource } from "../../lib/protectedResource";
import { ClinicalEmpty, ClinicalHeader, ClinicalResult, Panel } from "../clinical/ClinicalUI";
import { displayDate } from "./patientData";
import "./patientSprint.css";

const groups = [
  ["Blood pressure", ["systolic_bp", "diastolic_bp"]], ["Heart rate", ["heart_rate"]],
  ["Body temperature", ["temperature"]], ["Oxygen saturation", ["oxygen_saturation"]],
  ["Weight", ["weight"]], ["Respiratory rate", ["respiratory_rate"]], ["Blood glucose", ["blood_glucose_mg_dl"]],
] as const;
type Measurement = { id: number; recorded_at: string; source: string; recorded_by_name: string | null; organization_name: string; values: Record<string, string | number | null> };
type Trends = { from: string; to: string; measurements: Measurement[]; units: Record<string, string>; truncated: boolean };

export default function HealthTrends() {
  const [range, setRange] = useState("");
  const [group, setGroup] = useState(0);
  const query = useProtectedResource<Trends>("/patient/health-trends/?" + range);
  const [title, fields] = groups[group];

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const params = new URLSearchParams();
    for (const key of ["from", "to"]) {
      const value = String(form.get(key) ?? "");
      if (value) params.set(key, value);
    }
    if (params.toString() === range) query.reload(); else setRange(params.toString());
  }

  return <div className="clinical clinical-stack">
    <ClinicalHeader title="Health trends" description="Measurements your care team recorded." />
    <form className="ds-card clinical-filter" onSubmit={filter}>
      <label>From<input className="ds-control" name="from" type="date" /></label>
      <label>To<input className="ds-control" name="to" type="date" /></label>
      <Button type="submit" variant="outline">Apply date range</Button>
    </form>
    <Panel title={title} icon={Activity}>
      <label>Measurement<select className="ds-control" value={group} onChange={event => setGroup(Number(event.target.value))}>
        {groups.map(([name], index) => <option value={index} key={name}>{name}</option>)}
      </select></label>
      <ClinicalResult {...query} label="Loading recorded measurements…">
        {query.data && <MeasurementChart data={query.data} fields={fields} />}
      </ClinicalResult>
    </Panel>
  </div>;
}

function MeasurementChart({ data, fields }: { data: Trends; fields: readonly string[] }) {
  const unit = data.units[fields[0]];
  const series = fields.filter(field => data.units[field] === unit);
  const label = (field: string) => field === "systolic_bp" ? "Systolic" : field === "diastolic_bp" ? "Diastolic" : "Reading";
  const readings = data.measurements.flatMap(record => {
    const values = series.flatMap(field => {
      const value = record.values[field];
      return value == null || value === "" || !Number.isFinite(Number(value)) ? [] : [{ field, value: Number(value) }];
    });
    return values.length ? [{ ...record, readings: values }] : [];
  });
  if (!readings.length) return <ClinicalEmpty title="No measurements in this date range" />;
  const values = readings.flatMap(row => row.readings.map(value => value.value));
  const min = Math.min(...values);
  const max = Math.max(...values);
  const first = Date.parse(readings[0].recorded_at);
  const last = Date.parse(readings[readings.length - 1].recorded_at);
  return <div className="clinical-stack clinical-form">
    <p>{displayDate(data.from)}–{displayDate(data.to)} · {unit}</p>
    <div className="sprint-chart" aria-hidden="true">
      <div className="sprint-chart-scale"><span>{max}</span><span>{min}</span></div>
      <div className="sprint-chart-plot">{readings.map(row => row.readings.map(({ field, value }) => <span key={row.id + field}
        className="sprint-chart-dot" data-second={field === series[1]} style={{
          left: `${last === first ? 50 : 2 + 96 * (Date.parse(row.recorded_at) - first) / (last - first)}%`,
          bottom: `${max === min ? 50 : 5 + 90 * (value - min) / (max - min)}%`,
        }} title={`${label(field)} · ${value} ${unit} · ${displayDate(row.recorded_at, true)}`} />))}</div>
    </div>
    {series.length > 1 && <p className="sprint-chart-legend"><span>Systolic</span><span>Diastolic</span></p>}
    {data.truncated && <p role="status">Showing the most recent measurements in this range. Narrow the date range for older entries.</p>}
    <details><summary>Measurement dates and sources ({readings.length})</summary>
      <ul className="clinical-list clinical-history">{readings.slice().reverse().map(row => <li key={row.id}>
        <strong>{displayDate(row.recorded_at, true)}</strong>
        <p>{row.readings.map(item => `${label(item.field)} ${item.value} ${unit}`).join(" · ")}</p>
        <p>{row.recorded_by_name || "Recording professional unavailable"} · {row.organization_name} · {row.source === "CLINICIAN_RECORD" ? "Clinician record" : row.source}</p>
      </li>)}</ul>
    </details>
  </div>;
}
