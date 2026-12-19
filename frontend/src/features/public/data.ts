export interface PublicOrganization {
  id: number;
  name: string;
  type: string;
  city: string;
  state: string;
  timezone?: string;
}

export interface Doctor {
  id: number;
  name: string;
  specialization: string;
  qualification: string;
  experience_years: number;
  consultation_fee: string;
  bio: string;
  organizations: PublicOrganization[];
  profile_picture_url?: string;
}

export interface Hospital extends PublicOrganization {
  address: string;
  departments: string[];
  doctor_count: number;
}

export interface Story {
  id: number;
  title: string;
  description: string;
  category: string;
  cover_image_url: string;
  organization_name: string;
  organization_city: string;
  published_at: string | null;
}

export interface HospitalProfile {
  id: number;
  name: string;
  organization_type: string;
  city: string;
  state: string;
  address_line: string;
  postal_code: string;
  email: string;
  phone_number: string;
  description: string;
  verification_status: string;
  logo_url: string;
  cover_image_url: string;
  facilities_and_services: unknown;
  operating_hours: unknown;
  departments: { id: number; name: string; description: string }[];
  doctors: Omit<Doctor, "organizations">[];
  active_stories: Story[];
}

export type DirectoryKind = "doctors" | "hospitals" | "stories";
export type Results<T> = { count: number; results: T[] };

const matches = (value: string, term: string) =>
  value.toLowerCase().includes(term.trim().toLowerCase());

export function filterDoctors(doctors: Doctor[], filters: URLSearchParams) {
  const search = filters.get("search") ?? "";
  const city = filters.get("city") ?? "";
  const specialty = filters.get("specialization") ?? "";
  const organization = filters.get("organization");
  const max = filters.get("max_fee")?.trim();
  return doctors.filter(doctor => {
    const matchesMembership = doctor.organizations.some(member =>
      (!organization || String(member.id) === organization) && matches(member.city, city));
    return matchesMembership && matches(doctor.specialization, specialty)
      && matches([doctor.name, doctor.specialization, doctor.qualification].join(" "), search)
      && (!max || (Number.isFinite(Number(max)) && Number(doctor.consultation_fee) <= Number(max)));
  });
}

export function filterHospitals(hospitals: Hospital[], filters: URLSearchParams) {
  const search = filters.get("search") ?? "";
  const city = filters.get("city") ?? "";
  const type = filters.get("type");
  return hospitals.filter(hospital =>
    matches([hospital.name, hospital.city, hospital.state, ...hospital.departments].join(" "), search)
    && matches(hospital.city, city) && (!type || hospital.type === type));
}

export function directoryHref(kind: DirectoryKind, fields: Record<string, string> = {}, base = "") {
  const query = new URLSearchParams();
  Object.entries(fields).forEach(([key, value]) => {
    if (value.trim()) query.set(key, value.trim());
  });
  return base + "/" + kind + (query.size ? "?" + query : "");
}

export function safeImageUrl(value?: string) {
  if (!value) return undefined;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password ? url.href : undefined;
  } catch {
    return undefined;
  }
}

export const locationLabel = (city: string, state: string) => [city, state].filter(Boolean).join(", ");
