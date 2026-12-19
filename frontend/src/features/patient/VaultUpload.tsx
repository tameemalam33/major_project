import { useRef, useState, type FormEvent } from "react";
import { UploadCloud } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { API_URL } from "../../lib/api";
import { sessionSnapshot } from "../../lib/session";
import { categories, validateUpload } from "./patientData";
import { responseError, useActionSignal } from "./patientRequest";

class UploadFailure extends Error {
  readonly canStartNewAttempt: boolean;
  readonly validationFailed: boolean;

  constructor(message: string, canStartNewAttempt: boolean, validationFailed: boolean) {
    super(message);
    this.canStartNewAttempt = canStartNewAttempt;
    this.validationFailed = validationFailed;
  }
}

function sendFile(form: FormData, signal: AbortSignal, onProgress: (value: number) => void) {
  return new Promise<void>((resolve, reject) => {
    const token = sessionSnapshot();
    if (!token || signal.aborted) {
      reject(new Error("Your session has expired. Sign in again."));
      return;
    }
    const request = new XMLHttpRequest();
    const abort = () => request.abort();
    request.open("POST", API_URL + "/patient/documents/upload/");
    request.setRequestHeader("Authorization", `Bearer ${token}`);
    request.responseType = "json";
    request.timeout = 120_000;
    request.upload.onprogress = event => {
      if (event.lengthComputable) onProgress(Math.floor(100 * event.loaded / event.total));
    };
    request.onload = () => {
      if (sessionSnapshot() !== token) reject(new Error("Your session changed. Sign in again."));
      else if ((request.status === 200 || request.status === 201) && request.response?.document?.id) resolve();
      else {
        const reference = request.getResponseHeader("X-Vault-Request-ID") ?? "";
        const message = responseError(request.response, "The upload could not be confirmed.");
        reject(new UploadFailure(
          /^[0-9a-f]{32}$/.test(reference) ? `${message} Reference ${reference}.` : message,
          request.response?.upload_status === "retry_allowed",
          request.status === 400,
        ));
      }
    };
    request.onerror = () => reject(new Error("The upload connection was interrupted."));
    request.ontimeout = () => reject(new Error("The upload response timed out."));
    request.onabort = () => reject(new DOMException("Upload cancelled.", "AbortError"));
    request.onloadend = () => signal.removeEventListener("abort", abort);
    signal.addEventListener("abort", abort, { once: true });
    request.send(form);
  });
}

export default function VaultUpload({ initialFile, onDismiss, onComplete }: {
  initialFile?: File; onDismiss: (refresh: boolean) => void; onComplete: () => void;
}) {
  const [file, setFile] = useState(initialFile);
  const [error, setError] = useState(initialFile ? validateUpload(initialFile) : "");
  const [transfer, setTransfer] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [attempted, setAttempted] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const attempt = useRef<FormData>(null);
  const inFlight = useRef(false);
  const actionSignal = useActionSignal();

  function choose(selected?: File) {
    setFile(selected);
    setError(selected ? validateUpload(selected) : "");
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    const signal = actionSignal();
    event.preventDefault();
    if (!signal || inFlight.current) return;
    const validation = file ? validateUpload(file) : "Select a document to upload.";
    if (!file || validation) { setError(validation); return; }
    if (!attempt.current) {
      const fields = new FormData(event.currentTarget);
      const title = String(fields.get("title") ?? "").trim();
      fields.set("title", title || file.name);
      fields.set("file", file);
      fields.set("upload_attempt_id", crypto.randomUUID());
      if (!fields.get("document_date")) fields.delete("document_date");
      attempt.current = fields;
    }
    setError(""); setTransfer(null); setBusy(true);
    inFlight.current = true;
    setAttempted(true);
    try {
      await sendFile(attempt.current, signal, setTransfer);
      if (!signal.aborted) onComplete();
    } catch (failure) {
      if (!signal.aborted) {
        const message = failure instanceof Error ? failure.message : "The upload could not be confirmed.";
        const canStartNewAttempt = failure instanceof UploadFailure &&
          (failure.canStartNewAttempt || (!confirming && failure.validationFailed));
        if (canStartNewAttempt) attempt.current = null;
        setConfirming(!canStartNewAttempt);
        setError(canStartNewAttempt ? message : `${message} Check this upload again or close and refresh your Vault.`);
      }
    } finally {
      inFlight.current = false;
      if (!signal.aborted) setBusy(false);
    }
  }

  const fieldsDisabled = busy || confirming;
  const dismiss = () => onDismiss(attempted);
  return <Dialog title="Upload a document" onDismiss={dismiss} busy={busy}>
    <form className="ds-dialog-form" onSubmit={upload}>
      <div className="patient-dropzone" data-drag={dragOver}
        onDragOver={event => { event.preventDefault(); if (!fieldsDisabled) setDragOver(true); }}
        onDragLeave={() => setDragOver(false)}
        onDrop={event => {
          event.preventDefault(); setDragOver(false);
          if (!fieldsDisabled) {
            if (event.dataTransfer.files.length === 1) choose(event.dataTransfer.files[0]);
            else { setFile(undefined); setError("Choose one file at a time."); }
          }
        }}>
        <UploadCloud size={28} aria-hidden />
        <label>Choose a file or drop it here
          <input type="file" accept=".pdf,.jpeg,.jpg,.png,application/pdf,image/jpeg,image/png"
            disabled={fieldsDisabled} aria-describedby="vault-upload-limit" onChange={event => choose(event.target.files?.[0])} />
        </label>
        <small id="vault-upload-limit">PDF, JPEG or PNG · Maximum 10 MiB</small>
        {file && <p><strong>{file.name}</strong> · {file.size >= 1024 * 1024
          ? `${(file.size / (1024 * 1024)).toFixed(1)} MiB` : `${(file.size / 1024).toFixed(1)} KiB`}</p>}
      </div>
      <label>Document title<input className="ds-control" name="title" placeholder={file?.name ?? "Use the file name"} maxLength={255} disabled={fieldsDisabled} /></label>
      <label>Category<select className="ds-control" name="category" disabled={fieldsDisabled} defaultValue="OTHER">
        {Object.entries(categories).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <label>Document date (optional)<input className="ds-control" type="date" name="document_date" disabled={fieldsDisabled} /></label>
      <label>Description (optional)<textarea className="ds-control" name="description" rows={2} disabled={fieldsDisabled} /></label>
      {busy && <div className="patient-upload-progress">
        <label>File transfer<progress max={100} value={transfer ?? undefined} /></label>
        <p role="status">{transfer === 100 ? "File transferred. Waiting for secure processing…" : "Uploading your file…"}</p>
      </div>}
      {error && <p className="ds-dialog-error vault-upload-error" role="alert">{error}</p>}
      <div className="ds-dialog-actions">
        <Button variant="outline" disabled={busy} onClick={dismiss}>{attempted ? "Close and refresh Vault" : "Close"}</Button>
        <Button type="submit" busy={busy}>{busy ? "Uploading…" : confirming ? "Check upload again" : "Upload document"}</Button>
      </div>
    </form>
  </Dialog>;
}
