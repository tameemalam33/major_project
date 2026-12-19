import type { FormEvent } from "react";
import { Search } from "lucide-react";
import { navigate, useLocation } from "../../app/navigation";
import { Button } from "../../components/ui";
import { directoryHref, filterDoctors, filterHospitals, type DirectoryKind, type Doctor, type Hospital, type Results, type Story } from "./data";
import { DoctorCard, HospitalCard, StoryCard } from "./PublicCards";
import { PublicLink, PublicLoading, PublicStatus } from "./PublicLayout";
import { usePublicResource } from "./usePublicResource";

const labels = {
  doctors: { title: "Find a doctor", intro: "Compare professional profiles and find a doctor at an approved hospital or clinic.", item: "doctor" },
  hospitals: { title: "Explore hospitals and clinics", intro: "Browse approved facilities, their departments, and the doctors who practice there.", item: "facility" },
  stories: { title: "Healthcare stories", intro: "Read published updates from organizations on Mediqo.", item: "story" },
};

export default function Directory({ kind, onBookDoctor, workspace = false }: {
  kind: DirectoryKind; onBookDoctor: (doctor: Doctor | number) => void; workspace?: boolean;
}) {
  const base = workspace ? "/workspace/patient" : "";
  const location = useLocation();
  const url = new URL(location, window.location.origin);
  const filters = url.searchParams;
  const query = usePublicResource<Results<Doctor | Hospital | Story>>(kind + "/", workspace);
  const { title, intro, item } = labels[kind];
  const results = query.data?.results ?? [];
  const doctors = kind === "doctors" ? results as Doctor[] : [];
  const hospitals = kind === "hospitals" ? results as Hospital[] : [];
  const cities = [...new Set(kind === "doctors"
    ? doctors.flatMap(doctor => doctor.organizations.map(org => org.city))
    : hospitals.map(hospital => hospital.city))].filter(Boolean).sort();
  const specialties = [...new Set(doctors.map(doctor => doctor.specialization).filter(Boolean))].sort();
  const storySearch = filters.get("search")?.trim().toLowerCase() ?? "";
  const found = kind === "doctors" ? filterDoctors(doctors, filters) : kind === "hospitals"
    ? filterHospitals(hospitals, filters) : (results as Story[]).filter(story =>
      [story.title, story.description, story.organization_name].join(" ").toLowerCase().includes(storySearch));
  const currentSpecialty = filters.get("specialization") ?? "";
  const association = filters.get("organization");
  const affiliatedName = doctors.flatMap(doctor => doctor.organizations).find(org => String(org.id) === association)?.name;

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = Object.fromEntries(Array.from(new FormData(event.currentTarget), ([key, value]) => [key, String(value)]));
    if (kind === "doctors" && association) fields.organization = association;
    navigate(directoryHref(kind, fields, base));
  }

  return <>
    <section className="public-intro">
      <div className="public-container">
        {!workspace && <nav className="public-breadcrumb" aria-label="Breadcrumb"><PublicLink href="/">Home</PublicLink><span aria-hidden="true">/</span><span aria-current="page">{title}</span></nav>}
        <h1>{title}</h1><p>{intro}</p>
      </div>
    </section>
    <section className="public-container public-section" aria-label={title + " results"}>
      <form className="public-filter ds-card" role="search" aria-label={"Filter " + kind} onSubmit={search} key={location}>
        <label>{kind === "doctors" ? "Doctor or specialty" : kind === "hospitals" ? "Facility name or department" : "Search stories"}
          <input className="ds-control" type="search" name="search" defaultValue={filters.get("search") ?? ""}
            placeholder={kind === "doctors" ? "Enter a name or specialty" : kind === "hospitals" ? "Enter a facility or department" : "Enter a title or keyword"} />
        </label>
        {kind !== "stories" && <label>City<input className="ds-control" name="city" list="directory-cities"
          defaultValue={filters.get("city") ?? ""} placeholder="Any city" />
          <datalist id="directory-cities">{cities.map(city => <option key={city} value={city} />)}</datalist>
        </label>}
        {kind === "doctors" && <>
          <label>Specialty<select className="ds-control" name="specialization" defaultValue={currentSpecialty}>
            <option value="">All specialties</option>
            {currentSpecialty && !specialties.includes(currentSpecialty) && <option value={currentSpecialty}>{currentSpecialty}</option>}
            {specialties.map(specialty => <option key={specialty}>{specialty}</option>)}
          </select></label>
          <label>Maximum fee (₹)<input className="ds-control" name="max_fee" min="0" step="0.01" type="number"
            defaultValue={filters.get("max_fee") ?? ""} placeholder="Any fee" /></label>
        </>}
        {kind === "hospitals" && <label>Facility type<select className="ds-control" name="type" defaultValue={filters.get("type") ?? ""}>
          <option value="">All facilities</option><option value="HOSPITAL">Hospitals</option><option value="CLINIC">Clinics</option>
        </select></label>}
        <div className="public-filter-actions"><Button type="submit"><Search size={17} aria-hidden="true" />Search</Button>
          {filters.size > 0 && <PublicLink href={base + "/" + kind} className="ds-button ghost">Clear filters</PublicLink>}
        </div>
      </form>
      {affiliatedName && <p className="public-badge">Affiliated with {affiliatedName}</p>}
      {query.loading ? <PublicLoading label={"Loading " + kind + "…"} />
        : query.error ? <PublicStatus title={"Could not load " + kind} message={query.error} retry={query.retry} />
        : <>
          <p className="public-result-count" role="status">{found.length} {found.length === 1 ? item : kind === "stories" ? "stories" : kind === "hospitals" ? "facilities" : "doctors"}</p>
          {!found.length ? <PublicStatus title={filters.size ? "No results match your filters" : "Nothing listed yet"}
            message={filters.size ? "Try a different search or clear your filters." : "Check back as new listings become available."} />
            : <div className="public-grid">
              {kind === "doctors" ? (found as Doctor[]).map(doctor => <DoctorCard key={doctor.id} doctor={doctor} book={() => onBookDoctor(doctor)} base={base} />)
                : kind === "hospitals" ? (found as Hospital[]).map(hospital => <HospitalCard key={hospital.id} hospital={hospital} base={base} />)
                : (found as Story[]).map(story => <StoryCard key={story.id} story={story} />)}
            </div>}
        </>}
    </section>
  </>;
}
