import { deepStrictEqual, equal, rejects } from "node:assert/strict";
import { test } from "node:test";
import { isRole, readRoute, workspaces, workspacePath } from "../src/app/routes.ts";
import { requireAccessToken, setSessionSnapshot } from "../src/lib/session.ts";

test("each implemented workspace section survives a refresh", () => {
  for (const [role, workspace] of Object.entries(workspaces)) {
    for (const section of Object.keys(workspace.sections)) {
      deepStrictEqual(readRoute(workspacePath(role, section)), {
        page: "workspace", role, section, organizationId: null,
      });
    }
  }
});

test("organization context is scoped to the organization workspace", () => {
  deepStrictEqual(readRoute(workspacePath("ORGANIZATION_ADMIN", "stories", 42)), {
    page: "workspace", role: "ORGANIZATION_ADMIN", section: "stories", organizationId: 42,
  });
  for (const path of [
    "/workspace/patient/vault?organization=42",
    "/workspace/organization/stories?organization=0",
    "/workspace/organization/stories?organization=9007199254740992",
  ]) equal(readRoute(path).page, "missing");
});

test("legacy clinician directories resolve to the organization staff workspace", () => {
  for (const section of ["doctors", "nurses"]) {
    deepStrictEqual(readRoute(`/workspace/organization/${section}?organization=42`), {
      page: "workspace", role: "ORGANIZATION_ADMIN", section: "staff", organizationId: 42,
    });
  }
});

test("booking is refresh-safe and future features are unavailable", () => {
  deepStrictEqual(readRoute("/book/42"), { page: "book", doctorId: 42 });
  equal(readRoute("/book/-1").page, "missing");
  equal(readRoute("/workspace/receptionist").page, "missing");
  deepStrictEqual(readRoute("/workspace/nurse/notifications"), {
    page: "workspace", role: "NURSE", section: "notifications", organizationId: null,
  });
  equal(readRoute("/workspace/patient/medication-reminders").page, "missing");
  equal(readRoute("/workspace/patient/toString").page, "missing");
  equal(isRole("RECEPTIONIST"), false);
  equal(isRole("constructor"), false);
});

test("protected requests lose the previous token on account changes and logout", async () => {
  await rejects(requireAccessToken(), /session has expired/);
  setSessionSnapshot("synthetic-user-one");
  equal(await requireAccessToken(), "synthetic-user-one");
  setSessionSnapshot(null);
  await rejects(requireAccessToken(), /session has expired/);
  setSessionSnapshot("synthetic-user-two");
  equal(await requireAccessToken(), "synthetic-user-two");
  setSessionSnapshot(null);
  await rejects(requireAccessToken(), /session has expired/);
});
