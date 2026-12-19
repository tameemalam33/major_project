from datetime import time, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    Appointment,
    CareTask,
    ConsultationNote,
    DoctorAccessPermission,
    DoctorAvailability,
    DoctorProfile,
    MedicalDocument,
    NurseProfile,
    Organization,
    OrganizationMembership,
    PatientVitals,
    Prescription,
    User,
)


class ClinicalAndVaultAuthorizationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.patient = cls.user("patient", User.Role.PATIENT)
        cls.other_patient = cls.user("other-patient", User.Role.PATIENT)
        cls.doctor = cls.create_doctor("doctor")
        cls.other_doctor = cls.create_doctor("other-doctor")
        cls.nurse = cls.create_nurse("nurse")
        cls.other_nurse = cls.create_nurse("other-nurse")
        cls.org_admin = cls.user("org-admin", User.Role.ORGANIZATION_ADMIN)
        cls.super_admin = cls.user("super-admin", User.Role.SUPER_ADMIN)
        cls.super_admin.is_staff = True
        cls.super_admin.save(update_fields=["is_staff"])
        cls.org = cls.organization("one")
        cls.other_org = cls.organization("two")
        for profile in (cls.doctor, cls.other_doctor, cls.nurse, cls.other_nurse):
            cls.add_membership(profile.user, cls.org)
        cls.add_membership(cls.org_admin, cls.org)
        cls.encounter = cls.appointment(cls.patient, cls.doctor, cls.org)
        cls.task = CareTask.objects.create(
            appointment=cls.encounter, organization=cls.org, assigned_nurse=cls.nurse,
            task_description="Synthetic triage",
        )
        cls.vital = cls.record_vital(cls.encounter)
        cls.report_doc = cls.document("synthetic-report", MedicalDocument.Category.LAB_REPORT)
        cls.rx_doc = cls.document("synthetic-prescription", MedicalDocument.Category.PRESCRIPTION)
        cls.other_doc = cls.document("synthetic-certificate", MedicalDocument.Category.MEDICAL_CERTIFICATE)

    def setUp(self):
        self.client = APIClient()
        identity_patch = patch("core.views.get_supabase_user", side_effect=self.resolve_identity)
        identity_patch.start()
        self.addCleanup(identity_patch.stop)

    @staticmethod
    def user(name, role, *, bound=True):
        return User.objects.create_user(
            username=name, email=f"{name}@example.test", role=role,
            supabase_uid=uuid4() if bound else None,
        )

    @classmethod
    def create_doctor(cls, name):
        return DoctorProfile.objects.create(
            user=cls.user(name, User.Role.DOCTOR), specialization="General",
            qualification="Synthetic", license_number=name, is_verified=True,
        )

    @classmethod
    def create_nurse(cls, name):
        return NurseProfile.objects.create(
            user=cls.user(name, User.Role.NURSE), qualification="Synthetic",
            license_number=name, is_verified=True,
        )

    @classmethod
    def organization(cls, name):
        return Organization.objects.create(
            name=name, organization_type=Organization.OrganizationType.HOSPITAL,
            registration_number=name, email=f"{name}@example.test",
            verification_status=Organization.VerificationStatus.APPROVED,
            created_by=cls.super_admin,
        )

    @staticmethod
    def add_membership(user, organization):
        return OrganizationMembership.objects.create(user=user, organization=organization, role=user.role)

    @staticmethod
    def appointment(patient, doctor, organization, *, day=-3, status=Appointment.Status.COMPLETED):
        return Appointment.objects.create(
            patient=patient, doctor=doctor, organization=organization,
            appointment_date=timezone.localdate() + timedelta(days=day),
            start_time=time(9), end_time=time(9, 30), visit_type=Appointment.VisitType.HOSPITAL,
            patient_name=patient.username, patient_age=35, patient_gender="Other",
            patient_phone="0000000000", reason_for_visit="Synthetic clinical reason", status=status,
        )

    @classmethod
    def record_vital(cls, appointment):
        return PatientVitals.objects.create(
            patient=appointment.patient, organization=appointment.organization,
            appointment=appointment, recorded_by=cls.nurse.user, heart_rate=70,
        )

    @classmethod
    def document(cls, name, category):
        return MedicalDocument.objects.create(
            patient=cls.patient, title=name, category=category,
            description="Sensitive narrative attached to synthetic data",
            related_appointment=cls.encounter, related_organization=cls.org,
            storage_path=f"synthetic/{name}.pdf", file_name=f"{name}.pdf",
            file_type="application/pdf", file_size=100,
        )

    @staticmethod
    def resolve_identity(token):
        local_user = User.objects.filter(supabase_uid=token).first()
        if local_user is not None:
            return SimpleNamespace(id=token, email=local_user.email, user_metadata={})
        return None

    def request(self, method, path, actor, data=None):
        return getattr(self.client, method)(
            path, data=data, format="json", HTTP_AUTHORIZATION=f"Bearer {actor.supabase_uid}"
        )

    def vitals(self, actor, patient=None, **filters):
        return self.request("get", "/api/vitals/", actor, {
            "patient_id": (patient or self.patient).pk, **filters,
        })

    def create_grant(self, **overrides):
        return DoctorAccessPermission.objects.create(**{
            "patient": self.patient, "doctor": self.doctor, "organization": self.org,
            "scope": DoctorAccessPermission.Scope.FULL_VAULT, **overrides,
        })

    def grant_request(self, **overrides):
        return self.request("post", "/api/patient/doctor-access/", self.patient, {
            "doctor_id": self.doctor.pk, "organization_id": self.org.pk,
            "scope": DoctorAccessPermission.Scope.DOCUMENTS_ONLY, **overrides,
        })

    def vault(self, suffix):
        return self.request("get", f"/api/doctor/patients/{self.patient.pk}/{suffix}/", self.doctor.user)

    def assert_vault_denied(self):
        for suffix in ("health-vault", "documents", "timeline", f"documents/{self.report_doc.pk}/download"):
            with self.subTest(endpoint=suffix):
                response = self.vault(suffix)
                self.assertEqual(response.status_code, 403, response.data)
                self.assertNotIn("documents", response.data)
                self.assertNotIn("download_url", response.data)

    def prescription(self, **overrides):
        return self.request("post", "/api/doctor/prescriptions/", self.doctor.user, {
            "patient_id": self.patient.pk, "organization_id": self.org.pk,
            "diagnosis": "Synthetic diagnosis",
            "medicines": [{"name": "Synthetic medicine", "dosage": "5 mg", "frequency": "Daily"}],
            **overrides,
        })

    def test_patient_reads_own_vitals_despite_provider_suspension(self):
        self.org.verification_status = Organization.VerificationStatus.SUSPENDED
        self.org.save(update_fields=["verification_status"])
        response = self.vitals(self.patient)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.data["vitals"]], [self.vital.pk])

    def test_patient_cannot_read_other_patient_vitals_or_create_vitals(self):
        self.assertEqual(self.vitals(self.other_patient).status_code, 403)
        response = self.request("post", "/api/vitals/", self.patient, {
            "appointment_id": self.encounter.pk, "heart_rate": 71,
        })
        self.assertEqual(response.status_code, 403)

    def test_unrelated_doctor_sharing_facility_cannot_read_vitals(self):
        self.assertEqual(self.vitals(self.other_doctor.user).status_code, 403)

    def test_doctor_reads_own_completed_encounter_records(self):
        response = self.request(
            "get", f"/api/doctor/patients/{self.patient.pk}/records/", self.doctor.user,
            {"appointment_id": self.encounter.pk, "organization_id": self.org.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.data["vitals"]], [self.vital.pk])

    def test_clinical_records_exclude_other_doctors_and_other_tenants(self):
        local_other = self.appointment(self.patient, self.other_doctor, self.org)
        self.add_membership(self.doctor.user, self.other_org)
        foreign = self.appointment(self.patient, self.other_doctor, self.other_org)
        self.record_vital(local_other)
        self.record_vital(foreign)
        for appointment in (local_other, foreign):
            ConsultationNote.objects.create(
                patient=self.patient, doctor=self.other_doctor, organization=appointment.organization,
                appointment=appointment, symptoms="Synthetic", diagnosis="private",
                treatment_plan="Synthetic",
            )
        response = self.request(
            "get", f"/api/doctor/patients/{self.patient.pk}/records/", self.doctor.user,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.data["vitals"]], [self.vital.pk])
        self.assertEqual(response.data["consultation_notes"], [])
        self.assertEqual(self.vitals(self.doctor.user, organization_id=self.other_org.pk).status_code, 403)

    def test_unassigned_nurse_cannot_read_vitals(self):
        self.assertEqual(self.vitals(self.other_nurse.user).status_code, 403)

    def test_workspace_doctor_lists_and_summary_stay_in_selected_organization(self):
        self.add_membership(self.doctor.user, self.other_org)
        other = self.appointment(self.other_patient, self.doctor, self.other_org, day=0)
        for encounter in (self.encounter, other):
            ConsultationNote.objects.create(
                patient=encounter.patient, doctor=self.doctor, organization=encounter.organization,
                appointment=encounter, symptoms="Synthetic", diagnosis="Synthetic", treatment_plan="Synthetic",
            )
        filters = {"organization_id": self.org.pk, "include": "activity"}
        appointments = self.request("get", "/api/doctor/appointments/", self.doctor.user, filters)
        self.assertEqual([item["id"] for item in appointments.data["appointments"]], [self.encounter.pk])
        people = self.request("get", "/api/doctor/patients/", self.doctor.user, filters)
        self.assertEqual([item["patient_id"] for item in people.data["patients"]], [self.patient.pk])
        self.assertEqual(people.data["patients"][0]["appointments"][0]["organization_id"], self.org.pk)
        summary = self.request("get", "/api/doctor/overview/", self.doctor.user, filters)
        self.assertEqual(summary.data["stats"]["total_appointments"], 1)
        self.assertEqual([item["appointment_id"] for item in summary.data["recent_activity"]], [self.encounter.pk])

    def test_workspace_appointment_decision_checks_selected_organization(self):
        self.add_membership(self.doctor.user, self.other_org)
        pending = self.appointment(self.other_patient, self.doctor, self.other_org, status=Appointment.Status.PENDING)
        url = f"/api/doctor/appointments/{pending.pk}/decision/"
        data = {"organization_id": self.org.pk, "action": "ACCEPT"}
        self.assertEqual(self.request("post", url, self.doctor.user, data).status_code, 404)
        pending.refresh_from_db()
        self.assertEqual(pending.status, Appointment.Status.PENDING)
        self.assertEqual(self.request("post", url, self.doctor.user, {**data, "organization_id": self.other_org.pk}).status_code, 200)

    def test_workspace_nurse_counts_and_mutations_respect_selected_organization(self):
        self.add_membership(self.nurse.user, self.other_org)
        self.add_membership(self.doctor.user, self.other_org)
        other = self.appointment(self.other_patient, self.doctor, self.other_org)
        task = CareTask.objects.create(appointment=other, organization=self.other_org, assigned_nurse=self.nurse,
                                       status=CareTask.Status.IN_PROGRESS, task_description="Synthetic second task")
        local = {"organization_id": self.org.pk}
        listing = self.request("get", "/api/nurse/assignments/", self.nurse.user, local)
        self.assertEqual([item["id"] for item in listing.data["assignments"]], [self.task.pk])
        self.assertEqual(listing.data["assignments"][0]["patient_id"], self.patient.pk)
        summary = self.request("get", "/api/nurse/overview/", self.nurse.user, local).data["stats"]
        self.assertEqual((summary["pending_tasks"], summary["in_progress_tasks"], summary["assigned_patients"]), (1, 0, 1))
        url = f"/api/nurse/tasks/{task.pk}/update/"
        self.assertEqual(self.request("post", url, self.nurse.user, {**local, "status": "COMPLETED"}).status_code, 404)
        task.refresh_from_db()
        self.assertEqual(task.status, CareTask.Status.IN_PROGRESS)

    def test_workspace_vault_enforces_grant_organization_on_view_and_download(self):
        self.add_membership(self.doctor.user, self.other_org)
        self.appointment(self.patient, self.doctor, self.other_org)
        self.create_grant(scope=DoctorAccessPermission.Scope.REPORTS_ONLY)
        prefix = f"/api/doctor/patients/{self.patient.pk}/"
        granted = self.request("get", prefix + "health-vault/", self.doctor.user, {"organization_id": self.org.pk})
        self.assertEqual(granted.data["organization_id"], self.org.pk)
        self.assertEqual([doc["id"] for doc in granted.data["documents"]], [self.report_doc.pk])
        for suffix in ("health-vault/", f"documents/{self.report_doc.pk}/download/"):
            denied = self.request("get", prefix + suffix, self.doctor.user, {"organization_id": self.other_org.pk})
            self.assertEqual(denied.status_code, 403)
            self.assertNotIn("documents", denied.data)

    def test_workspace_vault_skips_unused_summary_without_changing_document_scope(self):
        self.create_grant()
        url = f"/api/doctor/patients/{self.patient.pk}/health-vault/"
        context = {"organization_id": self.org.pk}
        legacy = self.request("get", url, self.doctor.user, context)
        workspace = self.request("get", url, self.doctor.user, {**context, "include": "documents"})
        self.assertEqual(workspace.status_code, 200)
        self.assertIsNotNone(legacy.data["health_summary"])
        self.assertIsNone(workspace.data["health_summary"])
        self.assertEqual(workspace.data["documents"], legacy.data["documents"])

    def test_workspace_doctor_availability_excludes_unapproved_organizations(self):
        schedule = DoctorAvailability.objects.create(doctor=self.doctor, organization=self.org, weekday=0,
                                                      start_time=time(9), end_time=time(11), slot_duration_minutes=15)
        self.org.verification_status = Organization.VerificationStatus.SUSPENDED
        self.org.save(update_fields=["verification_status"])
        result = self.request("get", "/api/doctor/availability/", self.doctor.user, {"organization_id": self.org.pk})
        self.assertEqual(result.data["schedules"], [])
        self.assertEqual(self.request("delete", f"/api/doctor/availability/{schedule.pk}/", self.doctor.user).status_code, 404)

    def test_clinician_profile_edits_survive_session_verification(self):
        changed = self.request("patch", "/api/doctor/profile/", self.doctor.user, {"full_name": "Updated Clinician"})
        self.assertEqual(changed.status_code, 200)
        with patch("core.views.get_supabase_user", return_value=SimpleNamespace(
            id=self.doctor.user.supabase_uid, email=self.doctor.user.email,
            user_metadata={"full_name": "Signup Name"},
        )):
            verified = self.request("post", "/api/profile/sync/", self.doctor.user)
        self.assertEqual(verified.data["full_name"], "Updated Clinician")

    def test_assigned_nurse_records_and_reads_structured_vitals(self):
        response = self.request("post", "/api/vitals/", self.nurse.user, {
            "care_task_id": self.task.pk, "heart_rate": 72,
        })
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["vitals"]["appointment"], self.encounter.pk)
        self.task.refresh_from_db()
        self.assertEqual(self.task.vitals["pulse"], "72")
        self.assertEqual(self.vitals(self.nurse.user).data["count"], 2)

    def test_legacy_task_update_cannot_take_other_nurses_assignment(self):
        response = self.request("post", f"/api/nurse/tasks/{self.task.pk}/update/", self.other_nurse.user, {
            "vitals": {"pulse": "72"}, "status": "COMPLETED",
        })
        self.assertEqual(response.status_code, 404)
        self.task.refresh_from_db()
        self.assertEqual(self.task.assigned_nurse_id, self.nurse.pk)
        self.assertEqual(self.task.vitals, {})
        self.assertEqual(self.request("get", "/api/nurse/assignments/", self.other_nurse.user).data["count"], 0)

    def test_nurse_cannot_modify_mismatched_task_context(self):
        self.add_membership(self.nurse.user, self.other_org)
        self.task.organization = self.other_org
        self.task.save(update_fields=["organization"])
        response = self.request("post", f"/api/nurse/tasks/{self.task.pk}/update/", self.nurse.user, {
            "vitals": {"pulse": "72"},
        })
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.vitals(self.nurse.user).status_code, 403)

    def test_organization_admin_cannot_read_vitals_but_can_read_schedule(self):
        self.assertEqual(self.vitals(self.org_admin).status_code, 403)
        response = self.request("get", f"/api/organization/{self.org.pk}/appointments/", self.org_admin)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(set(response.data["appointments"][0]["patient"]), {"name"})
        self.assertNotIn("Synthetic clinical reason", str(response.data))

    def test_super_admin_cannot_read_or_write_vitals_but_can_audit(self):
        self.assertEqual(self.vitals(self.super_admin).status_code, 403)
        self.assertEqual(self.request("post", "/api/vitals/", self.super_admin, {
            "appointment_id": self.encounter.pk, "heart_rate": 72,
        }).status_code, 403)
        self.assertEqual(self.request("get", "/api/superadmin/audit-logs/", self.super_admin).status_code, 200)

    def test_inactive_clinicians_denied(self):
        for profile in (self.doctor, self.nurse):
            profile.user.is_active = False
            profile.user.save(update_fields=["is_active"])
            self.assertEqual(self.vitals(profile.user).status_code, 403)

    def test_unverified_nurse_denied_at_structured_and_legacy_entries(self):
        self.nurse.is_verified = False
        self.nurse.save(update_fields=["is_verified"])
        self.assertEqual(self.vitals(self.nurse.user).status_code, 403)
        self.assertEqual(self.request("post", f"/api/nurse/tasks/{self.task.pk}/update/", self.nurse.user, {
            "vitals": {"pulse": "72"},
        }).status_code, 403)

    def test_unverified_doctor_denied_even_with_full_vault_grant(self):
        self.create_grant()
        self.doctor.is_verified = False
        self.doctor.save(update_fields=["is_verified"])
        self.assertEqual(self.vitals(self.doctor.user).status_code, 403)
        self.assert_vault_denied()

    def test_suspended_organization_denies_clinical_and_vault_access(self):
        self.create_grant()
        self.org.verification_status = Organization.VerificationStatus.SUSPENDED
        self.org.save(update_fields=["verification_status"])
        self.assertEqual(self.vitals(self.doctor.user).status_code, 403)
        self.assertEqual(self.vitals(self.nurse.user).status_code, 403)
        self.assert_vault_denied()

    def test_memberships_deactivated_or_removed_deny_clinical_and_vault_access(self):
        self.create_grant()
        membership = OrganizationMembership.objects.get(user=self.doctor.user, organization=self.org)
        membership.is_active = False
        membership.save(update_fields=["is_active"])
        self.assertEqual(self.vitals(self.doctor.user).status_code, 403)
        self.assert_vault_denied()
        membership.delete()
        self.assertEqual(self.vitals(self.doctor.user).status_code, 403)
        OrganizationMembership.objects.get(user=self.nurse.user, organization=self.org).delete()
        self.assertEqual(self.vitals(self.nurse.user).status_code, 403)

    def test_unrelated_patient_id_cannot_receive_prescription(self):
        response = self.prescription(patient_id=self.other_patient.pk)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Prescription.objects.exists())

    def test_prescription_rejects_inconsistent_organization_and_patient(self):
        self.add_membership(self.doctor.user, self.other_org)
        for mismatch in ({"organization_id": self.other_org.pk}, {"patient_id": self.other_patient.pk}):
            response = self.prescription(appointment_id=self.encounter.pk, **mismatch)
            self.assertEqual(response.status_code, 403)
        self.assertFalse(Prescription.objects.exists())

    def test_pending_and_cancelled_appointments_cannot_authorize_prescriptions(self):
        for encounter_status in (Appointment.Status.PENDING, Appointment.Status.CANCELLED, Appointment.Status.REJECTED):
            self.encounter.status = encounter_status
            self.encounter.save(update_fields=["status"])
            self.assertEqual(self.prescription(appointment_id=self.encounter.pk).status_code, 403)
        self.assertFalse(Prescription.objects.exists())

    def test_prescription_requires_valid_medicines_and_links_canonical_encounter(self):
        self.assertEqual(self.prescription(medicines=[{"name": "Incomplete"}]).status_code, 400)
        response = self.prescription(appointment_id=self.encounter.pk)
        self.assertEqual(response.status_code, 201, response.data)
        record = Prescription.objects.get()
        self.assertEqual((record.appointment_id, record.patient_id, record.organization_id), (
            self.encounter.pk, self.patient.pk, self.org.pk,
        ))
        result = self.request("get", "/api/patient/prescriptions/", self.patient)
        self.assertEqual(result.data["prescriptions"][0]["diagnosis"], "Synthetic diagnosis")

    def test_consultation_rejects_another_patients_appointment(self):
        other_encounter = self.appointment(self.other_patient, self.doctor, self.org, day=-7)
        body = {
            "patient_id": self.patient.pk, "organization_id": self.org.pk,
            "appointment_id": other_encounter.pk, "symptoms": "Synthetic",
            "diagnosis": "Synthetic diagnosis", "treatment_plan": "Synthetic follow-up",
        }
        self.assertEqual(self.request("post", "/api/doctor/consultations/", self.doctor.user, body).status_code, 403)
        self.assertFalse(ConsultationNote.objects.exists())
        body["appointment_id"] = self.encounter.pk
        self.assertEqual(self.request("post", "/api/doctor/consultations/", self.doctor.user, body).status_code, 201)

    def test_vitals_reject_inconsistent_patient_organization_or_appointment(self):
        for mismatch in ({"patient_id": self.other_patient.pk}, {"organization_id": self.other_org.pk}):
            response = self.request("post", "/api/vitals/", self.nurse.user, {
                "appointment_id": self.encounter.pk, "care_task_id": self.task.pk,
                "heart_rate": 71, **mismatch,
            })
            self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(PatientVitals.objects.count(), 1)

    def test_historical_appointment_alone_cannot_authorize_vault_timeline(self):
        self.assertEqual(self.vault("timeline").status_code, 403)

    def test_missing_grant_denies_all_doctor_vault_routes(self):
        self.assert_vault_denied()

    def test_revoked_grant_denies_subsequent_requests(self):
        grant = self.create_grant()
        self.assertEqual(self.vault("health-vault").status_code, 200)
        response = self.request("delete", f"/api/patient/doctor-access/{grant.pk}/", self.patient)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Previously issued links", response.data["message"])
        self.assert_vault_denied()

    def test_expired_grant_denied_even_before_status_is_materialized(self):
        self.create_grant(expires_at=timezone.now() - timedelta(minutes=1))
        self.assert_vault_denied()
        response = self.request("get", "/api/patient/doctor-access/", self.patient)
        self.assertEqual(response.data["doctor_access_grants"][0]["status"], "EXPIRED")
        overview = self.request("get", "/api/patient/health-vault/", self.patient)
        self.assertEqual(overview.data["active_doctor_grants"], [])

    @patch("core.views.open_vault_object")
    def test_reports_only_hides_clinical_data_in_every_response(self, opener):
        self.create_grant(scope=DoctorAccessPermission.Scope.REPORTS_ONLY)
        overview = self.vault("health-vault").data
        self.assertIsNone(overview["health_summary"])
        self.assertEqual(overview["total_accessible_documents"], 1)
        self.assertNotIn("description", overview["documents"][0])
        self.assertNotIn("related_appointment", overview["documents"][0])
        timeline = self.vault("timeline").data
        self.assertEqual([entry["id"] for entry in timeline["timeline"]], [f"doc_{self.report_doc.pk}"])
        self.assertNotIn("summary", timeline["timeline"][0])
        response = self.vault(f"documents/{self.rx_doc.pk}/download")
        self.assertEqual(response.status_code, 404)
        opener.assert_not_called()
        opener.return_value.chunks.return_value = iter([b"test document"])
        permitted = self.vault(f"documents/{self.report_doc.pk}/download")
        self.assertEqual(permitted.status_code, 200)
        self.assertEqual(b"".join(permitted.streaming_content), b"test document")
        opener.assert_called_once_with(self.report_doc)

    def test_prescriptions_only_excludes_reports_and_other_documents(self):
        self.create_grant(scope=DoctorAccessPermission.Scope.PRESCRIPTIONS_ONLY)
        documents = self.vault("documents").data["documents"]
        self.assertEqual([row["id"] for row in documents], [self.rx_doc.pk])
        self.assertEqual(self.vault(f"documents/{self.report_doc.pk}/download").status_code, 404)
        self.assertEqual(self.vault("timeline").data["count"], 1)

    def test_documents_only_excludes_clinical_summary_and_non_document_events(self):
        self.create_grant(scope=DoctorAccessPermission.Scope.DOCUMENTS_ONLY)
        self.assertIsNone(self.vault("health-vault").data["health_summary"])
        timeline = self.vault("timeline").data["timeline"]
        self.assertEqual(len(timeline), 3)
        self.assertEqual({entry["type"] for entry in timeline}, {"DOCUMENT"})

    def test_missing_or_invalid_stored_scope_never_falls_back_to_full_vault(self):
        for scope in ("", "UNKNOWN"):
            self.create_grant(scope=scope)
            self.assert_vault_denied()
            DoctorAccessPermission.objects.all().delete()

    def test_grant_requires_valid_explicit_scope(self):
        self.assertEqual(self.grant_request(scope="UNSCOPED").status_code, 400)
        response = self.request("post", "/api/patient/doctor-access/", self.patient, {"doctor_id": self.doctor.pk})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(DoctorAccessPermission.objects.exists())

    def test_grant_rejects_invalid_expiry_without_replacing_existing_grant(self):
        grant = self.create_grant()
        for invalid in (0, -1, False, 1.5, "", None, "invalid", 2**63 - 1):
            with self.subTest(duration=invalid):
                self.assertEqual(self.grant_request(expires_in_days=invalid).status_code, 400)
        self.assertEqual(self.grant_request(expires_at="2000-01-01T00:00:00Z").status_code, 400)
        self.assertEqual(self.grant_request(expires_at="invalid").status_code, 400)
        grant.refresh_from_db()
        self.assertEqual(grant.status, DoctorAccessPermission.Status.ACTIVE)
        self.assertEqual(DoctorAccessPermission.objects.count(), 1)

    def test_grant_rejects_wrong_tenant_even_if_doctor_has_membership(self):
        self.add_membership(self.doctor.user, self.other_org)
        self.assertEqual(self.grant_request(organization_id=self.other_org.pk).status_code, 403)

    def test_existing_scoped_grant_cannot_switch_to_a_different_tenant(self):
        self.create_grant()
        self.add_membership(self.doctor.user, self.other_org)
        self.appointment(self.patient, self.doctor, self.other_org, day=-2)
        OrganizationMembership.objects.get(user=self.doctor.user, organization=self.org).delete()
        self.assert_vault_denied()

    def test_legacy_grant_without_organization_is_limited_to_its_original_context(self):
        self.create_grant(organization=None)
        valid = self.vault("health-vault")
        self.assertEqual(valid.status_code, 200)
        self.assertIn("latest_vitals", valid.data["health_summary"])
        self.assertIn("no-store", valid.headers["Cache-Control"])
        self.add_membership(self.doctor.user, self.other_org)
        self.appointment(self.patient, self.doctor, self.other_org, day=-2)
        OrganizationMembership.objects.get(user=self.doctor.user, organization=self.org).delete()
        self.assert_vault_denied()

    @patch("core.views.open_vault_object")
    def test_download_rechecks_grant_expiry_on_every_binary_request(self, opener):
        grant = self.create_grant(expires_at=timezone.now() + timedelta(seconds=50))
        opener.return_value.chunks.side_effect = lambda: iter([b"test document"])
        response = self.vault(f"documents/{self.report_doc.pk}/download")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"test document")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIsNone(response.headers.get("Location"))
        grant.expires_at = timezone.now() - timedelta(seconds=1)
        grant.save(update_fields=["expires_at"])
        self.assertEqual(self.vault(f"documents/{self.report_doc.pk}/download").status_code, 403)
        opener.assert_called_once_with(self.report_doc)

    def test_replacement_commits_one_active_grant_and_keeps_history(self):
        old = self.create_grant()
        response = self.grant_request(expires_in_days="7")
        self.assertEqual(response.status_code, 201, response.data)
        old.refresh_from_db()
        self.assertEqual(old.status, DoctorAccessPermission.Status.REVOKED)
        self.assertEqual(DoctorAccessPermission.objects.filter(status="ACTIVE").count(), 1)
        self.assertIsNone(self.vault("health-vault").data["health_summary"])

    def test_failed_grant_replacement_preserves_existing_active_grant(self):
        old = self.create_grant()
        with patch.object(DoctorAccessPermission.objects, "create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.grant_request(expires_in_days=7)
        old.refresh_from_db()
        self.assertEqual(old.status, DoctorAccessPermission.Status.ACTIVE)

    @patch("core.views.get_supabase_user")
    def test_bound_account_cannot_be_rebound_via_email_fallback(self, identity):
        original_uid = self.doctor.user.supabase_uid
        identity.return_value = SimpleNamespace(
            id=uuid4(), email=self.doctor.user.email, user_metadata={"full_name": "Changed"},
        )
        response = self.client.post("/api/profile/sync/", HTTP_AUTHORIZATION="Bearer other")
        self.assertEqual(response.status_code, 409)
        self.doctor.user.refresh_from_db()
        self.assertEqual(self.doctor.user.supabase_uid, original_uid)
        self.assertNotEqual(self.doctor.user.first_name, "Changed")

    @patch("core.views.get_supabase_user")
    def test_unbound_staff_account_can_link_to_its_supabase_identity(self, identity):
        invited = self.user("invited", User.Role.ORGANIZATION_ADMIN, bound=False)
        uid = uuid4()
        identity.return_value = SimpleNamespace(id=uid, email=invited.email, user_metadata={})
        response = self.client.post("/api/profile/sync/", HTTP_AUTHORIZATION="Bearer invited")
        self.assertEqual(response.status_code, 200)
        invited.refresh_from_db()
        self.assertEqual(invited.supabase_uid, uid)
        self.assertEqual(invited.role, User.Role.ORGANIZATION_ADMIN)
