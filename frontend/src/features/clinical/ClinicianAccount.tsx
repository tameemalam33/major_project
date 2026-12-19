import { useState, type FormEvent } from "react";
import { Building2, LockKeyhole, Moon, UserRound } from "lucide-react";
import { Button, Dialog } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { safeImageUrl } from "../public/data";
import { ClinicalEmpty, ClinicalHeader, ClinicalResult, FactGrid, Feedback, Panel, useClinicalAction } from "./ClinicalUI";
import type { Clinician, ClinicianWorkspaceProps } from "./clinicalData";

type Profile = {
  name?: string; full_name?: string; email: string; phone_number: string; qualification: string;
  license_number: string; experience_years: number; is_verified: boolean; specialization?: string;
  consultation_fee?: string; bio?: string; profile_picture_url?: string;
  assigned_departments?: { id: number; name: string; organization_name: string }[];
};

function ProfileForm({ role, profile, endpoint, onNameChange }: {
  role: Clinician; profile: Profile; endpoint: string; onNameChange?: (name: string) => void;
}) {
  const doctor = role === "DOCTOR";
  const action = useClinicalAction();
  const [saved, setSaved] = useState(profile);
  const [message, setMessage] = useState("");
  const [imageFailed, setImageFailed] = useState(false);
  const image = safeImageUrl(saved.profile_picture_url);
  const displayName = saved.full_name ?? saved.name ?? saved.email;

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const data = Object.fromEntries([...form].map(([key, value]) => [key, String(value).trim()]));
    setMessage("");
    if (doctor && (!data.full_name || data.full_name.split(" ")[0].length > 150 || data.full_name.split(" ").slice(1).join(" ").length > 150)) {
      action.setError("Enter a valid professional name."); return;
    }
    void action.run(signal => protectedRequest<{ profile: Partial<Profile> }>(endpoint, {
      method: "PATCH", signal, body: JSON.stringify(data),
    }), result => {
      if (!result.profile) { action.setError("The profile update could not be confirmed."); return; }
      setSaved(previous => ({ ...previous, ...result.profile }));
      if (result.profile.full_name) onNameChange?.(result.profile.full_name);
      setMessage("Profile updated.");
    });
  }

  return <Panel icon={UserRound} title={doctor ? "Professional information" : "Nursing profile"}>
    <div className="clinical-identity">
      <span className="clinical-avatar">{image && !imageFailed
        ? <img src={image} alt="" referrerPolicy="no-referrer" onError={() => setImageFailed(true)} />
        : <UserRound size={29} aria-hidden />}</span>
      <div><strong>{displayName}</strong><p>{saved.email}</p></div>
    </div>
    <FactGrid values={[
      ["License number", saved.license_number], ["Verification", saved.is_verified ? "Verified" : "Awaiting verification"],
      ["Specialization", saved.specialization], ...(doctor ? [["Qualification", saved.qualification] as [string, string]] : []),
    ]} />
    <form className="clinical-stack clinical-form" onSubmit={save}>
      <fieldset disabled={action.busy} className="clinical-field-grid">
        {doctor && <label>Professional name<input className="ds-control" name="full_name" defaultValue={displayName} autoComplete="name" required /></label>}
        {!doctor && <label>Qualification<input className="ds-control" name="qualification" defaultValue={saved.qualification} maxLength={200} /></label>}
        <label>Phone number<input className="ds-control" name="phone_number" type="tel" defaultValue={saved.phone_number ?? ""} autoComplete="tel" maxLength={20} /></label>
        <label>Experience (years)<input className="ds-control" name="experience_years" type="number" min="0" max={doctor ? 70 : undefined} step="1" defaultValue={saved.experience_years} required /></label>
        {doctor && <>
          <label>Consultation fee (₹)<input className="ds-control" name="consultation_fee" type="number" min="0" max="99999999.99" step=".01" defaultValue={saved.consultation_fee} required /></label>
          <label className="clinical-wide">Biography<textarea className="ds-control" name="bio" rows={4} defaultValue={saved.bio} /></label>
        </>}
      </fieldset>
      <Feedback error={action.error} message={message} />
      <div><Button type="submit" busy={action.busy}>Save profile</Button></div>
    </form>
  </Panel>;
}

export default function ClinicianAccount({ role, props, onNameChange }: {
  role: Clinician; props: ClinicianWorkspaceProps; onNameChange?: (name: string) => void;
}) {
  return props.section === "settings" ? <AccountSettings props={props} /> : <AccountProfile role={role} props={props} onNameChange={onNameChange} />;
}

function AccountProfile({ role, props, onNameChange }: { role: Clinician; props: ClinicianWorkspaceProps; onNameChange?: (name: string) => void }) {
  const endpoint = "/" + role.toLowerCase() + "/profile/";
  const query = useProtectedResource<Profile>(endpoint);
  return <div className="clinical-stack">
    <ClinicalHeader title={role === "DOCTOR" ? "Professional Profile" : "Profile"} description="Review your credentials and contact details." />
    <ClinicalResult {...query} label="Loading your profile…">
      {query.data && <div className="clinical-columns">
        <ProfileForm role={role} profile={query.data} endpoint={endpoint} onNameChange={onNameChange} />
        <Panel icon={Building2} title="Approved organizations">
          {props.organizations.length ? <ul className="clinical-list clinical-history">{props.organizations.map(org =>
            <li key={org.id}><strong>{org.name}</strong><p>{[org.city, org.state].filter(Boolean).join(", ")}</p>
              {!!org.departments?.length && <p>{org.departments.join(" · ")}</p>}</li>)}</ul>
            : <ClinicalEmpty title="No approved organizations" />}
        </Panel>
      </div>}
    </ClinicalResult>
  </div>;
}

function AccountSettings({ props }: { props: ClinicianWorkspaceProps }) {
  const [confirm, setConfirm] = useState(false);
  const [message, setMessage] = useState("");
  const action = useClinicalAction();
  return <div className="clinical-stack">
    <ClinicalHeader title="Settings" description="Manage your workspace appearance and account security." />
    <Panel icon={Moon} title="Appearance">
      <div className="clinical-row"><p>{props.theme === "dark" ? "Dark mode" : "Light mode"}</p>
        <Button variant="outline" onClick={props.onToggleTheme}>Switch theme</Button></div>
    </Panel>
    <Panel icon={LockKeyhole} title="Account security">
      <div className="clinical-row"><p>Send a password reset link to {props.email}.</p>
        <Button variant="outline" busy={action.busy} onClick={() => {
          setMessage("");
          void action.run(async signal => {
            const { resetPassword } = await import("../../lib/auth");
            signal.throwIfAborted();
            return resetPassword(props.email);
          }, () => setMessage("Password reset email requested."));
        }}>Send reset email</Button></div>
      <Feedback error={action.error} message={message} />
      <div className="clinical-row"><p>End your Mediqo session.</p><Button variant="destructive" onClick={() => setConfirm(true)}>Log out</Button></div>
    </Panel>
    {confirm && <Dialog title="Log out of Mediqo?" onDismiss={() => setConfirm(false)}><div className="ds-dialog-actions">
      <Button variant="outline" onClick={() => setConfirm(false)} autoFocus>Stay signed in</Button>
      <Button variant="destructive" onClick={props.onLogout}>Log out</Button>
    </div></Dialog>}
  </div>;
}
