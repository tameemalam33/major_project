"""Exercise connected care in Chromium against disposable PostgreSQL and Django."""
import argparse
import json
import statistics
import sys
from datetime import datetime, time, timezone as utc
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from sprint_browser import (
    ORIGIN, ROOT, BrowserAPI, assert_accessible_controls, assert_layout, open_page, seed,
)


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def heading(page, name):
    return page.get_by_role("heading", name=name, exact=True)


def visit(page, path):
    page.goto(ORIGIN + path)


def run(browser, data, dist, output, appointment, original_task):
    from core.models import Appointment, ConsultationNote, DoctorAccessPermission, Prescription

    patient = data.users["PATIENT"]
    apis = {role: BrowserAPI(data, dist, role) for role in ("PATIENT", "DOCTOR", "NURSE")}
    contexts = []
    org = f"organization={data.first.pk}"
    encounter = f"/workspace/doctor/records?{org}&patient={patient.pk}&appointment={appointment.pk}"
    task_page = f"/workspace/nurse/assignments?{org}&task={original_task.pk}"
    follow_path = "/workspace/patient/follow-ups"
    try:
        def for_role(role):
            context, page = open_page(browser, apis[role], role)
            contexts.append(context)
            return page

        patient_page = for_role("PATIENT")
        visit(patient_page, f"/workspace/patient/appointments?appointment={appointment.pk}")
        detail = patient_page.get_by_role("dialog", name="Appointment details")
        expect(detail).to_be_visible()
        button(detail, "Check in").click()
        modal = patient_page.get_by_role("dialog", name="Check in")
        button(modal, "Confirm").click()
        expect(detail.get_by_text("Checked in", exact=True)).to_be_visible()
        button(detail, "Close").click()

        doctor = for_role("DOCTOR")
        visit(doctor, f"/workspace/doctor/queue?{org}")
        expect(heading(doctor, "Clinical queue")).to_be_visible()
        button(doctor, "Mark waiting").click()
        button(doctor.get_by_role("dialog", name="Mark waiting"), "Confirm").click()
        expect(doctor.get_by_text("Waiting", exact=True)).to_be_visible()
        doctor.get_by_role("link", name="Open consultation").first.click()
        expect(heading(doctor, "Encounter workspace")).to_be_visible()
        button(doctor, "Assign nurse task").click()
        modal = doctor.get_by_role("dialog", name="Assign nurse task")
        modal.get_by_label("Assigned nurse").select_option(label="Leena Thomas")
        modal.get_by_label("Priority").select_option("URGENT")
        modal.get_by_label("Instructions").fill("Synthetic care assignment")
        button(modal, "Assign nurse task").click()
        expect(doctor.get_by_text("Task assigned.", exact=True)).to_be_visible()
        assigned_item = doctor.locator("li").filter(has_text="Synthetic care assignment")
        button(assigned_item, "Reassign task").click()
        modal = doctor.get_by_role("dialog", name="Reassign nurse task")
        modal.get_by_label("Assigned nurse").select_option(label="Alternate Nurse")
        button(modal, "Reassign nurse task").click()
        expect(doctor.get_by_text("Task reassigned.", exact=True)).to_be_visible()
        doctor.get_by_label("Conversation").select_option(label="Leena Thomas")
        doctor.get_by_label("Message", exact=True).fill("Synthetic doctor message")
        button(doctor, "Send message").click()
        expect(doctor.get_by_text("Synthetic doctor message", exact=True)).to_be_visible()

        nurse = for_role("NURSE")
        visit(nurse, task_page)
        button(nurse, "Record vitals").click()
        modal = nurse.get_by_role("dialog", name="Record vitals")
        modal.get_by_label("Respiratory rate (breaths/min)").fill("16")
        modal.get_by_label("Blood glucose (mg/dL)").fill("100.5")
        button(modal, "Save vitals").click()
        expect(nurse.get_by_text("Vitals recorded.", exact=True)).to_be_visible()
        expect(nurse.get_by_text("100.5 mg/dL", exact=True)).to_be_visible()
        button(nurse, "Show encounter care").click()
        button(nurse, "Mark vitals ready").click()
        button(nurse.get_by_role("dialog", name="Mark vitals ready"), "Confirm").click()
        expect(nurse.get_by_text("Vitals ready", exact=True)).to_be_visible()
        expect(nurse.get_by_text("Synthetic doctor message", exact=True)).to_be_visible()
        button(nurse, "Mark as read (1 unread)").click()
        expect(nurse.get_by_text("Messages marked as read.", exact=True)).to_be_visible()
        nurse.get_by_label("Message", exact=True).fill("Synthetic nurse reply")
        button(nurse, "Send message").click()
        expect(nurse.get_by_text("Synthetic nurse reply", exact=True)).to_be_visible()
        button(nurse, "Update task").click()
        modal = nurse.get_by_role("dialog", name="Update care task")
        modal.get_by_label("Task status").select_option("COMPLETED")
        modal.get_by_label("Add a care observation (optional)").fill("Synthetic observations")
        button(modal, "Save task update").click()
        expect(nurse.get_by_text("Task completed.", exact=True)).to_be_visible()

        visit(doctor, f"/workspace/doctor/templates?{org}")
        button(doctor, "New template").click()
        modal = doctor.get_by_role("dialog", name="Create prescription template")
        modal.get_by_label("Template name").fill("Synthetic template")
        modal.get_by_label("Medicine name").fill("Synthetic medication")
        modal.get_by_label("Dosage").fill("Synthetic dose")
        modal.get_by_label("Frequency").fill("Synthetic frequency")
        button(modal, "Save template").click()
        expect(doctor.get_by_text("Prescription template saved.", exact=True)).to_be_visible()
        button(doctor, "Edit").click()
        modal = doctor.get_by_role("dialog", name="Edit template")
        modal.get_by_label("Template name").fill("Revised synthetic template")
        button(modal, "Save template").click()
        expect(doctor.get_by_text("Revised synthetic template", exact=True)).to_be_visible()

        visit(doctor, encounter)
        expect(heading(doctor, "Encounter workspace")).to_be_visible()
        button(doctor, "Review task").click()
        modal = doctor.get_by_role("dialog", name="Review completed task")
        expect(modal.get_by_text("Synthetic observations")).to_be_visible()
        modal.get_by_label("Review notes (optional)").fill("Synthetic review")
        button(modal, "Review completed task").click()
        expect(doctor.get_by_text("Task review recorded.", exact=True)).to_be_visible()
        button(doctor, "Start consultation").click()
        button(doctor.get_by_role("dialog", name="Start consultation"), "Confirm").click()
        expect(doctor.get_by_text("In consultation", exact=True)).to_be_visible()

        draft = doctor.locator("section").filter(has=heading(doctor, "Consultation draft"))
        draft.get_by_label("Symptoms", exact=True).fill("Synthetic draft symptoms")
        draft.get_by_label("Diagnosis", exact=True).fill("Synthetic draft diagnosis")
        draft.get_by_label("Treatment plan", exact=True).fill("Synthetic treatment plan")
        expect(draft.get_by_text("Draft saved", exact=False)).to_be_visible()
        assert not apis["DOCTOR"].executor.submit(ConsultationNote.objects.filter(appointment=appointment).exists).result()
        doctor.reload()
        expect(heading(doctor, "Encounter workspace")).to_be_visible(timeout=15000)
        expect(doctor.get_by_role("textbox", name="Symptoms", exact=True)).to_have_value("Synthetic draft symptoms")
        stores = doctor.evaluate("JSON.stringify({...localStorage, ...sessionStorage})")
        assert "Synthetic draft symptoms" not in stores
        assert apis["DOCTOR"].executor.submit(Prescription.objects.filter(appointment=appointment).count).result() == 0
        button(doctor, "Issue prescription").click()
        modal = doctor.get_by_role("dialog", name="Issue digital prescription")
        modal.get_by_label("Personal template").select_option(label="Revised synthetic template")
        button(modal, "Load into draft").click()
        expect(modal.get_by_label("Dosage")).to_have_value("Synthetic dose")
        assert apis["DOCTOR"].executor.submit(Prescription.objects.filter(appointment=appointment).count).result() == 0
        modal.get_by_label("Diagnosis").fill("Synthetic reviewed diagnosis")
        button(modal, "Issue prescription").click()
        expect(doctor.get_by_text("Digital prescription issued.", exact=True)).to_be_visible()
        button(doctor, "Authorize prescribed medication").click()
        modal = doctor.get_by_role("dialog", name="Authorize prescribed medication")
        modal.get_by_label("Issued prescription item").select_option(index=1)
        expect(modal.get_by_text("Synthetic dose")).to_be_visible()
        modal.get_by_label("Authorized route").fill("Synthetic route")
        button(modal, "Confirm medication order").click()
        expect(doctor.get_by_text("Administration order authorized.", exact=True)).to_be_visible()

        button(nurse, "Refresh medication orders").click()
        expect(nurse.get_by_text("Synthetic dose", exact=True)).to_be_visible()
        expect(button(nurse, "Authorize prescribed medication")).to_have_count(0)
        button(nurse, "Record administration").click()
        modal = nurse.get_by_role("dialog", name="Record medication administration")
        modal.get_by_label("Actual administration time").fill("2026-12-15T09:20")
        modal.get_by_label("UTC offset", exact=False).fill("+05:30")
        modal.get_by_label("Observations (optional)").fill("Synthetic administration observation")
        button(modal, "Confirm administration record").click()
        expect(nurse.get_by_text("Administration recorded.", exact=True)).to_be_visible()
        expect(nurse.get_by_text("Synthetic administration observation", exact=True)).to_be_visible()

        doctor.get_by_label("Recommended date").fill("2027-01-04")
        doctor.get_by_label("Follow-up instructions (optional)").fill("Synthetic follow-up")
        button(doctor, "Save recommendation").click()
        expect(doctor.get_by_text("Follow-up recommendation saved for the patient.", exact=True)).to_be_visible()
        visit(patient_page, follow_path)
        expect(patient_page.get_by_text("Synthetic follow-up", exact=True)).to_be_visible()
        follow_booking = patient_page.get_by_role("link", name="Find a follow-up appointment")
        expect(follow_booking).to_have_attribute("href", f"/book/{data.doctor.pk}?organization={data.first.pk}&date=2027-01-04")
        follow_booking.click()
        expect(heading(patient_page, "Book an appointment")).to_be_visible()
        expect(patient_page.get_by_label("Appointment date", exact=True)).to_have_value("2027-01-04")
        visit(patient_page, "/workspace/patient/notifications")
        expect(patient_page.get_by_text("Follow-up recommendation", exact=True)).to_be_visible()
        button(patient_page, "Mark all listed and earlier as read").click()
        expect(patient_page.get_by_text("0 unread", exact=True)).to_be_visible()

        button(doctor, "Show Health Vault").click()
        expect(heading(doctor, "Shared Health Vault")).to_be_visible()
        expect(doctor.get_by_text("Vault access restricted", exact=True)).to_be_visible()
        button(doctor, "Hide Health Vault").click()
        apis["DOCTOR"].executor.submit(
            DoctorAccessPermission.objects.create, patient=patient, doctor=data.doctor,
            organization=data.first, scope="REPORTS_ONLY",
        ).result()
        button(doctor, "Show Health Vault").click()
        expect(doctor.get_by_text("Synthetic Vault report", exact=True)).to_be_visible()
        button(doctor, "Hide Health Vault").click()
        button(doctor, "Complete consultation").click()
        modal = doctor.get_by_role("dialog", name="Complete consultation?")
        button(modal, "Finalize note and complete").click()
        expect(doctor.get_by_text("Consultation finalized.", exact=False)).to_be_visible()
        assert apis["DOCTOR"].executor.submit(ConsultationNote.objects.filter(appointment=appointment).count).result() == 1
        assert apis["DOCTOR"].executor.submit(Appointment.objects.get, pk=appointment.pk).result().status == "COMPLETED"
        for page, name, width in ((doctor, "encounter-desktop", 1440), (doctor, "encounter-mobile", 390),
                                  (nurse, "nurse-care-mobile", 390)):
            page.set_viewport_size({"width": width, "height": 960 if width == 1440 else 844})
            page.evaluate("window.scrollTo(0, 0)")
            assert_layout(page)
            assert_accessible_controls(page)
            page.screenshot(path=output / f"{name}.png", animations="disabled")

        visit(doctor, f"/workspace/doctor/templates?{org}")
        button(doctor, "Remove").click()
        button(doctor.get_by_role("dialog", name="Remove prescription template?"), "Remove template").click()
        expect(doctor.get_by_text("Prescription template removed.", exact=True)).to_be_visible()
        assert not any(api.errors for api in apis.values()), {role: api.errors for role, api in apis.items()}
        key_paths = {"GET /api/doctor/queue/", f"GET /api/encounters/{appointment.pk}/workspace/",
                     f"PUT /api/encounters/{appointment.pk}/draft/", "GET /api/notifications/"}
        measured = {}
        for path in sorted(key_paths):
            calls = [call for api in apis.values() for call in api.requests[path]]
            measured[path] = {"calls": len(calls), "median_ms": round(statistics.median(ms for _, ms in calls), 1),
                              "max_queries": max(count for count, _ in calls)}
        print(json.dumps(measured, indent=2))
        print("Connected browser workflows passed for patient, doctor and nurse; three responsive captures.")
    finally:
        for context in contexts:
            context.close()
        for api in apis.values():
            api.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--cluster", required=True, type=Path)
    parser.add_argument("--dist", type=Path, default=ROOT / "frontend" / "dist")
    parser.add_argument("--output", type=Path, default=ROOT / "reports" / "phase-6ab" / "screenshots")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "backend"))
    import django
    from django.conf import settings
    from django.db import connection
    from django.test.utils import setup_databases, teardown_databases

    django.setup()
    assert connection.vendor == "postgresql" and connection.settings_dict["HOST"] == "127.0.0.1"
    assert settings.SUPABASE_URL == "https://auth.mediqo.test"
    with connection.cursor() as cursor:
        cursor.execute("SHOW data_directory")
        assert Path(cursor.fetchone()[0]).resolve() == args.cluster.resolve()
    settings.DATABASES["default"]["TEST"]["NAME"] = f"test_mediqo_care_browser_{uuid4().hex[:8]}"
    databases = setup_databases(verbosity=0, interactive=False)
    try:
        args.output.mkdir(parents=True, exist_ok=True)
        with patch("django.utils.timezone.now", return_value=datetime(2026, 12, 15, 4, 0, tzinfo=utc.utc)):
            data = seed()
            from core.models import Appointment, CareTask, MedicalDocument, NurseProfile, OrganizationMembership, User
            from core.vault_services import generate_vault_storage_path

            Appointment.objects.filter(status="CONFIRMED").update(
                start_time=time(10), end_time=time(10, 30), schedule_timezone="Asia/Kolkata",
            )
            data.first.scheduling_timezone = "Asia/Kolkata"
            data.first.save(update_fields=["scheduling_timezone"])
            appointment = Appointment.objects.get(status="CONFIRMED")
            original_task = CareTask.objects.get(appointment=appointment)
            alternate = User.objects.create_user(
                username="alternate-nurse", first_name="Alternate", last_name="Nurse",
                email="alternate-nurse@example.test", role="NURSE", supabase_uid=uuid4(),
            )
            NurseProfile.objects.create(
                user=alternate, qualification="Synthetic", license_number="SYNTHETIC-NURSE", is_verified=True,
            )
            OrganizationMembership.objects.create(user=alternate, organization=data.first, role="NURSE")
            patient = data.users["PATIENT"]
            MedicalDocument.objects.create(
                patient=patient, uploaded_by=patient, title="Synthetic Vault report", category="LAB_REPORT",
                storage_path=generate_vault_storage_path(str(patient.supabase_uid), ".pdf"),
                file_name="synthetic.pdf", file_type="application/pdf", file_size=40,
            )
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=args.browser)
                run(browser, data, args.dist, args.output, appointment, original_task)
                browser.close()
    finally:
        teardown_databases(databases, verbosity=0)


if __name__ == "__main__":
    main()
