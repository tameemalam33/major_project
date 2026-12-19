import { useEffect } from "react";
import { ArrowRight, Building2, Camera, FileText, MapPin, UserRound } from "lucide-react";
import { Button } from "../../components/ui";
import { directoryHref, locationLabel, safeImageUrl, type DirectoryKind, type Doctor, type HospitalProfile, type Story } from "./data";
import { DoctorCard, PublicationDate, PublicImage, StoryCard } from "./PublicCards";
import { PublicLink, PublicLoading, PublicStatus } from "./PublicLayout";
import { usePublicResource } from "./usePublicResource";

const directoryTitles = { doctors: "Doctors", hospitals: "Hospitals", stories: "Healthcare stories" };
const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });

function DoctorProfile({ doctor, book, base }: { doctor: Doctor; book: (doctor: Doctor) => void; base: string }) {
  const fee = doctor.consultation_fee.trim() && Number(doctor.consultation_fee);
  return <>
    <div className="profile-heading">
      <PublicImage className="provider-avatar" url={doctor.profile_picture_url} fallback={<UserRound size={38} />} />
      <div><p className="public-card-category">{doctor.specialization}</p><h1>{doctor.name}</h1>
        {doctor.qualification && <p>{doctor.qualification}</p>}
        <div className="public-card-facts">
          <span>{doctor.experience_years} {doctor.experience_years === 1 ? "year" : "years"} of experience</span>
          {typeof fee === "number" && Number.isFinite(fee) && <span>Consultation fee {currency.format(fee)}</span>}
        </div>
        {doctor.organizations.length > 0 && <Button onClick={() => book(doctor)}>Book appointment <ArrowRight size={17} aria-hidden="true" /></Button>}
      </div>
    </div>
    <div className="profile-sections">
      {doctor.bio && <section className="ds-card profile-panel"><h2>About</h2><p>{doctor.bio}</p></section>}
      <section className="ds-card profile-panel"><h2>Hospitals and clinics</h2>
        {doctor.organizations.length ? <div className="profile-affiliations">{doctor.organizations.map(org =>
          <PublicLink href={base + "/hospitals/" + org.id} key={org.id}><strong>{org.name}</strong>
            <span>{locationLabel(org.city, org.state)}</span></PublicLink>)}</div>
          : <p>No approved affiliations are currently listed.</p>}
      </section>
    </div>
  </>;
}

function visibleHours(value: unknown) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return [];
  return Object.entries(value).flatMap(([day, hours]) => {
    if (typeof hours === "string" && hours.trim()) return [[day, hours]];
    if (hours && typeof hours === "object" && "open" in hours && "close" in hours
        && typeof hours.open === "string" && typeof hours.close === "string") {
      return [[day, hours.open + "–" + hours.close]];
    }
    return [];
  });
}

