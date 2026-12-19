import { useState, type FormEvent } from "react";
import { LockKeyhole, LogOut, Moon, Sun, UserRound } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { Feedback, PatientHeader, PatientPanel, PatientResult } from "./PatientUI";
import { patientRequest, useActionSignal, usePatientResource } from "./patientRequest";

type Profile = { full_name: string; email: string; phone_number: string; date_joined: string };
type Theme = "light" | "dark";

function ProfileForm({ profile, onNameChange }: { profile: Profile; onNameChange: (name: string) => void }) {
  const [saved, setSaved] = useState(profile);
  const [name, setName] = useState(profile.full_name);
  const [phone, setPhone] = useState(profile.phone_number ?? "");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const actionSignal = useActionSignal();
  const dirty = name.trim() !== saved.full_name || phone.trim() !== (saved.phone_number ?? "");

  async function save(event: FormEvent) {
    const signal = actionSignal();
    event.preventDefault();
    if (!signal || busy || !dirty) return;
    setMessage(""); setError("");
    if (!name.trim()) { setError("Enter your full name."); return; }
    const [firstName, ...rest] = name.trim().split(" ");
    if (firstName.length > 150 || rest.join(" ").length > 150) {
      setError("First and last names must each be 150 characters or fewer."); return;
    }
    setBusy(true);
    try {
      const result = await patientRequest<{ profile: Profile }>("/patient/profile/", {
        method: "PATCH", body: JSON.stringify({ full_name: name.trim(), phone_number: phone.trim() }), signal,
      });
      setSaved(result.profile); setName(result.profile.full_name); setPhone(result.profile.phone_number ?? "");
      onNameChange(result.profile.full_name);
      setMessage("Your profile was updated.");
    } catch (failure) {
      if (!signal.aborted) setError(failure instanceof Error ? failure.message : "Could not update your profile.");
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  return <PatientPanel title="Personal and contact information" icon={UserRound}>
    <form className="patient-form patient-stack" onSubmit={save}>
      <div className="patient-form-grid">
        <label>Full name<input autoComplete="name" className="ds-control" required value={name} disabled={busy}
          onChange={event => setName(event.target.value)} /></label>
        <label>Phone number<input type="tel" autoComplete="tel" className="ds-control" maxLength={20} value={phone}
          disabled={busy} onChange={event => setPhone(event.target.value)} /></label>
        <label>Email address<input className="ds-control" type="email" readOnly value={saved.email} /></label>
      </div>
      <Feedback message={message} error={error} />
      <div className="patient-actions"><Button type="submit" busy={busy} disabled={!dirty}>{busy ? "Saving…" : "Save changes"}</Button></div>
    </form>
  </PatientPanel>;
}

function PatientProfile({ onNameChange }: { onNameChange: (name: string) => void }) {
  const profile = usePatientResource<Profile>("/patient/profile/");
  return <div className="patient-stack">
    <PatientHeader title="My profile" description="Update the name and phone number used by your Mediqo account." />
    <PatientResult {...profile} label="Loading your profile…">{profile.data && <ProfileForm profile={profile.data} onNameChange={onNameChange} />}</PatientResult>
  </div>;
}

function Settings({ email, theme, onToggleTheme, onLogout }: {
  email: string; theme: Theme; onToggleTheme: () => void; onLogout: () => void;
}) {
  const [confirmLogout, setConfirmLogout] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const actionSignal = useActionSignal();
  async function sendReset() {
    const signal = actionSignal();
    if (!signal || busy) return;
    setBusy(true); setMessage(""); setError("");
    try {
      const { resetPassword } = await import("../../lib/auth");
      if (signal.aborted) return;
      await resetPassword(email);
      if (!signal.aborted) setMessage("Password reset email requested. Check your inbox for the link.");
    } catch {
      if (!signal.aborted) setError("The reset email could not be requested. Please try again.");
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }
  return <div className="patient-stack">
    <PatientHeader title="Settings" description="Manage your display preferences and account security." />
    <PatientPanel title="Appearance" icon={theme === "dark" ? Moon : Sun}>
      <div className="patient-setting"><div><h3>Display theme</h3><p>{theme === "dark" ? "Dark" : "Light"} mode is on for this browser.</p></div>
        <Button variant="outline" onClick={onToggleTheme}>Use {theme === "dark" ? "light" : "dark"} theme</Button>
      </div>
    </PatientPanel>
    <PatientPanel title="Account security" icon={LockKeyhole}>
      <div className="patient-setting"><div><h3>Reset password</h3><p>Send a password reset link to {email}.</p></div>
        <Button variant="outline" busy={busy} onClick={() => void sendReset()}>{busy ? "Sending…" : "Send reset email"}</Button>
      </div>
      <Feedback message={message} error={error} />
      <div className="patient-setting"><div><h3>Log out</h3><p>End your Mediqo session.</p></div>
        <Button variant="destructive" onClick={() => setConfirmLogout(true)}><LogOut size={17} aria-hidden />Log out</Button>
      </div>
    </PatientPanel>
    {confirmLogout && <Dialog title="Log out of Mediqo?" onDismiss={() => setConfirmLogout(false)}>
      <div className="ds-dialog-actions"><Button autoFocus variant="outline" onClick={() => setConfirmLogout(false)}>Stay signed in</Button>
        <Button variant="destructive" onClick={onLogout}>Log out</Button></div>
    </Dialog>}
  </div>;
}

export default function PatientAccount({ section, onNameChange, ...settings }: {
  section: string; email: string; theme: Theme; onToggleTheme: () => void; onLogout: () => void; onNameChange: (name: string) => void;
}) {
  return section === "profile" ? <PatientProfile onNameChange={onNameChange} /> : <Settings {...settings} />;
}
