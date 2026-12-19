import { useEffect, useState, type FormEvent } from "react";
import { History, ShieldCheck, ShieldPlus } from "lucide-react";
import { navigate, useLocation } from "../../app/navigation";
import { workspacePath } from "../../app/routes";
import { Button, Dialog } from "../../components/ui";
import { displayDate, permissionIsActive } from "./patientData";
import { EmptyState, Feedback, PatientHeader, PatientLink, PatientResult, StatusBadge } from "./PatientUI";
import { patientRequest, useActionSignal, usePatientResource } from "./patientRequest";

const scopes = {
  DOCUMENTS_ONLY: ["Documents only", "All uploaded documents, without clinical summaries or clinician-issued prescriptions."],
  REPORTS_ONLY: ["Reports only", "Uploaded blood and lab reports, X-rays, ECGs, MRI, CT and ultrasound files."],
  PRESCRIPTIONS_ONLY: ["Prescription files only", "Uploaded prescription documents in your Health Vault."],
  FULL_VAULT: ["Full Health Vault", "All uploaded documents and the clinical summary and history available through the Vault."],
} as const;
type Scope = keyof typeof scopes;
type Grant = {
  id: number; doctor: number; doctor_name: string; doctor_specialization: string; organization_name?: string;
  scope: Scope; status: string; granted_at: string; expires_at: string | null; revoked_at: string | null;
};
type Encounter = {
  id: number; status: string; doctor: { id: number; name: string }; organization: { id: number; name: string };
};
type Audit = { id: number; action: string; actor_name: string; actor_role: string; timestamp: string };

