import { useState } from "react";
import {
  Activity, ArrowUpRight, CloudUpload, Download, FileImage, FileText, FolderLock,
  LayoutGrid, List, Search, ShieldCheck, Trash2,
} from "lucide-react";
import { navigate, useLocation } from "../../app/navigation";
import { workspacePath } from "../../app/routes";
import { Button, Dialog } from "../../components/ui";
import { apiFetch } from "../../lib/api";
import { requireAccessToken, sessionSnapshot } from "../../lib/session";
import { downloadVaultDocument } from "../../lib/vaultDownload";
import { categories, deletionMessage, displayDate } from "./patientData";
import { type PatientIcon, EmptyState, Feedback, PatientHeader, PatientLink, PatientResult } from "./PatientUI";
import { responseError, useActionSignal, usePatientResource } from "./patientRequest";
import VaultUpload from "./VaultUpload";

type VaultDocument = {
  id: number; title: string; category: string; category_display: string; description: string;
  document_date: string; file_name: string; file_type: string; formatted_file_size: string;
  created_at: string; doctor_name?: string; organization_name?: string;
};
type TimelineItem = { id: string; type: string; date: string; title: string; provider: string; summary: string };
const vaultPath = workspacePath("PATIENT", "vault");

function VaultTimeline() {
  const timeline = usePatientResource<{ timeline: TimelineItem[] }>("/patient/health-timeline/");
  return <PatientResult {...timeline} label="Loading your health timeline…">
    {timeline.data?.timeline.length ? <ol className="ds-card patient-panel patient-activity">
      {timeline.data.timeline.map(entry => <li key={entry.id}><strong>{entry.title}</strong>
        <time dateTime={entry.date}>{displayDate(entry.date)}{entry.provider && ` · ${entry.provider}`}</time>
        {entry.summary && <p>{entry.summary}</p>}
      </li>)}</ol> : <div className="ds-card patient-panel"><EmptyState icon={Activity} title="Nothing on your timeline yet">
      Your uploaded files and care history will appear here.
    </EmptyState></div>}
  </PatientResult>;
}

