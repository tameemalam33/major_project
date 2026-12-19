import { useState, type FormEvent } from "react";
import { Building2, ExternalLink, Globe2, MapPin } from "lucide-react";
import { Button } from "../../components/ui";
import { protectedRequest, useProtectedResource } from "../../lib/protectedResource";
import { defaultScheduleZone } from "../appointments/scheduleData";
import { ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, FactGrid, Feedback, Panel, useClinicalAction } from "../clinical/ClinicalUI";
import { safeImageUrl } from "../public/data";
import { AdminStatus, OrganizationToast } from "./OrganizationUI";
import { organizationEndpoint } from "./organizationData";

type Profile = {
  id: number; name: string; organization_type: string; registration_number: string; verification_status: string;
  description: string; logo_url: string; cover_image_url: string; email: string; phone_number: string;
  address_line: string; city: string; state: string; postal_code: string;
  latitude: string | null; longitude: string | null; facilities_and_services: unknown; operating_hours: unknown;
  scheduling_timezone?: string;
};

const fields = [
  { name: "email", label: "Public email", type: "email", maxLength: 254, required: true },
  { name: "phone_number", label: "Public phone number", type: "tel", maxLength: 20, required: true },
  { name: "address_line", label: "Street address", maxLength: 255, required: true },
  { name: "city", label: "City", maxLength: 100, required: true },
  { name: "state", label: "State", maxLength: 100, required: true },
  { name: "postal_code", label: "Postal code", maxLength: 20, required: true },
  { name: "logo_url", label: "Logo URL", type: "url", maxLength: 1000 },
  { name: "cover_image_url", label: "Cover image URL", type: "url", maxLength: 1000 },
] as const;
const lines = (value: string) => value.split("\n").map(line => line.trim()).filter(Boolean);
const facilities = (value: unknown) => Array.isArray(value)
  ? value.filter((item): item is string => typeof item === "string" && !!item.trim()) : [];

function readHours(value: unknown): [string, string][] {
  if (!value || typeof value !== "object" || Array.isArray(value)) return [];
  return Object.entries(value).flatMap(([label, hours]) => {
    if (typeof hours === "string") return [[label, hours]];
    if (hours && typeof hours === "object" && typeof hours.open === "string" && typeof hours.close === "string") {
      return [[label, hours.open + "–" + hours.close]];
    }
    return [];
  });
}

function formHours(value: string) {
  const schedule: Record<string, string> = Object.create(null);
  for (const line of lines(value)) {
    const separator = line.indexOf(":");
    const day = line.slice(0, separator).trim();
    const hours = line.slice(separator + 1).trim();
    if (separator < 1 || !day || !hours || Object.hasOwn(schedule, day)) {
      throw new Error("Enter a unique day or service label followed by its hours on each line.");
    }
    schedule[day] = hours;
  }
  return schedule;
}

