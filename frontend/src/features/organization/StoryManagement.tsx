import { useState, type FormEvent } from "react";
import { FileText, Plus } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, FactGrid, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { labelStatus } from "../clinical/clinicalData";
import { displayDate } from "../patient/patientData";
import { safeImageUrl } from "../public/data";
import { AdminStatus, ConfirmAction, OrganizationToast } from "./OrganizationUI";
import { organizationEndpoint } from "./organizationData";

type Story = {
  id: number; title: string; description: string; category: string; cover_image_url: string;
  status: "DRAFT" | "PENDING_REVIEW" | "PUBLISHED" | "REJECTED" | "ARCHIVED";
  author_name: string; patient_consent_confirmed: boolean; published_at: string | null;
  updated_at: string; expires_at: string | null; moderation_notes: string; moderated_by: number | null;
};
type StoryAction = "submit" | "draft" | "withdraw" | "archive";
const consentCategory = "PATIENT_SUCCESS_STORY";
const categories = [
  ["HEALTH_AWARENESS", "Health awareness and education"],
  ["MEDICAL_CAMP", "Medical camp or outreach"],
  ["HOSPITAL_ANNOUNCEMENT", "Hospital announcement"],
  ["DOCTOR_INTRODUCTION", "Doctor introduction"],
  ["NEW_FACILITY", "New facility or service"],
  ["HEALTHCARE_ACHIEVEMENT", "Healthcare achievement"],
  [consentCategory, "Patient success story"],
];
const statuses = ["DRAFT", "PENDING_REVIEW", "PUBLISHED", "REJECTED", "ARCHIVED"];
const actions: Record<StoryAction, { title: string; label: string; message: string; destructive?: boolean }> = {
  submit: { title: "Submit for moderation?", label: "Submit for review", message: "Platform reviewers will review the current version before it can appear publicly." },
  draft: { title: "Return to draft?", label: "Return to draft", message: "This will remove the story from review or public visibility until an updated draft is approved." },
  withdraw: { title: "Withdraw patient consent?", label: "Withdraw consent", message: "Withdrawing consent archives the story immediately and removes it from public view.", destructive: true },
  archive: { title: "Archive story?", label: "Archive", message: "Archiving removes public visibility. Archived stories cannot be edited or resubmitted.", destructive: true },
};
const categoryName = (value: string) => categories.find(([key]) => key === value)?.[1] ?? labelStatus(value);
const canSubmit = (story: Story) => story.status === "DRAFT" || story.status === "REJECTED"
  || story.status === "PUBLISHED" && story.moderated_by == null;

function StoryEditor({ story, busy, error, onCancel, onSave }: {
  story?: Story; busy: boolean; error: string; onCancel: () => void; onSave: (fields: Record<string, unknown>) => void;
}) {
  const [category, setCategory] = useState(story?.category ?? categories[0][0]);
  const consentRequired = category === consentCategory;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    onSave({
      title: String(form.get("title")).trim(), description: String(form.get("description")).trim(),
      cover_image_url: String(form.get("cover_image_url")).trim(), category,
      ...(consentRequired ? { patient_consent_confirmed: form.get("consent") === "on" } : {}),
    });
  }

  return <Dialog title={story ? "Edit story" : "New story"} onDismiss={onCancel} busy={busy}>
    <form className="organization-dialog-form clinical-dialog-content" onSubmit={submit}>
      <p>{story && (story.status === "PUBLISHED" || story.status === "PENDING_REVIEW")
        ? "Saving changes returns this story to draft. Submit it for a new review before it can appear publicly again."
        : "Save your story as a draft before submitting it for moderation."}</p>
      <fieldset className="clinical-field-grid" disabled={busy}>
        <label className="clinical-wide">Title<input className="ds-control" name="title" maxLength={255} defaultValue={story?.title} required /></label>
        <label>Category<select className="ds-control" value={category} disabled={busy || story?.category === consentCategory}
          onChange={event => setCategory(event.target.value)}>
          {categories.map(([key, label]) => <option value={key} key={key}>{label}</option>)}
        </select></label>
        <label>Cover image URL<input className="ds-control" name="cover_image_url" type="url" maxLength={1000} defaultValue={story?.cover_image_url} /></label>
        <label className="clinical-wide">Story content<textarea name="description" rows={8} className="ds-control" defaultValue={story?.description} required /></label>
        {consentRequired && <label className="clinical-wide organization-check">
          <input type="checkbox" name="consent" required />
          <span>I have documented informed patient consent for this version and have protected personal health identifiers.</span>
        </label>}
      </fieldset>
      <Feedback error={error} />
      <div className="ds-dialog-actions"><Button variant="outline" disabled={busy} onClick={onCancel}>Cancel</Button>
        <Button type="submit" busy={busy}>{story ? "Save changes" : "Save draft"}</Button></div>
    </form>
  </Dialog>;
}

