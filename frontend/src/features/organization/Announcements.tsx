import { useState, type FormEvent } from "react";
import { Newspaper } from "lucide-react";
import type { OrganizationSummary } from "../../app/useAccount";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { Badge, ClinicalEmpty, ClinicalHeader, ClinicalResult, FactGrid, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { displayDate } from "../patient/patientData";

type Announcement = {
  id: number; title: string; body: string; target_role: string; department_id: number | null;
  publish_at: string; expires_at: string | null; read_at: string | null; status: string;
};

function localDateTime(value?: string | null) {
  if (!value) return "";
  const date = new Date(value);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 16);
}

export default function Announcements({ organization, manage = false }: { organization: OrganizationSummary; manage?: boolean }) {
  const path = `/organization/${organization.id}/announcements/`;
  const query = useProtectedResource<{ announcements: Announcement[] }>(path);
  const [editor, setEditor] = useState<Announcement | "new">();
  const [archive, setArchive] = useState<Announcement>();
  const [message, setMessage] = useState("");
  const action = useClinicalAction();

  function done(text: string) {
    setEditor(undefined);
    setArchive(undefined);
    setMessage(text);
    query.reload();
  }

  return <div className="clinical-stack">
    <ClinicalHeader title="Announcements" description={organization.name}
      actions={manage && <Button onClick={() => setEditor("new")}>New announcement</Button>} />
    <Feedback error={!archive ? action.error : undefined} message={message} />
    <Panel title={manage ? "Organization announcements" : "Staff announcements"} icon={Newspaper}>
      <ClinicalResult {...query} label="Loading announcements…">
        {query.data?.announcements.length ? <ul className="clinical-list clinical-history">
          {query.data.announcements.map(row => <li key={row.id}>
            <div className="clinical-titlebar"><h3>{row.title}</h3><Badge status={manage ? row.status : row.read_at ? "Read" : "Unread"} /></div>
            <p className="clinical-observations">{row.body}</p>
            <FactGrid values={[
              ["Published", displayDate(row.publish_at, true)], ["Expires", row.expires_at && displayDate(row.expires_at, true)],
              ["Audience", manage ? row.target_role || "All staff roles" : undefined],
            ]} />
            <div className="clinical-actions">
              {manage && row.status !== "ARCHIVED" && <>
                <Button variant="outline" onClick={() => setEditor(row)}>Edit</Button>
                <Button variant="ghost" onClick={() => { action.setError(""); setArchive(row); }}>Archive</Button>
              </>}
              {!manage && !row.read_at && <Button variant="outline" disabled={action.busy} onClick={() => void action.run(
                signal => protectedRequest(path + row.id + "/read/", { method: "PATCH", signal }), () => done("Announcement marked read."),
              )}>Mark as read</Button>}
            </div>
          </li>)}
        </ul> : <ClinicalEmpty title="No announcements to display" />}
      </ClinicalResult>
    </Panel>
    {editor && <AnnouncementEditor path={path} organizationId={organization.id} initial={editor === "new" ? undefined : editor}
      onClose={() => setEditor(undefined)} onSaved={() => done("Announcement saved.")} />}
    {archive && <Dialog title="Archive announcement?" busy={action.busy} onDismiss={() => setArchive(undefined)}>
      <p>{archive.title}</p><Feedback error={action.error} />
      <div className="ds-dialog-actions"><Button variant="outline" disabled={action.busy} onClick={() => setArchive(undefined)}>Cancel</Button>
        <Button variant="destructive" busy={action.busy} onClick={() => void action.run(
          signal => protectedRequest(path + archive.id + "/", { signal, method: "DELETE" }), () => done("Announcement archived."),
        )}>Archive announcement</Button></div>
    </Dialog>}
  </div>;
}

function AnnouncementEditor({ path, organizationId, initial, onClose, onSaved }: {
  path: string; organizationId: number; initial?: Announcement; onClose: () => void; onSaved: () => void;
}) {
  const departments = useProtectedResource<{ departments: { id: number; name: string; is_active: boolean }[] }>(
    `/organization/${organizationId}/departments/`,
  );
  const action = useClinicalAction();
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const date = (key: string) => form.get(key) ? new Date(String(form.get(key))).toISOString() : undefined;
    const fields = {
      title: form.get("title"), body: form.get("body"), target_role: form.get("role"),
      department_id: Number(form.get("department")) || null,
      publish_at: date("publish"), expires_at: date("expires") ?? null,
    };
    void action.run(signal => protectedRequest<{ announcement: Announcement }>(initial ? path + initial.id + "/" : path, {
      method: initial ? "PATCH" : "POST", signal, body: JSON.stringify(fields),
    }), result => { if (result.announcement?.id) onSaved(); else action.setError("The announcement could not be confirmed."); });
  }

  return <Dialog title={initial ? "Edit announcement" : "New announcement"} busy={action.busy} onDismiss={onClose}>
    <form className="ds-dialog-form" onSubmit={submit}>
      <fieldset className="clinical-stack clinical-field-grid" disabled={action.busy}>
        <label className="clinical-wide">Title<input className="ds-control" name="title" defaultValue={initial?.title} maxLength={150} required /></label>
        <label className="clinical-wide">Announcement<textarea className="ds-control" name="body" defaultValue={initial?.body} maxLength={5000} rows={4} required /></label>
        <label>Staff role<select className="ds-control" name="role" defaultValue={initial?.target_role ?? ""}>
          <option value="">All staff roles</option><option value="DOCTOR">Doctors</option><option value="NURSE">Nurses</option>
          <option value="RECEPTIONIST">Receptionists</option><option value="ORGANIZATION_ADMIN">Administrators</option>
        </select></label>
        <label>Department<select className="ds-control" name="department" defaultValue={initial?.department_id ?? ""}
          disabled={departments.loading || !!departments.error}>
          <option value="">All departments</option>
          {departments.data?.departments.filter(row => row.is_active || row.id === initial?.department_id)
            .map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
        </select></label>
        <label>Publish time ({zone})<input className="ds-control" type="datetime-local" name="publish" defaultValue={localDateTime(initial?.publish_at)} /></label>
        <label>Expiry time ({zone})<input className="ds-control" type="datetime-local" name="expires" defaultValue={localDateTime(initial?.expires_at)} /></label>
      </fieldset>
      <Feedback error={action.error || departments.error} />
      <div className="ds-dialog-actions"><Button variant="outline" onClick={onClose} disabled={action.busy}>Cancel</Button>
        <Button type="submit" busy={action.busy} disabled={departments.loading || !!departments.error}>Save announcement</Button></div>
    </form>
  </Dialog>;
}
