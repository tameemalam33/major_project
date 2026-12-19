import { useState } from "react";
import { Building2, LockKeyhole, Moon, UserRound } from "lucide-react";
import { workspacePath } from "../../app/routes";
import { Button } from "../../components/ui";
import { ClinicalEmpty, ClinicalHeader, ClinicalLink, FactGrid, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { AdminStatus, ConfirmAction, OrganizationToast } from "./OrganizationUI";
import type { OrganizationWorkspaceProps } from "./organizationData";

export default function OrganizationSettings(props: OrganizationWorkspaceProps) {
  const { organization, organizations, name, email, theme, onToggleTheme, onLogout } = props;
  const [confirm, setConfirm] = useState(false);
  const [message, setMessage] = useState("");
  const action = useClinicalAction();

  function sendReset() {
    setMessage("");
    void action.run(async signal => {
      const { resetPassword } = await import("../../lib/auth");
      signal.throwIfAborted();
      return resetPassword(email);
    }, () => setMessage("Password reset email requested."));
  }

  return <>
    <ClinicalHeader title="Settings" description="Manage organization access, workspace appearance and your account." />
    <div className="organization-overview-grid">
      <div className="clinical-stack">
        <Panel title="Organizations" icon={Building2}>
          {organizations.length ? <ul className="clinical-list clinical-history">{organizations.map(item => <li key={item.id} className="clinical-row">
            <div><strong>{item.name}</strong><p>{[item.city, item.state].filter(Boolean).join(", ")}</p><AdminStatus status={item.verification_status} /></div>
            {item.id === organization?.id ? <span className="clinical-muted">Selected</span>
              : <ClinicalLink href={workspacePath("ORGANIZATION_ADMIN", "settings", item.id)} secondary>Switch to {item.name}</ClinicalLink>}
          </li>)}</ul> : <ClinicalEmpty title="No active organization administrator memberships" />}
          {organization?.verification_status === "APPROVED" && <div className="organization-panel-actions">
            <ClinicalLink href={workspacePath("ORGANIZATION_ADMIN", "profile", organization.id)} secondary>Edit hospital profile</ClinicalLink>
          </div>}
        </Panel>
        <Panel title="Appearance" icon={Moon}><div className="clinical-row">
          <p>{theme === "dark" ? "Dark mode" : "Light mode"}</p>
          <Button variant="outline" onClick={onToggleTheme}>Switch theme</Button>
        </div></Panel>
      </div>
      <div className="clinical-stack">
        <Panel title="Your account" icon={UserRound}><FactGrid values={[["Name", name], ["Email", email], ["Role", "Organization admin"]]} /></Panel>
        <Panel title="Account security" icon={LockKeyhole}>
          <div className="clinical-row"><p>Send a password reset link to your account email.</p>
            <Button variant="outline" busy={action.busy} onClick={sendReset}>Send reset email</Button></div>
          <Feedback error={action.error} />
          <div className="clinical-row"><p>End your Mediqo session.</p><Button variant="destructive" onClick={() => setConfirm(true)}>Log out</Button></div>
        </Panel>
      </div>
    </div>
    {confirm && <ConfirmAction title="Log out of Mediqo?" label="Log out" destructive busy={false} error=""
      onCancel={() => setConfirm(false)} onConfirm={() => { setConfirm(false); onLogout(); }}>Sign in again to manage your organizations.</ConfirmAction>}
    <OrganizationToast message={message} onDismiss={() => setMessage("")} />
  </>;
}
