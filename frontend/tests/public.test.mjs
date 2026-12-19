import { deepStrictEqual, equal } from "node:assert/strict";
import { test } from "node:test";
import { isRecoveryLocation, readRoute } from "../src/app/routes.ts";
import { directoryHref, filterDoctors, filterHospitals, safeImageUrl } from "../src/features/public/data.ts";

test("public directories, profiles and onboarding survive direct navigation", () => {
  for (const kind of ["doctors", "hospitals", "stories"]) {
    deepStrictEqual(readRoute("/" + kind), { page: "directory", kind });
    deepStrictEqual(readRoute("/" + kind + "/42"), { page: "public-profile", kind, id: 42 });
    equal(readRoute("/" + kind + "/-1").page, "missing");
    equal(readRoute("/" + kind + "/9007199254740992").page, "missing");
  }
  equal(readRoute("/organizations/apply").page, "organization-apply");
  equal(readRoute("/sign-in?mode=recover").page, "sign-in");
});

test("facility and city filters must match the same public membership", () => {
  const directory = [
    { id: 1, name: "Ananya Rao", specialization: "Neurology", qualification: "MD", consultation_fee: "750",
      organizations: [{ id: 41, city: "Pune" }, { id: 42, city: "Mumbai" }] },
    { id: 2, name: "Amit Sen", specialization: "Cardiology", qualification: "MD", consultation_fee: "500",
      organizations: [{ id: 43, city: "Pune" }] },
  ];
  const ids = filters => filterDoctors(directory, new URLSearchParams(filters)).map(doctor => doctor.id);
  deepStrictEqual(ids("city=pune&organization=41"), [1]);
  deepStrictEqual(ids("city=pune&organization=42"), []);
  deepStrictEqual(ids("organization=41&max_fee=700"), []);
  deepStrictEqual(ids("search=rao&specialization=neuro"), [1]);
});

test("directories support shareable filters and reject unsafe media URLs", () => {
  const facilities = [
    { name: "Hill Hospital", city: "Pune", state: "Maharashtra", departments: ["Cardiology"], type: "HOSPITAL" },
    { name: "Elm Clinic", city: "Pune", state: "Maharashtra", departments: [], type: "CLINIC" },
  ];
  deepStrictEqual(filterHospitals(facilities, new URLSearchParams("type=HOSPITAL&search=cardio")), [facilities[0]]);
  equal(directoryHref("doctors", { search: " heart care ", city: "", organization: "41" }), "/doctors?search=heart+care&organization=41");
  equal(safeImageUrl("javascript:alert(1)"), undefined);
  equal(safeImageUrl("https://user:secret@example.test/a.png"), undefined);
  equal(safeImageUrl("https://example.test/a.png"), "https://example.test/a.png");
});

test("recovery callbacks and reset refreshes are distinguishable from normal navigation", () => {
  equal(isRecoveryLocation("/#type=recovery&access_token=synthetic"), true);
  equal(isRecoveryLocation("/?type=recovery&code=synthetic"), true);
  equal(isRecoveryLocation("/sign-in?mode=reset"), true);
  equal(isRecoveryLocation("/sign-in?mode=recover"), false);
  equal(isRecoveryLocation("/#home-care"), false);
  equal(isRecoveryLocation("/?type=recovery"), false);
});
