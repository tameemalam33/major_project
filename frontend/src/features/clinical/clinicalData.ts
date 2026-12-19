import { workspacePath } from "../../app/routes.ts";
import type { OrganizationSummary } from "../../app/useAccount";

export type Clinician = "DOCTOR" | "NURSE";
export type ClinicianWorkspaceProps = {
  name: string; email: string; theme: "light" | "dark"; section: string;
  organization?: OrganizationSummary; organizations: OrganizationSummary[]; requestedId: number | null;
  onToggleTheme: () => void; onLogout: () => void;
};
export type AppointmentStatus = "PENDING" | "CONFIRMED" | "COMPLETED" | "CANCELLED" | "REJECTED";
export type TaskStatus = "PENDING" | "IN_PROGRESS" | "COMPLETED";
export type Appointment = {
  id: number; patient: { id: number; name: string; age?: number; gender?: string; phone?: string };
  organization: { id: number; name: string }; appointment_date: string; start_time: string; end_time: string;
  status: AppointmentStatus; visit_type: string; reason_for_visit?: string; existing_conditions?: string; home_address?: string;
};
export type CareTask = {
  id: number; patient_id: number; patient_name: string; organization_id: number; organization_name: string;
  appointment_id: number; appointment_date: string; appointment_time: string; doctor_name: string;
  department_name: string; task_description: string; status: TaskStatus; vitals: Record<string, unknown>; notes: string;
  priority?: "ROUTINE" | "URGENT"; instructions?: string; reviewed_at?: string | null; review_notes?: string;
};

const names: Record<string, string> = {
  PENDING: "Pending", IN_PROGRESS: "In progress", COMPLETED: "Completed",
  CONFIRMED: "Confirmed", CANCELLED: "Cancelled", REJECTED: "Declined",
};
export const labelStatus = (status: string) => names[status] ?? status;

export function idFromQuery(value: string | null) {
  if (!value || !/^[1-9]\d*$/.test(value) || !Number.isSafeInteger(Number(value))) return undefined;
  return Number(value);
}

type Params = Record<string, string | number>;
export function scopedApi(path: string, organizationId: number, params: Params = {}) {
  return path + "?" + new URLSearchParams(Object.entries({ ...params, organization_id: organizationId })
    .map(([key, value]) => [key, String(value)]));
}

export function clinicalHref(role: Clinician, section: string, organizationId?: number, params: Params = {}) {
  const path = workspacePath(role, section, organizationId);
  const suffix = new URLSearchParams(Object.entries(params).map(([key, value]) => [key, String(value)]));
  return suffix.size ? path + (path.includes("?") ? "&" : "?") + suffix : path;
}

export function appointmentActions(status: AppointmentStatus) {
  if (status === "PENDING") return ["ACCEPT", "REJECT", "CANCEL"] as const;
  if (status === "CONFIRMED") return ["COMPLETE", "CANCEL"] as const;
  return [];
}

export function hasCareEncounter(status: AppointmentStatus) {
  return status === "CONFIRMED" || status === "COMPLETED";
}

export const vaultScopeLabels: Record<string, string> = {
  FULL_VAULT: "Full Health Vault", DOCUMENTS_ONLY: "Documents only",
  REPORTS_ONLY: "Reports only", PRESCRIPTIONS_ONLY: "Uploaded prescriptions only",
};

export const vitalFields = [
  { name: "systolic_bp", label: "Systolic blood pressure", unit: "mmHg", min: 50, max: 260, step: 1 },
  { name: "diastolic_bp", label: "Diastolic blood pressure", unit: "mmHg", min: 30, max: 160, step: 1 },
  { name: "heart_rate", label: "Pulse", unit: "bpm", min: 30, max: 260, step: 1 },
  { name: "temperature", label: "Temperature", unit: "°C", min: 30, max: 45, step: 0.1 },
  { name: "oxygen_saturation", label: "Oxygen saturation", unit: "%", min: 50, max: 100, step: 1 },
  { name: "respiratory_rate", label: "Respiratory rate", unit: "breaths/min", min: 0, max: 200, step: 1 },
  { name: "blood_glucose_mg_dl", label: "Blood glucose", unit: "mg/dL", min: 0, max: 9999.9, step: 0.1 },
  { name: "weight", label: "Weight", unit: "kg", min: 0.5, max: 500, step: 0.01 },
  { name: "height", label: "Height", unit: "cm", min: 20, max: 300, step: 0.01 },
] as const;

export type VitalField = (typeof vitalFields)[number]["name"];
export type Vitals = Partial<Record<VitalField, number | string | null>> & {
  id: number; recorded_at: string; blood_pressure?: string; recorded_by_name?: string; notes?: string;
};

export function vitalMeasurements(fields: Pick<FormData, "get">) {
  const measurements: Partial<Record<VitalField, number>> = {};
  for (const field of vitalFields) {
    const input = String(fields.get(field.name) ?? "").trim();
    if (!input) continue;
    const value = Number(input);
    if (!Number.isFinite(value) || value < field.min || value > field.max) {
      throw new Error(`${field.label} must be between ${field.min} and ${field.max} ${field.unit}.`);
    }
    measurements[field.name] = value;
  }
  if (!Object.keys(measurements).length) throw new Error("Enter at least one measurement.");
  const { systolic_bp, diastolic_bp } = measurements;
  if (systolic_bp !== undefined && diastolic_bp !== undefined && diastolic_bp >= systolic_bp) {
    throw new Error("Diastolic blood pressure must be lower than systolic blood pressure.");
  }
  return measurements;
}
