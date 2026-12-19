"""Phase 5.2D browser verification using only synthetic route responses."""
import argparse
import json
import re
import statistics
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import Error, expect, sync_playwright

from patient_browser import (
    CREATED, DOCUMENT_BYTES, DOCTOR, NOTE, ORG, ORIGIN, PERFORMANCE_INIT, ROOT, RX, VITALS,
    Fixture, assert_layout, bench, click_nav, document, login,
)

SECOND_ORG = {**ORG, "id": 5, "name": "Riverside Clinic", "type": "CLINIC", "city": "Pune"}
FACILITIES = {4: ORG, 5: SECOND_ORG}
PEOPLE = {1: "Anaya Rao", 2: "Neel Mehta", 3: "Tara Shah"}
TODAY = date.today().isoformat()
REPORT = "Synthetic shared blood report"


class ClinicalFixture(Fixture):
    def __init__(self, dist, role):
        super().__init__(dist, role)
        self.profile["full_name"] = "Dr. Mira Shah" if role == "DOCTOR" else "Leena Thomas"
        self.profile["organizations"] = [
            {**org, "is_active": True, "verification_status": "APPROVED", "role": role}
            for org in FACILITIES.values()
        ]
        self.profile.update({"name": self.profile["full_name"], "qualification": "Synthetic training",
                             "license_number": "SYNTHETIC-01", "is_verified": True, "experience_years": 8,
                             "specialization": "Internal Medicine", "consultation_fee": "850.00", "bio": "Synthetic biography"})
        self.visits = [
            self.visit(21, 1, 4, "CONFIRMED"), self.visit(22, 2, 4, "COMPLETED"),
            self.visit(23, 1, 4, "PENDING"), self.visit(24, 1, 4, "PENDING"),
            self.visit(25, 3, 5, "CONFIRMED"),
        ]
        self.tasks = [
            self.task(61, 21, 1, 4, "PENDING", "Record admission observations"),
            self.task(62, 22, 2, 4, "IN_PROGRESS", "Review recorded vitals"),
            self.task(63, 25, 3, 5, "PENDING", "Complete encounter observations"),
        ]
        self.notes = [dict(NOTE)]
        self.prescriptions = [dict(RX)]
        self.measurements = [dict(VITALS)]
        self.schedules = [{"id": 71, "organization_id": 4, "weekday": 0,
                           "start_time": "09:00", "end_time": "11:00", "slot_duration_minutes": 30, "is_active": True}]
        self.vault_granted = True
        self.vault_expiry = None
        self.hold_vault = False
        self.held_vault = None

    def visit(self, number, patient, organization, status):
        return {"id": number, "patient": {"id": patient, "name": PEOPLE[patient], "age": 35, "gender": "Female", "phone": "1234567890"},
                "organization": FACILITIES[organization], "appointment_date": TODAY, "start_time": "10:30", "end_time": "11:00",
                "visit_type": "HOSPITAL", "status": status, "reason_for_visit": "Synthetic follow-up"}

    def task(self, number, appointment, patient, organization, status, description):
        return {"id": number, "appointment_id": appointment, "patient_id": patient, "patient_name": PEOPLE[patient], "organization_id": organization,
                "organization_name": FACILITIES[organization]["name"], "status": status, "appointment_date": TODAY, "appointment_time": "10:30",
                "doctor_name": DOCTOR["name"], "task_description": description, "vitals": {}, "notes": "", "department_name": "Outpatient"}

    def route(self, route):
        request = route.request
        url = urlparse(request.url)
        path = url.path
        method = request.method
        if method == "OPTIONS" or not path.startswith(("/api/doctor/", "/api/nurse/", "/api/vitals/")):
            return super().route(route)
        headers = {"access-control-allow-origin": ORIGIN, "access-control-expose-headers": "Content-Disposition"}
        self.requests[f"{method} {path}"] += 1
        query = parse_qs(url.query)
        data = request.post_data_json if request.post_data else {}
        organization = int(query.get("organization_id", [data.get("organization_id", 4)])[0])

        def respond(value, status=200):
            route.fulfill(status=status, json=value, headers=headers)

        def deny():
            return respond({"error": "Access denied in the synthetic care context."}, 403)

        if request.headers.get("authorization") != f"Bearer {self.session['access_token']}":
            return respond({"error": "Authentication required."}, 401)
        if path == self.error_path:
            return respond({"error": "Synthetic service temporarily unavailable."}, 503)
        if organization not in FACILITIES or (path.startswith("/api/doctor/") and self.role != "DOCTOR") or (
            path.startswith("/api/nurse/") and self.role != "NURSE"
        ):
            return deny()
        visits = [item for item in self.visits if item["organization"]["id"] == organization]
        counts = Counter(item["status"] for item in visits)
        tasks = [task for task in self.tasks if task["organization_id"] == organization]
        if path == "/api/doctor/overview/":
            today = [{"id": appt["id"], "patient_id": appt["patient"]["id"], "patient_name": appt["patient"]["name"],
                      "start_time": appt["start_time"], "end_time": appt["end_time"], "status": appt["status"],
                      "organization_name": appt["organization"]["name"]} for appt in visits]
            return respond({"doctor": {"name": self.profile["full_name"], "is_verified": True},
                            "stats": {"total_appointments": len(visits), "today_appointments": len(visits),
                                      "pending_appointments": counts["PENDING"], "completed_appointments": counts["COMPLETED"],
                                      "upcoming_consultations": counts["CONFIRMED"], "availability_status": True},
                            "today_appointments": today, "recent_activity": []})
        if path == "/api/doctor/appointments/":
            return respond({"appointments": visits})
        if re.fullmatch(r"/api/doctor/appointments/\d+/decision/", path):
            item = next((value for value in visits if value["id"] == int(path.split("/")[4])), None)
            if item is None:
                return deny()
            item["status"] = {"ACCEPT": "CONFIRMED", "REJECT": "REJECTED", "COMPLETE": "COMPLETED", "CANCEL": "CANCELLED"}[data["action"]]
            return respond({"appointment": item})
        if path == "/api/doctor/patients/":
            patients = {}
            for visit in visits:
                if visit["status"] not in {"CONFIRMED", "COMPLETED"}:
                    continue
                p = visit["patient"]
                patient = patients.setdefault(p["id"], {**p, "patient_id": p["id"], "last_visit_date": TODAY, "appointments": []})
                patient["appointments"].append({"id": visit["id"], "date": TODAY, "time": "10:30", "status": visit["status"],
                                                "organization_id": organization, "reason": visit["reason_for_visit"]})
            return respond({"patients": list(patients.values())})
        if path.startswith("/api/doctor/patients/"):
            patient = int(path.split("/")[4])
            if not any(visit["patient"]["id"] == patient and visit["status"] in {"CONFIRMED", "COMPLETED"} for visit in visits):
                return deny()
            if path.endswith("/records/"):
                return respond({"patient": {"id": patient, "name": PEOPLE[patient], "phone_number": "1234567890"},
                                "consultation_notes": self.notes if patient == 1 else [],
                                "prescriptions": self.prescriptions if patient == 1 else [],
                                "vitals": self.measurements if patient == 1 else []})
            if path.endswith("/download/"):
                if patient != 1 or organization != 4 or not self.vault_granted:
                    return deny()
                return route.fulfill(body=DOCUMENT_BYTES, headers={**headers, "Content-Type": "application/pdf",
                                                                    "Content-Disposition": 'attachment; filename="synthetic.pdf"'})
            if path.endswith("/health-vault/"):
                if self.hold_vault and patient == 1:
                    self.held_vault = route
                    return
                if not self.vault_granted or patient != 1 or organization != 4:
                    return deny()
                return respond(self.grant_payload())
        if path in {"/api/doctor/consultations/", "/api/doctor/prescriptions/"}:
            assert any(vis["id"] == data["appointment_id"] and vis["patient"]["id"] == data["patient_id"] for vis in visits)
            if path.endswith("/consultations/"):
                note = {**NOTE, **data, "id": 52, "appointment": data["appointment_id"]}
                self.notes.insert(0, note)
                return respond({"note": note}, 201)
            prescription = {**RX, **data, "id": 32}
            self.prescriptions.insert(0, prescription)
            return respond({"prescription": prescription}, 201)
        if path.startswith("/api/doctor/availability/"):
            if method == "GET":
                return respond({"schedules": [item for item in self.schedules if item["organization_id"] == organization]})
            if method == "POST":
                schedule = {**data, "id": 72, "weekday": int(data["weekday"])}
                self.schedules.append(schedule)
                return respond({"schedule": schedule}, 201)
            item = next(item for item in self.schedules if item["id"] == int(path.split("/")[4]) and item["organization_id"] == organization)
            if method == "PATCH":
                item.update(data, weekday=int(data["weekday"]))
                return respond({"schedule": item})
            item["is_active"] = False
            return respond({"id": item["id"], "is_active": False})
        if path == "/api/nurse/overview/":
            task_counts = Counter(task["status"] for task in tasks)
            return respond({"nurse": self.profile, "organizations": [FACILITIES[organization]],
                            "stats": {"pending_tasks": task_counts["PENDING"], "in_progress_tasks": task_counts["IN_PROGRESS"],
                                      "completed_tasks": task_counts["COMPLETED"], "assigned_patients": len({item["patient_id"] for item in tasks}),
                                      "total_assigned_tasks": len(tasks), "completed_today": 0, "active_patients_today": len(tasks)},
                            "recent_tasks": tasks, "today_patients": []})
        if path == "/api/nurse/assignments/":
            return respond({"assignments": tasks})
        if re.fullmatch(r"/api/nurse/tasks/\d+/update/", path):
            task = next((item for item in tasks if item["id"] == int(path.split("/")[4])), None)
            if task is None:
                return deny()
            task.update(status=data["status"], notes=data["notes"])
            return respond({"task": task})
        if path == "/api/vitals/":
            context = data if method == "POST" else {key: int(query[key][0]) for key in ("patient_id", "appointment_id", "care_task_id")}
            if not any((task["id"], task["patient_id"], task["appointment_id"]) == (
                context["care_task_id"], context["patient_id"], context["appointment_id"],
            ) for task in tasks):
                return deny()
            if method == "POST":
                assert context["heart_rate"] == 78 and context["temperature"] == 37.2
                assert "blood_glucose" not in context and "weight" not in context
                new = {**context, "id": 42, "recorded_at": CREATED, "recorded_by_name": self.profile["full_name"]}
                self.measurements.append(new)
                return respond({"vitals": new}, 201)
            return respond({"patient_id": context["patient_id"], "vitals": [
                entry for entry in self.measurements if entry.get("appointment", entry.get("appointment_id")) == context["appointment_id"]
            ]})
        if path in {"/api/doctor/profile/", "/api/nurse/profile/"}:
            if method == "PATCH":
                self.profile.update(data)
                return respond({"profile": self.profile})
            return respond(self.profile)
        self.unexpected.append(path)
        return respond({"error": "Unknown synthetic API route."}, 404)

    def grant_payload(self):
        return {"patient": {"id": 1}, "organization_id": 4, "granted_scope": "REPORTS_ONLY", "permission_expires_at": self.vault_expiry,
                "documents": [document(11, REPORT, "BLOOD_TEST", "Blood test")]}


