from concurrent.futures import ThreadPoolExecutor
from datetime import time, timedelta
from threading import Barrier
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.db import connection, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    Appointment, AuditLog, CareTask, ConsultationNote, DoctorProfile, NurseProfile,
    Organization, OrganizationMembership, Prescription, User,
)
from .queue_models import InAppNotification


class ConnectedCareFixtures:
    @classmethod
    def setUpTestData(cls):
        cls.patient = cls.create_user("patient", User.Role.PATIENT)
        cls.other_patient = cls.create_user("other-patient", User.Role.PATIENT)
        cls.admin = cls.create_user("admin", User.Role.SUPER_ADMIN)
        cls.organization = cls.create_organization("clinic")
        cls.other_organization = cls.create_organization("other-clinic")
        cls.doctor = cls.create_professional("doctor", User.Role.DOCTOR, cls.organization)
        cls.other_doctor = cls.create_professional("other-doctor", User.Role.DOCTOR, cls.organization)
        cls.nurse = cls.create_professional("nurse", User.Role.NURSE, cls.organization)
        cls.other_nurse = cls.create_professional("other-nurse", User.Role.NURSE, cls.organization)
        cls.outside_nurse = cls.create_professional("outside-nurse", User.Role.NURSE, cls.other_organization)
        cls.encounter = Appointment.objects.create(
            patient=cls.patient, doctor=cls.doctor, organization=cls.organization,
            appointment_date=timezone.localdate(), start_time=time(9), end_time=time(9, 30),
            visit_type=Appointment.VisitType.HOSPITAL, status=Appointment.Status.CONFIRMED,
            patient_name="Synthetic patient", patient_age=35, patient_gender="Other", patient_phone="0000000000",
            reason_for_visit="Synthetic encounter",
        )

    @staticmethod
    def create_user(name, role):
        return User.objects.create_user(username=name, role=role, email=f"{name}@example.test", supabase_uid=uuid4())

    @classmethod
    def create_organization(cls, name):
        return Organization.objects.create(
            name=name, organization_type=Organization.OrganizationType.HOSPITAL,
            registration_number=name, email=f"{name}@example.test",
            verification_status=Organization.VerificationStatus.APPROVED, created_by=cls.admin,
        )

    @classmethod
    def create_professional(cls, name, role, organization):
        user = cls.create_user(name, role)
        OrganizationMembership.objects.create(user=user, organization=organization, role=role)
        profile_fields = {"user": user, "is_verified": True, "qualification": "Synthetic", "license_number": name}
        if role == User.Role.DOCTOR:
            return DoctorProfile.objects.create(specialization="General", **profile_fields)
        return NurseProfile.objects.create(**profile_fields)

    def setUp(self):
        self.client = APIClient()
        self.url = f"/api/encounters/{self.encounter.pk}/"
        patcher = patch("core.views.get_supabase_user", side_effect=self.identity)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def identity(token):
        user = User.objects.filter(supabase_uid=token).first()
        if user is not None:
            return SimpleNamespace(id=token, email=user.email, user_metadata={})
        return None

    def request(self, method, path, actor, data=None):
        return getattr(self.client, method)(
            path, data=data, format="json", HTTP_AUTHORIZATION=f"Bearer {actor.supabase_uid}",
        )

    def assign(self, nurse):
        response = self.request("post", self.url + "tasks/", self.doctor.user, {
            "nurse_id": nurse.pk, "instructions": "Record synthetic observations", "priority": CareTask.Priority.URGENT,
        })
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["task"]["id"]

    def issue_prescription(self):
        response = self.request("post", "/api/doctor/prescriptions/", self.doctor.user, {
            "appointment_id": self.encounter.pk, "diagnosis": "Synthetic diagnosis",
            "medicines": [{"name": "Synthetic medication", "dosage": "Synthetic dose", "frequency": "Synthetic frequency"}],
        })
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["prescription"]["id"]


