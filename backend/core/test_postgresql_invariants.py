from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import time
from io import BytesIO
from threading import Barrier, Event
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, IntegrityError, connection, connections, transaction
from django.test import TransactionTestCase
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from .models import (
    Appointment,
    AuditLog,
    DoctorAccessPermission,
    DoctorProfile,
    MedicalDocument,
    Organization,
    OrganizationMembership,
    User,
    VaultStorageOperation,
)
from .test_phase_51b import example_pdf


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL trigger and row locks")
class PostgreSQLInvariantsTests(TransactionTestCase):
    def setUp(self):
        self.patient = User.objects.create_user(
            username="pg-patient", email="pg-patient@example.test", role=User.Role.PATIENT,
            supabase_uid=uuid4(),
        )
        doctor_user = User.objects.create_user(username="pg-doctor", role=User.Role.DOCTOR)
        self.doctor = DoctorProfile.objects.create(
            user=doctor_user, specialization="General", qualification="Synthetic",
            license_number="pg-test", is_verified=True,
        )
        self.organization = Organization.objects.create(
            name="Synthetic PostgreSQL hospital", organization_type=Organization.OrganizationType.HOSPITAL,
            registration_number="pg-test", email="pg-org@example.test",
            verification_status=Organization.VerificationStatus.APPROVED,
            created_by=self.patient,
        )
        OrganizationMembership.objects.create(
            user=doctor_user, organization=self.organization, role=User.Role.DOCTOR,
        )

    def test_raw_audit_writes_are_rejected_and_the_transaction_rolls_back(self):
        event = AuditLog.objects.create(action=AuditLog.Action.DOCTOR_ACCESS_GRANT)
        for statement in (
            "UPDATE core_auditlog SET target_id = 'changed' WHERE id = %s",
            "DELETE FROM core_auditlog WHERE id = %s",
        ):
            with self.subTest(statement=statement):
                with self.assertRaises(DatabaseError) as error, transaction.atomic():
                    AuditLog.objects.create(action=AuditLog.Action.DOCTOR_ACCESS_REVOKE)
                    with connection.cursor() as cursor:
                        cursor.execute(statement, [event.pk])
                self.assertEqual(error.exception.__cause__.sqlstate, "42501")
                self.assertEqual(list(AuditLog.objects.values_list("pk", "target_id")), [(event.pk, "")])

    def test_database_rejects_duplicate_active_grants(self):
        pair = {"patient": self.patient, "doctor": self.doctor, "organization": self.organization}
        DoctorAccessPermission.objects.create(**pair)
        with self.assertRaises(IntegrityError) as error, transaction.atomic():
            DoctorAccessPermission.objects.create(**pair)
        self.assertEqual(error.exception.__cause__.diag.constraint_name, "unique_active_patient_doctor_grant")
        DoctorAccessPermission.objects.create(**pair, status=DoctorAccessPermission.Status.REVOKED)
        self.assertEqual(DoctorAccessPermission.objects.filter(status="ACTIVE").count(), 1)

    def test_concurrent_grant_replacement_keeps_one_active_grant_and_history(self):
        Appointment.objects.create(
            doctor=self.doctor, patient=self.patient, organization=self.organization,
            appointment_date=timezone.localdate(), start_time=time(9), end_time=time(9, 30),
            patient_name="Synthetic patient", patient_age=35, patient_gender="Other",
            patient_phone="0000000000", reason_for_visit="Synthetic care encounter",
            status=Appointment.Status.COMPLETED,
        )
        DoctorAccessPermission.objects.create(
            patient=self.patient, doctor=self.doctor, organization=self.organization,
        )
        identity = SimpleNamespace(id=str(self.patient.supabase_uid), email=self.patient.email, user_metadata={})
        start = Barrier(2, timeout=10)

        def replace(scope):
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET statement_timeout = '15s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    session = cursor.fetchone()[0]
                start.wait()
                response = APIClient().post(
                    "/api/patient/doctor-access/",
                    {"doctor_id": self.doctor.pk, "organization_id": self.organization.pk, "scope": scope},
                    format="json", HTTP_AUTHORIZATION=f"Bearer {identity.id}",
                )
                return session, response.status_code
            finally:
                connections.close_all()

        with patch("core.views.get_supabase_user", return_value=identity):
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(replace, ("DOCUMENTS_ONLY", "REPORTS_ONLY")))
        self.assertEqual([status for _, status in results], [201, 201])
        self.assertEqual(len({session for session, _ in results}), 2)
        self.assertEqual(DoctorAccessPermission.objects.filter(status="ACTIVE").count(), 1)
        self.assertEqual(DoctorAccessPermission.objects.filter(status="REVOKED").count(), 2)
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.DOCTOR_ACCESS_GRANT).count(), 2)

    def test_concurrent_upload_replay_only_writes_one_object(self):
        identity = SimpleNamespace(id=str(self.patient.supabase_uid))
        upload_id = str(uuid4())
        both_started = Barrier(2, timeout=10)
        storage_started = Event()
        release_storage = Event()
        png = BytesIO()
        Image.new("RGB", (2, 2)).save(png, format="PNG")

        def submit(name, contents, mime):
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET statement_timeout = '15s'")
                both_started.wait()
                return APIClient().post(
                    "/api/patient/documents/upload/",
                    {"upload_attempt_id": upload_id, "file": SimpleUploadedFile(
                        name, contents, content_type=mime,
                    )},
                    format="multipart", HTTP_AUTHORIZATION=f"Bearer {identity.id}",
                )
            finally:
                connections.close_all()

        def hold_storage(*_args):
            storage_started.set()
            if not release_storage.wait(timeout=15):
                raise TimeoutError("Synthetic storage release was not signaled")

        with patch("core.views.get_supabase_user", return_value=identity), patch(
            "core.views.upload_vault_object", side_effect=hold_storage,
        ) as storage, ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(submit, "synthetic.pdf", example_pdf(), "application/pdf"),
                executor.submit(submit, "synthetic.png", png.getvalue(), "image/png"),
            ]
            try:
                self.assertTrue(storage_started.wait(timeout=10))
                completed, _ = wait(futures, timeout=10, return_when=FIRST_COMPLETED)
                self.assertEqual(len(completed), 1)
                retry = completed.pop().result()
                self.assertEqual(retry.status_code, 409)
                self.assertEqual(retry.data["upload_status"], "pending")
            finally:
                release_storage.set()
            self.assertEqual(sorted(future.result().status_code for future in futures), [201, 409])
            storage.assert_called_once()

        self.assertEqual(MedicalDocument.objects.count(), 1)
        self.assertEqual(VaultStorageOperation.objects.count(), 1)
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.DOCUMENT_UPLOAD).count(), 1)
