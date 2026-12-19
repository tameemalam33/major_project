import { useState, type FormEvent } from "react";
import { MessagesSquare } from "lucide-react";
import { Button } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { displayDate } from "../patient/patientData";
import { ClinicalEmpty, ClinicalResult, Feedback, Panel, useClinicalAction } from "./ClinicalUI";
import { encounterApi, type ClinicalMessage, type EncounterScope, type NurseChoice } from "./encounterData";

type Thread = { messages: ClinicalMessage[]; unread_count: number; has_more: boolean };

export default function ClinicalMessages({ nurses, ...scope }: EncounterScope & { nurses?: NurseChoice[] }) {
  const [recipient, setRecipient] = useState<number>();
  const nurseId = nurses?.some(nurse => nurse.id === recipient) ? recipient : undefined;
  return <Panel title="Care team messages" icon={MessagesSquare}>
    {nurses && <label>Conversation<select className="ds-control" value={nurseId ?? ""}
      onChange={event => setRecipient(Number(event.target.value) || undefined)}>
      <option value="">All encounter messages</option>
      {nurses.map(nurse => <option key={nurse.id} value={nurse.id}>{nurse.name}</option>)}
    </select></label>}
    <MessageThread key={nurseId ?? "all"} {...scope} nurseId={nurseId} canSend={!nurses || nurseId !== undefined} />
  </Panel>;
}

function MessageThread({ appointmentId, organizationId, nurseId, canSend }: EncounterScope & {
  nurseId?: number; canSend: boolean;
}) {
  const [body, setBody] = useState("");
  const [older, setOlder] = useState<Thread>();
  const [feedback, setFeedback] = useState("");
  const action = useClinicalAction();
  const params: Record<string, number> = nurseId ? { nurse_id: nurseId } : {};
  const path = encounterApi(appointmentId, "messages", organizationId, params);
  const resource = useProtectedResource<Thread>(path);
  const messages = [...(older?.messages ?? []), ...(resource.data?.messages ?? [])];
  const first = messages[0]?.id;
  const latest = resource.data?.messages.at(-1)?.id;

  function refresh() {
    setOlder(undefined);
    resource.reload();
  }

  function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!body.trim()) return;
    setFeedback("");
    void action.run(signal => protectedRequest<{ message: ClinicalMessage }>(path, {
      signal, method: "POST", body: JSON.stringify({ body: body.trim(), ...params }),
    }), result => {
      if (!result.message?.id) { action.setError("The message could not be verified. Refresh the conversation."); return; }
      setBody("");
      setFeedback("Message sent.");
      refresh();
    });
  }

  function markRead() {
    if (!latest) return;
    void action.run(signal => protectedRequest(encounterApi(appointmentId, "messages/read", organizationId), {
      signal, method: "POST", body: JSON.stringify({ through_id: latest, ...params }),
    }), () => {
      setFeedback("Messages marked as read.");
      resource.reload();
      setOlder(undefined);
    });
  }

  function loadEarlier() {
    if (!first) return;
    void action.run(signal => protectedRequest<Thread>(
      encounterApi(appointmentId, "messages", organizationId, { ...params, before_id: first }), { signal },
    ), result => setOlder(previous => ({ ...result, messages: [...result.messages, ...(previous?.messages ?? [])] })));
  }

  return <div className="clinical-stack clinical-form">
    <Feedback error={action.error} message={feedback} />
    <ClinicalResult {...resource} label="Loading care team messages…">
      <div className="clinical-actions">
        <Button variant="outline" disabled={action.busy} onClick={refresh}>Refresh messages</Button>
        {!!resource.data?.unread_count && <Button variant="outline" disabled={action.busy || !latest}
          onClick={markRead}>Mark as read ({resource.data.unread_count} unread)</Button>}
        {(older?.has_more ?? resource.data?.has_more) && <Button variant="ghost" disabled={action.busy}
          onClick={loadEarlier}>Load earlier messages</Button>}
      </div>
      {messages.length ? <ul className="clinical-list clinical-history">{messages.map(message => <li key={message.id}>
        <div className="clinical-titlebar">
          <strong>{message.sender_name}</strong>
          <span>{message.incoming ? (message.read_at ? "" : "Unread") : (message.read_at ? "Read" : "Sent")}</span>
        </div>
        <p>{displayDate(message.created_at, true)}</p>
        <p className="clinical-observations">{message.body}</p>
      </li>)}</ul> : <ClinicalEmpty title="No messages in this conversation" />}
    </ClinicalResult>
    {canSend ? <form className="clinical-stack" onSubmit={send}>
      <label>Message<textarea className="ds-control" required rows={3} maxLength={4000}
        value={body} onChange={event => setBody(event.target.value)} disabled={action.busy} /></label>
      <div><Button type="submit" busy={action.busy} disabled={!body.trim()}>Send message</Button></div>
    </form> : <p>Select an assigned nurse to send a message.</p>}
  </div>;
}