class ConnectedCareTests(ConnectedCareFixtures, TestCase):
    def test_workspace_is_scoped_to_current_encounter_and_assignment(self):
        doctor = self.request("get", self.url + "workspace/", self.doctor.user)
        self.assertEqual(doctor.status_code, 200, doctor.data)
        self.assertIn("no-store", doctor["Cache-Control"])
        for actor in (self.other_doctor.user, self.patient, self.nurse.user):
            self.assertEqual(self.request("get", self.url + "workspace/", actor).status_code, 403)
        self.assertEqual(self.request("get", self.url + "workspace/", self.doctor.user, {
            "organization_id": self.other_organization.pk,
        }).status_code, 403)
        self.assign(self.nurse)
        workspace = self.request("get", self.url + "workspace/", self.nurse.user)
        self.assertEqual(workspace.status_code, 200, workspace.data)
        self.assertEqual(len(workspace.data["tasks"]), 1)
        self.assertEqual(workspace.data["history"], {"notes": [], "vitals": [], "prescriptions": []})
        OrganizationMembership.objects.filter(user=self.nurse.user).update(is_active=False)
        self.assertEqual(self.request("get", self.url + "workspace/", self.nurse.user).status_code, 403)

    def test_draft_conflicts_reject_stale_edits_and_completion_replays_without_a_nurse(self):
        payload = {
            "version": 0, "symptoms": "Synthetic symptoms", "diagnosis": "Synthetic assessment",
            "treatment_plan": "Synthetic treatment plan", "clinical_observations": "",
        }
        self.assertEqual(self.request("put", self.url + "draft/", self.doctor.user, payload).data["draft"]["version"], 1)
        self.assertEqual(self.request("put", self.url + "draft/", self.doctor.user, {
            **payload, "treatment_plan": "Stale treatment plan",
        }).status_code, 409)
        self.assertEqual(self.request("post", self.url + "complete/", self.doctor.user, {"version": 0}).status_code, 409)
        for _ in range(2):
            complete = self.request("post", self.url + "complete/", self.doctor.user, {"version": 1})
            self.assertEqual(complete.status_code, 200, complete.data)
            self.assertTrue(complete.data["draft"]["finalized"])
        self.assertEqual(ConsultationNote.objects.get(appointment=self.encounter).treatment_plan, payload["treatment_plan"])
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.status, Appointment.Status.COMPLETED)
        self.assertEqual(InAppNotification.objects.filter(recipient=self.patient, kind="QUEUE_CHANGED").count(), 1)

    def test_personal_templates_do_not_issue_prescriptions_and_cannot_be_modified_by_peers(self):
        path = "/api/doctor/prescription-templates/"
        payload = {
            "name": "My synthetic template",
            "medicines": [{"name": "Synthetic item", "dosage": "Synthetic dose", "frequency": "Synthetic frequency"}],
        }
        created = self.request("post", path, self.doctor.user, payload)
        self.assertEqual(created.status_code, 201, created.data)
        item = path + f"{created.data['template']['id']}/"
        self.assertEqual(self.request("get", path, self.other_doctor.user).data["templates"], [])
        self.assertEqual(self.request("patch", item, self.other_doctor.user, {"name": "Changed"}).status_code, 404)
        self.assertEqual(self.request("delete", item, self.other_doctor.user).status_code, 404)
        self.assertEqual(self.request("patch", item, self.doctor.user, {"name": "Updated"}).data["template"]["name"], "Updated")
        self.assertEqual(self.request("delete", item, self.doctor.user).status_code, 200)
        self.assertFalse(Prescription.objects.exists())
        self.assertFalse(InAppNotification.objects.filter(kind="PRESCRIPTION_ISSUED").exists())

    def test_task_reassignment_revokes_access_and_records_completion_and_review(self):
        bad = self.request("post", self.url + "tasks/", self.doctor.user, {
            "nurse_id": self.outside_nurse.pk, "instructions": "Synthetic tasks stay in their organization",
        })
        self.assertEqual(bad.status_code, 400, bad.data)
        task_id = self.assign(self.nurse)
        detail = self.url + f"tasks/{task_id}/"
        legacy = f"/api/nurse/tasks/{task_id}/update/"
        reassign = {"action": "REASSIGN", "nurse_id": self.other_nurse.pk}
        self.assertEqual(self.request("patch", detail, self.other_doctor.user, reassign).status_code, 403)
        self.assertEqual(self.request("patch", detail, self.doctor.user, reassign).status_code, 200)
        self.assertEqual(self.request("get", self.url + "workspace/", self.nurse.user).status_code, 403)
        self.assertEqual(self.request("post", legacy, self.nurse.user, {"status": "COMPLETED"}).status_code, 404)
        self.assertEqual(self.request("patch", detail, self.doctor.user, {"action": "REVIEW"}).status_code, 409)
        self.assertEqual(self.request("post", legacy, self.other_nurse.user, {
            "status": "IN_PROGRESS", "notes": "Synthetic observations",
        }).status_code, 200)
        for _ in range(2):
            self.assertEqual(self.request("post", legacy, self.other_nurse.user, {"status": "COMPLETED"}).status_code, 200)
        review = self.request("patch", detail, self.doctor.user, {"action": "REVIEW", "review_notes": "Synthetic review"})
        self.assertEqual(review.status_code, 200, review.data)
        self.assertEqual(review.data["task"]["review_notes"], "Synthetic review")
        self.assertEqual(self.request("post", legacy, self.other_nurse.user, {"status": "PENDING"}).status_code, 409)
        self.assertEqual(InAppNotification.objects.filter(kind="TASK_COMPLETED", recipient=self.doctor.user).count(), 1)
        audit = AuditLog.objects.get(action=AuditLog.Action.CARE_TASK_REASSIGN, target_id=str(task_id))
        self.assertEqual(audit.details["previous_nurse_id"], self.nurse.pk)
        self.assertEqual(audit.details["nurse_id"], self.other_nurse.pk)

    def test_vitals_append_measurements_with_explicit_units_time_and_actor(self):
        task_id = self.assign(self.nurse)
        recorded_at = (timezone.now() - timedelta(minutes=5)).replace(microsecond=0)
        payload = {
            "appointment_id": self.encounter.pk, "care_task_id": task_id, "heart_rate": 72,
            "respiratory_rate": 18, "blood_glucose_mg_dl": "101.2", "recorded_at": recorded_at.isoformat(),
        }
        path = "/api/vitals/"
        self.assertEqual(self.request("post", path, self.other_nurse.user, payload).status_code, 403)
        for field, bad_value in (
            ("respiratory_rate", 201), ("blood_glucose_mg_dl", "-1"),
            ("recorded_at", (timezone.now() + timedelta(days=1)).isoformat()),
            ("recorded_at", recorded_at.replace(tzinfo=None).isoformat()),
        ):
            with self.subTest(field=field, value=bad_value):
                self.assertEqual(self.request("post", path, self.nurse.user, {**payload, field: bad_value}).status_code, 400)
        result = self.request("post", path, self.nurse.user, payload)
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.data["vitals"]["recorded_by"], self.nurse.user_id)
        self.assertEqual(result.data["vitals"]["respiratory_rate"], 18)
        self.assertEqual(result.data["vitals"]["blood_glucose_mg_dl"], "101.2")
        self.assertEqual(self.encounter.vitals_records.get().recorded_at, recorded_at)

    def test_medication_administration_requires_assigned_staff_and_prescribed_dose(self):
        self.assign(self.nurse)
        prescription = self.issue_prescription()
        self.assertEqual(InAppNotification.objects.filter(kind="PRESCRIPTION_ISSUED", recipient=self.patient).count(), 1)
        path = self.url + "medication-orders/"
        payload = {"prescription_id": prescription, "medicine_index": 0, "dose": "Synthetic dose", "route": "Synthetic route"}
        self.assertEqual(self.request("post", path, self.nurse.user, payload).status_code, 403)
        self.assertEqual(self.request("post", path, self.doctor.user, {**payload, "dose": "Altered dose"}).status_code, 400)
        created = self.request("post", path, self.doctor.user, payload)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(self.request("post", path, self.doctor.user, payload).status_code, 200)
        detail = path + f"{created.data['medication']['id']}/administrations/"
        administration = {"status": "ADMINISTERED", "administered_at": timezone.now().isoformat()}
        self.assertEqual(self.request("post", detail, self.other_nurse.user, administration).status_code, 403)
        self.assertEqual(self.request("post", detail, self.nurse.user, {**administration, "dose": "Altered dose"}).status_code, 400)
        response = self.request("post", detail, self.nurse.user, administration)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["administration"]["recorded_by_name"], self.nurse.user.username)
        self.assertEqual(self.request("post", detail, self.nurse.user, administration).status_code, 409)

    def test_follow_up_visible_only_to_patient_and_does_not_create_appointment(self):
        future = (timezone.localdate() + timedelta(days=7)).isoformat()
        create = self.request("post", self.url + "follow-ups/", self.doctor.user, {
            "recommended_date": future, "instructions": "Synthetic instructions",
        })
        self.assertEqual(create.status_code, 201, create.data)
        path = "/api/patient/follow-ups/"
        self.assertEqual(self.request("get", path, self.other_patient).data["follow_ups"], [])
        record, = self.request("get", path, self.patient).data["follow_ups"]
        self.assertEqual(record["recommended_date"].isoformat(), future)
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(InAppNotification.objects.filter(kind="FOLLOW_UP", recipient=self.patient).count(), 1)

    def test_messages_require_current_participants_and_only_recipient_can_mark_read(self):
        path = self.url + "messages/"
        message = {"body": "Synthetic message", "nurse_id": self.nurse.pk}
        self.assertEqual(self.request("post", path, self.doctor.user, message).status_code, 400)
        task_id = self.assign(self.nurse)
        sent = self.request("post", path, self.doctor.user, message)
        self.assertEqual(sent.status_code, 201, sent.data)
        self.assertEqual(self.request("get", path, self.other_nurse.user).status_code, 403)
        through = {"through_id": sent.data["message"]["id"]}
        self.assertEqual(self.request("post", path + "read/", self.doctor.user, through).data["marked_read"], 0)
        self.assertEqual(self.request("get", path, self.nurse.user).data["unread_count"], 1)
        self.assertEqual(self.request("post", path + "read/", self.nurse.user, through).data["marked_read"], 1)
        response = self.request("post", path, self.nurse.user, {"body": "Synthetic reply"})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.request("get", path, self.doctor.user).data["unread_count"], 1)
        self.assertEqual(self.request("patch", self.url + f"tasks/{task_id}/", self.doctor.user, {
            "action": "REASSIGN", "nurse_id": self.other_nurse.pk,
        }).status_code, 200)
        self.assertEqual(self.request("get", path, self.nurse.user).status_code, 403)
        self.assertEqual(self.request("get", path, self.other_nurse.user).data["messages"], [])
        self.assertEqual(self.request("get", path, self.doctor.user).data["unread_count"], 0)


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row locks")
class ConcurrentConsultationTests(ConnectedCareFixtures, TransactionTestCase):
    def setUp(self):
        self.setUpTestData()
        super().setUp()

    def competing_requests(self, method, endpoint, payloads):
        start = Barrier(2, timeout=10)
        token = self.doctor.user.supabase_uid
        url = self.url + endpoint

        def submit(payload):
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET statement_timeout = '15s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    session_id = cursor.fetchone()[0]
                start.wait()
                response = getattr(APIClient(), method)(url, payload, format="json", HTTP_AUTHORIZATION=f"Bearer {token}")
                return session_id, response
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(submit, payloads))
        self.assertEqual(len({session_id for session_id, _ in results}), 2)
        return [response for _, response in results]

    def test_parallel_draft_writes_have_one_winner_and_completion_replays_share_one_note(self):
        draft = {"version": 0, "symptoms": "Synthetic symptoms", "diagnosis": "Synthetic diagnosis", "clinical_observations": ""}
        writes = self.competing_requests("put", "draft/", [
            {**draft, "treatment_plan": "First synthetic plan"},
            {**draft, "treatment_plan": "Second synthetic plan"},
        ])
        self.assertCountEqual([response.status_code for response in writes], [200, 409])
        winner = next(response.data["draft"] for response in writes if response.status_code == 200)
        completions = self.competing_requests("post", "complete/", [{"version": winner["version"]}] * 2)
        self.assertEqual([response.status_code for response in completions], [200, 200])
        note = ConsultationNote.objects.get(appointment=self.encounter)
        self.assertEqual(note.treatment_plan, winner["treatment_plan"])
        self.assertEqual({response.data["note"]["id"] for response in completions}, {note.pk})
        self.assertEqual(InAppNotification.objects.filter(kind="QUEUE_CHANGED", recipient=self.patient).count(), 1)
