import { useState } from "react";
import { Bell } from "lucide-react";
import { workspacePath, type Role } from "../../app/routes";
import { Button } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { displayDate } from "../patient/patientData";
import { ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, Feedback, Panel, useClinicalAction } from "./ClinicalUI";
import { clinicalHref } from "./clinicalData";

const labels: Record<string, string> = {
  APPOINTMENT_CONFIRMED: "Appointment confirmed", APPOINTMENT_CANCELLED: "Appointment cancelled",
  APPOINTMENT_RESCHEDULED: "Appointment rescheduled", QUEUE_CHANGED: "Visit status updated",
  TASK_ASSIGNED: "Care task assigned", TASK_COMPLETED: "Care task completed", PRESCRIPTION_ISSUED: "New prescription",
  FOLLOW_UP: "Follow-up recommendation", CLINICAL_MESSAGE: "New encounter message",
};
type Notice = { id: number; kind: string; subject_id: number; created_at: string; read_at: string | null };
type Inbox = { notifications: Notice[]; unread_count: number; has_more: boolean };

export default function Notifications({ role, organizationId }: { role: Role; organizationId?: number }) {
  const [unread, setUnread] = useState(false);
  const [pages, setPages] = useState<number[]>([]);
  const query = new URLSearchParams();
  if (unread) query.set("unread", "true");
  if (pages.length) query.set("before", String(pages.at(-1)));
  const resource = useProtectedResource<Inbox>("/notifications/?" + query.toString());
  const action = useClinicalAction();
  const [message, setMessage] = useState("");
  const data = resource.data;
  const notices = data?.notifications ?? [];

  function markRead(id: number, all = false) {
    setMessage("");
    void action.run(signal => protectedRequest<{ unread_count: number }>(
      all ? "/notifications/" : `/notifications/${id}/`,
      { signal, method: "PATCH", ...(all ? { body: JSON.stringify({ through_id: id }) } : {}) },
    ), () => { setMessage(all ? "Notifications marked read." : "Notification marked read."); resource.reload(); });
  }

  function destination(item: Notice) {
    if (role === "PATIENT") {
      if (item.kind === "PRESCRIPTION_ISSUED") return workspacePath(role, "prescriptions");
      if (item.kind === "FOLLOW_UP") return workspacePath(role, "follow-ups");
      return workspacePath(role, "appointments") + "?appointment=" + item.subject_id;
    }
    // Inboxes are user-scoped. The clinician selects the care organization before opening any record.
    if (role === "DOCTOR") return clinicalHref(role, "appointments", organizationId);
    if (role === "NURSE") return clinicalHref(role, "assignments", organizationId);
  }

  return <div className="clinical clinical-stack">
    <ClinicalHeader title="Notifications" description="Updates about appointments and care." />
    <Panel title="Inbox" icon={Bell}>
      <div className="clinical-actions">
        <Button variant="outline" aria-pressed={unread} onClick={() => { setUnread(!unread); setPages([]); }}>Unread only</Button>
        <Button variant="outline" busy={resource.loading} onClick={resource.reload}>Refresh inbox</Button>
        {!pages.length && data?.unread_count && notices[0] ? <Button variant="ghost" busy={action.busy}
          onClick={() => markRead(notices[0].id, true)}>Mark all listed and earlier as read</Button> : null}
      </div>
      <Feedback error={action.error} message={message} />
      <ClinicalResult {...resource} label="Loading notifications…">
        {data && <><p role="status">{data.unread_count} unread</p>
          {notices.length ? <ul className="clinical-list clinical-history">{notices.map(item => {
            const href = destination(item);
            return <li className="clinical-titlebar" key={item.id}>
              <div><strong>{labels[item.kind] ?? "Care update"}</strong>
                <p>{displayDate(item.created_at, true)} · {item.read_at ? "Read" : "Unread"}</p></div>
              <div className="clinical-actions">
                {href && <ClinicalLink href={href} secondary>Open workspace section</ClinicalLink>}
                {!item.read_at && <Button variant="ghost" disabled={action.busy} onClick={() => markRead(item.id)}>Mark read</Button>}
              </div>
            </li>;
          })}</ul> : <ClinicalEmpty title={unread ? "No unread notifications" : "No notifications yet"} />}
          <div className="clinical-actions">
            {pages.length > 0 && <Button variant="outline" onClick={() => setPages(history => history.slice(0, -1))}>Previous page</Button>}
            {data.has_more && notices.length > 0 && <Button variant="outline" onClick={() =>
              setPages(history => [...history, notices[notices.length - 1].id])}>Next page</Button>}
          </div>
        </>}
      </ClinicalResult>
    </Panel>
  </div>;
}
