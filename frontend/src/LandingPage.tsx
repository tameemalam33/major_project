import type { FormEvent } from "react";
import {
  Activity, ArrowRight, ArrowUpRight, Building2, CalendarDays, ClipboardList, FileHeart,
  FileText, HeartPulse, House, MapPin, Search, ShieldCheck, Stethoscope, UserRound,
} from "lucide-react";
import { navigate } from "./app/navigation";
import { workspacePath, type Role } from "./app/routes";
import { Button } from "./components/ui";
import { directoryHref, type Doctor, type Hospital, type Results, type Story } from "./features/public/data";
import { DoctorCard, HospitalCard, StoryCard } from "./features/public/PublicCards";
import { PublicLink, PublicLoading, PublicStatus } from "./features/public/PublicLayout";
import { usePublicResource } from "./features/public/usePublicResource";
import portraitSmall from "./assets/public-hero-640.webp";
import portraitLarge from "./assets/public-hero-1120.webp";

export type { Doctor } from "./features/public/data";

const vaultCategories = ["X-rays", "ECG reports", "Laboratory reports", "MRI and CT", "Ultrasound", "Prescriptions", "Medical bills", "Other documents"];
const capabilities = [
  { icon: CalendarDays, title: "Hospital appointments", text: "Choose a doctor and facility, then request an available appointment slot." },
  { icon: FileText, title: "Digital prescriptions", text: "Find prescriptions issued to you during eligible appointments in your patient portal." },
  { icon: Activity, title: "Connected clinical care", text: "See available consultation records and vitals linked to your care." },
  { icon: Building2, title: "Organization management", text: "Approved organizations can manage their teams, appointment schedules, and healthcare stories." },
];
const homeCareSteps = ["Request care", "Organization reviews the request", "Eligible clinician is assigned", "Confirm the visit and charges", "Receive care at home"];
const patientSteps = [
  { icon: Search, title: "Find care", text: "Explore doctors and approved hospitals." },
  { icon: UserRound, title: "Sign in", text: "Create a patient account or sign in." },
  { icon: CalendarDays, title: "Book an appointment", text: "Choose a facility and request a slot." },
  { icon: Stethoscope, title: "Meet your care team", text: "Attend your confirmed appointment." },
  { icon: FileHeart, title: "Manage your records", text: "See available records and organize your documents." },
];
const frequentlyAsked = [
  ["How do I find a doctor?", "Search by name or specialty and narrow the directory by city. Doctor profiles show their approved hospital or clinic affiliations."],
  ["When is my appointment confirmed?", "A booking creates an appointment request. Check your patient portal for the doctor's decision and your current appointment status."],
  ["Who can see my Health Vault documents?", "Documents stay private. You can grant an eligible doctor specific access and revoke future access from your patient portal."],
  ["How can my organization join Mediqo?", "Submit the hospital or clinic application for review. Approval is required before an organization can operate on the platform."],
  ["Can I request Home Care today?", "Home Care is upcoming. The planned service will be coordinated by participating organizations and is not an emergency response service."],
];

