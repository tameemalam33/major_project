import { useState } from "react";
import { ClipboardCheck } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { ClinicalResult, Feedback, Panel, useClinicalAction } from "./ClinicalUI";
import { scopedApi } from "./clinicalData";

const labels: Record<string, string> = {
  SCHEDULED: "Scheduled", CHECKED_IN: "Checked in", WAITING: "Waiting",
  VITALS_READY: "Vitals ready", IN_CONSULTATION: "In consultation",
  COMPLETED: "Completed", CANCELLED: "Cancelled", NO_SHOW: "No-show",
};
const actions: Record<string, string> = {
  CHECK_IN: "Check in", WAITING: "Mark waiting", VITALS_READY: "Mark vitals ready",
  IN_CONSULTATION: "Start consultation", NO_SHOW: "Mark no-show",
};

export type QueueRecord = {
  appointment_id: number;
  state: string;
  version: number;
  checked_in_at: string | null;
  actions: string[];
};

export function QueueControls({ record, organizationId, onApplied, onRefresh }: {
  record: QueueRecord;
  organizationId?: number;
  onApplied: (record: QueueRecord) => void;
  onRefresh: () => void;
}) {
  const [selected, setSelected] = useState<string>();
  const action = useClinicalAction();

  function confirm() {
    if (!selected) return;
    void action.run(signal => protectedRequest<{ queue: QueueRecord }>(`/appointments/${record.appointment_id}/queue/`, {
      method: "PATCH", signal, body: JSON.stringify({
        action: selected, expected_version: record.version, ...(organizationId ? { organization_id: organizationId } : {}),
      }),
    }), result => {
      if (result.queue?.appointment_id !== record.appointment_id) {
        action.setError("This update could not be verified for your appointment.");
        return;
      }
      onApplied(result.queue);
      setSelected(undefined);
    });
  }

  function close() {
    action.setError("");
    setSelected(undefined);
  }

  return <div className="clinical-stack">
    <p role="status"><strong>{labels[record.state] ?? record.state}</strong></p>
    <div className="clinical-actions">
      {record.actions.filter(item => actions[item]).map(item =>
        <Button key={item} variant={item === "NO_SHOW" ? "destructive" : "outline"} onClick={() => setSelected(item)}>
          {actions[item]}
        </Button>)}
      <Button variant="ghost" onClick={onRefresh}>Refresh visit status</Button>
    </div>
    {selected && <Dialog title={actions[selected]} busy={action.busy} onDismiss={close}>
      <p>{selected === "NO_SHOW" ? "This closes the appointment as a no-show." : "Confirm the change to this visit."}</p>
      <Feedback error={action.error} />
      <div className="ds-dialog-actions">
        <Button variant="outline" disabled={action.busy} onClick={close}>Cancel</Button>
        {action.error && <Button variant="outline" onClick={() => { close(); onRefresh(); }}>Refresh visit status</Button>}
        <Button busy={action.busy} variant={selected === "NO_SHOW" ? "destructive" : "primary"} onClick={confirm}>Confirm</Button>
      </div>
    </Dialog>}
  </div>;
}

export default function PatientQueue({ appointmentId, organizationId }: { appointmentId: number; organizationId?: number }) {
  const path = `/appointments/${appointmentId}/queue/`;
  const resource = useProtectedResource<{ queue: QueueRecord }>(organizationId ? scopedApi(path, organizationId) : path);
  const [updated, setUpdated] = useState<QueueRecord>();
  const record = updated?.appointment_id === appointmentId ? updated : resource.data?.queue;
  return <Panel title="Visit status" icon={ClipboardCheck}>
    <ClinicalResult {...resource} label="Loading visit status…">
      {record && <QueueControls record={record} organizationId={organizationId} onApplied={setUpdated}
        onRefresh={() => { setUpdated(undefined); resource.reload(); }} />}
    </ClinicalResult>
  </Panel>;
}
