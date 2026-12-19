export const careTimeZone = "Asia/Kolkata";
const localClock = new Intl.DateTimeFormat("en-CA", {
  // Availability currently compares schedule wall times with Django's UTC clock.
  timeZone: "UTC", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const dates = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: careTimeZone });
const dateTimes = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium", timeStyle: "short", timeZone: careTimeZone,
});
const times = new Intl.DateTimeFormat("en-IN", {
  hour: "numeric", minute: "2-digit", timeZone: careTimeZone,
});

export function careDateTime(now = new Date()) {
  const parts = Object.fromEntries(localClock.formatToParts(now).map(part => [part.type, part.value]));
  return { date: `${parts.year}-${parts.month}-${parts.day}`, time: `${parts.hour}:${parts.minute}` };
}

export function displayDate(value: string, withTime = false) {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return value;
  return (withTime ? dateTimes : dates).format(date);
}

export function displayTime(value: string) {
  return times.format(new Date(`2000-01-01T${value.slice(0, 5)}:00+05:30`));
}

const appointmentStates: Record<string, string> = {
  PENDING: "Pending approval", CONFIRMED: "Confirmed", COMPLETED: "Completed",
  CANCELLED: "Cancelled", REJECTED: "Declined", NO_SHOW: "No show",
};

export function appointmentStatus(value: string) {
  return appointmentStates[value] ?? value;
}

export function isUpcoming(date: string, time: string, status: string, now = new Date()) {
  const local = careDateTime(now);
  return (status === "PENDING" || status === "CONFIRMED")
    && (date > local.date || (date === local.date && time > local.time));
}

export const categories = {
  X_RAY: "X-ray", ECG_REPORT: "ECG report", BLOOD_TEST: "Blood test", LAB_REPORT: "Lab report",
  MRI_SCAN: "MRI", CT_SCAN: "CT", ULTRASOUND: "Ultrasound", PRESCRIPTION: "Prescription",
  MEDICAL_BILL: "Medical bill", DISCHARGE_SUMMARY: "Discharge summary",
  MEDICAL_CERTIFICATE: "Medical certificate", OTHER: "Other",
} as const;

export function categoryLabel(category: string) {
  return categories[category as keyof typeof categories] ?? category;
}

export function validateUpload(file: Pick<File, "name" | "size" | "type">) {
  const types: Record<string, string> = { pdf: "application/pdf", jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png" };
  const expected = types[file.name.split(".").at(-1)?.toLowerCase() ?? ""];
  if (!expected || (file.type && file.type !== "application/octet-stream" && file.type !== expected)) {
    return "Choose a PDF, JPEG or PNG file.";
  }
  if (!file.size) return "Choose a file that contains data.";
  if (file.size > 10 * 1024 * 1024) return "Files must be 10 MiB or smaller.";
  return "";
}

export function deletionMessage(status: number, state?: string) {
  if (status === 202 && state === "pending") return "Document archived and inaccessible. Physical file removal is pending.";
  if (status === 200 && state === "completed") return "Document archived and physical file removal confirmed.";
  throw new Error("The deletion status could not be confirmed. Check the document list before retrying.");
}

export function permissionIsActive(grant: { status: string; expires_at: string | null }, now = Date.now()) {
  return grant.status === "ACTIVE" && (!grant.expires_at || Date.parse(grant.expires_at) > now);
}
