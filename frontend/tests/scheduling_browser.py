"""Exercise scheduling in Chromium through Django and a disposable local PostgreSQL database."""

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright

from sprint_browser import ORIGIN, ROOT, BrowserAPI, assert_accessible_controls, assert_layout, open_page, seed


ZONE = "Asia/Kolkata"


def schedule_url(organization):
    return f"{ORIGIN}/workspace/doctor/availability?organization={organization.pk}"


def configure_timezone(browser, data, dist):
    admin = BrowserAPI(data, dist, "ORGANIZATION_ADMIN")
    try:
        context, page = open_page(browser, admin, "ORGANIZATION_ADMIN")
        page.goto(f"{ORIGIN}/workspace/organization/profile?organization={data.first.pk}")
        zone = page.get_by_label("Scheduling time zone")
        expect(zone).to_have_value("UTC")
        zone.fill(ZONE)
        page.get_by_role("button", name="Save and publish").click()
        expect(page.get_by_text("Public profile updated.")).to_be_visible()
        page.reload()
        expect(zone).to_have_value(ZONE)
        assert not admin.errors, admin.errors
        context.close()
    finally:
        admin.close()


def configure_schedule(page, data, closed_date):
    page.goto(schedule_url(data.first))
    expect(page.get_by_role("heading", name="Weekly availability")).to_be_visible()
    page.get_by_role("button", name="Edit", exact=True).click()
    dialog = page.get_by_role("dialog", name="Edit availability")
    dialog.get_by_label("Slot length (minutes)").fill("30")
    dialog.get_by_role("button", name="Add break").click()
    dialog.get_by_label("Break 1 start").fill("10:00")
    dialog.get_by_label("Break 1 end").fill("09:45")
    dialog.get_by_role("button", name="Save availability").click()
    expect(dialog.get_by_role("alert")).to_contain_text("within these working hours")
    dialog.get_by_label("Break 1 end").fill("10:30")
    dialog.get_by_role("button", name="Save availability").click()
    expect(page.get_by_text("Availability saved.")).to_be_visible()
    expect(page.get_by_text("Break 10:00 am–10:30 am")).to_be_visible()

    page.get_by_role("button", name="Add exception").click()
    dialog = page.get_by_role("dialog", name="Add availability exception")
    dialog.get_by_label("First date").fill(closed_date)
    dialog.get_by_label("Reason (optional)").fill("Synthetic leave")
    dialog.get_by_role("button", name="Save exception").click()
    expect(page.get_by_text("Availability exception added.")).to_be_visible()
    expect(page.get_by_text("Synthetic leave", exact=True)).to_be_visible()

    page.goto(schedule_url(data.second))
    expect(page.get_by_text("No availability has been added for this organization")).to_be_visible()
    expect(page.get_by_text("No availability exceptions", exact=True)).to_be_visible()


def claim_first_slot(data, day):
    from core.models import Appointment, User

    alternate = User.objects.create_user(
        username="scheduling-competitor", email="scheduling-competitor@example.test", role="PATIENT", supabase_uid=uuid4(),
    )
    start = datetime.fromisoformat(f"{day}T09:00:00").replace(tzinfo=ZoneInfo(ZONE))
    end = start + timedelta(minutes=30)
    Appointment.objects.create(
        doctor=data.doctor, organization=data.first, patient=alternate, appointment_date=start.date(),
        start_time=start.time(), end_time=end.time(), scheduled_start=start, scheduled_end=end, schedule_timezone=ZONE,
        status="PENDING", patient_name="Synthetic slot holder", patient_age=36, patient_gender="OTHER",
        patient_phone="0123456789", reason_for_visit="Synthetic competing booking",
    )


def book_and_reschedule(page, api, data, day, closed_date, output):
    from core.models import Appointment

    page.goto(f"{ORIGIN}/book/{data.doctor.pk}")
    facility = page.get_by_label("Hospital or clinic")
    appointment_date = page.get_by_label("Appointment date")
    facility.select_option(str(data.second.pk))
    appointment_date.fill(day)
    expect(page.get_by_text("No available times for this date.", exact=False)).to_be_visible()
    facility.select_option(str(data.first.pk))
    appointment_date.fill(closed_date)
    expect(page.get_by_text("No available times for this date.", exact=False)).to_be_visible()
    appointment_date.fill(day)
    expect(page.get_by_text(f"Facility time · {ZONE}")).to_be_visible()
    expect(page.get_by_role("radio", name="10:00 am", exact=True)).to_have_count(0)
    page.get_by_role("radio", name="9:00 am", exact=True).check()
    page.get_by_label("Patient name").fill("Scheduling Test Patient")
    page.get_by_label("Age", exact=True).fill("35")
    page.get_by_label("Gender").select_option("OTHER")
    page.get_by_label("Phone number").fill("0123456789")
    page.get_by_label("Reason for visit").fill("Synthetic scheduling visit")
    submit = page.get_by_role("button", name="Request appointment", exact=True)

    api.executor.submit(claim_first_slot, data, day).result()
    submit.click()
    expect(page.get_by_role("alert")).to_contain_text("no longer available")
    expect(page.get_by_role("radio", name="9:00 am Booked")).to_be_disabled()
    expect(page.get_by_label("Patient name")).to_have_value("Scheduling Test Patient")
    page.get_by_role("radio", name="9:30 am", exact=True).check()
    capture_widths(page, output, "booking")
    submit.click()
    expect(page.get_by_role("heading", name="Appointment requested")).to_be_visible()
    page.get_by_role("button", name="View appointments").click()
    card = page.locator(".patient-appointment").filter(has_text="Pending approval")
    appointment = api.executor.submit(Appointment.objects.get, patient_name="Scheduling Test Patient").result()
    expect(card.filter(has_text="9:30 am").get_by_role("button")).to_be_visible()
    page.goto(f"{ORIGIN}/workspace/patient/appointments?appointment={appointment.pk}")
    page.get_by_role("button", name="Reschedule", exact=True).click()
    dialog = page.get_by_role("dialog", name="Reschedule appointment")
    expect(dialog.get_by_role("radio", name="9:30 am Current time")).to_be_disabled()
    dialog.get_by_role("radio", name="10:30 am", exact=True).check()
    dialog.get_by_role("button", name="Confirm reschedule").click()
    expect(page.get_by_text("Appointment rescheduled to", exact=False)).to_be_visible()
    api.executor.submit(appointment.refresh_from_db).result()
    assert appointment.start_time.strftime("%H:%M") == "10:30"
    assert appointment.status == "PENDING" and appointment.schedule_timezone == ZONE
    return appointment