export default function StoryManagement({ organizationId }: { organizationId: number }) {
  const endpoint = organizationEndpoint(organizationId, "stories/");
  const resource = useProtectedResource<{ stories: Story[] }>(endpoint);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [editor, setEditor] = useState<Story | "new">();
  const [reading, setReading] = useState<Story>();
  const [confirming, setConfirming] = useState<{ story: Story; operation: StoryAction }>();
  const [patched, setPatched] = useState<Record<number, Story>>({});
  const [message, setMessage] = useState("");
  const action = useClinicalAction();
  const all = [
    ...Object.values(patched),
    ...(resource.data?.stories ?? []).filter(story => !patched[story.id]),
  ].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  const visible = all.filter(story => (!status || story.status === status)
    && [story.title, story.description, categoryName(story.category)].join(" ").toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));

  function refresh() { setPatched({}); resource.reload(); }

  function confirmed(story: Story, text: string) {
    setPatched(previous => ({ ...previous, [story.id]: story }));
    setEditor(undefined); setConfirming(undefined); setMessage(text);
  }

  function save(data: Record<string, unknown>) {
    setMessage("");
    const cover = data.cover_image_url;
    if (typeof cover === "string" && cover && !safeImageUrl(cover)) {
      action.setError("Use a public HTTPS image URL.");
      return;
    }
    const current = editor === "new" ? undefined : editor;
    const body = { ...data, ...(current ? { expected_version: current.updated_at } : {}) };
    void action.run(signal => protectedRequest<{ story: Story; message: string }>(current ? endpoint + current.id + "/" : endpoint, {
      method: current ? "PATCH" : "POST", signal, body: JSON.stringify(body),
    }), result => confirmed(result.story, result.message));
  }

  function perform() {
    if (!confirming) return;
    const { story, operation } = confirming;
    setMessage("");
    const path = endpoint + story.id + "/";
    if (operation === "archive") {
      const params = new URLSearchParams({ expected_version: story.updated_at });
      void action.run(signal => protectedRequest<{ message: string }>(path + "?" + params, { method: "DELETE", signal }),
        result => confirmed({ ...story, status: "ARCHIVED" }, result.message));
      return;
    }
    const fields = operation === "withdraw" ? { patient_consent_confirmed: false }
      : { status: operation === "submit" ? "PENDING_REVIEW" : "DRAFT" };
    void action.run(signal => protectedRequest<{ story: Story; message: string }>(path, {
      method: "PATCH", signal, body: JSON.stringify({ ...fields, expected_version: story.updated_at }),
    }), result => confirmed(result.story, operation === "submit" ? "Story submitted for review." : result.message));
  }

  function begin(story: Story, operation: StoryAction) {
    action.setError(""); setConfirming({ story, operation });
  }
  const config = confirming && actions[confirming.operation];

  return <>
    <ClinicalHeader title="Healthcare stories" description="Manage drafts, patient consent and platform moderation."
      actions={<div className="clinical-actions">
        <Button variant="outline" busy={resource.loading} onClick={refresh}>Refresh</Button>
        <Button onClick={() => { action.setError(""); setEditor("new"); }}><Plus size={18} aria-hidden />New story</Button>
      </div>} />
    <div className="ds-card clinical-filter">
      <label>Search stories<input className="ds-control" type="search" value={query} onChange={event => setQuery(event.target.value)} /></label>
      <label>Publication status<select className="ds-control" value={status} onChange={event => setStatus(event.target.value)}>
        <option value="">All statuses</option>{statuses.map(value => <option value={value} key={value}>{labelStatus(value)}</option>)}
      </select></label>
    </div>
    <ClinicalResult {...resource} reload={refresh} label="Loading healthcare stories…">
      <Panel title="Story library" icon={FileText}>
        {visible.length ? <ul className="clinical-list clinical-cards">{visible.map(story => {
          const archived = story.status === "ARCHIVED";
          const publiclyVisible = story.status === "PUBLISHED" && story.moderated_by != null
            && !!story.published_at && new Date(story.published_at).getTime() <= Date.now()
            && (!story.expires_at || new Date(story.expires_at).getTime() > Date.now())
            && (story.category !== consentCategory || story.patient_consent_confirmed);
          return <li className="ds-card clinical-item" key={story.id}>
            <div className="clinical-titlebar">
              <AdminStatus status={story.status === "PUBLISHED" && !publiclyVisible ? "NOT_PUBLIC" : story.status} />
              <small className="clinical-muted">{categoryName(story.category)}</small>
            </div>
            <h3>{story.title}</h3>
            <p className="organization-card-description">{story.description}</p>
            {story.status === "REJECTED" && story.moderation_notes && <p><strong>Review feedback</strong> · {story.moderation_notes}</p>}
            {story.category === consentCategory && <p>Patient consent {story.patient_consent_confirmed ? "attested" : "not active"}</p>}
            <div className="clinical-actions">
              <Button variant="ghost" onClick={() => setReading(story)}>Details</Button>
              {!archived && <Button variant="outline" onClick={() => { action.setError(""); setEditor(story); }}>Edit</Button>}
              {canSubmit(story) && <Button variant="secondary" onClick={() => begin(story, "submit")}>Submit for review</Button>}
              {(story.status === "PENDING_REVIEW" || publiclyVisible) && <Button variant="outline" onClick={() => begin(story, "draft")}>Return to draft</Button>}
              {!archived && story.category === consentCategory && story.patient_consent_confirmed
                && <Button variant="outline" onClick={() => begin(story, "withdraw")}>Withdraw consent</Button>}
              {!archived && <Button variant="destructive" onClick={() => begin(story, "archive")}>Archive</Button>}
              {publiclyVisible && <ClinicalLink href={"/stories/" + story.id} secondary>View published story</ClinicalLink>}
            </div>
          </li>;
        })}</ul> : <ClinicalEmpty title={all.length ? "No matching stories" : "No healthcare stories yet"} />}
      </Panel>
    </ClinicalResult>
    {reading && <Dialog title={reading.title} onDismiss={() => setReading(undefined)}>
      <div className="clinical-stack">
        <FactGrid values={[
          ["Category", categoryName(reading.category)], ["Author", reading.author_name], ["Status", <AdminStatus status={reading.status} />],
          ["Updated", displayDate(reading.updated_at, true)], ["Published", reading.published_at && displayDate(reading.published_at, true)],
          ["Patient consent", reading.category === consentCategory ? (reading.patient_consent_confirmed ? "Attested" : "Inactive") : undefined],
          ["Review feedback", reading.moderation_notes],
        ]} />
        <p className="organization-story-body">{reading.description}</p>
        <div className="ds-dialog-actions"><Button variant="outline" onClick={() => setReading(undefined)}>Close</Button></div>
      </div>
    </Dialog>}
    {editor && <StoryEditor story={editor === "new" ? undefined : editor} onSave={save} onCancel={() => setEditor(undefined)} busy={action.busy} error={action.error} />}
    {confirming && config && <ConfirmAction title={config.title} label={config.label} busy={action.busy} error={action.error}
      destructive={config.destructive} onCancel={() => setConfirming(undefined)} onConfirm={perform}>{config.message}</ConfirmAction>}
    <OrganizationToast message={message} onDismiss={() => setMessage("")} />
  </>;
}
