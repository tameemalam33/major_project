import { useState, type FormEvent } from "react";
import { Pill } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { ClinicalEmpty, ClinicalHeader, ClinicalResult, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import MedicineEditor, { blankMedicine } from "../clinical/MedicineEditor";
import type { Template } from "../clinical/encounterData";

const endpoint = "/doctor/prescription-templates/";

function TemplateEditor({ template, onClose, onSaved }: {
  template?: Template; onClose: () => void; onSaved: (text: string) => void;
}) {
  const action = useClinicalAction();
  const [medicines, setMedicines] = useState(template?.medicines.length ? template.medicines : [blankMedicine]);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    void action.run(signal => protectedRequest(
      template ? endpoint + template.id + "/" : endpoint, {
        method: template ? "PATCH" : "POST", signal, body: JSON.stringify({
          name: String(fields.get("name") ?? "").trim(), medicines,
          instructions: String(fields.get("instructions") ?? "").trim(),
        }),
      }), () => onSaved("Prescription template saved."));
  }
  return <Dialog title={template ? "Edit template" : "Create prescription template"} busy={action.busy} onDismiss={onClose}>
    <form className="ds-dialog-form" onSubmit={submit}>
      <label>Template name<input className="ds-control" name="name" required maxLength={100} disabled={action.busy} defaultValue={template?.name} /></label>
      <MedicineEditor medicines={medicines} onChange={setMedicines} disabled={action.busy} />
      <label>Instructions (optional)<textarea className="ds-control" name="instructions" rows={3} maxLength={4000}
        disabled={action.busy} defaultValue={template?.instructions} /></label>
      <Feedback error={action.error} />
      <div className="ds-dialog-actions"><Button variant="outline" disabled={action.busy} onClick={onClose}>Cancel</Button>
        <Button type="submit" busy={action.busy}>Save template</Button></div>
    </form>
  </Dialog>;
}

export function TemplatePicker({ disabled, onApply }: { disabled?: boolean; onApply: (template: Template) => void }) {
  const resource = useProtectedResource<{ templates: Template[] }>(endpoint);
  const [choice, setChoice] = useState("");
  const template = resource.data?.templates.find(item => String(item.id) === choice);
  return <ClinicalResult {...resource} label="Loading prescription templates…">
    {!!resource.data?.templates.length && <div className="clinical-filter">
      <label>Personal template<select className="ds-control" value={choice} disabled={disabled} onChange={event => setChoice(event.target.value)}>
        <option value="">Choose a template</option>
        {resource.data.templates.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      <Button variant="outline" disabled={disabled || !template} onClick={() => template && onApply(template)}>Load into draft</Button>
    </div>}
  </ClinicalResult>;
}

export default function PrescriptionTemplates() {
  const query = useProtectedResource<{ templates: Template[] }>(endpoint);
  const [editor, setEditor] = useState<Template | "new">();
  const [deleting, setDeleting] = useState<Template>();
  const [message, setMessage] = useState("");
  const action = useClinicalAction();
  function saved(text: string) {
    setMessage(text);
    setEditor(undefined);
    setDeleting(undefined);
    query.reload();
  }
  return <div className="clinical-stack">
    <ClinicalHeader title="Prescription templates" description="Manage reusable medicine entries. Review each patient’s prescription before issuing it."
      actions={<Button onClick={() => setEditor("new")}>New template</Button>} />
    <Feedback message={message} />
    <Panel title="Personal templates" icon={Pill}>
      <ClinicalResult {...query} label="Loading personal templates…">
        {query.data?.templates.length ? <ul className="clinical-list clinical-history">{query.data.templates.map(item =>
          <li className="clinical-titlebar" key={item.id}>
            <div><strong>{item.name}</strong><p>{item.medicines.length} medicine entries</p></div>
            <div className="clinical-actions">
              <Button variant="outline" onClick={() => setEditor(item)}>Edit</Button>
              <Button variant="ghost" onClick={() => { action.setError(""); setDeleting(item); }}>Remove</Button>
            </div>
          </li>)}</ul> : <ClinicalEmpty title="No prescription templates" />}
      </ClinicalResult>
    </Panel>
    {editor && <TemplateEditor template={editor === "new" ? undefined : editor} onClose={() => setEditor(undefined)} onSaved={saved} />}
    {deleting && <Dialog title="Remove prescription template?" busy={action.busy} onDismiss={() => setDeleting(undefined)}>
      <p>{deleting.name}</p><Feedback error={action.error} />
      <div className="ds-dialog-actions">
        <Button variant="outline" disabled={action.busy} onClick={() => setDeleting(undefined)}>Cancel</Button>
        <Button variant="destructive" busy={action.busy} onClick={() => void action.run(signal =>
          protectedRequest(endpoint + deleting.id + "/", { method: "DELETE", signal }),
        () => saved("Prescription template removed."))}>Remove template</Button>
      </div>
    </Dialog>}
  </div>;
}
