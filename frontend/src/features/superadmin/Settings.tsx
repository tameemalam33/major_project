import { useState } from "react";
import { LockKeyhole, Moon, UserRound } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { useClinicalAction } from "../clinical/ClinicalUI";
import { FactGrid, Header, Panel, Toast } from "./AdminUI";
import type { SuperAdminProps } from "./SuperAdminDashboard";

export default function Settings({ name, email, theme, onToggleTheme, onLogout }: SuperAdminProps) {
  const [confirmLogout, setConfirmLogout] = useState(false);
  const [message, setMessage] = useState("");
  const action = useClinicalAction();

  function requestReset() {
    setMessage("");
    void action.run(async signal => {
      const { resetPassword } = await import("../../lib/auth");
      signal.throwIfAborted();
      return resetPassword(email);
    }, () => setMessage("Password reset email requested."));
  }

  return <div className="sa-stack">
    <Header title="Settings">Manage your Mediqo administrator account and workspace appearance.</Header>
    <div className="sa-panels">
      <Panel title="Account" icon={UserRound}>
        <FactGrid values={[["Name", name], ["Email", email], ["Role", "Super Admin"]]} />
      </Panel>
      <Panel title="Appearance" icon={Moon}>
        <div className="sa-account-row"><p>{theme === "dark" ? "Dark theme" : "Light theme"}</p>
          <Button variant="outline" onClick={onToggleTheme}>{theme === "dark" ? "Use light theme" : "Use dark theme"}</Button></div>
      </Panel>
      <Panel title="Account security" icon={LockKeyhole}>
        <div className="sa-account-row"><p>Reset your account password by email.</p><Button variant="outline" busy={action.busy} onClick={requestReset}>Send reset email</Button></div>
        <div className="sa-account-row"><p>End your Mediqo session.</p><Button variant="destructive" onClick={() => setConfirmLogout(true)}>Log out</Button></div>
        {action.error && <p className="sa-error" role="alert">{action.error}</p>}
      </Panel>
    </div>
    {confirmLogout && <Dialog title="Log out of Mediqo?" onDismiss={() => setConfirmLogout(false)}><div className="ds-dialog-actions">
      <Button variant="outline" onClick={() => setConfirmLogout(false)} autoFocus>Stay signed in</Button>
      <Button variant="destructive" onClick={onLogout}>Log out</Button>
    </div></Dialog>}
    <Toast message={message} onDismiss={() => setMessage("")} />
  </div>;
}
