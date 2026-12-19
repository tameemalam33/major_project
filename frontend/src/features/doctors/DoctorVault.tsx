import { useEffect, useRef, useState } from "react";
import { Download, LockKeyhole, ShieldCheck } from "lucide-react";
import type { OrganizationSummary } from "../../app/useAccount";
import { Button, LoadingState } from "../../components/ui";
import { protectedRequest, ProtectedRequestError } from "../../lib/protectedResource";
import { requireAccessToken } from "../../lib/session";
import { downloadVaultDocument } from "../../lib/vaultDownload";
import { displayDate } from "../patient/patientData";
import { ClinicalEmpty, FactGrid, Feedback, Panel } from "../clinical/ClinicalUI";
import { scopedApi, vaultScopeLabels } from "../clinical/clinicalData";
import type { CarePatient } from "./DoctorPeople";

type Document = {
  id: number; title: string; category_display: string; document_date: string; formatted_file_size: string;
};
type Grant = {
  patient: { id: number }; organization_id: number | null; granted_scope: string;
  permission_expires_at: string | null; documents: Document[];
};
type VaultState = { status: "checking" } | { status: "available"; grant: Grant } |
  { status: "denied" | "expired" | "error"; message: string };

const FOREGROUND_RECHECK_MS = 30_000;
const FOCUS_RECHECK_COOLDOWN_MS = 5_000;

