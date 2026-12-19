from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from threading import Barrier
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.db import connection, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Appointment, AuditLog, DoctorAvailability, DoctorProfile, Organization, OrganizationMembership, User
from .queue_models import EncounterQueue, InAppNotification


class SchedulingFixtures:
    def setUp(self):
        self.client = APIClient()
        self.day = timezone.localdate() + timedelta(days=7)
        self.patient = self.account("patient", User.Role.PATIENT)
        self.other_patient = self.account("other-patient", User.Role.PATIENT)
        self.admin = self.account("admin", User.Role.ORGANIZATION_ADMIN)
        self.east = self.organization("East", "Asia/Kolkata")
        self.west = self.organization("West", "UTC")
        OrganizationMembership.objects.create(user=self.admin, organization=self.east, role=self.admin.role)
        self.doctor = self.profile("doctor", self.east, self.west)
        self.other_doctor = self.profile("other-doctor", self.west)
        self.shift(self.doctor, self.east, time(9), time(12), breaks=[{"start_time": "10:00", "end_time": "10:15"}])
        self.shift(self.doctor, self.west, time(3, 45), time(7))
        self.shift(self.other_doctor, self.west, time(3, 45), time(7))
        auth = patch("core.views.get_supabase_user", side_effect=lambda token: SimpleNamespace(id=token))
        auth.start()
        self.addCleanup(auth.stop)

    @staticmethod
    def account(name, role):
        return User.objects.create_user(username=name, email=f"{name}@example.test", supabase_uid=uuid4(), role=role)

    def organization(self, name, zone):
        return Organization.objects.create(
            name=name, organization_type=Organization.OrganizationType.HOSPITAL, registration_number=name,
            email=f"{name}@example.test", verification_status=Organization.VerificationStatus.APPROVED,
            scheduling_timezone=zone, created_by=self.admin,
        )

    def profile(self, name, *organizations):
        user = self.account(name, User.Role.DOCTOR)
        doctor = DoctorProfile.objects.create(
            user=user, qualification="Synthetic", specialization="General", license_number=name, is_verified=True,
        )
        for organization in organizations:
            OrganizationMembership.objects.create(user=user, organization=organization, role=user.role)
        return doctor

    def shift(self, doctor, organization, start, end, *, day=None, breaks=()):
        return DoctorAvailability.objects.create(
            doctor=doctor, organization=organization, weekday=(day or self.day).weekday(),
            start_time=start, end_time=end, slot_duration_minutes=30, breaks=list(breaks),
        )

    @staticmethod
    def headers(user):
        return {"HTTP_AUTHORIZATION": f"Bearer {user.supabase_uid}"}

    def book(self, patient, doctor, organization, start, *, client=None, day=None, **data):
        return (client or self.client).post("/api/appointments/book/", {
            "doctor_id": doctor.pk, "organization_id": organization.pk,
            "appointment_date": (day or self.day).isoformat(), "start_time": start, "visit_type": "HOSPITAL",
            "patient_age": 30, "patient_name": "Synthetic Patient", "patient_gender": "Other",
            "patient_phone": "0000000000", "reason_for_visit": "Synthetic appointment", **data,
        }, format="json", **self.headers(patient))

    def slots(self, doctor, organization, *, day=None, patient=None):
        url = "/api/patient/availability/" if patient else "/api/public/availability/"
        return self.client.get(url, {
            "doctor_id": doctor.pk, "organization_id": organization.pk, "date": (day or self.day).isoformat(),
        }, **(self.headers(patient) if patient else {}))


