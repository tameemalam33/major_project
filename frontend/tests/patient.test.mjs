import { deepEqual, equal, throws } from "node:assert/strict";
import { test } from "node:test";
import { patientNavigation, readRoute } from "../src/app/routes.ts";
import { deletionMessage, displayDate, isUpcoming, permissionIsActive, validateUpload } from "../src/features/patient/patientData.ts";

test("patient privacy and discovery detail URLs survive direct navigation", () => {
  deepEqual(readRoute("/workspace/patient/doctors/43"), {
    page: "workspace", role: "PATIENT", section: "doctors", organizationId: null, profileId: 43,
  });
  equal(readRoute("/workspace/patient/hospitals/2?organization=1").page, "missing");
  equal(readRoute("/workspace/patient/access-control?view=history").section, "access-control");
  equal(readRoute("/workspace/patient/vault/42").page, "missing");
  equal(patientNavigation.flatMap(([, sections]) => sections).length, 12);
});

test("appointments distinguish pending future, elapsed, and closed visits", () => {
  const now = new Date("2026-12-06T08:30:10Z");
  equal(isUpcoming("2026-12-06", "08:35", "PENDING", now), true);
  equal(isUpcoming("2026-12-06", "08:30", "CONFIRMED", now), false);
  equal(isUpcoming("2026-12-07", "10:00", "CANCELLED", now), false);
  equal(displayDate("2026-12-06"), "6 Dec 2026");
});

test("upload accepts the 10 MiB boundary and rejects empty and unsupported files", () => {
  const pdf = { name: "report.PDF", size: 10 * 1024 * 1024, type: "application/pdf" };
  equal(validateUpload(pdf), "");
  equal(validateUpload({ ...pdf, size: pdf.size + 1 }), "Files must be 10 MiB or smaller.");
  equal(validateUpload({ ...pdf, size: 0 }), "Choose a file that contains data.");
  equal(validateUpload({ ...pdf, type: "image/png" }), "Choose a PDF, JPEG or PNG file.");
  equal(validateUpload({ ...pdf, name: "report.exe", type: "" }), "Choose a PDF, JPEG or PNG file.");
});

test("only confirmed deletion can be described as physically complete", () => {
  equal(deletionMessage(202, "pending"), "Document archived and inaccessible. Physical file removal is pending.");
  equal(deletionMessage(200, "completed"), "Document archived and physical file removal confirmed.");
  throws(() => deletionMessage(202, "completed"));
  throws(() => deletionMessage(200, "pending"));
  throws(() => deletionMessage(503));
});

test("expired and revoked grants are never presented as active", () => {
  const expiry = "2026-12-06T08:30:00Z";
  equal(permissionIsActive({ status: "ACTIVE", expires_at: expiry }, Date.parse(expiry)), false);
  equal(permissionIsActive({ status: "ACTIVE", expires_at: null }), true);
  equal(permissionIsActive({ status: "REVOKED", expires_at: null }), false);
});
