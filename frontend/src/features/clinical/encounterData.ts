import { scopedApi, type AppointmentStatus, type TaskStatus, type Vitals } from "./clinicalData";

export function encounterApi(appointmentId: number, resource: string, organizationId: number, params?: Record<string, string | number>) {
  return scopedApi(`/encounters/${appointmentId}/${resource}/`, organizationId, params);
}

export type EncounterScope = { appointmentId: number; organizationId: number };

export const draftFields = [
  { key: "symptoms", label: "Symptoms" }, { key: "diagnosis", label: "Diagnosis" },
  { key: "clinical_observations", label: "Clinical observations (optional)" },
  { key: "treatment_plan", label: "Treatment plan" },
] as const;
export type DraftFields = Record<(typeof draftFields)[number]["key"], string>;
export type Draft = DraftFields & { version: number; updated_at: string; finalized: boolean };
export const emptyDraft: DraftFields = { symptoms: "", diagnosis: "", clinical_observations: "", treatment_plan: "" };

export type Medicine = { name: string; dosage: string; frequency: string; duration?: string; instructions?: string };
export type Template = { id: number; name: string; medicines: Medicine[]; instructions: string };
export type ClinicalNote = DraftFields & { id: number; created_at: string; follow_up_date?: string | null };
export type Prescription = { id: number; diagnosis: string; medicines: Medicine[]; instructions: string; prescribed_date: string };
export type FollowUp = { id: number; recommended_date: string; instructions: string };
export type NurseChoice = { id: number; name: string };
export type EncounterTask = {
  id: number; nurse_id: number | null; nurse_name: string | null; priority: "ROUTINE" | "URGENT"; instructions: string;
  status: TaskStatus; notes: string; reviewed_at: string | null; review_notes: string;
};
export type MedicationStatus = "ADMINISTERED" | "NOT_GIVEN" | "REFUSED" | "HELD";
export type MedicationOrder = {
  id: number; prescription_id: number; medicine_index: number; medicine_name: string; dose: string; route: string;
  scheduled_at: string | null;
  administration: null | { id: number; status: MedicationStatus; administered_at: string | null;
    recorded_at: string; recorded_by_name: string; observations: string };
};
export type ClinicalMessage = {
  id: number; sender_id: number; sender_name: string; sender_role: string; nurse_id: number;
  body: string; created_at: string; read_at: string | null; incoming: boolean;
};
export type EncounterWorkspace = {
  appointment: { id: number; patient_id: number; organization_id: number; status: AppointmentStatus;
    appointment_date: string; start_time: string; end_time: string };
  patient: { id: number; name: string; age: number; gender: string };
  vitals: Vitals[]; notes: ClinicalNote[]; prescriptions: Prescription[];
  history?: { vitals: Vitals[]; notes: ClinicalNote[]; prescriptions: Prescription[] };
  draft: Draft | null; tasks: EncounterTask[]; nurses: NurseChoice[];
  follow_ups: FollowUp[]; medications: MedicationOrder[]; unread_messages: number;
};
