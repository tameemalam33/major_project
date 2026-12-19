import type { Role } from "../../app/routes";

export const roles: Role[] = ["SUPER_ADMIN", "ORGANIZATION_ADMIN", "DOCTOR", "NURSE", "RECEPTIONIST", "PATIENT"];
export const roleNames: Record<Role, string> = {
  SUPER_ADMIN: "Super Admin", ORGANIZATION_ADMIN: "Organization Admin",
  DOCTOR: "Doctor", NURSE: "Nurse", RECEPTIONIST: "Receptionist", PATIENT: "Patient",
};

export const enumLabel = (value: string) => {
  const words = value.toLowerCase().replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
};

const time = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const date = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" });
export function adminDate(value: string, dateOnly = false) {
  const day = new Date(value);
  return Number.isFinite(day.getTime()) ? (dateOnly ? date : time).format(day) : value;
}

export function adminPath(path: string, filters: Record<string, string | number>) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== "") query.set(key, String(value));
  }
  return `/superadmin/${path}/${query.size ? `?${query}` : ""}`;
}

export type Page = { has_next: boolean; count: number };

export interface AuditEvent {
  id: number;
  action: string;
  actor_name: string;
  actor_role: Role | "";
  organization_name?: string;
  target_model: string;
  target_id: string;
  created_at: string;
}
