import { useState, type ReactNode } from "react";
import { ArrowRight, Building2, CalendarDays, FileText, MapPin, Stethoscope, UserRound } from "lucide-react";
import { locationLabel, safeImageUrl, type Doctor, type Hospital, type Story } from "./data";
import { PublicLink } from "./PublicLayout";

export function PublicImage({ url, fallback, className }: { url?: string; fallback: ReactNode; className: string }) {
  const source = safeImageUrl(url);
  const [failed, setFailed] = useState<string>();
  return <div className={className} aria-hidden="true">
    {source && source !== failed
      ? <img src={source} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer"
          onError={() => setFailed(source)} />
      : fallback}
  </div>;
}

type DoctorDisplay = Omit<Doctor, "organizations"> & { organizations?: Doctor["organizations"] };

export function DoctorCard({ doctor, book, base = "" }: { doctor: DoctorDisplay; book: (id: number) => void; base?: string }) {
  const places = [...new Set(doctor.organizations?.map(org => org.city).filter(Boolean) ?? [])];
  return <article className="public-card ds-card doctor-card">
    <div className="public-card-identity">
      <PublicImage className="provider-avatar" url={doctor.profile_picture_url} fallback={<UserRound size={26} />} />
      <div><p className="public-card-category">{doctor.specialization}</p><h3>{doctor.name}</h3></div>
    </div>
    {doctor.qualification && <p>{doctor.qualification}</p>}
    <div className="public-card-facts">
      <span><Stethoscope size={16} aria-hidden="true" />{doctor.experience_years} {doctor.experience_years === 1 ? "year" : "years"} of experience</span>
      {!!places.length && <span><MapPin size={16} aria-hidden="true" />{places.join(", ")}</span>}
    </div>
    {!!doctor.organizations?.length && <p className="public-card-facilities">{doctor.organizations.map(org => org.name).join(" · ")}</p>}
    <div className="public-card-actions">
      <PublicLink href={base + "/doctors/" + doctor.id} className="ds-button outline" aria-label={"View profile for " + doctor.name}>View profile</PublicLink>
      <button className="ds-button secondary" type="button" aria-label={"Book appointment with " + doctor.name}
        onClick={() => book(doctor.id)}>Book appointment <ArrowRight size={15} aria-hidden="true" /></button>
    </div>
  </article>;
}

export function HospitalCard({ hospital, base = "" }: { hospital: Hospital; base?: string }) {
  const place = locationLabel(hospital.city, hospital.state);
  return <article className="public-card ds-card">
    <div className="public-card-identity"><span className="public-icon"><Building2 size={24} aria-hidden="true" /></span>
      <div><p className="public-card-category">{hospital.type === "CLINIC" ? "Clinic" : "Hospital"}</p><h3>{hospital.name}</h3></div>
    </div>
    {place && <p className="public-card-facts"><span><MapPin size={16} aria-hidden="true" />{place}</span></p>}
    {!!hospital.departments.length && <div className="public-tags">{hospital.departments.slice(0, 3).map(dept => <span key={dept}>{dept}</span>)}</div>}
    <div className="public-card-actions">
      <PublicLink href={base + "/hospitals/" + hospital.id} className="ds-button outline"
        aria-label={"View hospital profile for " + hospital.name}>View hospital <ArrowRight size={15} aria-hidden="true" /></PublicLink>
    </div>
  </article>;
}

export function PublicationDate({ value }: { value: string | null }) {
  if (!value || !Number.isFinite(Date.parse(value))) return null;
  return <span className="story-date"><CalendarDays size={15} aria-hidden="true" />
    <time dateTime={value}>{new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: "Asia/Kolkata" }).format(new Date(value))}</time>
  </span>;
}

export function StoryCard({ story }: { story: Story }) {
  return <article className="public-card ds-card story-card">
    <PublicImage className="story-image" url={story.cover_image_url} fallback={<FileText size={35} />} />
    <div className="story-card-content">
      <p className="public-card-category">{story.organization_name}</p>
      <h3><PublicLink href={"/stories/" + story.id}>{story.title}</PublicLink></h3>
      <p className="story-preview">{story.description}</p>
      <PublicationDate value={story.published_at} />
      <PublicLink href={"/stories/" + story.id} className="public-text-link" aria-label={"Read " + story.title}>
        Read story <ArrowRight size={16} aria-hidden="true" />
      </PublicLink>
    </div>
  </article>;
}