class SchedulingTests(SchedulingFixtures, TestCase):
    def test_breaks_special_hours_leave_and_daylight_saving(self):
        response = self.slots(self.doctor, self.east)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["timezone"], "Asia/Kolkata")
        self.assertEqual([slot["start_time"] for slot in response.data["available_slots"]],
                         ["09:00", "09:30", "10:15", "10:45", "11:15"])
        self.assertEqual(response.data["slots"][0]["scheduled_start"], f"{self.day}T03:30:00+00:00")

        path = "/api/doctor/availability/exceptions/"
        headers = self.headers(self.doctor.user)
        day = self.day.isoformat()
        scope = {"organization_id": self.east.pk, "date": day}
        special = self.client.post(path, {
            **scope, "kind": "AVAILABLE", "start_time": "15:00", "end_time": "16:00", "slot_duration_minutes": 20,
        }, format="json", **headers)
        self.assertEqual(special.status_code, 201, special.data)
        self.assertEqual([slot["start_time"] for slot in self.slots(self.doctor, self.east).data["available_slots"]],
                         ["15:00", "15:20", "15:40"])
        leave = self.client.post(path, {
            **scope, "kind": "UNAVAILABLE", "end_date": (self.day + timedelta(days=3)).isoformat(),
        }, format="json", **headers)
        self.assertEqual(leave.status_code, 201, leave.data)
        self.assertEqual(self.slots(self.doctor, self.east).data["total_slots"], 0)
        self.assertGreater(self.slots(self.doctor, self.west).data["total_slots"], 0)

        self.west.scheduling_timezone = "America/New_York"
        self.west.save(update_fields=["scheduling_timezone"])
        spring = date(2040, 3, 11)
        self.shift(self.doctor, self.west, time(1), time(4), day=spring)
        with patch("core.scheduling.timezone.now", return_value=datetime(2040, 3, 10, tzinfo=UTC)):
            response = self.slots(self.doctor, self.west, day=spring)
        self.assertEqual([slot["start_time"] for slot in response.data["available_slots"]],
                         ["01:00", "03:00", "03:30"])

    def test_lifecycle_timezones_audit_notifications_and_queue_reset(self):
        booked = self.book(self.patient, self.doctor, self.east, "09:00")
        self.assertEqual(booked.status_code, 201, booked.data)
        appointment_id = booked.data["appointment"]["id"]
        doctor_headers = self.headers(self.doctor.user)
        patient_headers = self.headers(self.patient)
        decision = self.client.post(f"/api/doctor/appointments/{appointment_id}/decision/", {
            "action": "ACCEPT", "organization_id": self.east.pk,
        }, format="json", **doctor_headers)
        self.assertEqual(decision.status_code, 200, decision.data)

        appointment = Appointment.objects.get(pk=appointment_id)
        EncounterQueue.objects.create(appointment=appointment, state=EncounterQueue.State.WAITING, version=2)
        reschedule_path = f"/api/patient/appointments/{appointment_id}/reschedule/"
        updated = self.client.post(reschedule_path, {"new_date": str(self.day), "new_time": "10:15"},
                                   format="json", **patient_headers)
        self.assertEqual(updated.status_code, 200, updated.data)
        appointment.refresh_from_db()
        queue = EncounterQueue.objects.get(appointment=appointment)
        self.assertEqual((queue.state, queue.version), (EncounterQueue.State.SCHEDULED, 3))
        self.assertEqual(appointment.scheduled_start.isoformat(), f"{self.day}T04:45:00+00:00")
        replayed = self.client.post(reschedule_path, {"new_date": str(self.day), "new_time": "10:15"},
                                    format="json", **patient_headers)
        self.assertEqual(replayed.status_code, 200, replayed.data)
        queue.refresh_from_db()
        self.assertEqual(queue.version, 3)

        # Changing the organization's time zone leaves an existing booking's instant and wall time intact.
        settings = f"/api/organization/{self.east.pk}/profile/"
        invalid = self.client.patch(settings, {"scheduling_timezone": "Unsupported/Zone"},
                                    format="json", **self.headers(self.admin))
        self.assertEqual(invalid.status_code, 400, invalid.data)
        saved = self.client.patch(settings, {"scheduling_timezone": "UTC"},
                                  format="json", **self.headers(self.admin))
        self.assertEqual(saved.status_code, 200, saved.data)
        appointments = self.client.get("/api/patient/appointments/?status=UPCOMING", **patient_headers)
        self.assertEqual(appointments.data["appointments"][0]["timezone"], "Asia/Kolkata")
        self.assertEqual(appointments.data["appointments"][0]["scheduled_start"], appointment.scheduled_start.isoformat())
        for period in ("day", "week"):
            calendar = self.client.get("/api/doctor/calendar/", {
                "organization_id": self.east.pk, "date": str(self.day), "range": period,
            }, **doctor_headers)
            self.assertEqual(calendar.status_code, 200, calendar.data)
            self.assertEqual(calendar.data["timezone"], "UTC")
            self.assertEqual([item["id"] for item in calendar.data["appointments"]], [appointment_id])
        other_organization = self.client.get("/api/doctor/calendar/", {
            "organization_id": self.west.pk, "date": str(self.day), "range": "week",
        }, **doctor_headers)
        self.assertEqual(other_organization.data["appointments"], [])

        cancel_path = f"/api/patient/appointments/{appointment_id}/cancel/"
        queue.state = EncounterQueue.State.IN_CONSULTATION
        queue.save(update_fields=["state"])
        self.assertEqual(self.client.post(cancel_path, {}, format="json", **patient_headers).status_code, 409)
        queue.state = EncounterQueue.State.SCHEDULED
        queue.save(update_fields=["state"])
        cancelled = self.client.post(cancel_path, {}, format="json", **patient_headers)
        self.assertEqual(cancelled.status_code, 200, cancelled.data)
        status = self.client.get(f"/api/appointments/{appointment_id}/queue/", **patient_headers)
        self.assertEqual(status.data["queue"]["state"], "CANCELLED")
        self.assertCountEqual(InAppNotification.objects.filter(subject_id=appointment_id).values_list("kind", "recipient_id"), [
            ("APPOINTMENT_CONFIRMED", self.patient.pk), ("APPOINTMENT_CANCELLED", self.doctor.user_id),
            ("APPOINTMENT_RESCHEDULED", self.patient.pk), ("APPOINTMENT_RESCHEDULED", self.doctor.user_id),
        ])
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.APPOINTMENT_RESCHEDULE).count(), 1)
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.APPOINTMENT_CANCEL).count(), 1)

    def test_slot_revalidation_rejects_elapsed_stale_and_overlapping_instants(self):
        stale = self.book(self.patient, self.doctor, self.east, "09:00", scheduled_start=f"{self.day}T09:00:00Z")
        self.assertEqual(stale.status_code, 409, stale.data)
        with patch("core.scheduling.timezone.now", return_value=datetime.combine(self.day, time(3, 45), UTC)):
            response = self.slots(self.doctor, self.east)
            self.assertEqual(response.data["slots"][0]["status"], "PAST")
            elapsed = self.book(self.patient, self.doctor, self.east, "09:00")
            self.assertEqual(elapsed.status_code, 400, elapsed.data)

        legacy = Appointment.objects.create(
            patient=self.patient, doctor=self.doctor, organization=self.east, appointment_date=self.day,
            start_time=time(9), end_time=time(9, 30), schedule_timezone="Asia/Kolkata",
            patient_name="Synthetic patient", patient_age=30, patient_gender="Other", patient_phone="0000000000",
            reason_for_visit="Synthetic appointment", status=Appointment.Status.CONFIRMED,
        )
        doctor_conflict = self.book(self.other_patient, self.doctor, self.west, "03:45")
        self.assertEqual(doctor_conflict.status_code, 409, doctor_conflict.data)
        self.assertIn("already booked", doctor_conflict.data["error"])
        patient_conflict = self.book(self.patient, self.other_doctor, self.west, "03:45")
        self.assertEqual(patient_conflict.status_code, 409, patient_conflict.data)
        self.assertIn("already have an appointment", patient_conflict.data["error"])
        private_slots = self.slots(self.other_doctor, self.west, patient=self.patient)
        public_slots = self.slots(self.other_doctor, self.west)
        self.assertEqual(private_slots.data["slots"][0]["status"], "PATIENT_CONFLICT")
        self.assertEqual(public_slots.data["slots"][0]["status"], "AVAILABLE")
        cancelled = self.client.post(f"/api/patient/appointments/{legacy.pk}/cancel/", {},
                                     format="json", **self.headers(self.patient))
        self.assertEqual(cancelled.status_code, 200, cancelled.data)
        self.assertEqual(self.book(self.patient, self.doctor, self.west, "03:45").status_code, 201)


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row locks")
class ConcurrentSchedulingTests(SchedulingFixtures, TransactionTestCase):
    def concurrent_booking(self, second_patient, second_doctor):
        ready = Barrier(2, timeout=10)

        def submit(arguments):
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET statement_timeout = '15s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    session = cursor.fetchone()[0]
                ready.wait()
                response = self.book(*arguments, client=APIClient())
                return session, response.status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(submit, [
                (self.patient, self.doctor, self.east, "09:00"),
                (second_patient, second_doctor, self.west, "03:45"),
            ]))
        self.assertEqual(len({session for session, _ in results}), 2)
        self.assertEqual(sorted(status for _, status in results), [201, 409])
        self.assertEqual(Appointment.objects.count(), 1)

    def test_separate_patients_cannot_concurrently_book_overlapping_doctor_slots(self):
        self.concurrent_booking(self.other_patient, self.doctor)

    def test_patient_cannot_concurrently_book_overlapping_slots_with_separate_doctors(self):
        self.concurrent_booking(self.patient, self.other_doctor)
