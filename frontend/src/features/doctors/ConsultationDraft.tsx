import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ClipboardPenLine } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, ProtectedRequestError, useActionSignal } from "../../lib/protectedResource";
import { displayDate } from "../patient/patientData";
import { Feedback, Panel } from "../clinical/ClinicalUI";
import { draftFields, emptyDraft, encounterApi, type ClinicalNote, type Draft, type DraftFields } from "../clinical/encounterData";

function fieldsOf(draft: DraftFields) {
  return {
    symptoms: draft.symptoms.trim(), diagnosis: draft.diagnosis.trim(),
    clinical_observations: draft.clinical_observations.trim(), treatment_plan: draft.treatment_plan.trim(),
  };
}

export default function ConsultationDraft({ appointmentId, organizationId, initial, completed, onCompleted }: {
  appointmentId: number; organizationId: number; initial: Draft | null; completed: boolean; onCompleted: (note: ClinicalNote) => void;
}) {
  const [values, setValues] = useState<DraftFields>(initial ?? emptyDraft);
  const fieldId = useId();
  const [saved, setSaved] = useState(initial);
  const [busy, setBusy] = useState<"save" | "complete" | "reload">();
  const [failure, setFailure] = useState<{ message: string; conflict: boolean }>();
  const [completionError, setCompletionError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const lock = useRef(false);
  const signalForEncounter = useActionSignal();
  const draftPath = encounterApi(appointmentId, "draft", organizationId);
  const finalized = completed || saved?.finalized === true;
  const version = saved?.version ?? 0;
  const dirty = draftFields.some(({ key }) => values[key].trim() !== (saved?.[key] ?? "").trim());

  const save = useCallback(async (fields: DraftFields) => {
    const signal = signalForEncounter();
    if (!signal || signal.aborted || lock.current) return;
    lock.current = true;
    setBusy("save");
    try {
      const result = await protectedRequest<{ draft: Draft }>(draftPath, {
        method: "PUT", signal, body: JSON.stringify({ ...fieldsOf(fields), version, organization_id: organizationId }),
      });
      signal.throwIfAborted();
      setSaved(result.draft);
    } catch (error) {
      if (!signal.aborted) setFailure({
        message: error instanceof Error ? error.message : "The draft save could not be confirmed.",
        conflict: error instanceof ProtectedRequestError && error.status === 409,
      });
    } finally {
      lock.current = false;
      if (!signal.aborted) setBusy(undefined);
    }
  }, [draftPath, organizationId, signalForEncounter, version]);

  useEffect(() => {
    if (!dirty || busy || failure || finalized) return;
    const timer = window.setTimeout(() => void save(values), 650);
    return () => window.clearTimeout(timer);
  }, [busy, dirty, failure, finalized, save, values]);

  async function reload() {
    const signal = signalForEncounter();
    if (!signal || signal.aborted || lock.current) return;
    lock.current = true;
    setBusy("reload");
    try {
      const result = await protectedRequest<{ draft: Draft | null }>(draftPath, { signal });
      signal.throwIfAborted();
      setSaved(result.draft);
      setValues(result.draft ?? emptyDraft);
      setFailure(undefined);
      setCompletionError("");
      setConfirm(false);
    } catch (error) {
      if (!signal.aborted) setFailure({
        message: error instanceof Error ? error.message : "The saved draft could not be loaded.", conflict: true,
      });
    } finally {
      lock.current = false;
      if (!signal.aborted) setBusy(undefined);
    }
  }

  async function complete() {
    const signal = signalForEncounter();
    if (!signal || signal.aborted || lock.current || dirty || !version || finalized) return;
    lock.current = true;
    setBusy("complete");
    setCompletionError("");
    try {
      const result = await protectedRequest<{ draft: Draft; note: ClinicalNote; status: string }>(
        encounterApi(appointmentId, "complete", organizationId), {
          signal, method: "POST", body: JSON.stringify({ version, organization_id: organizationId }),
        });
      if (!result.draft?.finalized || !result.note?.id || result.status !== "COMPLETED") throw new Error("Completion could not be verified. Reload the encounter.");
      signal.throwIfAborted();
      setSaved(result.draft);
      setConfirm(false);
      onCompleted(result.note);
    } catch (error) {
      if (!signal.aborted) {
        const message = error instanceof Error ? error.message : "Completion could not be confirmed.";
        if (error instanceof ProtectedRequestError && error.status === 409) setFailure({ message, conflict: true });
        else setCompletionError(message);
        setConfirm(false);
      }
    } finally {
      lock.current = false;
      if (!signal.aborted) setBusy(undefined);
    }
  }

  const ready = Boolean(saved?.symptoms?.trim() && saved?.diagnosis?.trim() && saved?.treatment_plan?.trim());
  return <Panel title="Consultation draft" icon={ClipboardPenLine}>
    {finalized ? <p role="status">{saved?.finalized ? "Consultation finalized. See the recorded note below." : "This encounter is complete."}</p> : <>
      <p role="status">{busy === "save" ? "Saving draft…" : busy === "reload" ? "Loading saved draft…" :
        failure ? "Draft changes need attention." : dirty ? "Unsaved changes" :
          saved ? `Draft saved · ${displayDate(saved.updated_at, true)}` : "Drafts are saved to this encounter as you type."}</p>
      <div className="clinical-form clinical-stack">
        {draftFields.map(({ key, label }) => <label key={key}>
          <span id={`${fieldId}-${key}`}>{label}</span>
          <textarea className="ds-control" aria-labelledby={`${fieldId}-${key}`} value={values[key]} maxLength={10000} rows={2}
            disabled={busy === "complete" || busy === "reload"} onChange={event =>
              setValues(previous => ({ ...previous, [key]: event.target.value }))} />
        </label>)}
        <Feedback error={failure?.message ?? completionError} />
        {failure?.conflict && <p>Loading the saved draft will replace the edits shown here.</p>}
        <div className="clinical-actions">
          {failure?.conflict ? <Button variant="outline" busy={busy === "reload"} onClick={() => void reload()}>Load saved draft</Button>
            : <Button variant="outline" busy={busy === "save"} disabled={!dirty || busy === "complete"} onClick={() => {
              setFailure(undefined); void save(values);
            }}>{failure ? "Retry draft save" : "Save draft now"}</Button>}
          <Button disabled={!ready || dirty || !!busy || !!failure} onClick={() => setConfirm(true)}>Complete consultation</Button>
        </div>
      </div>
    </>}
    {confirm && <Dialog title="Complete consultation?" busy={busy === "complete"} onDismiss={() => setConfirm(false)}>
      <p>This finalizes the draft as a consultation note and marks the encounter complete.</p>
      <div className="ds-dialog-actions">
        <Button variant="outline" disabled={busy === "complete"} onClick={() => setConfirm(false)}>Cancel</Button>
        <Button busy={busy === "complete"} onClick={() => void complete()}>Finalize note and complete</Button>
      </div>
    </Dialog>}
  </Panel>;
}