export default function DoctorVault({ patient, organization }: { patient: CarePatient; organization: OrganizationSummary }) {
  const patientId = patient.patient_id;
  const organizationId = organization.id;
  const [state, setState] = useState<VaultState>({ status: "checking" });
  const [revision, setRevision] = useState(0);
  const [downloadError, setDownloadError] = useState("");
  const [busy, setBusy] = useState<number>();
  const transfer = useRef<AbortController>(null);

  useEffect(() => {
    let request: AbortController | undefined;
    let expiryTimer: number | undefined;
    let pollTimer: number | undefined;
    let lastCheck = 0;
    let active = true;
    const recheck = async () => {
      window.clearTimeout(expiryTimer);
      window.clearTimeout(pollTimer);
      request?.abort();
      if (document.hidden) {
        transfer.current?.abort();
        setState({ status: "checking" });
        return;
      }
      const controller = new AbortController();
      request = controller;
      lastCheck = Date.now();
      setState({ status: "checking" });
      const expire = () => {
        controller.abort();
        transfer.current?.abort();
        window.clearTimeout(pollTimer);
        setState({ status: "expired", message: "This Health Vault permission has expired." });
      };
      try {
        const grant = await protectedRequest<Grant>(scopedApi(`/doctor/patients/${patientId}/health-vault/`, organizationId, { include: "documents" }), {
          signal: controller.signal,
        });
        if (!active || controller.signal.aborted || document.hidden) return;
        if (grant.patient.id !== patientId || (grant.organization_id != null && grant.organization_id !== organizationId)
          || !Object.hasOwn(vaultScopeLabels, grant.granted_scope)) {
          transfer.current?.abort();
          setState({ status: "denied", message: "Vault access could not be verified for this care context." });
          return;
        }
        if (grant.permission_expires_at) {
          const remaining = Date.parse(grant.permission_expires_at) - Date.now();
          if (!Number.isFinite(remaining) || remaining <= 0) { expire(); return; }
          if (remaining <= 2_147_483_647) expiryTimer = window.setTimeout(expire, remaining);
        }
        setState({ status: "available", grant });
        // Poll only while protected information is visible. Focus and visibility
        // changes can recheck sooner without adding a second polling loop.
        const elapsed = Math.max(0, Date.now() - lastCheck);
        pollTimer = window.setTimeout(() => { void recheck(); }, Math.max(0, FOREGROUND_RECHECK_MS - elapsed));
      } catch (failure) {
        if (!controller.signal.aborted && active) {
          transfer.current?.abort();
          const code = failure instanceof ProtectedRequestError ? failure.status : undefined;
          const denied = code === 401 || code === 403 || code === 404;
          setState({
            status: denied ? "denied" : "error",
            message: failure instanceof Error ? failure.message : "Vault access could not be checked.",
          });
        }
      }
    };
    const visibility = () => { void recheck(); };
    const focus = () => { if (!document.hidden && Date.now() - lastCheck >= FOCUS_RECHECK_COOLDOWN_MS) void recheck(); };
    const pageHide = () => {
      request?.abort();
      transfer.current?.abort();
      window.clearTimeout(expiryTimer);
      window.clearTimeout(pollTimer);
      setState({ status: "checking" });
    };
    const pageShow = (event: PageTransitionEvent) => { if (event.persisted) void recheck(); };
    void recheck();
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("focus", focus);
    window.addEventListener("pagehide", pageHide);
    window.addEventListener("pageshow", pageShow);
    return () => {
      active = false;
      request?.abort();
      transfer.current?.abort();
      window.clearTimeout(expiryTimer);
      window.clearTimeout(pollTimer);
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("focus", focus);
      window.removeEventListener("pagehide", pageHide);
      window.removeEventListener("pageshow", pageShow);
    };
  }, [organizationId, patientId, revision]);

  async function download(documentId: number) {
    if (transfer.current || state.status !== "available") return;
    const controller = new AbortController();
    transfer.current = controller;
    setDownloadError("");
    setBusy(documentId);
    try {
      const token = await requireAccessToken();
      await downloadVaultDocument(scopedApi(`/doctor/patients/${patientId}/documents/${documentId}/download/`, organizationId), token, controller.signal);
    } catch (failure) {
      if (!controller.signal.aborted) {
        setDownloadError(failure instanceof Error ? failure.message : "Unable to download the document.");
        setState({ status: "checking" });
        setRevision(value => value + 1);
      }
    } finally {
      if (transfer.current === controller) {
        transfer.current = null;
        setBusy(undefined);
      }
    }
  }

  return <Panel title="Shared Health Vault" icon={ShieldCheck}>
    <FactGrid values={[["Patient", patient.name], ["Organization", organization.name]]} />
    {state.status === "checking" && <LoadingState label="Verifying Health Vault permission…" />}
    {(state.status === "denied" || state.status === "expired" || state.status === "error") && <div className="clinical-stack">
      <ClinicalEmpty title={state.status === "expired" ? "Permission expired" : state.status === "denied" ? "Vault access restricted" : "Vault verification unavailable"} />
      <Feedback error={state.message} />
      <div><Button variant="outline" onClick={() => setRevision(value => value + 1)}>Check access again</Button></div>
    </div>}
    {state.status === "available" && <>
      <FactGrid values={[
        ["Permission scope", vaultScopeLabels[state.grant.granted_scope]],
        ["Expires", state.grant.permission_expires_at ? displayDate(state.grant.permission_expires_at, true) : "No expiry set"],
        ["Shared categories", [...new Set(state.grant.documents.map(item => item.category_display))].join(", ")],
      ]} />
      <Feedback error={downloadError} />
      {state.grant.documents.length ? <ul className="clinical-list clinical-history">{state.grant.documents.map(item =>
        <li className="clinical-file" key={item.id}><div><strong>{item.title}</strong>
          <p>{[item.category_display, item.document_date && displayDate(item.document_date), item.formatted_file_size].filter(Boolean).join(" · ")}</p>
        </div><Button variant="outline" busy={busy === item.id} disabled={busy !== undefined && busy !== item.id}
          aria-label={`Download ${item.title}`} onClick={() => void download(item.id)}><Download size={17} aria-hidden />Download</Button></li>)}</ul>
        : <ClinicalEmpty title="No shared documents in this permission scope"><LockKeyhole size={17} aria-hidden /> Files appear here when shared by the patient.</ClinicalEmpty>}
    </>}
  </Panel>;
}