function DocumentDetails({ id, onDismiss, onDownload, onRemove }: {
  id: string; onDismiss: () => void; onDownload: (document: VaultDocument) => Promise<void>;
  onRemove: (document: VaultDocument) => void;
}) {
  const details = usePatientResource<VaultDocument>(`/patient/documents/${id}/`);
  const doc = details.data;
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState("");
  async function download(document: VaultDocument) {
    setDownloading(true); setError("");
    try { await onDownload(document); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Could not download the document."); }
    finally { setDownloading(false); }
  }
  return <Dialog title="Document details" onDismiss={onDismiss}>
    <PatientResult {...details} label="Loading document details…">
      {doc && <div className="patient-stack">
        <div><h3>{doc.title}</h3>{doc.description && <p>{doc.description}</p>}</div>
        <dl className="patient-facts">{[
          ["Category", doc.category_display], ["Document date", displayDate(doc.document_date)],
          ["File name", doc.file_name], ["Size", doc.formatted_file_size], ["Uploaded", displayDate(doc.created_at, true)],
          ["Doctor", doc.doctor_name], ["Organization", doc.organization_name],
        ].filter(([, value]) => Boolean(value)).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
        <Feedback error={error} />
        <div className="patient-actions"><Button busy={downloading} onClick={() => void download(doc)}><Download size={17} aria-hidden />Download</Button>
          <Button variant="destructive" onClick={() => onRemove(doc)}><Trash2 size={17} aria-hidden />Delete document</Button></div>
      </div>}
    </PatientResult>
    <div className="ds-dialog-actions patient-dialog-footer"><Button variant="outline" onClick={onDismiss}>Close</Button></div>
  </Dialog>;
}

export default function HealthVault() {
  const location = useLocation();
  const params = new URL(location, window.location.origin).searchParams;
  const timeline = params.get("view") === "timeline";
  const fromLink = params.get("document");
  const [documentId, setDocumentId] = useState<string>();
  function closeDetail() {
    setDocumentId(undefined);
    if (fromLink) navigate(vaultPath, true);
  }

  return <div className="patient-stack">
    <PatientHeader title="Health Vault" description="Keep your reports, scans, and medical documents together in private storage." actions={
      <PatientLink section="access-control" className="ds-button outline"><ShieldCheck size={18} aria-hidden />Manage access</PatientLink>
    } />
    <nav className="patient-filter-tabs" aria-label="Health Vault views">
      <PatientLink section="vault" current={!timeline} className={timeline ? "ds-button ghost" : "ds-button secondary"}>Documents</PatientLink>
      <PatientLink section="vault" query="?view=timeline" current={timeline} className={timeline ? "ds-button secondary" : "ds-button ghost"}>Health timeline</PatientLink>
    </nav>
    {timeline ? <VaultTimeline /> : <Documents selected={documentId ?? fromLink ?? undefined}
      onSelect={setDocumentId} onDismiss={closeDetail} />}
  </div>;
}

function Documents({ selected, onSelect, onDismiss }: {
  selected?: string; onSelect: (id: string) => void; onDismiss: () => void;
}) {
  const query = usePatientResource<{ documents: VaultDocument[] }>("/patient/documents/");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [sort, setSort] = useState("newest");
  const [view, setView] = useState<"grid" | "list">("grid");
  const [upload, setUpload] = useState<{ file?: File }>();
  const [deleteTarget, setDeleteTarget] = useState<{ id: number; title: string }>();
  const [pending, setPending] = useState<Record<number, { id: number; title: string }>>({});
  const [deleted, setDeleted] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [deleteError, setDeleteError] = useState("");
  const actionSignal = useActionSignal();

  async function download(doc: VaultDocument) {
    const token = await requireAccessToken();
    await downloadVaultDocument(`/patient/documents/${doc.id}/download/`, token, actionSignal());
  }

  async function remove() {
    const signal = actionSignal();
    if (!signal || busy || !deleteTarget) return;
    const token = sessionSnapshot();
    setBusy(true); setDeleteError(""); setMessage("");
    try {
      const response = await apiFetch(`/patient/documents/${deleteTarget.id}/`, { method: "DELETE", signal });
      const body = await response.json().catch(() => null);
      if (signal.aborted || token !== sessionSnapshot()) return;
      if (!response.ok) throw new Error(responseError(body, "Deletion could not be confirmed."));
      const status = deletionMessage(response.status, body?.deletion_status);
      setPending(previous => {
        const next = { ...previous };
        if (response.status === 202) next[deleteTarget.id] = deleteTarget;
        else delete next[deleteTarget.id];
        return next;
      });
      setDeleted(previous => new Set(previous).add(deleteTarget.id));
      setMessage(status);
      setDeleteTarget(undefined);
      onDismiss();
    } catch (failure) {
      if (!signal.aborted) setDeleteError((failure instanceof Error ? failure.message : "Deletion could not be confirmed.")
        + " Retry to reconcile this request or reload the document list.");
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  const all = (query.data?.documents ?? []).filter(doc => !deleted.has(doc.id));
  const term = search.trim().toLocaleLowerCase();
  const filtered = all.filter(doc => (!category || doc.category === category) &&
    [doc.title, doc.file_name, doc.description].some(value => value?.toLocaleLowerCase().includes(term)));
  filtered.sort((a, b) => sort === "name" ? a.title.localeCompare(b.title)
    : sort === "document" ? b.document_date.localeCompare(a.document_date)
    : b.created_at.localeCompare(a.created_at));
  const imageFile = (doc: VaultDocument) => doc.file_type.startsWith("image/");

  return <>
    <div className="ds-card patient-vault-banner"
      onDragOver={event => event.preventDefault()}
      onDrop={event => {
        event.preventDefault();
        const files = event.dataTransfer.files;
        setError(files.length !== 1 ? "Drop one document at a time." : "");
        if (files.length === 1) setUpload({ file: files[0] });
      }}>
      <span className="patient-icon"><FolderLock size={25} aria-hidden /></span>
      <div><h2>{query.data ? `${all.length} ${all.length === 1 ? "document" : "documents"}` : "Your documents"}</h2>
        <p>Drop a file here or browse to upload. PDF, JPEG or PNG up to 10 MiB.</p></div>
      <Button onClick={() => { setError(""); setUpload({}); }}><CloudUpload size={19} aria-hidden />Upload document</Button>
    </div>
    <Feedback message={message} error={error} />
    {Object.values(pending).map(doc => <div className="ds-card patient-pending" key={doc.id}>
      <div><strong>{doc.title}</strong><p>Archived. Physical removal is pending.</p></div>
      <Button variant="outline" onClick={() => { setDeleteError(""); setDeleteTarget(doc); }}>Check removal</Button>
    </div>)}
    <div className="ds-card patient-filters">
      <label>Search documents<span className="patient-search"><Search size={17} aria-hidden />
        <input type="search" className="ds-control" placeholder="Title or filename" value={search} onChange={event => setSearch(event.target.value)} />
      </span></label>
      <label>Category<select className="ds-control" value={category} onChange={event => setCategory(event.target.value)}>
        <option value="">All categories</option>
        {Object.entries(categories).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <label>Sort by<select className="ds-control" value={sort} onChange={event => setSort(event.target.value)}>
        <option value="newest">Newest upload</option><option value="document">Document date</option><option value="name">Name</option>
      </select></label>
      <div className="patient-view-buttons" role="group" aria-label="Document layout">
        <Button icon variant={view === "grid" ? "secondary" : "outline"} aria-label="Grid view" aria-pressed={view === "grid"} onClick={() => setView("grid")}><LayoutGrid size={19} aria-hidden /></Button>
        <Button icon variant={view === "list" ? "secondary" : "outline"} aria-label="List view" aria-pressed={view === "list"} onClick={() => setView("list")}><List size={20} aria-hidden /></Button>
      </div>
    </div>

    <PatientResult {...query} label="Loading your documents…">
      {(term || category) && <p className="patient-muted" role="status">{filtered.length} matching {filtered.length === 1 ? "document" : "documents"}</p>}
      {filtered.length ? <ul className={`patient-documents patient-documents-${view}`}>{filtered.map(doc => {
        const Icon: PatientIcon = imageFile(doc) ? FileImage : FileText;
        const type = imageFile(doc) ? (doc.file_type === "image/png" ? "PNG" : "JPEG") : (doc.file_type === "application/pdf" ? "PDF" : "File");
        return <li className="ds-card patient-document" key={doc.id}>
          <div className="patient-file-illustration"><Icon size={32} aria-hidden /><span>{type}</span></div>
          <div className="patient-document-info"><span className="patient-badge">{doc.category_display}</span>
            <h3>{doc.title}</h3><p>{displayDate(doc.document_date)} · {doc.formatted_file_size}</p></div>
          <Button variant="outline" onClick={() => onSelect(String(doc.id))} aria-label={`View details for ${doc.title}`}>
            View details<ArrowUpRight size={16} aria-hidden /></Button>
        </li>;
      })}</ul> : <div className="ds-card patient-panel"><EmptyState icon={FolderLock}
        title={term || category ? "No documents match these filters" : "Your Vault is ready for your first file"}
        actions={term || category ? <Button variant="outline" onClick={() => { setSearch(""); setCategory(""); }}>Clear filters</Button> : undefined}>
        {term || category ? "Try a different search or category." : "Upload a report, scan, or other medical document to get started."}
      </EmptyState></div>}
    </PatientResult>

    {upload && <VaultUpload initialFile={upload.file} onDismiss={refresh => {
      setUpload(undefined);
      if (refresh) query.reload();
    }} onComplete={() => {
      setUpload(undefined); setMessage("Document uploaded to your Health Vault."); query.reload();
    }} />}
    {selected && /^[1-9]\d*$/.test(selected) && !deleteTarget &&
      <DocumentDetails key={selected} id={selected} onDismiss={onDismiss} onDownload={download}
        onRemove={doc => { setDeleteError(""); setDeleteTarget(doc); }} />}
    {deleteTarget && <Dialog title={pending[deleteTarget.id] ? "Check physical removal" : "Delete document?"}
      busy={busy} onDismiss={() => setDeleteTarget(undefined)}>
      <div className="patient-stack">
        {pending[deleteTarget.id] ? <p>{deleteTarget.title} is archived. You can ask Mediqo to confirm physical removal.</p>
          : <p><strong>{deleteTarget.title}</strong> will be archived and become inaccessible. Mediqo will then remove the stored file.</p>}
        <Feedback error={deleteError} />
        <div className="ds-dialog-actions">
          <Button autoFocus variant="outline" disabled={busy} onClick={() => setDeleteTarget(undefined)}>Go back</Button>
          <Button variant="destructive" busy={busy} onClick={() => void remove()}>
            {busy ? "Request in progress…" : pending[deleteTarget.id] ? "Check removal" : "Delete document"}
          </Button>
        </div>
      </div>
    </Dialog>}
  </>;
}
