import { useRef, useState, type ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { followLink } from "../../app/navigation";
import { Button, LoadingState } from "../../components/ui";
import { useActionSignal } from "../../lib/protectedResource";
import { displayDate } from "../patient/patientData";
import { labelStatus, vitalFields, type Vitals } from "./clinicalData";
import "./clinical.css";

export function ClinicalLink({ href, children, secondary = false }: {
  href: string; children: ReactNode; secondary?: boolean;
}) {
  return <a className={`ds-button ${secondary ? "outline" : "primary"}`} href={href} onClick={event => followLink(event)}>{children}</a>;
}

export function ClinicalHeader({ title, description, actions }: { title: string; description?: string; actions?: ReactNode }) {
  return <header className="clinical-header"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{actions}</header>;
}

export function Panel({ title, icon: Icon, children, action }: { title: string; icon: LucideIcon; children: ReactNode; action?: ReactNode }) {
  return <section className="ds-card clinical-panel">
    <header><span className="clinical-icon"><Icon size={20} aria-hidden /></span><h2>{title}</h2>{action}</header>
    {children}
  </section>;
}

export function ClinicalEmpty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="clinical-empty"><strong>{title}</strong>{children && <p>{children}</p>}</div>;
}

export function ClinicalResult({ loading, error, reload, label, children }: {
  loading: boolean; error?: string; reload: () => void; label: string; children: ReactNode;
}) {
  if (loading) return <LoadingState label={label} />;
  if (error) return <section className="ds-card clinical-panel clinical-stack">
    <p className="clinical-error" role="alert">{error}</p>
    <div><Button variant="outline" onClick={reload}>Try again</Button></div>
  </section>;
  return children;
}

export function Badge({ status }: { status: string }) {
  return <span className="clinical-badge" data-status={status}>{labelStatus(status)}</span>;
}

export function Feedback({ error, message }: { error?: string; message?: string }) {
  return <>{error && <p className="clinical-error" role="alert">{error}</p>}
    {message && <p className="clinical-message" role="status">{message}</p>}</>;
}

export function Metrics({ items }: { items: { label: string; value: number; icon: LucideIcon }[] }) {
  return <dl className="clinical-metrics">{items.map(({ label, value, icon: Icon }) =>
    <div className="ds-card" key={label}><span aria-hidden className="clinical-icon"><Icon size={21} /></span>
      <dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}

export function FactGrid({ values }: { values: [string, ReactNode][] }) {
  return <dl className="clinical-facts">{values.filter(([, value]) => value !== undefined && value !== null && value !== "").map(([label, value]) =>
    <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
  )}</dl>;
}

export function VitalHistory({ readings }: { readings: Vitals[] }) {
  if (!readings.length) return <ClinicalEmpty title="No vitals recorded for this care context" />;
  return <ul className="clinical-list clinical-history">{readings.map(reading => <li key={reading.id}>
    <strong>{displayDate(reading.recorded_at, true)}</strong>
    {reading.recorded_by_name && <p>{reading.recorded_by_name}</p>}
    <FactGrid values={[
      ["Blood pressure", reading.blood_pressure && `${reading.blood_pressure} mmHg`],
      ...vitalFields.filter(field => !reading.blood_pressure || !field.name.endsWith("_bp")).map(
        (field): [string, string | undefined] => [field.label, reading[field.name] == null ? undefined : `${reading[field.name]} ${field.unit}`],
      ),
      ["Notes", reading.notes],
    ]} />
  </li>)}</ul>;
}

export function useClinicalAction() {
  const actionSignal = useActionSignal();
  const lock = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run<T>(operation: (signal: AbortSignal) => Promise<T>, confirm: (result: T) => void) {
    const signal = actionSignal();
    if (!signal || signal.aborted || lock.current) return;
    lock.current = true;
    setBusy(true); setError("");
    try {
      const value = await operation(signal);
      if (!signal.aborted) confirm(value);
    } catch (failure) {
      if (!signal.aborted) setError(failure instanceof Error ? failure.message : "The change could not be confirmed.");
    } finally {
      lock.current = false;
      if (!signal.aborted) setBusy(false);
    }
  }

  return { busy, error, setError, run };
}
