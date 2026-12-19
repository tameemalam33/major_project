from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from .models import Appointment, OrganizationMembership, PatientVitals, Prescription, User
from .patient_hub_models import MedicationReminderOccurrence
from .patient_hub_services import deliver_medication
from .queue_models import InAppNotification
from .test_connected_care import ConnectedCareFixtures


class PatientHubTests(ConnectedCareFixtures, TestCase):
    plans = "/api/patient/medication-plans/"
    adherence = "/api/patient/medication-adherence/"
    follow_ups = "/api/patient/follow-ups/"
    emergency = "/api/patient/emergency-profile/"
    preferences = "/api/notifications/preferences/"
    feedback = "/api/patient/feedback/"
    complaints = "/api/patient/complaints/"

    def plan_payload(self):
        prescription_id = self.issue_prescription()
        prescription = Prescription.objects.get(pk=prescription_id)
        prescription.medicines[0]["duration"] = "3 days"
        prescription.save(update_fields=["medicines"])
        start = timezone.localdate() + timedelta(days=1)
        return {
            "prescription_id": prescription_id, "medicine_index": 0, "timezone": "Asia/Kolkata",
            "start_date": start.isoformat(), "end_date": (start + timedelta(days=2)).isoformat(),
            "times": ["09:00"], "schedule_confirmed": True,
        }

    def create_plan(self):
        response = self.request("post", self.plans, self.patient, self.plan_payload())
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["plan"]

    def test_reminder_requires_owner_explicit_times_and_prescribed_duration(self):
        payload = self.plan_payload()
        self.assertEqual(self.request("post", self.plans, self.other_patient, payload).status_code, 404)
        for change in (
            {"timezone": "Unknown/Place"}, {"schedule_confirmed": False}, {"times": ["9am"]},
            {"times": ["09:00", "09:00"]}, {"end_date": payload["start_date"]}, {"medicine_index": 999},
        ):
            with self.subTest(change=change):
                self.assertEqual(self.request("post", self.plans, self.patient, {**payload, **change}).status_code, 400)
        saved = self.request("post", self.plans, self.patient, payload)
        self.assertEqual(saved.status_code, 201, saved.data)
        self.assertEqual(self.request("post", self.plans, self.patient, payload).status_code, 200)
        self.assertEqual(MedicationReminderOccurrence.objects.count(), 3)
        self.assertEqual(MedicationReminderOccurrence.objects.first().scheduled_at.strftime("%H:%M"), "03:30")
        self.assertEqual(Prescription.objects.get(pk=payload["prescription_id"]).medicines[0]["dosage"], "Synthetic dose")

    def test_worker_replay_snooze_and_adherence_are_patient_scoped(self):
        self.create_plan()
        row = MedicationReminderOccurrence.objects.first()
        now = row.scheduled_at + timedelta(minutes=3)
        with patch("django.utils.timezone.now", return_value=now):
            call_command("process_patient_reminders", stdout=StringIO())
            call_command("process_patient_reminders", stdout=StringIO())
            self.assertEqual(InAppNotification.objects.filter(kind="MEDICATION_REMINDER", recipient=self.patient).count(), 1)
            url = f"{self.adherence}{row.pk}/"
            self.assertEqual(self.request("patch", url, self.other_patient, {"status": "TAKEN"}).status_code, 404)
            snooze = {"status": "SNOOZED", "snooze_minutes": 5}
            self.assertEqual(self.request("patch", url, self.patient, snooze).status_code, 200)
            self.assertEqual(self.request("patch", url, self.patient, snooze).status_code, 200)
            row.refresh_from_db()
            self.assertEqual(row.reminder_version, 2)
        with patch("django.utils.timezone.now", return_value=now + timedelta(minutes=6)):
            call_command("process_patient_reminders", stdout=StringIO())
            self.assertEqual(InAppNotification.objects.filter(kind="MEDICATION_REMINDER", recipient=self.patient).count(), 2)
            self.assertEqual(self.request("patch", url, self.patient, {"status": "TAKEN"}).status_code, 200)
            overview = self.request("get", self.adherence, self.patient, {"timezone": "Asia/Kolkata"})
            self.assertEqual(overview.status_code, 200, overview.data)
            self.assertEqual(overview.data["daily_summary"]["taken"], 1)
            self.assertEqual(overview.data["daily_summary"]["adherence_percentage"], 100)
            self.assertEqual(len(overview.data["weekly_summary"]), 7)
            self.assertEqual(self.request("get", self.adherence, self.other_patient).data["occurrences"], [])

    def test_worker_honors_preferences_and_marks_stale_alerts_processed(self):
        self.create_plan()
        row = MedicationReminderOccurrence.objects.first()
        self.assertEqual(self.request("patch", self.preferences, self.patient, {"medication_reminders": False}).status_code, 200)
        self.assertEqual(deliver_medication(row.reminder_at, 100), (1, 0))
        self.assertEqual(self.request("patch", self.preferences, self.patient, {"medication_reminders": True}).status_code, 200)
        self.assertEqual(deliver_medication(row.reminder_at, 100), (0, 0))
        late = row.reminder_at + timedelta(days=5)
        self.assertEqual(deliver_medication(late, 100), (2, 0))
        self.assertFalse(InAppNotification.objects.filter(kind="MEDICATION_REMINDER").exists())
        self.assertFalse(MedicationReminderOccurrence.objects.filter(reminder_processed_at__isnull=True).exists())

    def test_follow_up_visibility_reminder_and_closure(self):
        result = self.request("post", self.url + "follow-ups/", self.doctor.user, {
            "recommended_date": (timezone.localdate() + timedelta(days=2)).isoformat(), "instructions": "Synthetic follow-up",
        })
        self.assertEqual(result.status_code, 201, result.data)
        row = result.data["follow_up"]
        path = f"{self.follow_ups}{row['id']}/"
        reminder_at = timezone.now() + timedelta(minutes=10)
        self.assertEqual(self.request("patch", path, self.other_patient, {"status": "DISMISSED"}).status_code, 404)
        self.assertEqual(self.request("get", self.follow_ups, self.other_patient).data["follow_ups"], [])
        scheduled = self.request("patch", path, self.patient, {"reminder_at": reminder_at.isoformat()})
        self.assertEqual(scheduled.status_code, 200, scheduled.data)
        self.assertEqual(scheduled.data["follow_up"]["status"], "UPCOMING")
        with patch("django.utils.timezone.now", return_value=reminder_at):
            call_command("process_patient_reminders", stdout=StringIO())
            call_command("process_patient_reminders", stdout=StringIO())
        self.assertEqual(InAppNotification.objects.filter(kind="FOLLOW_UP_REMINDER", recipient=self.patient).count(), 1)
        self.assertEqual(self.request("patch", path, self.patient, {"status": "COMPLETED"}).data["follow_up"]["status"], "COMPLETED")
        self.assertEqual(Appointment.objects.count(), 1)

    def test_emergency_and_trends_privacy(self):
        saved = self.request("patch", self.emergency, self.patient, {
            "emergency_contacts": [{"name": "Sample contact", "phone": "+0012345678"}],
            "allergies": ["Synthetic allergy"], "blood_group": "A+",
        })
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(saved.data["profile"]["source"], "PATIENT_REPORTED")
        self.assertEqual(self.request("get", self.emergency, self.other_patient).data["profile"]["allergies"], [])
        self.assertEqual(self.request("get", self.emergency, self.doctor.user).status_code, 403)
        PatientVitals.objects.create(
            patient=self.patient, organization=self.organization, recorded_by=self.doctor.user,
            blood_pressure="125/85", heart_rate=72,
        )
        PatientVitals.objects.create(patient=self.patient, organization=self.organization, blood_pressure="125 kPa")
        trends = "/api/patient/health-trends/"
        result = self.request("get", trends, self.patient)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(len(result.data["measurements"]), 1)
        self.assertEqual(result.data["measurements"][0]["values"], {"systolic_bp": 125, "diastolic_bp": 85, "heart_rate": 72})
        self.assertEqual(self.request("get", trends, self.other_patient).data["measurements"], [])

    def test_feedback_requires_completed_appointment_and_stops_duplicates(self):
        payload = {
            "appointment_id": self.encounter.pk, "service_rating": 4,
            "waiting_rating": 3, "professionalism_rating": 5, "comments": "Synthetic feedback",
        }
        self.assertEqual(self.request("post", self.feedback, self.patient, payload).status_code, 404)
        Appointment.objects.filter(pk=self.encounter.pk).update(status=Appointment.Status.COMPLETED)
        self.assertEqual(self.request("post", self.feedback, self.other_patient, payload).status_code, 404)
        self.assertEqual(self.request("post", self.feedback, self.patient, payload).status_code, 201)
        self.assertEqual(self.request("post", self.feedback, self.patient, payload).status_code, 409)

    def test_complaints_are_private_to_patient_and_approved_organization_admin(self):
        admin = self.create_user("org-admin", User.Role.ORGANIZATION_ADMIN)
        OrganizationMembership.objects.create(user=admin, organization=self.organization, role=admin.role)
        foreign_admin = self.create_user("elsewhere-admin", User.Role.ORGANIZATION_ADMIN)
        OrganizationMembership.objects.create(user=foreign_admin, organization=self.other_organization, role=foreign_admin.role)
        created = self.request("post", self.complaints, self.patient, {
            "appointment_id": self.encounter.pk, "subject": "Synthetic case", "description": "Private case",
        })
        self.assertEqual(created.status_code, 201, created.data)
        complaint = created.data["complaint"]
        org = f"/api/organization/{self.organization.pk}/complaints/"
        detail = f"{org}{complaint['id']}/"
        self.assertEqual(self.request("get", self.complaints, self.other_patient).data["complaints"], [])
        for actor in (self.doctor.user, foreign_admin):
            self.assertEqual(self.request("get", org, actor).status_code, 403)
        update = {"status": "IN_REVIEW", "message": "Synthetic response"}
        self.assertEqual(self.request("patch", detail, foreign_admin, update).status_code, 403)
        self.assertEqual(self.request("patch", detail, admin, update).status_code, 200)
        self.assertEqual(self.request("patch", detail, admin, update).status_code, 200)
        current = self.request("get", self.complaints, self.patient).data["complaints"][0]
        self.assertEqual(len(current["updates"]), 1)
        self.assertEqual(current["updates"][0]["message"], update["message"])
        self.assertEqual(InAppNotification.objects.filter(kind="COMPLAINT_UPDATED", recipient=self.patient).count(), 1)
