from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timezone
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.db import connections, transaction
from django.test import TransactionTestCase
from rest_framework.test import APIClient

from .models import (
    Appointment, AuditLog, CareTask, ConsultationDraft, DoctorProfile, NurseProfile, Organization,
    OrganizationMembership, PatientVitals, User,
)
from .notifications import notify
from .queue_models import EncounterQueue, InAppNotification


class QueueWorkflowTests(TransactionTestCase):
    def setUp(self):
        def user(name, role):
            return User.objects.create_user(
                username=name, email=f"{name}@example.test", role=role, supabase_uid=uuid4(),
            )

        self.patient = user("queue-patient", User.Role.PATIENT)
        self.other = user("queue-other", User.Role.PATIENT)
        self.doctor_user = user("queue-doctor", User.Role.DOCTOR)
        self.nurse_user = user("queue-nurse", User.Role.NURSE)
        self.doctor = DoctorProfile.objects.create(
            user=self.doctor_user, specialization="Synthetic", qualification="Synthetic",
            license_number="queue-doctor", is_verified=True,
        )
        self.nurse = NurseProfile.objects.create(
            user=self.nurse_user, qualification="Synthetic", license_number="queue-nurse", is_verified=True,
        )
        self.organization = Organization.objects.create(
            name="Synthetic queue clinic", organization_type="CLINIC", registration_number="queue-clinic",
            email="queue-clinic@example.test", verification_status="APPROVED", scheduling_timezone="Asia/Kolkata",
            created_by=self.patient,
        )
        for member in (self.doctor_user, self.nurse_user):
            OrganizationMembership.objects.create(user=member, role=member.role, organization=self.organization)
        self.now = datetime(2026, 12, 15, 4, 0, tzinfo=timezone.utc)
        self.appointment = Appointment.objects.create(
            patient=self.patient, doctor=self.doctor, organization=self.organization,
            appointment_date=self.now.date(), start_time=time(10), end_time=time(10, 30),
            patient_name="Synthetic patient", patient_age=35, patient_gender="Other",
            patient_phone="0000000000", reason_for_visit="Synthetic", status=Appointment.Status.CONFIRMED,
            schedule_timezone=self.organization.scheduling_timezone,
        )
        self.queue_path = f"/api/appointments/{self.appointment.pk}/queue/"
        identities = {str(item.supabase_uid): item for item in (self.patient, self.other, self.doctor_user, self.nurse_user)}

        def authenticate(token):
            owner = identities.get(token)
            return SimpleNamespace(id=str(owner.supabase_uid), email=owner.email, user_metadata={}) if owner else None

        auth_patch = patch("core.views.get_supabase_user", side_effect=authenticate)
        now_patch = patch("django.utils.timezone.now", return_value=self.now)
        auth_patch.start()
        now_patch.start()
        self.addCleanup(auth_patch.stop)
        self.addCleanup(now_patch.stop)

    @staticmethod
    def actor_client(user):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {user.supabase_uid}")
        return client

    def transition(self, user, action, version, *, scoped=True):
        context = {"organization_id": self.organization.pk} if scoped else {}
        return self.actor_client(user).patch(
            self.queue_path, {"action": action, "expected_version": version, **context}, format="json",
        )

    def test_role_organization_and_assigned_nurse_transitions(self):
        self.assertEqual(self.transition(self.other, "CHECK_IN", 0).status_code, 404)
        self.assertEqual(self.transition(self.patient, "WAITING", 0).status_code, 403)
        self.assertEqual(self.transition(self.doctor_user, "CHECK_IN", 0, scoped=False).status_code, 400)
        self.assertEqual(self.transition(self.nurse_user, "WAITING", 0).status_code, 404)
        conflict = self.actor_client(self.doctor_user).patch(
            f"{self.queue_path}?organization_id={self.organization.pk + 1}",
            {"action": "CHECK_IN", "expected_version": 0, "organization_id": self.organization.pk}, format="json",
        )
        self.assertEqual(conflict.status_code, 400)
        checked_in = self.transition(self.patient, "CHECK_IN", 0)
        self.assertEqual(checked_in.status_code, 200, checked_in.data)
        self.assertEqual(checked_in.data["queue"]["state"], "CHECKED_IN")
        CareTask.objects.create(
            appointment=self.appointment, organization=self.organization, assigned_nurse=self.nurse,
            patient_name="Synthetic patient", task_description="Synthetic observation",
        )
        self.assertEqual(self.transition(self.nurse_user, "IN_CONSULTATION", 1).status_code, 403)
        self.assertEqual(self.transition(self.nurse_user, "VITALS_READY", 1).status_code, 409)
        self.assertEqual(self.transition(self.nurse_user, "WAITING", 1).status_code, 200)
        PatientVitals.objects.create(
            appointment=self.appointment, organization=self.organization, patient=self.patient,
            recorded_by=self.nurse_user, respiratory_rate=16,
        )
        self.assertEqual(self.transition(self.nurse_user, "VITALS_READY", 2).status_code, 200)
        consult = self.transition(self.doctor_user, "IN_CONSULTATION", 3)
        self.assertEqual(consult.data["queue"]["state"], "IN_CONSULTATION")
        self.assertEqual(consult.data["queue"]["version"], 4)
        self.assertEqual(AuditLog.objects.filter(action="QUEUE_TRANSITION").count(), 4)
        self.assertEqual(InAppNotification.objects.filter(kind="QUEUE_CHANGED").count(), 6)

    def test_doctor_can_start_without_a_nurse_and_day_listing_is_scoped(self):
        path = f"/api/doctor/queue/?organization_id={self.organization.pk}"
        listing = self.actor_client(self.doctor_user).get(path)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["timezone"], "Asia/Kolkata")
        self.assertEqual([row["appointment_id"] for row in listing.data["visits"]], [self.appointment.pk])
        self.assertEqual(self.actor_client(self.nurse_user).get(path).status_code, 403)
        self.assertEqual(self.transition(self.patient, "CHECK_IN", 0).status_code, 200)
        self.assertEqual(self.transition(self.doctor_user, "IN_CONSULTATION", 1).data["queue"]["state"], "IN_CONSULTATION")

    def test_no_show_only_after_visit_end_and_closes_appointment(self):
        self.assertEqual(self.transition(self.doctor_user, "NO_SHOW", 0).status_code, 409)
        with patch("django.utils.timezone.now", return_value=self.now.replace(hour=6)):
            result = self.transition(self.doctor_user, "NO_SHOW", 0)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["queue"]["state"], "NO_SHOW")
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, Appointment.Status.CANCELLED)
        self.assertEqual(self.transition(self.patient, "CHECK_IN", 1).status_code, 409)

    def test_no_show_cannot_close_an_encounter_with_a_consultation_draft(self):
        ConsultationDraft.objects.create(appointment=self.appointment, symptoms="Synthetic draft")
        with patch("django.utils.timezone.now", return_value=self.now.replace(hour=6)):
            result = self.transition(self.doctor_user, "NO_SHOW", 0)
        self.assertEqual(result.status_code, 409)
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, Appointment.Status.CONFIRMED)
        self.assertFalse(InAppNotification.objects.exists())

    def test_concurrent_check_in_has_one_transition_and_notification(self):
        barrier = Barrier(2, timeout=10)

        def check_in(actor):
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET statement_timeout = '15s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pid = cursor.fetchone()[0]
                barrier.wait()
                response = self.transition(actor, "CHECK_IN", 0)
                return pid, response.status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(check_in, (self.patient, self.doctor_user)))
        self.assertEqual(len({pid for pid, _ in results}), 2)
        self.assertEqual(sorted(status for _, status in results), [200, 409])
        self.assertEqual(EncounterQueue.objects.get(appointment=self.appointment).version, 1)
        self.assertEqual(InAppNotification.objects.filter(kind="QUEUE_CHANGED").count(), 1)
        self.assertEqual(AuditLog.objects.filter(action="QUEUE_TRANSITION").count(), 1)

    def test_notifications_are_atomic_deduplicated_and_owner_only(self):
        with self.assertRaises(RuntimeError):
            notify(self.patient.pk, "FOLLOW_UP", self.appointment.pk, "outside-transaction")
        with self.assertRaisesMessage(ValueError, "rollback"), transaction.atomic():
            notify(self.patient.pk, "FOLLOW_UP", self.appointment.pk, "rolled-back")
            raise ValueError("rollback")
        self.assertFalse(InAppNotification.objects.exists())
        with transaction.atomic():
            first = notify(self.patient.pk, "FOLLOW_UP", self.appointment.pk, "repeat")
            replay = notify(self.patient.pk, "FOLLOW_UP", self.appointment.pk, "repeat")
            alien = notify(self.other.pk, "FOLLOW_UP", self.appointment.pk, "repeat")
        self.assertEqual(first.pk, replay.pk)
        notices = self.actor_client(self.patient).get("/api/notifications/?unread=true")
        self.assertEqual(notices.data["unread_count"], 1)
        self.assertEqual([row["id"] for row in notices.data["notifications"]], [first.pk])
        self.assertEqual(self.actor_client(self.other).patch(f"/api/notifications/{first.pk}/", {}, format="json").status_code, 404)
        self.assertEqual(self.actor_client(self.patient).patch(
            "/api/notifications/", {"through_id": alien.pk}, format="json",
        ).data["unread_count"], 0)
        first.refresh_from_db()
        alien.refresh_from_db()
        self.assertIsNotNone(first.read_at)
        self.assertIsNone(alien.read_at)