function HospitalDetails({ hospital, book, base }: { hospital: HospitalProfile; book: (id: number) => void; base: string }) {
  const place = locationLabel(hospital.city, hospital.state);
  const address = [hospital.address_line, place, hospital.postal_code].filter(Boolean).join(", ");
  const facilities = Array.isArray(hospital.facilities_and_services)
    ? hospital.facilities_and_services.filter((item): item is string => typeof item === "string" && !!item.trim()) : [];
  const hours = visibleHours(hospital.operating_hours);
  return <>
    {safeImageUrl(hospital.cover_image_url) && <PublicImage className="profile-cover" url={hospital.cover_image_url} fallback={<Camera size={30} />} />}
    <div className="profile-heading">
      <PublicImage className="profile-logo" url={hospital.logo_url} fallback={<Building2 size={38} />} />
      <div><p className="public-card-category">{hospital.organization_type === "CLINIC" ? "Clinic" : "Hospital"}{hospital.verification_status === "APPROVED" ? " · Approved organization" : ""}</p>
        <h1>{hospital.name}</h1>{address && <p className="public-card-facts"><span><MapPin size={17} aria-hidden="true" />{address}</span></p>}
      </div>
    </div>
    <div className="profile-sections">
      {(hospital.description || hospital.email || hospital.phone_number) && <section className="ds-card profile-panel"><h2>About this facility</h2>
        {hospital.description && <p>{hospital.description}</p>}
        {hospital.email && <p>{hospital.email}</p>}{hospital.phone_number && <p>{hospital.phone_number}</p>}
      </section>}
      {!!hospital.departments.length && <section className="ds-card profile-panel"><h2>Departments</h2>
        <ul>{hospital.departments.map(dept => <li key={dept.id}><strong>{dept.name}</strong>{dept.description && <p>{dept.description}</p>}</li>)}</ul>
      </section>}
      {(facilities.length > 0 || hours.length > 0) && <section className="ds-card profile-panel">
        {facilities.length > 0 && <><h2>Facilities and services</h2><div className="public-tags">{facilities.map((facility, index) => <span key={index}>{facility}</span>)}</div></>}
        {hours.length > 0 && <><h2>Operating hours</h2><dl>{hours.map(([day, interval]) => <div key={day}><dt>{day}</dt><dd>{interval}</dd></div>)}</dl></>}
      </section>}
      <section><div className="public-section-heading"><h2>Doctors at {hospital.name}</h2>
        {!!hospital.doctors.length && <PublicLink className="public-text-link" href={directoryHref("doctors", { organization: String(hospital.id) }, base)}>
          View affiliated doctors <ArrowRight size={17} aria-hidden="true" />
        </PublicLink>}</div>
        {hospital.doctors.length > 0 ? <div className="public-grid">{hospital.doctors.map(doctor => <DoctorCard key={doctor.id} doctor={doctor} book={book} base={base} />)}</div>
          : <PublicStatus title="No doctors are listed for this facility" message="The directory will show doctors as eligible profiles become available." />}
      </section>
      {hospital.active_stories.length > 0 && <section><div className="public-section-heading"><h2>Published stories</h2></div>
        <div className="public-grid">{hospital.active_stories.map(story => <StoryCard key={story.id} story={story} />)}</div>
      </section>}
    </div>
  </>;
}

function StoryDetails({ story }: { story: Story }) {
  return <article className="profile-article"><p className="public-card-category">{story.organization_name}</p><h1>{story.title}</h1>
    <p className="public-card-facts">{story.organization_city && <span>{story.organization_city}</span>}<PublicationDate value={story.published_at} /></p>
    {safeImageUrl(story.cover_image_url) && <PublicImage className="story-image" url={story.cover_image_url} fallback={<FileText size={36} />} />}
    <p>{story.description}</p>
  </article>;
}

export default function PublicProfile({ kind, id, onBookDoctor, workspace = false }: {
  kind: DirectoryKind;
  id: number;
  onBookDoctor: (doctor: Doctor | number) => void;
  workspace?: boolean;
}) {
  const base = workspace ? "/workspace/patient" : "";
  const query = usePublicResource<Doctor | HospitalProfile | Story>(kind + "/" + id + "/");
  const data = query.data;
  const title = data && ("title" in data ? data.title : data.name);
  useEffect(() => {
    if (title) document.title = title + " · Mediqo";
  }, [title]);

  return <div className="public-container public-profile">
    <nav className="public-breadcrumb" aria-label="Breadcrumb"><PublicLink href={workspace ? base + "/overview" : "/"}>{workspace ? "Overview" : "Home"}</PublicLink><span aria-hidden="true">/</span>
      <PublicLink href={base + "/" + kind}>{directoryTitles[kind]}</PublicLink>
      {title && <><span aria-hidden="true">/</span><span aria-current="page">{title}</span></>}
    </nav>
    {query.loading ? <PublicLoading label="Loading profile…" />
      : query.error ? <PublicStatus title={query.missing ? "Page unavailable" : "Could not load this page"}
        message={query.error} retry={query.missing ? undefined : query.retry} />
      : kind === "doctors" ? <DoctorProfile doctor={data as Doctor} book={onBookDoctor} base={base} />
      : kind === "hospitals" ? <HospitalDetails hospital={data as HospitalProfile} book={onBookDoctor} base={base} />
      : <StoryDetails story={data as Story} />}
  </div>;
}