def clinician_path(role, section, suffix=""):
    return f"/workspace/{role.lower()}/{section}{suffix}"


def goto(page, role, section, suffix=""):
    page.goto(ORIGIN + clinician_path(role, section, suffix))


def open_context(browser, dist, role):
    fixture = ClinicalFixture(dist, role)
    context = browser.new_context(viewport={"width": 1440, "height": 950}, reduced_motion="reduce")
    context.route("**/*", fixture.route)
    page = context.new_page()
    page.emulate_media(reduced_motion="reduce")
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    return fixture, context, page, errors


def login_role(page, role, section="overview"):
    login(page, clinician_path(role, section))
    expect(page.locator(".workspace-main")).to_be_visible()
    expect(page.get_by_role("combobox", name="Select organization")).to_have_value("4")


def choose_patient(page, name):
    page.locator("li").filter(has=page.get_by_role("heading", name=name, exact=True)).get_by_role(
        "link", name=re.compile("Open (chart|consultation)")).click()


def open_vault(page):
    page.get_by_role("link", name="Health Vault", exact=True).click()


def switch_org(page, pk):
    page.get_by_role("combobox", name="Select organization").select_option(str(pk))


def run_doctor(browser, dist, output):
    fixture, context, page, errors = open_context(browser, dist, "DOCTOR")
    login_role(page, "DOCTOR")
    expect(page.get_by_role("heading", name="Today’s appointments")).to_be_visible()
    page.screenshot(path=output / "doctor-overview-desktop.png")

    for number, action, confirmation, result in [
        (23, "Accept request", "Confirm accept request", "confirmed"),
        (24, "Decline request", "Confirm decline request", "declined"),
        (21, "Mark completed", "Confirm completion", "completed"),
    ]:
        goto(page, "DOCTOR", "appointments", f"?organization=4&appointment={number}")
        page.get_by_role("dialog").get_by_role("button", name=action, exact=True).click()
        page.get_by_role("button", name=confirmation, exact=True).click()
        expect(page.get_by_text(f"Appointment status updated to {result}.")).to_be_visible()

    click_nav(page, "Consultations")
    choose_patient(page, PEOPLE[1])
    expect(page.get_by_role("heading", name="Recorded vitals")).to_be_visible()
    page.get_by_role("combobox", name="Select care appointment").select_option("21")
    page.get_by_role("button", name="Write consultation note").click()
    form = page.get_by_role("dialog")
    form.get_by_label("Diagnosis").fill("Synthetic observed condition")
    form.get_by_label("Symptoms").fill("Synthetic recorded symptoms")
    form.get_by_label("Treatment plan").fill("Synthetic care documentation")
    form.get_by_role("button", name="Record note").click()
    expect(page.get_by_text("Consultation note recorded.")).to_be_visible()
    page.get_by_role("button", name="Issue prescription").click()
    form = page.get_by_role("dialog")
    form.get_by_label("Diagnosis").fill("Synthetic encounter diagnosis")
    form.get_by_label("Medicine name").fill("Example test medicine")
    form.get_by_label("Dosage").fill("Fixture dose")
    form.get_by_label("Frequency").fill("Fixture frequency")
    form.get_by_role("button", name="Add medicine").click()
    form.get_by_role("button", name="Remove medicine 2").click()
    form.get_by_role("button", name="Issue prescription", exact=True).click()
    expect(page.get_by_text("Digital prescription issued.")).to_be_visible()
    page.screenshot(path=output / "doctor-chart-desktop.png")

    open_vault(page)
    expect(page.get_by_text(REPORT, exact=True)).to_be_visible()
    expect(page.get_by_text("Reports only", exact=True)).to_be_visible()
    with page.expect_download() as result:
        page.get_by_role("button", name="Download " + REPORT).click()
    assert Path(result.value.path()).read_bytes() == DOCUMENT_BYTES
    fixture.vault_granted = False
    page.evaluate("""() => { const clock = Date.now.bind(Date); Date.now = () => clock() + 11_000;
      window.dispatchEvent(new Event('focus')); }""")
    expect(page.get_by_text("Vault access restricted", exact=True)).to_be_visible()
    expect(page.get_by_text(REPORT, exact=True)).to_have_count(0)
    fixture.vault_granted = True
    fixture.vault_expiry = (datetime.now(timezone.utc) + timedelta(seconds=14)).isoformat()
    page.get_by_role("button", name="Check access again").click()
    expect(page.get_by_text(REPORT, exact=True)).to_be_visible()
    expect(page.get_by_text("Permission expired", exact=True)).to_be_visible(timeout=7000)
    expect(page.get_by_text(REPORT, exact=True)).to_have_count(0)
    fixture.vault_expiry = None
    page.get_by_role("button", name="Check access again").click()
    expect(page.get_by_text(REPORT, exact=True)).to_be_visible()
    switch_org(page, 5)
    expect(page.get_by_role("heading", name=PEOPLE[3])).to_be_visible()
    expect(page.get_by_text(REPORT, exact=True)).to_have_count(0)
    page.go_back()
    expect(page.get_by_text(REPORT, exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_text(REPORT, exact=True)).to_be_visible()
    fixture.error_path = "/api/doctor/patients/1/health-vault/"
    page.reload()
    expect(page.get_by_text("Vault verification unavailable")).to_be_visible()
    expect(page.get_by_text(REPORT, exact=True)).to_have_count(0)
    fixture.error_path = None

    fixture.hold_vault = True
    with page.expect_request(re.compile(r"/api/doctor/patients/1/health-vault/")):
        goto(page, "DOCTOR", "patients", "?organization=4&patient=1&view=vault")
    expect(page.get_by_text("Verifying Health Vault permission…")).to_be_visible()
    assert fixture.held_vault is not None
    page.get_by_role("link", name="Back to patients").click()
    choose_patient(page, PEOPLE[2])
    open_vault(page)
    expect(page.get_by_text("Vault access restricted", exact=True)).to_be_visible()
    try:
        fixture.held_vault.fulfill(json=fixture.grant_payload(), headers={"access-control-allow-origin": ORIGIN})
    except Error:
        pass  # Chromium may already have discarded the aborted route.
    expect(page.get_by_role("heading", name=PEOPLE[2], exact=True)).to_be_visible()
    expect(page.get_by_text(REPORT, exact=True)).to_have_count(0)
    fixture.hold_vault = False
    goto(page, "DOCTOR", "patients", "?organization=5&patient=1")
    expect(page.get_by_text("This patient is unavailable in the selected organization.")).to_be_visible()
    goto(page, "DOCTOR", "patients", "?organization=999&patient=1")
    expect(page.get_by_role("heading", name="Organization access unavailable")).to_be_visible()
    goto(page, "NURSE", "assignments")
    expect(page.get_by_role("heading", name="Access unavailable")).to_be_visible()

    goto(page, "DOCTOR", "availability", "?organization=4")
    page.get_by_role("button", name="Add availability").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Day").select_option("2")
    dialog.get_by_label("Start time").fill("09:00")
    dialog.get_by_label("End time").fill("10:00")
    dialog.get_by_role("button", name="Save availability").click()
    expect(page.get_by_text("Availability saved.")).to_be_visible()
    wednesday = page.locator("li").filter(has=page.get_by_role("heading", name="Wednesday"))
    wednesday.get_by_role("button", name="Edit").click()
    page.get_by_role("dialog").get_by_label("End time").fill("11:00")
    page.get_by_role("button", name="Save availability").click()
    expect(page.get_by_text("Availability saved.")).to_be_visible()
    wednesday.get_by_role("button", name="Deactivate").click()
    page.get_by_role("button", name="Confirm deactivation").click()
    expect(page.get_by_text("Availability deactivated.")).to_be_visible()

    click_nav(page, "Professional Profile")
    page.get_by_label("Biography").fill("Updated fixture biography")
    page.get_by_role("button", name="Save profile").click()
    expect(page.get_by_text("Profile updated.")).to_be_visible()
    check_widths(page, "DOCTOR", ("overview", "appointments", "patients?patient=1", "records?patient=1&appointment=21", "availability", "profile", "settings"))
    page.set_viewport_size({"width": 390, "height": 900})
    goto(page, "DOCTOR", "overview")
    expect(page.get_by_role("heading", name="Today’s appointments")).to_be_visible()
    page.screenshot(path=output / "doctor-overview-mobile.png")
    goto(page, "DOCTOR", "patients", "?organization=4&patient=1&view=vault")
    expect(page.get_by_text(REPORT, exact=True)).to_be_visible()
    page.get_by_label("Account options").click()
    page.get_by_role("button", name="Log out", exact=True).click()
    page.wait_for_url(ORIGIN + "/")
    expect(page.get_by_text(REPORT, exact=True)).to_have_count(0)
    goto(page, "DOCTOR", "patients", "?organization=4&patient=1&view=vault")
    expect(page.get_by_role("button", name="Sign in", exact=True)).to_be_visible()
    assert not errors and not fixture.unexpected, (errors, fixture.unexpected)
    context.close()


def run_nurse(browser, dist, output):
    fixture, context, page, errors = open_context(browser, dist, "NURSE")
    login_role(page, "NURSE")
    expect(page.get_by_role("heading", name="Recent assigned tasks")).to_be_visible()
    page.screenshot(path=output / "nurse-overview-desktop.png")
    page.set_viewport_size({"width": 390, "height": 900})
    page.screenshot(path=output / "nurse-overview-mobile.png")
    page.locator("li").filter(has=page.get_by_role("heading", name=PEOPLE[1], exact=True)).get_by_role("link", name="Open task").click()
    expect(page.get_by_role("heading", name="Assigned care task")).to_be_visible()
    record = page.get_by_role("button", name="Record vitals")
    record.focus()
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog", name="Record vitals")
    expect(dialog).to_be_visible()
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    page.keyboard.press("Escape")
    expect(record).to_be_focused()
    focus_outline = record.evaluate("el => getComputedStyle(el).outlineStyle")
    assert focus_outline not in ("none", "hidden"), focus_outline
    page.keyboard.press("Enter")
    dialog.get_by_role("button", name="Save vitals").click()
    expect(dialog.get_by_role("alert")).to_have_text("Enter at least one measurement.")
    dialog.get_by_label("Pulse (bpm)").fill("78")
    dialog.get_by_label("Temperature (°C)").fill("37.2")
    page.screenshot(path=output / "nurse-vitals-mobile.png")
    dialog.get_by_role("button", name="Save vitals").click()
    expect(page.get_by_text("Vitals recorded.")).to_be_visible()
    expect(page.get_by_text("78 bpm", exact=True)).to_be_visible()
    page.get_by_role("button", name="Update task").click()
    page.get_by_role("dialog").locator("select[name=status]").select_option("COMPLETED")
    page.get_by_label("Add a care observation (optional)").fill("Synthetic observation recorded.")
    page.get_by_role("button", name="Save task update").click()
    expect(page.get_by_text("Task completed.", exact=True)).to_be_visible()
    expect(page.get_by_text("Synthetic observation recorded.")).to_be_visible()
    page.get_by_role("link", name="Back to my tasks").click()
    expect(page.locator("li").filter(has=page.get_by_role("heading", name=PEOPLE[1], exact=True)).get_by_text("Completed", exact=True)).to_be_visible()
    click_nav(page, "Assigned Patients")
    page.locator("li").filter(has=page.get_by_role("heading", name=PEOPLE[1], exact=True)).get_by_role("link", name="View assigned care").click()
    expect(page.get_by_role("heading", name="Anaya Rao’s assigned tasks")).to_be_visible()
    switch_org(page, 5)
    expect(page.get_by_role("heading", name=PEOPLE[3], exact=True)).to_be_visible()
    expect(page.get_by_text(PEOPLE[1], exact=True)).to_have_count(0)
    page.go_back()
    expect(page.get_by_role("heading", name="Anaya Rao’s assigned tasks")).to_be_visible()
    page.reload()
    expect(page.get_by_role("heading", name="Anaya Rao’s assigned tasks")).to_be_visible()
    goto(page, "NURSE", "assignments", "?organization=5&task=61")
    expect(page.get_by_text("This task is unavailable for your assignments in the selected organization.")).to_be_visible()
    goto(page, "NURSE", "assignments", "?organization=4&task=999")
    expect(page.get_by_text("This task is unavailable for your assignments in the selected organization.")).to_be_visible()
    goto(page, "NURSE", "patient-care", "?organization=4&patient=999")
    expect(page.get_by_text("This patient is unavailable for your assignments in the selected organization.")).to_be_visible()
    goto(page, "DOCTOR", "records")
    expect(page.get_by_role("heading", name="Access unavailable")).to_be_visible()
    fixture.error_path = "/api/nurse/assignments/"
    goto(page, "NURSE", "assignments")
    expect(page.get_by_role("alert")).to_have_text("Synthetic service temporarily unavailable.")
    fixture.error_path = None
    page.get_by_role("button", name="Try again").click()
    expect(page.get_by_role("heading", name="Task list")).to_be_visible()

    click_nav(page, "Profile")
    page.get_by_label("Qualification").fill("Updated fixture qualification")
    page.get_by_role("button", name="Save profile").click()
    expect(page.get_by_text("Profile updated.")).to_be_visible()
    goto(page, "NURSE", "schedule")
    expect(page.get_by_role("heading", name="My Tasks")).to_be_visible()
    assert fixture.requests["GET /api/nurse/schedule/"] == 0
    check_widths(page, "NURSE", ("overview", "assignments", "patient-care", "assignments?task=61", "assignments?task=61&view=record-vitals", "profile", "settings"))
    page.set_viewport_size({"width": 390, "height": 900})
    goto(page, "NURSE", "settings")
    page.get_by_role("button", name="Log out", exact=True).click()
    page.get_by_role("dialog").get_by_role("button", name="Log out", exact=True).click()
    page.wait_for_url(ORIGIN + "/")
    goto(page, "NURSE", "assignments")
    expect(page.get_by_role("button", name="Sign in", exact=True)).to_be_visible()
    assert not errors and not fixture.unexpected, (errors, fixture.unexpected)
    context.close()


def check_widths(page, role, screens):
    for width in (360, 390, 768, 1024, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        for screen in screens:
            path, separator, rest = screen.partition("?")
            goto(page, role, path, (separator + rest) if separator else "")
            expect(page.locator(".workspace-main h1").first).to_be_visible()
            assert_layout(page)
            if "record-vitals" in rest:
                dialog = page.get_by_role("dialog", name="Record vitals")
                expect(dialog).to_be_visible()
                assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth"), width


def bench_clinician(browser, dist, role):
    samples = []
    for _ in range(5):
        fixture = ClinicalFixture(dist, role)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        context.route("**/*", fixture.route)
        page = context.new_page()
        url = ORIGIN + clinician_path(role, "overview")
        login(page, clinician_path(role, "overview"))
        expect(page.locator(".workspace-main")).to_be_visible()
        page.wait_for_load_state("networkidle")
        fixture.requests.clear()
        fixture.scripts.clear()
        page.add_init_script(PERFORMANCE_INIT)
        page.goto(url, wait_until="networkidle")
        expect(page.locator(".workspace-main")).to_be_visible()
        timing = page.evaluate("""() => ({ dom_ms: performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd,
          lcp_ms: window.phaseLcp, cls: window.phaseCls })""")
        timing["js_kb"] = sum(path.stat().st_size for path in fixture.scripts) / 1000
        timing["requests"] = sum(count for path, count in fixture.requests.items() if "/api/" in path)
        samples.append(timing)
        context.close()
    return {key: round(statistics.median(sample[key] for sample in samples), 2) for key in samples[0]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "reports" / "phase-5.2d")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--flows-only", action="store_true")
    modes.add_argument("--bench-only", action="store_true")
    options = parser.parse_args()
    options.output.mkdir(parents=True, exist_ok=True)
    current = ROOT / "frontend" / "dist"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=options.browser)
        if not options.bench_only:
            run_doctor(browser, current, options.output)
            run_nurse(browser, current, options.output)
            print("Doctor and nurse controlled flows passed at all five widths.", flush=True)
        if not options.flows_only:
            builds = [("after", current)]
            if options.baseline:
                builds.insert(0, ("before", options.baseline))
            performance = {}
            for label, dist in builds:
                performance[label] = {role.lower(): bench_clinician(browser, dist, role) for role in ("DOCTOR", "NURSE")}
                performance[label]["public"] = bench(browser, dist, landing=True)
                performance[label]["patient"] = bench(browser, dist)
                print(label, json.dumps(performance[label]), flush=True)
        browser.close()


if __name__ == "__main__":
    main()