export default function LandingPage({ role, onBookDoctor }: { role?: Role; onBookDoctor: (id: number) => void }) {
  const doctors = usePublicResource<Results<Doctor>>("doctors/");
  const hospitals = usePublicResource<Results<Hospital>>("hospitals/");
  const stories = usePublicResource<Results<Story>>("stories/");
  const providers = doctors.data?.results ?? [];
  const specialties = Array.from(new Set(providers.map(doctor => doctor.specialization.trim()).filter(Boolean))).sort().slice(0, 8);
  const cities = Array.from(new Set(providers.flatMap(doctor => doctor.organizations.map(org => org.city)).filter(Boolean))).sort();
  const vault = role === "PATIENT" ? workspacePath("PATIENT", "vault") : role ? "#health-vault" : workspacePath("PATIENT", "vault");

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    navigate(directoryHref("doctors", { search: String(fields.get("search") ?? ""), city: String(fields.get("city") ?? "") }));
  }

  return <>
    <section className="public-hero">
      <div className="public-container public-hero-layout">
        <div className="public-hero-content">
          <h1>Better healthcare<br className="public-hero-break" /> <span>starts here.</span></h1>
          <p>Find a doctor, explore hospitals, and keep your health documents in one private place.</p>
          <div className="public-hero-actions">
            <PublicLink href="/doctors" className="ds-button primary">Find a doctor <ArrowRight size={19} aria-hidden="true" /></PublicLink>
            <PublicLink href="/hospitals" className="ds-button outline">Explore hospitals</PublicLink>
          </div>
          <form className="public-hero-search" onSubmit={search} role="search" aria-label="Search for a doctor">
            <label><Search size={19} aria-hidden="true" /><span>Doctor or specialty<input name="search" type="search" placeholder="Name or specialty" /></span></label>
            <label><MapPin size={19} aria-hidden="true" /><span>City<input name="city" list="hero-cities" placeholder="Enter a city" /></span></label>
            <datalist id="hero-cities">{cities.map(city => <option value={city} key={city} />)}</datalist>
            <Button type="submit">Search</Button>
          </form>
        </div>
        <figure className="public-hero-media">
          <img src={portraitLarge} srcSet={portraitSmall + " 640w, " + portraitLarge + " 1120w"}
            sizes="(min-width: 78rem) 560px, (min-width: 61rem) 46vw, (min-width: 40rem) 90vw, 94vw"
            width={1120} height={875} fetchPriority="high" decoding="async"
            alt="Illustration of a clinician listening to a patient in a consultation room" />
          <figcaption>Illustrative scene</figcaption>
        </figure>
      </div>
    </section>
    <div className="public-proof"><div className="public-container">
      <span><Stethoscope aria-hidden="true" /> Verified doctor profiles</span>
      <span><Building2 aria-hidden="true" /> Approved hospitals and clinics</span>
      <span><ShieldCheck aria-hidden="true" /> Patient-controlled document access</span>
    </div></div>

    <section className="public-section public-container" aria-labelledby="specialty-heading">
      <div className="public-section-heading">
        <div><h2 id="specialty-heading">Find care by specialty</h2><p>Explore specialties represented in the Mediqo directory.</p></div>
        <PublicLink href="/doctors" className="public-text-link">Browse all doctors <ArrowRight size={17} aria-hidden="true" /></PublicLink>
      </div>
      {doctors.loading ? <PublicLoading label="Loading specialties…" />
        : doctors.error ? <PublicStatus title="Specialties are unavailable" message={doctors.error} retry={doctors.retry} />
        : specialties.length ? <div className="public-specialties">{specialties.map((specialty, index) => {
          const Icon = [HeartPulse, Stethoscope, Activity, FileHeart][index % 4];
          return <PublicLink key={specialty} className="ds-card specialty-card" href={directoryHref("doctors", { specialization: specialty })}>
            <span className="public-icon"><Icon size={22} aria-hidden="true" /></span>
            <strong>{specialty}</strong><ArrowUpRight size={17} aria-hidden="true" />
          </PublicLink>;
        })}</div> : <PublicStatus title="No specialties listed yet" message="Check the directory again when new doctor profiles are available." />}
    </section>

    <div className="public-band">
      <section className="public-section public-container" aria-labelledby="doctors-heading">
        <div className="public-section-heading">
          <div><h2 id="doctors-heading">Meet doctors on Mediqo</h2><p>Review professional profiles, specialties, and hospital affiliations.</p></div>
          <PublicLink href="/doctors" className="public-text-link">View doctor directory <ArrowRight size={17} aria-hidden="true" /></PublicLink>
        </div>
        {doctors.loading ? <PublicLoading label="Loading doctors…" />
          : doctors.error ? <PublicStatus title="Doctor profiles are unavailable" message={doctors.error} retry={doctors.retry} />
          : providers.length ? <div className="public-grid">{providers.slice(0, 3).map(doctor => <DoctorCard key={doctor.id} doctor={doctor} book={onBookDoctor} />)}</div>
          : <PublicStatus title="No doctors are listed yet" message="Profiles will appear as eligible doctors join the directory." />}
      </section>
      <section className="public-section public-container band-follow" aria-labelledby="hospitals-heading">
        <div className="public-section-heading">
          <div><h2 id="hospitals-heading">Explore hospitals and clinics</h2><p>Find approved facilities and see which doctors practice there.</p></div>
          <PublicLink href="/hospitals" className="public-text-link">View hospital directory <ArrowRight size={17} aria-hidden="true" /></PublicLink>
        </div>
        {hospitals.loading ? <PublicLoading label="Loading hospitals…" />
          : hospitals.error ? <PublicStatus title="Hospitals are unavailable" message={hospitals.error} retry={hospitals.retry} />
          : hospitals.data?.results.length ? <div className="public-grid">{hospitals.data.results.slice(0, 3).map(hospital => <HospitalCard key={hospital.id} hospital={hospital} />)}</div>
          : <PublicStatus title="No hospitals are listed yet" message="Approved organizations will appear here once they are available." />}
      </section>
    </div>

    <section className="public-section public-container" id="health-vault" aria-labelledby="ecosystem-heading">
      <div className="public-section-heading">
        <div><h2 id="ecosystem-heading">Manage your care in one place</h2><p>From your first appointment to the records you keep afterward.</p></div>
      </div>
      <div className="public-bento">
        <article className="vault-feature">
          <span className="public-icon"><ShieldCheck size={25} aria-hidden="true" /></span>
          <h3>Health Vault</h3>
          <p>Keep supported medical documents in a private Vault. Choose which eligible doctors can access them and revoke future access when needed.</p>
          <div className="vault-categories">{vaultCategories.map(category => <span key={category}><FileText size={14} aria-hidden="true" />{category}</span>)}</div>
          {role !== undefined && role !== "PATIENT" ? null : (
            <PublicLink href={vault} className="ds-button primary">{role ? "Open my Health Vault" : "Sign in to Health Vault"} <ArrowRight size={16} aria-hidden="true" /></PublicLink>
          )}
        </article>
        <div className="bento-companions">{capabilities.map(({ icon: Icon, title, text }) => <article key={title} className="ds-card capability-card">
          <span className="public-icon"><Icon size={21} aria-hidden="true" /></span><h3>{title}</h3><p>{text}</p>
        </article>)}</div>
      </div>
    </section>

    <section className="public-section home-care-section" id="home-care" aria-labelledby="home-care-heading">
      <div className="public-container home-care-layout">
        <div className="home-care-intro">
          <span className="public-icon"><House size={26} aria-hidden="true" /></span>
          <p className="public-badge">Upcoming</p><h2 id="home-care-heading">Care at home, coordinated by your organization.</h2>
          <p>Participating organizations will coordinate visits from eligible doctors or nurses. Planned services include home consultations, routine monitoring, wound care, and nursing support.</p>
          <p>Home Care is not yet available and is not an emergency service.</p>
        </div>
        <ol className="home-care-steps">{homeCareSteps.map(step => <li key={step}>{step}</li>)}</ol>
      </div>
    </section>

    <section className="public-section public-container" aria-labelledby="patient-journey">
      <div className="public-section-heading"><div><h2 id="patient-journey">How Mediqo works</h2><p>What to expect from discovery to follow-up.</p></div></div>
      <ol className="patient-steps">{patientSteps.map(({ icon: Icon, title, text }) => <li key={title} className="ds-card">
        <span className="public-icon"><Icon size={22} aria-hidden="true" /></span><h3>{title}</h3><p>{text}</p>
      </li>)}</ol>
    </section>

    <section className="public-section public-band" aria-labelledby="stories-heading">
      <div className="public-container">
        <div className="public-section-heading">
          <div><h2 id="stories-heading">Healthcare stories</h2><p>Published updates from organizations on Mediqo.</p></div>
          <PublicLink href="/stories" className="public-text-link">See all stories <ArrowRight size={17} aria-hidden="true" /></PublicLink>
        </div>
        {stories.loading ? <PublicLoading label="Loading healthcare stories…" />
          : stories.error ? <PublicStatus title="Healthcare stories are unavailable" message={stories.error} retry={stories.retry} />
          : stories.data?.results.length ? <div className="public-grid">{stories.data.results.slice(0, 3).map(story => <StoryCard key={story.id} story={story} />)}</div>
          : <PublicStatus title="No stories have been published yet" message="Approved updates will appear here when organizations publish them." />}
      </div>
    </section>

    <section className="public-section public-container" id="organizations" aria-labelledby="organizations-heading">
      <div className="organization-callout"><div><span className="public-icon"><Building2 size={24} aria-hidden="true" /></span>
        <h2 id="organizations-heading">Bring your hospital or clinic to Mediqo</h2>
        <p>Apply to list your facility, coordinate your care team, and manage appointments. Applications are reviewed before organizations become active.</p></div>
        <PublicLink href="/organizations/apply" className="ds-button primary">Apply to join Mediqo <ArrowRight size={18} aria-hidden="true" /></PublicLink>
      </div>
    </section>

    <section className="public-section public-container public-faq" id="faq" aria-labelledby="faq-heading">
      <div><span className="public-icon"><ClipboardList size={23} aria-hidden="true" /></span><h2 id="faq-heading">Frequently asked questions</h2></div>
      <div>{frequentlyAsked.map(([question, answer]) => <details key={question}>
        <summary>{question}</summary><p>{answer}</p>
      </details>)}</div>
    </section>
  </>;
}