function GrantDialog({ onDismiss, onComplete }: { onDismiss: () => void; onComplete: (message: string) => void }) {
  const encounters = usePatientResource<{ appointments: Encounter[] }>("/patient/appointments/");
  const [scope, setScope] = useState<Scope>("DOCUMENTS_ONLY");
  const [duration, setDuration] = useState("limited");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const actionSignal = useActionSignal();
  const eligible = new Map<string, Encounter>();
  for (const encounter of encounters.data?.appointments ?? []) {
    if (encounter.status === "CONFIRMED" || encounter.status === "COMPLETED") {
      const key = encounter.doctor.id + ":" + encounter.organization.id;
      if (!eligible.has(key)) eligible.set(key, encounter);
    }
  }

  async function grant(event: FormEvent<HTMLFormElement>) {
    const signal = actionSignal();
    event.preventDefault();
    if (!signal || busy) return;
    const fields = new FormData(event.currentTarget);
    const encounter = eligible.get(String(fields.get("encounter")));
    if (!encounter || !fields.has("consent")) { setError("Select an eligible doctor and confirm consent."); return; }
    setBusy(true); setError("");
    try {
      await patientRequest<{ grant: Grant }>("/patient/doctor-access/", {
        method: "POST", signal, body: JSON.stringify({
          doctor_id: encounter.doctor.id, organization_id: encounter.organization.id, scope,
          ...(duration === "limited" ? { expires_in_days: Number(fields.get("days")) } : {}),
          notes: String(fields.get("notes") ?? "").trim(),
        }),
      });
      if (!signal.aborted) onComplete(`Health Vault access granted to ${encounter.doctor.name}.`);
    } catch (failure) {
      if (!signal.aborted) setError(failure instanceof Error ? failure.message : "Could not grant access.");
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  return <Dialog title="Grant Health Vault access" busy={busy} onDismiss={onDismiss}>
    <PatientResult {...encounters} label="Finding eligible care appointments…">
      {eligible.size ? <form className="ds-dialog-form" onSubmit={grant}>
        <label>Doctor and organization<select className="ds-control" name="encounter" required defaultValue="" disabled={busy}>
          <option value="" disabled>Select an eligible care provider</option>
          {Array.from(eligible.entries(), ([key, encounter]) => <option key={key} value={key}>{encounter.doctor.name} · {encounter.organization.name}</option>)}
        </select></label>
        <label>Permission scope<select className="ds-control" value={scope} disabled={busy} aria-describedby="scope-description"
          onChange={event => setScope(event.target.value as Scope)}>
          {Object.entries(scopes).map(([key, [label]]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
        <p className="patient-muted" id="scope-description">{scopes[scope][1]}</p>
        <label>Access duration<select className="ds-control" value={duration} disabled={busy} onChange={event => setDuration(event.target.value)}>
          <option value="limited">Time-limited</option><option value="indefinite">Until I revoke access</option>
        </select></label>
        {duration === "limited" && <label>Number of days<input className="ds-control" name="days" type="number"
          min="1" step="1" defaultValue="30" required disabled={busy} /></label>}
        <label>Notes (optional)<textarea className="ds-control" name="notes" rows={2} disabled={busy} /></label>
        <label className="patient-consent"><input type="checkbox" name="consent" required disabled={busy} />
          <span>I consent to share this scope with the selected doctor. This replaces any active grant for that doctor.</span></label>
        <Feedback error={error} />
        <div className="ds-dialog-actions"><Button variant="outline" disabled={busy} onClick={onDismiss}>Cancel</Button>
          <Button type="submit" busy={busy}>{busy ? "Granting…" : "Confirm access"}</Button></div>
      </form> : <EmptyState icon={ShieldCheck} title="No eligible care providers">
        A confirmed or completed appointment is required to grant a doctor access.
      </EmptyState>}
    </PatientResult>
    {!eligible.size && <div className="ds-dialog-actions patient-dialog-footer"><Button variant="outline" onClick={onDismiss}>Close</Button></div>}
  </Dialog>;
}

function AuditHistory() {
  const audit = usePatientResource<{ access_logs: Audit[] }>("/patient/access-history/");
  return <PatientResult {...audit} label="Loading access history…">
    {audit.data?.access_logs.length ? <ol className="ds-card patient-panel patient-activity">{audit.data.access_logs.map(item =>
      <li key={item.id}><strong>{item.action}</strong><span>{item.actor_name}{item.actor_role ? ` · ${item.actor_role.toLowerCase().replaceAll("_", " ")}` : ""}</span>
        <time>{displayDate(item.timestamp.replace(" ", "T") + "Z", true)}</time></li>)}</ol>
      : <div className="ds-card patient-panel"><EmptyState icon={History} title="No access activity yet">
        Mediqo will list recorded Health Vault activity here.
      </EmptyState></div>}
  </PatientResult>;
}

export default function AccessControl() {
  const location = useLocation();
  const view = new URL(location, window.location.origin).searchParams.get("view");
  const path = workspacePath("PATIENT", "access-control");
  const [grantForm, setGrantForm] = useState(false);
  const [revision, setRevision] = useState(0);
  const [message, setMessage] = useState("");

  function complete(text: string) {
    setMessage(text);
    setGrantForm(false);
    setRevision(value => value + 1);
    if (view === "history") navigate(path);
  }

  return <div className="patient-stack">
    <PatientHeader title="Access Control" description="Choose which doctors can open your Health Vault and what they can see." actions={
      <Button onClick={() => setGrantForm(true)}><ShieldPlus size={19} aria-hidden />Grant access</Button>
    } />
    <nav className="patient-filter-tabs" aria-label="Access Control views">
      <PatientLink section="access-control" current={view !== "history"} className={view === "history" ? "ds-button ghost" : "ds-button secondary"}>Permissions</PatientLink>
      <PatientLink section="access-control" query="?view=history" current={view === "history"} className={view === "history" ? "ds-button secondary" : "ds-button ghost"}>Access history</PatientLink>
    </nav>
    <Feedback message={message} />
    {view === "history" ? <AuditHistory /> : <Permissions key={revision} onComplete={complete} />}
    {grantForm && <GrantDialog onDismiss={() => setGrantForm(false)} onComplete={complete} />}
  </div>;
}

function Permissions({ onComplete }: { onComplete: (message: string) => void }) {
  const query = usePatientResource<{ doctor_access_grants: Grant[] }>("/patient/doctor-access/");
  const [target, setTarget] = useState<Grant>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [now, setNow] = useState(Date.now);
  const actionSignal = useActionSignal();
  const grants = query.data?.doctor_access_grants;
  const active = grants?.filter(grant => permissionIsActive(grant, now)) ?? [];
  const inactive = grants?.filter(grant => !permissionIsActive(grant, now)) ?? [];

  useEffect(() => {
    const expires = grants?.flatMap(grant => grant.expires_at && permissionIsActive(grant, now) ? [Date.parse(grant.expires_at)] : []) ?? [];
    if (!expires.length) return;
    const next = Math.min(...expires);
    const update = () => setNow(Date.now());
    const timer = window.setTimeout(update, Math.max(0, Math.min(next - Date.now(), 2_147_483_647)));
    window.addEventListener("focus", update);
    return () => { window.clearTimeout(timer); window.removeEventListener("focus", update); };
  }, [grants, now]);

  async function revoke() {
    const signal = actionSignal();
    if (!signal || busy || !target) return;
    setBusy(true); setError("");
    try {
      await patientRequest(`/patient/doctor-access/${target.id}/`, { method: "DELETE", signal });
      if (!signal.aborted) onComplete(`Health Vault access revoked for ${target.doctor_name}.`);
    } catch (failure) {
      if (!signal.aborted) setError(failure instanceof Error ? failure.message : "Could not revoke access.");
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  return <PatientResult {...query} label="Loading doctor permissions…">
    <section className="patient-stack"><h2>Active permissions</h2>
      {active.length ? active.map(grant => <article className="ds-card patient-panel patient-permission" key={grant.id}>
        <div className="patient-title"><span className="patient-icon"><ShieldCheck size={21} aria-hidden /></span><div>
          <h3>{grant.doctor_name}</h3><p>{[grant.doctor_specialization, grant.organization_name].filter(Boolean).join(" · ") || "Organization unavailable"}</p>
        </div></div>
        <dl className="patient-facts">
          <div><dt>Scope</dt><dd>{scopes[grant.scope]?.[0] ?? grant.scope}</dd></div>
          <div><dt>Granted</dt><dd>{displayDate(grant.granted_at)}</dd></div>
          <div><dt>Expires</dt><dd>{grant.expires_at ? displayDate(grant.expires_at, true) : "Until revoked"}</dd></div>
        </dl>
        <p className="patient-muted">{scopes[grant.scope]?.[1]}</p>
        <div><Button variant="destructive" onClick={() => { setError(""); setTarget(grant); }}>Revoke access</Button></div>
      </article>) : <div className="ds-card patient-panel"><EmptyState icon={ShieldCheck} title="No active permissions">
        You can grant access to a doctor from an eligible appointment.
      </EmptyState></div>}
    </section>
    {inactive.length > 0 && <section className="ds-card patient-panel patient-stack"><h2>Past permissions</h2>
      {inactive.map(grant => <div className="patient-setting" key={grant.id}>
        <div><strong>{grant.doctor_name}</strong><p>{[grant.organization_name, scopes[grant.scope]?.[0], displayDate(grant.granted_at)].filter(Boolean).join(" · ")}</p></div>
        <StatusBadge value={grant.status === "ACTIVE" ? "EXPIRED" : grant.status} />
      </div>)}
    </section>}
    {target && <Dialog title="Revoke Health Vault access?" busy={busy} onDismiss={() => setTarget(undefined)}>
      <div className="patient-stack"><p>{target.doctor_name} will lose access on subsequent requests. Previously downloaded files remain with the recipient.</p>
        <Feedback error={error} /><div className="ds-dialog-actions">
        <Button autoFocus variant="outline" disabled={busy} onClick={() => setTarget(undefined)}>Keep access</Button>
        <Button variant="destructive" busy={busy} onClick={() => void revoke()}>{busy ? "Revoking…" : "Confirm revocation"}</Button>
        </div></div>
    </Dialog>}
  </PatientResult>;
}
