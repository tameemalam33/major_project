import { useState, type FormEvent } from "react";
import { ShieldCheck } from "lucide-react";
import { Button } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { ClinicalHeader, ClinicalResult, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { displayDate } from "./patientData";

const path = "/patient/emergency-profile/";
const lists = [["allergies", "Allergies"], ["chronic_conditions", "Chronic conditions"], ["current_medications", "Current medications"]] as const;
type Contact = { name: string; relationship: string; phone: string };
type Profile = Record<(typeof lists)[number][0], string[]> & { emergency_contacts: Contact[]; blood_group: string; instructions: string; updated_at: string | null };

export default function EmergencyProfile() {
  const query = useProtectedResource<{ profile: Profile }>(path);
  return <div className="clinical clinical-stack">
    <ClinicalHeader title="Emergency profile" description="Private information you report about yourself. It is not clinically verified." />
    <Panel title="Emergency information" icon={ShieldCheck}>
      <ClinicalResult {...query} label="Loading your emergency profile…">
        {query.data && <EmergencyForm initial={query.data.profile} />}
      </ClinicalResult>
    </Panel>
  </div>;
}

function EmergencyForm({ initial }: { initial: Profile }) {
  const [contacts, setContacts] = useState(initial.emergency_contacts);
  const [saved, setSaved] = useState(initial.updated_at);
  const [message, setMessage] = useState("");
  const action = useClinicalAction();
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = {
      emergency_contacts: contacts, blood_group: form.get("blood_group"), instructions: form.get("instructions"),
      ...Object.fromEntries(lists.map(([key]) => [key, String(form.get(key) ?? "").split("\n").map(line => line.trim()).filter(Boolean)])),
    };
    setMessage("");
    void action.run(signal => protectedRequest<{ profile: Profile }>(path, { signal, method: "PATCH", body: JSON.stringify(body) }),
      result => { setSaved(result.profile.updated_at); setContacts(result.profile.emergency_contacts); setMessage("Emergency profile saved."); });
  }

  return <form className="clinical-stack" onSubmit={submit}>
    {saved && <p>Last updated {displayDate(saved, true)}</p>}
    <label>Blood group<select className="ds-control" name="blood_group" defaultValue={initial.blood_group} disabled={action.busy}>
      {["UNKNOWN", "A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map(group =>
        <option key={group} value={group}>{group === "UNKNOWN" ? "Unknown" : group}</option>)}
    </select></label>
    <h3>Emergency contacts</h3>
    {contacts.map((contact, index) => <fieldset className="clinical-field-grid" key={index} disabled={action.busy}>
      <legend>Contact {index + 1}</legend>
      {(["name", "relationship", "phone"] as const).map(key => <label key={key}>{key === "name" ? "Name" : key === "relationship" ? "Relationship" : "Phone"}
        <input className="ds-control" required value={contact[key]} type={key === "phone" ? "tel" : "text"}
          onChange={event => setContacts(rows => rows.map((row, position) => position === index ? { ...row, [key]: event.target.value } : row))} />
      </label>)}
      <div><Button variant="ghost" onClick={() => setContacts(rows => rows.filter((_, position) => position !== index))}>Remove contact {index + 1}</Button></div>
    </fieldset>)}
    <div><Button variant="outline" disabled={action.busy || contacts.length >= 5}
      onClick={() => setContacts(rows => [...rows, { name: "", relationship: "", phone: "" }])}>Add emergency contact</Button></div>
    {lists.map(([key, label]) => <label key={key}>{label} (one per line)
      <textarea className="ds-control" name={key} defaultValue={initial[key].join("\n")} rows={3} disabled={action.busy} />
    </label>)}
    <label>Emergency instructions<textarea className="ds-control" name="instructions" defaultValue={initial.instructions} rows={4} disabled={action.busy} /></label>
    <Feedback message={message} error={action.error} />
    <div><Button type="submit" busy={action.busy}>Save emergency profile</Button></div>
  </form>;
}