function HospitalProfileForm({ profile, endpoint }: { profile: Profile; endpoint: string }) {
  const [saved, setSaved] = useState(profile);
  const [message, setMessage] = useState("");
  const action = useClinicalAction();
  const savedServices = facilities(saved.facilities_and_services).join("\n");
  const savedHours = readHours(saved.operating_hours).map(([day, hours]) => day + ": " + hours).join("\n");
  const savedTimezone = saved.scheduling_timezone ?? defaultScheduleZone;
  const publicPath = "/hospitals/" + saved.id;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setMessage("");
    action.setError("");
    const plainFields = [...fields.map(field => field.name), "description"] as const;
    const data: Record<string, unknown> = {};
    for (const key of plainFields) {
      const value = String(form.get(key) ?? "").trim();
      if (value !== (saved[key] ?? "")) data[key] = value;
    }
    for (const coordinate of ["latitude", "longitude"] as const) {
      const value = String(form.get(coordinate) ?? "").trim();
      if (value !== (saved[coordinate] ?? "")) data[coordinate] = value || null;
    }
    const nextFacilities = String(form.get("facilities_and_services") ?? "").trim();
    const nextHours = String(form.get("operating_hours") ?? "").trim();
    const nextTimezone = String(form.get("scheduling_timezone") ?? "").trim();
    if (nextTimezone !== savedTimezone) data.scheduling_timezone = nextTimezone;
    try {
      if (savedServices.trim() !== nextFacilities) data.facilities_and_services = lines(nextFacilities);
      if (savedHours.trim() !== nextHours) data.operating_hours = formHours(nextHours);
    } catch (error) {
      action.setError(error instanceof Error ? error.message : "Enter valid operating hours.");
      return;
    }
    if (Object.keys(data).length === 0) {
      setMessage("Your public profile is up to date.");
      return;
    }
    void action.run(signal => protectedRequest<Profile>(endpoint, { method: "PATCH", signal, body: JSON.stringify(data) }), result => {
      if (result.id !== saved.id) { action.setError("The profile update could not be confirmed."); return; }
      setSaved(result);
      setMessage("Public profile updated.");
    });
  }

  return <>
    <div className="organization-profile-grid">
      <Panel title="Public information" icon={Building2}>
        <FactGrid values={[["Registered name", saved.name], ["Organization type", saved.organization_type], ["Registration number", saved.registration_number],
          ["Approval status", <AdminStatus status={saved.verification_status} />]]} />
        <p>Information saved here is visible on the approved facility’s public profile.</p>
        <form className="clinical-stack clinical-form" onSubmit={submit}>
          <fieldset className="clinical-field-grid" disabled={action.busy}>
            <label className="clinical-wide">Public description
              <textarea name="description" className="ds-control" rows={5} maxLength={10000} defaultValue={saved.description} />
            </label>
            {fields.map(field => <label key={field.name}>{field.label}<input name={field.name} className="ds-control"
              type={"type" in field ? field.type : "text"} maxLength={field.maxLength} required={"required" in field} defaultValue={saved[field.name]} /></label>)}
            <p className="clinical-wide clinical-muted">Use public HTTPS image links. The logo and cover are visible to visitors.</p>
            <label>Latitude<input name="latitude" type="number" className="ds-control" min="-90" max="90" step="0.000001" defaultValue={saved.latitude ?? ""} /></label>
            <label>Longitude<input name="longitude" type="number" className="ds-control" min="-180" max="180" step="0.000001" defaultValue={saved.longitude ?? ""} /></label>
            <label className="clinical-wide">Facilities, services and specialties
              <textarea className="ds-control" name="facilities_and_services" rows={4} maxLength={6040} defaultValue={savedServices} aria-describedby="org-services-hint" />
              <small id="org-services-hint">Enter one public item per line.</small>
            </label>
            <label className="clinical-wide">Operating hours
              <textarea className="ds-control" name="operating_hours" rows={5} maxLength={2267} defaultValue={savedHours} aria-describedby="org-hours-hint" />
              <small id="org-hours-hint">Enter a day or service label and hours on each line. For example, Monday: 09:00–17:00.</small>
            </label>
            <label className="clinical-wide">Scheduling time zone
              <input className="ds-control" name="scheduling_timezone" maxLength={64} required defaultValue={savedTimezone}
                autoCapitalize="off" spellCheck={false} aria-describedby="org-timezone-hint" />
              <small id="org-timezone-hint">Use an IANA name such as Asia/Kolkata. Existing appointments keep their booked times.</small>
            </label>
          </fieldset>
          <Feedback error={action.error} />
          <div><Button type="submit" busy={action.busy}>Save and publish</Button></div>
        </form>
      </Panel>
      <ProfilePreview profile={saved} href={publicPath} />
    </div>
    <OrganizationToast message={message} onDismiss={() => setMessage("")} />
  </>;
}

function ProfilePreview({ profile, href }: { profile: Profile; href: string }) {
  const cover = safeImageUrl(profile.cover_image_url);
  const logo = safeImageUrl(profile.logo_url);
  const hours = readHours(profile.operating_hours);
  const services = facilities(profile.facilities_and_services);
  return <Panel title="Public profile preview" icon={Globe2}>
    <div className="clinical-stack organization-profile-preview">
      {cover && <img src={cover} className="organization-facility-cover" alt="" referrerPolicy="no-referrer" />}
      <header className="clinical-identity">
        <span className="clinical-avatar">{logo ? <img src={logo} alt="" referrerPolicy="no-referrer" /> : <Building2 size={24} aria-hidden />}</span>
        <div><h3>{profile.name}</h3><p>{profile.organization_type === "CLINIC" ? "Clinic" : "Hospital"}</p></div>
      </header>
      <p className="organization-location"><MapPin size={15} aria-hidden />{[profile.address_line, profile.city, profile.state, profile.postal_code].filter(Boolean).join(", ")}</p>
      {profile.description ? <p className="organization-profile-description">{profile.description}</p> : <ClinicalEmpty title="No public description added" />}
      <FactGrid values={[["Email", profile.email], ["Phone", profile.phone_number]]} />
      {services.length > 0 && <div className="organization-tags">{services.map((service, index) => <span className="clinical-badge" key={index}>{service}</span>)}</div>}
      {hours.length > 0 && <dl className="organization-hours">{hours.map(([day, time]) => <div key={day}><dt>{day}</dt><dd>{time}</dd></div>)}</dl>}
      <div><ClinicalLink href={href} secondary>View public profile <ExternalLink size={15} aria-hidden /></ClinicalLink></div>
    </div>
  </Panel>;
}

export default function HospitalProfile({ organizationId }: { organizationId: number }) {
  const endpoint = organizationEndpoint(organizationId, "profile/");
  const resource = useProtectedResource<Profile>(endpoint);
  return <>
    <ClinicalHeader title="Hospital profile" description="Manage the facility information that patients see in the public directory." />
    <ClinicalResult {...resource} label="Loading the hospital profile…">
      {resource.data && <HospitalProfileForm profile={resource.data} endpoint={endpoint} />}
    </ClinicalResult>
  </>;
}
