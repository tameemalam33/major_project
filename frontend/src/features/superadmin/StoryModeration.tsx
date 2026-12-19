import { useState } from "react";
import { ExternalLink } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { useProtectedResource } from "../../lib/protectedResource";
import { safeImageUrl } from "../public/data";
import { adminDate, adminPath, enumLabel, type Page } from "./adminData";
import { Badge, DecisionForm, Empty, FactGrid, Filters, focusHeading, Header, Pagination, ResourceState, Table, Toast, type Decision } from "./AdminUI";

type ModerationAction = "APPROVE" | "REJECT" | "TAKE_DOWN";
type StoryStatus = "PENDING_REVIEW" | "PUBLISHED" | "REJECTED" | "ARCHIVED";
interface StorySummary {
  id: number;
  title: string;
  organization_name: string;
  category: string;
  status: StoryStatus;
  updated_at: string;
}
interface ReviewStory extends StorySummary {
  organization_type: string;
  organization_city: string;
  author_name: string;
  description: string;
  cover_image_url: string;
  moderation_notes: string;
  patient_consent_confirmed: boolean;
  expires_at: string | null;
  published_at: string | null;
}

function StoryDetail({ id, title, onDismiss, onReview }: {
  id: number; title: string; onDismiss: () => void; onReview: (story: ReviewStory, action: ModerationAction) => void;
}) {
  const query = useProtectedResource<{ story: ReviewStory }>(`/superadmin/stories/${id}/`);
  const story = query.data?.story;
  const url = safeImageUrl(story?.cover_image_url);
  const requiresConsent = story?.category === "PATIENT_SUCCESS_STORY";
  return <Dialog title={story?.title ?? title} onDismiss={onDismiss}>
    <div className="sa-stack sa-dialog-body">
      <ResourceState {...query} label="Loading story and consent attestation…">{story && <>
        <FactGrid values={[
          ["Organization", [story.organization_name, story.organization_city].filter(Boolean).join(" · ")],
          ["Organization type", enumLabel(story.organization_type)], ["Submitted by", story.author_name], ["Category", enumLabel(story.category)],
          ["Status", <Badge value={story.status} />], ["Submitted review version", <time className="sa-version" dateTime={story.updated_at} title={story.updated_at}>{adminDate(story.updated_at)}</time>],
          ["Consent attestation", story.patient_consent_confirmed ? "Confirmed by the organization" : requiresConsent ? "Required and missing" : "Optional for this category"],
          ["Published", story.published_at ? adminDate(story.published_at) : null], ["Expires", story.expires_at ? adminDate(story.expires_at) : null],
        ]} />
        <p className="sa-story-content">{story.description}</p>
        {url && <div><a className="ds-button secondary" href={url} target="_blank" rel="noreferrer">Open cover image <ExternalLink size={16} aria-hidden /></a></div>}
        {story.moderation_notes && <div><h3>Moderation feedback</h3><p className="sa-story-content">{story.moderation_notes}</p></div>}
      </>}</ResourceState>
      <div className="ds-dialog-actions">
        <Button variant="outline" onClick={onDismiss} autoFocus>Close</Button>
        {story?.status === "PENDING_REVIEW" && <>
          <Button variant="destructive" onClick={() => onReview(story, "REJECT")}>Reject story</Button>
          <Button disabled={requiresConsent && !story.patient_consent_confirmed} onClick={() => onReview(story, "APPROVE")}>Approve story</Button>
        </>}
        {story?.status === "PUBLISHED" && <Button variant="destructive" onClick={() => onReview(story, "TAKE_DOWN")}>Take down story</Button>}
      </div>
    </div>
  </Dialog>;
}

const moderationLabels: Record<ModerationAction, string> = { APPROVE: "Approve story", REJECT: "Reject story", TAKE_DOWN: "Take down story" };

export default function StoryModeration() {
  const [filters, setFilters] = useState({ status: "PENDING_REVIEW", search: "", page: 1 });
  const [selected, setSelected] = useState<StorySummary>();
  const [decision, setDecision] = useState<Decision>();
  const [message, setMessage] = useState("");
  const query = useProtectedResource<Page & { stories: StorySummary[] }>(adminPath("stories", { ...filters, limit: 25, summary: 1 }));

  function refresh(message = "") {
    setMessage(message);
    setSelected(undefined);
    setDecision(undefined);
    query.reload();
    focusHeading();
  }

  function review(story: ReviewStory, action: ModerationAction) {
    const warning = action === "APPROVE" ? `Approve and publish “${story.title}” for public discovery?`
      : action === "REJECT" ? `Send your review feedback for “${story.title}” to its organization.`
        : `Remove “${story.title}” from public discovery and archive it.`;
    setDecision({
      label: moderationLabels[action], warning,
      endpoint: `/superadmin/stories/${story.id}/moderate/`,
      payload: { action, review_version: story.updated_at },
      destructive: action !== "APPROVE",
      reason: action !== "APPROVE" ? { field: "reason", required: action === "REJECT" } : undefined,
    });
  }

  return <div className="sa-stack">
    <Header title="Content Moderation">Review submitted healthcare stories, consent attestations and publication decisions.</Header>
    <Filters onApply={values => setFilters({ search: String(values.get("search")), status: String(values.get("status")), page: 1 })}>
      <label className="sa-field">Search stories<input className="ds-control" type="search" name="search" maxLength={200} placeholder="Story or organization name" /></label>
      <label className="sa-field">Publication status<select className="ds-control" name="status" defaultValue="PENDING_REVIEW">
        <option value="PENDING_REVIEW">Pending review</option><option value="PUBLISHED">Published</option>
        <option value="REJECTED">Rejected</option><option value="ARCHIVED">Archived</option>
      </select></label>
    </Filters>
    <ResourceState {...query} label="Loading moderation queue…">{query.data && <>
      {query.data.stories.length ? <Table label="Healthcare stories" items={query.data.stories} columns={[
        { id: "name", header: "Story", primary: true, cell: story => <>{story.title}<small>{story.organization_name}</small></> },
        { id: "category", header: "Category", cell: story => enumLabel(story.category) },
        { id: "date", header: "Updated", cell: story => adminDate(story.updated_at) },
        { id: "status", header: "Status", cell: story => <Badge value={story.status} /> },
        { id: "action", header: "Details", cell: story => <Button variant="outline" onClick={() => setSelected(story)}>Review story</Button> },
      ]} /> : <Empty title="No stories in this queue">Change the publication status or search for another story.</Empty>}
      <Pagination page={filters.page} hasNext={query.data.has_next} onPage={page => setFilters(current => ({ ...current, page }))} />
    </>}</ResourceState>
    {decision ? <DecisionForm decision={decision} onBack={() => setDecision(undefined)} onSuccess={refresh} onConflict={() => refresh()} /> : selected &&
      <StoryDetail id={selected.id} title={selected.title} onDismiss={() => setSelected(undefined)} onReview={review} />}
    <Toast message={message} onDismiss={() => setMessage("")} />
  </div>;
}