def accept_from_calendar(page, api, data, day, appointment, output):
    page.goto(schedule_url(data.first))
    page.get_by_label("Calendar date").fill(day)
    calendar = page.locator(".schedule-calendar")
    expect(calendar.locator(".schedule-calendar-day")).to_have_count(7)
    visit = calendar.get_by_role("link", name="Scheduling Test Patient", exact=False)
    expect(visit).to_contain_text("Pending")
    capture_widths(page, output, "calendar-week")
    page.get_by_role("button", name="Day", exact=True).click()
    expect(calendar.locator(".schedule-calendar-day")).to_have_count(1)
    expect(visit).to_contain_text("10:30 am")
    capture_widths(page, output, "calendar-day")
    visit.click()
    dialog = page.get_by_role("dialog", name="Appointment details")
    dialog.get_by_role("button", name="Accept request", exact=True).click()
    page.get_by_role("button", name="Confirm accept request", exact=True).click()
    expect(page.get_by_text("Appointment status updated to confirmed.")).to_be_visible()
    api.executor.submit(appointment.refresh_from_db).result()
    assert appointment.status == "CONFIRMED"

    page.goto(schedule_url(data.first))
    page.get_by_label("Calendar date").fill(day)
    expect(visit).to_contain_text("Confirmed")
    page.goto(schedule_url(data.second))
    page.get_by_label("Calendar date").fill(day)
    expect(calendar.locator(".schedule-calendar-day")).to_have_count(7)
    expect(visit).to_have_count(0)


def cancel_and_check_history(page, api, appointment):
    page.goto(f"{ORIGIN}/workspace/patient/appointments?appointment={appointment.pk}")
    page.get_by_role("button", name="Cancel appointment").click()
    page.get_by_role("button", name="Confirm cancellation").click()
    expect(page.get_by_text("Your appointment was cancelled.")).to_be_visible()
    expect(page.get_by_text("No appointments in this view", exact=True)).to_be_visible()
    page.get_by_role("link", name="Previous", exact=True).click()
    expect(page.locator(".patient-appointment").filter(has_text="10:30 am").get_by_text("Cancelled", exact=True)).to_be_visible()
    api.executor.submit(appointment.refresh_from_db).result()
    assert appointment.status == "CANCELLED"


def capture_widths(page, output, name):
    for width in (390, 768, 1440):
        page.set_viewport_size({"width": width, "height": 960})
        assert_layout(page)
        assert_accessible_controls(page)
        if output is not None and width != 768:
            page.screenshot(path=output / f"{name}-{width}.png", full_page=True)


def run(browser, dist, output, data, local_today):
    configure_timezone(browser, data, dist)
    target = local_today + timedelta(days=14 - local_today.weekday())
    day, closed_date = target.isoformat(), (target + timedelta(days=7)).isoformat()

    doctor = BrowserAPI(data, dist, "DOCTOR")
    patient = BrowserAPI(data, dist, "PATIENT")
    try:
        doctor_context, doctor_page = open_page(browser, doctor, "DOCTOR")
        configure_schedule(doctor_page, data, closed_date)
        patient_context, patient_page = open_page(browser, patient, "PATIENT")
        appointment = book_and_reschedule(patient_page, patient, data, day, closed_date, output)
        accept_from_calendar(doctor_page, doctor, data, day, appointment, output)
        cancel_and_check_history(patient_page, patient, appointment)
        assert not doctor.errors and not patient.errors, (doctor.errors, patient.errors)
        doctor_context.close()
        patient_context.close()
    finally:
        doctor.close()
        patient.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--cluster", type=Path, required=True)
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "backend"))

    import django
    from django.conf import settings
    from django.db import connection
    from django.test.utils import setup_databases, teardown_databases
    from django.utils import timezone

    django.setup()
    from core.models import Appointment

    assert connection.vendor == "postgresql" and connection.settings_dict["HOST"] == "127.0.0.1"
    assert settings.SUPABASE_URL == "https://auth.mediqo.test"
    with connection.cursor() as cursor:
        cursor.execute("SHOW data_directory")
        assert Path(cursor.fetchone()[0]).resolve() == args.cluster.resolve()
    settings.DATABASES["default"]["TEST"]["NAME"] = f"test_mediqo_scheduling_{uuid4().hex[:12]}"
    databases = setup_databases(verbosity=0, interactive=False)
    try:
        data = seed()
        local_today = timezone.now().astimezone(ZoneInfo(ZONE)).date()
        Appointment.objects.update(appointment_date=local_today - timedelta(days=2))
        if args.output:
            args.output.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=args.browser)
            run(browser, args.dist, args.output, data, local_today)
            browser.close()
        print("Scheduling flows passed against PostgreSQL. Booking, calendar week, and calendar day passed at 390, 768 and 1440 px.")
    finally:
        teardown_databases(databases, verbosity=0)


if __name__ == "__main__":
    main()
