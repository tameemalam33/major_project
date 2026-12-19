import json
from datetime import time, timedelta
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from pypdf import PdfWriter
from rest_framework.test import APIClient
from storage3.exceptions import StorageApiError

from .clinical_services import log_audit_event
from .models import (
    Appointment, AuditLog, DoctorAccessPermission, DoctorProfile, HealthcareStory,
    MedicalDocument, Organization, OrganizationMembership, User, VaultStorageOperation,
)
from .vault_services import MAX_UPLOAD_SIZE, generate_vault_storage_path, validate_medical_file
from .vault_storage import VaultStorageError, open_vault_object, remove_vault_object, upload_vault_object
from .vault_upload_diagnostics import trace_provider_request, trace_provider_response


def example_pdf():
    writer = PdfWriter()
    writer.add_blank_page(width=144, height=144)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class Phase51BFixtures:
    @classmethod
    def setUpTestData(cls):
        cls.patient = cls.user("patient", User.Role.PATIENT)
        cls.other_patient = cls.user("other-patient", User.Role.PATIENT)
        cls.doctor_user = cls.user("doctor", User.Role.DOCTOR)
        cls.admin = cls.user("org-admin", User.Role.ORGANIZATION_ADMIN)
        cls.other_admin = cls.user("other-admin", User.Role.ORGANIZATION_ADMIN)
        cls.superadmin = cls.user("super-admin", User.Role.SUPER_ADMIN, is_staff=True, is_superuser=True)
        cls.org = cls.organization("org")
        cls.other_org = cls.organization("other-org")
        cls.doctor = DoctorProfile.objects.create(
            user=cls.doctor_user, specialization="General", qualification="Synthetic",
            license_number="test-license", is_verified=True,
        )
        for actor, organization in ((cls.doctor_user, cls.org), (cls.admin, cls.org), (cls.other_admin, cls.other_org)):
            OrganizationMembership.objects.create(user=actor, organization=organization, role=actor.role)
        Appointment.objects.create(
            patient=cls.patient, doctor=cls.doctor, organization=cls.org,
            appointment_date=timezone.localdate(), start_time=time(9), end_time=time(9, 30),
            patient_name="Synthetic Patient", patient_age=35, patient_gender="Other",
            patient_phone="000000", reason_for_visit="Synthetic visit", status=Appointment.Status.COMPLETED,
        )

    @staticmethod
    def user(name, role, **fields):
        return User.objects.create_user(
            username=name, email=f"{name}@example.test", role=role, supabase_uid=uuid4(), **fields
        )

    @classmethod
    def organization(cls, name):
        return Organization.objects.create(
            name=name, organization_type=Organization.OrganizationType.HOSPITAL,
            registration_number=name, email=f"{name}@example.test", created_by=cls.superadmin,
            verification_status=Organization.VerificationStatus.APPROVED,
        )

    def setUp(self):
        self.client = APIClient()
        patcher = patch("core.views.get_supabase_user", side_effect=lambda token: SimpleNamespace(id=token))
        patcher.start()
        self.addCleanup(patcher.stop)

    def request(self, method, path, actor=None, data=None, form="json", **headers):
        if actor is not None:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {actor.supabase_uid}"
        return getattr(self.client, method)(path, data=data, format=form, **headers)


class VaultStorageReliabilityTests(Phase51BFixtures, TestCase):
    def upload(self, *, content=None, name="synthetic.pdf", mime="application/pdf", actor=None, **fields):
        data = example_pdf() if content is None else content
        file = SimpleUploadedFile(name, data, content_type=mime)
        return self.request("post", "/api/patient/documents/upload/", actor or self.patient,
                            {"file": file, **fields}, form="multipart")

    def document(self, category=MedicalDocument.Category.LAB_REPORT, **overrides):
        return MedicalDocument.objects.create(**{
            "patient": self.patient, "uploaded_by": self.patient,
            "category": category, "title": "Confidential synthetic filename and diagnosis",
            "file_name": "private-fixture.pdf", "file_type": "application/pdf", "file_size": 4,
            "storage_path": generate_vault_storage_path(str(self.patient.supabase_uid), ".pdf"),
            **overrides,
        })

    def grant(self, scope=DoctorAccessPermission.Scope.FULL_VAULT, **fields):
        return DoctorAccessPermission.objects.create(
            patient=self.patient, doctor=self.doctor, organization=self.org, scope=scope, **fields
        )

    def download(self, document, actor, **headers):
        url = (
            f"/api/doctor/patients/{self.patient.pk}/documents/{document.pk}/download/"
            if actor == self.doctor_user else f"/api/patient/documents/{document.pk}/download/"
        )
        return self.request("get", url, actor, **headers)

    def archive(self, document):
        return self.request("delete", f"/api/patient/documents/{document.pk}/", self.patient)

    def test_patient_overview_health_is_bounded_and_isolated(self):
        own = [self.document(title=f"Synthetic document {index}") for index in range(4)]
        self.document(title="Archived fixture", is_archived=True)
        self.document(patient=self.other_patient, uploaded_by=self.other_patient,
                      storage_path=generate_vault_storage_path(str(self.other_patient.supabase_uid), ".pdf"))
        self.grant()

        path = "/api/patient/overview/?include=health"
        with self.assertNumQueries(11):
            response = self.request("get", path, self.patient)
        self.assertEqual(response.status_code, 200)
        health = response.data["health"]
        self.assertEqual([item["id"] for item in health["recent_documents"]], [doc.pk for doc in own[:0:-1]])
        self.assertEqual(health["active_grants"], 1)
        self.assertNotIn("storage_path", health["recent_documents"][0])
        self.assertEqual(self.request("get", path, self.doctor_user).status_code, 403)
        with self.assertNumQueries(4):
            legacy = self.request("get", "/api/patient/overview/", self.patient)
        self.assertNotIn("health", legacy.data)

    def test_patient_profile_edits_survive_verification(self):
        profile = "/api/patient/profile/"
        saved = self.request("patch", profile, self.patient, {"full_name": "Updated Patient", "phone_number": ""})
        self.assertEqual(saved.status_code, 200)
        with patch("core.views.get_supabase_user", return_value=SimpleNamespace(
            id=self.patient.supabase_uid, email=self.patient.email,
            user_metadata={"full_name": "Signup Name", "phone_number": "0123456789"},
        )):
            verified = self.request("post", "/api/profile/sync/", self.patient)
        self.assertEqual(verified.status_code, 200)
        self.assertEqual(verified.data["full_name"], "Updated Patient")
        self.assertEqual(self.request("get", profile, self.patient).data["phone_number"], "")

    def test_vault_document_list_uses_bounded_queries(self):
        for index in range(5):
            self.document(title=f"Synthetic document {index}", related_doctor=self.doctor, related_organization=self.org)
        with self.assertNumQueries(2):
            response = self.request("get", "/api/patient/documents/", self.patient)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 5)

    @patch("core.views.upload_vault_object")
    def test_successful_upload_creates_metadata_and_finishes_intent(self, storage):
        response = self.upload(category=MedicalDocument.Category.ECG_REPORT)
        self.assertEqual(response.status_code, 201, response.data)
        document = MedicalDocument.objects.get()
        self.assertEqual(document.category, MedicalDocument.Category.ECG_REPORT)
        self.assertEqual(document.file_size, len(example_pdf()))
        self.assertEqual(document.file_name, "synthetic.pdf")
        self.assertTrue(document.storage_path.startswith(f"vault/{self.patient.supabase_uid}/"))
        self.assertNotIn("storage_path", response.data["document"])
        self.assertEqual(storage.call_args.args[0], document.storage_path)
        operation = VaultStorageOperation.objects.get()
        self.assertIsNotNone(operation.completed_at)
        self.assertEqual(operation.document_id, document.pk)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.DOCUMENT_UPLOAD, target_id=str(document.pk)).exists())

    @patch("core.views.upload_vault_object")
    def test_replaying_a_committed_attempt_returns_the_existing_document(self, storage):
        attempt_id = str(uuid4())
        committed = self.upload(upload_attempt_id=attempt_id)
        replayed = self.upload(upload_attempt_id=attempt_id)
        self.assertEqual(committed.status_code, 201)
        self.assertEqual(replayed.status_code, 200)
        self.assertEqual(committed.data["document"]["id"], replayed.data["document"]["id"])
        self.assertIn("no-store", replayed["Cache-Control"])
        self.assertEqual(VaultStorageOperation.objects.count(), 1)
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.DOCUMENT_UPLOAD).count(), 1)
        storage.assert_called_once()

        other = self.upload(upload_attempt_id=attempt_id, actor=self.other_patient)
        self.assertEqual(other.status_code, 201)
        self.assertNotEqual(other.data["document"]["id"], replayed.data["document"]["id"])
        document = MedicalDocument.objects.get(patient=self.patient)
        MedicalDocument.objects.filter(pk=document.pk).update(is_archived=True)
        archived = self.upload(upload_attempt_id=attempt_id)
        self.assertEqual(archived.status_code, 409)
        self.assertEqual(archived.data["upload_status"], "retry_allowed")
        self.assertNotIn("document", archived.data)
        self.assertEqual(storage.call_count, 2)

    @patch("core.vault_storage.private_storage_bucket")
    @patch("core.vault_storage.remove_vault_object")
    def test_ambiguous_storage_timeout_does_not_duplicate_the_object(self, remove, bucket):
        objects = {}
        upload = bucket.return_value.__enter__.return_value.upload

        def write_then_timeout(path, contents, _options):
            objects[path] = contents
            raise httpx.ReadTimeout("synthetic response loss after object creation")

        upload.side_effect = write_then_timeout
        attempt_id = str(uuid4())
        failure = self.upload(upload_attempt_id=attempt_id)
        self.assertEqual(failure.status_code, 503)
        pending = self.upload(upload_attempt_id=attempt_id)
        self.assertEqual(pending.status_code, 409)
        self.assertEqual(pending.data["upload_status"], "pending")
        upload.assert_called_once()
        operation = VaultStorageOperation.objects.get()
        self.assertEqual(set(objects), {operation.storage_path})
        self.assertFalse(MedicalDocument.objects.exists())
        self.assertEqual(operation.last_error, "read_timeout")
        audit = AuditLog.objects.get(action=AuditLog.Action.DOCUMENT_UPLOAD_FAILED)
        self.assertEqual(audit.details, {
            "outcome": "read_timeout", "phase": "storage_write", "request_id": failure["X-Vault-Request-ID"],
        })

        VaultStorageOperation.objects.update(ready_after=timezone.now())
        remove.side_effect = lambda path, **_options: objects.pop(path)
        call_command("reconcile_vault_storage", "--apply", stdout=StringIO())
        self.assertFalse(objects)
        self.assertEqual(self.upload(upload_attempt_id=attempt_id).data["upload_status"], "retry_allowed")
        upload.side_effect = lambda path, *_: SimpleNamespace(full_path=f"health-vault/{path}")
        self.assertEqual(self.upload(upload_attempt_id=str(uuid4())).status_code, 201)
        self.assertEqual(MedicalDocument.objects.count(), 1)

    @patch("core.vault_storage.private_storage_bucket", side_effect=httpx.ConnectTimeout("synthetic preflight timeout"))
    def test_storage_preflight_timeout_can_be_safely_retried(self, _bucket):
        attempt_id = str(uuid4())
        response = self.upload(upload_attempt_id=attempt_id)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["upload_status"], "retry_allowed")
        self.assertIsNotNone(VaultStorageOperation.objects.get().completed_at)
        audit = AuditLog.objects.get(action=AuditLog.Action.DOCUMENT_UPLOAD_FAILED)
        self.assertEqual(audit.details, {
            "outcome": "connect_timeout", "phase": "storage_preflight", "request_id": response["X-Vault-Request-ID"],
        })

    @patch("core.vault_storage.private_storage_bucket")
    def test_storage_write_connection_failure_can_be_resubmitted_without_cleanup(self, bucket):
        upload = bucket.return_value.__enter__.return_value.upload
        upload.side_effect = httpx.ConnectError("synthetic connection failure")
        response = self.upload(upload_attempt_id=uuid4())
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["upload_status"], "retry_allowed")
        self.assertTrue(VaultStorageOperation.objects.filter(last_error="connection_failed", completed_at__isnull=False).exists())
        upload.assert_called_once()

    @patch("core.vault_storage.private_storage_bucket")
    def test_provider_failure_log_correlates_gateway_response_without_private_fields(self, bucket):
        upstream = str(uuid4())
        upload = bucket.return_value.__enter__.return_value.upload

        def simulated_gateway(request):
            self.assertRegex(request.headers["traceparent"], r"^00-[0-9a-f]{32}-[0-9a-f]{16}-00$")
            return httpx.Response(503, headers={"sb-request-id": upstream}, json={"error": "private upstream payload"})

        with httpx.Client(
            transport=httpx.MockTransport(simulated_gateway),
            event_hooks={"request": [trace_provider_request], "response": [trace_provider_response]},
        ) as http:
            def invoke_storage(path, contents, _options):
                result = http.post("https://synthetic.example.test/storage/" + path, content=contents)
                self.assertEqual(result.status_code, 503)
                raise StorageApiError("private upstream payload", "SyntheticError", result.status_code)

            upload.side_effect = invoke_storage
            with self.assertLogs("core.vault_upload", level="INFO") as log:
                response = self.upload(title="Private fixture title", upload_attempt_id=uuid4())
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["upload_status"], "pending")
        event = json.loads(log.records[0].args[0])
        self.assertEqual(event["request_id"], response["X-Vault-Request-ID"])
        self.assertEqual(event["stage"], "storage_write")
        self.assertEqual(event["outcome"], "provider_unavailable")
        self.assertIn("validation", event["stage_ms"])
        self.assertIn("storage_write", event["stage_ms"])
        self.assertEqual(event["provider"][0]["provider_request_id"], upstream)
        self.assertEqual(event["provider"][0]["status"], 503)
        for private_value in ("Private fixture title", "private upstream payload", "vault/", str(self.patient.supabase_uid)):
            self.assertNotIn(private_value, log.output[0])
            self.assertNotIn(private_value, response.content.decode())
        upload.assert_called_once()

    @patch("core.views.upload_vault_object", side_effect=VaultStorageError("unavailable"))
    def test_storage_failure_leaves_no_successful_document(self, _storage):
        response = self.upload()
        self.assertEqual(response.status_code, 503)
        self.assertFalse(MedicalDocument.objects.exists())
        self.assertIsNone(VaultStorageOperation.objects.get().completed_at)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.DOCUMENT_UPLOAD_FAILED).exists())

    @patch("core.views.upload_vault_object")
    @patch("core.vault_storage.remove_vault_object")
    def test_metadata_failure_attempts_object_cleanup(self, remove, _upload):
        with patch.object(MedicalDocument.objects, "create", side_effect=IntegrityError("synthetic SQL failure")):
            response = self.upload()
        operation = VaultStorageOperation.objects.get()
        self.assertEqual(response.status_code, 503)
        remove.assert_called_once_with(operation.storage_path, retry_missing=True)
        self.assertIsNotNone(operation.completed_at)
        self.assertFalse(MedicalDocument.objects.exists())
        audit = AuditLog.objects.get(action=AuditLog.Action.DOCUMENT_UPLOAD_FAILED)
        self.assertEqual(audit.details, {
            "outcome": "database_error", "phase": "metadata", "request_id": response["X-Vault-Request-ID"],
        })

    @patch("core.views.upload_vault_object")
    @patch("core.vault_storage.remove_vault_object", side_effect=VaultStorageError("unavailable"))
    def test_failed_cleanup_is_queued_and_audited(self, _remove, _upload):
        with patch.object(MedicalDocument.objects, "create", side_effect=IntegrityError("synthetic SQL failure")):
            self.assertEqual(self.upload().status_code, 503)
        operation = VaultStorageOperation.objects.get()
        self.assertEqual(operation.last_error, "unavailable")
        self.assertEqual(operation.attempts, 1)
        self.assertIsNone(operation.completed_at)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.DOCUMENT_STORAGE_FAILED).exists())

    @patch("core.views.upload_vault_object", side_effect=VaultStorageError("conflict"))
    @patch("core.vault_storage.remove_vault_object")
    def test_upload_key_conflict_never_deletes_the_existing_object(self, remove, _upload):
        self.assertEqual(self.upload().status_code, 503)
        operation = VaultStorageOperation.objects.get()
        self.assertTrue(operation.manual_review)
        call_command("reconcile_vault_storage", "--apply", stdout=StringIO())
        remove.assert_not_called()

    @patch("core.vault_storage.remove_vault_object", side_effect=VaultStorageError("unavailable"))
    @patch("core.views.open_vault_object")
    def test_deletion_failure_is_reported_and_archived_document_is_inaccessible(self, opener, _remove):
        document = self.document()
        response = self.archive(document)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data["deletion_status"], "pending")
        document.refresh_from_db()
        self.assertTrue(document.is_archived)
        self.assertEqual(self.download(document, self.patient).status_code, 404)
        self.grant()
        self.assertEqual(self.download(document, self.doctor_user).status_code, 404)
        opener.assert_not_called()
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.DOCUMENT_ARCHIVE).exists())
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.DOCUMENT_STORAGE_FAILED).exists())

    @patch("core.vault_storage.remove_vault_object")
    def test_repeated_archive_is_safe_and_records_completed_physical_deletion(self, remove):
        document = self.document()
        for _ in range(2):
            response = self.archive(document)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data["deletion_status"], "completed")
        self.assertEqual(VaultStorageOperation.objects.count(), 1)
        self.assertTrue(MedicalDocument.objects.filter(pk=document.pk, is_archived=True).exists())
        remove.assert_called_once_with(document.storage_path, retry_missing=False)
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.DOCUMENT_STORAGE_REMOVED).count(), 1)

    @patch("core.views.upload_vault_object")
    def test_client_supplied_storage_paths_are_rejected(self, upload):
        response = self.upload(storage_path="vault/1/../example.pdf")
        self.assertEqual(response.status_code, 400)
        upload.assert_not_called()

    @patch("core.vault_storage.private_storage_bucket")
    def test_traversal_and_cross_patient_storage_keys_are_never_requested(self, storage):
        for key in (
            "vault/1/../other.pdf", "vault/1/%2e%2e.pdf",
            generate_vault_storage_path(str(self.other_patient.supabase_uid), ".pdf"),
        ):
            response = self.download(self.document(storage_path=key), self.patient)
            self.assertEqual(response.status_code, 503)
            self.assertNotIn(key, str(response.data))
        storage.assert_not_called()

    @patch("core.views.upload_vault_object")
    def test_truncated_and_spoofed_files_do_not_reach_storage(self, upload):
        for name, mime, content in (
            ("broken.pdf", "application/pdf", b"%PDF-1.7\ntruncated\n%%EOF"),
            ("broken.png", "image/png", b"\x89PNG\r\n\x1a\ntruncated"),
            ("broken.jpg", "image/jpeg", b"\xff\xd8\xffbad"),
            ("empty.pdf", "application/pdf", b""),
            ("wrong-type.pdf", "image/png", example_pdf()),
        ):
            with self.subTest(name=name):
                self.assertEqual(self.upload(content=content, name=name, mime=mime).status_code, 400)
        upload.assert_not_called()

    def test_valid_jpg_jpeg_and_png_are_parsed(self):
        for file_format, extension, mime in (("PNG", "png", "image/png"), ("JPEG", "jpg", "image/jpeg"), ("JPEG", "jpeg", "image/jpeg")):
            data = BytesIO()
            Image.new("RGB", (2, 2), "white").save(data, format=file_format)
            file = SimpleUploadedFile("synthetic." + extension, data.getvalue(), content_type=mime)
            self.assertTrue(validate_medical_file(file)[0])
            self.assertEqual(file.tell(), 0)

    @patch("core.views.upload_vault_object")
    def test_size_limit_and_dangerous_basename(self, upload):
        self.assertEqual(self.upload(content=b"x" * (MAX_UPLOAD_SIZE + 1)).status_code, 400)
        self.assertEqual(self.upload(name="CON.pdf").status_code, 400)
        upload.assert_not_called()

    @patch("core.views.open_vault_object")
    def test_unauthorized_and_anonymous_downloads_never_open_storage(self, opener):
        document = self.document()
        self.assertEqual(self.download(document, self.other_patient).status_code, 404)
        self.assertEqual(self.download(document, None).status_code, 401)
        self.assertEqual(self.download(document, self.doctor_user).status_code, 403)
        opener.assert_not_called()

    @patch("core.views.open_vault_object")
    def test_revoked_and_expired_doctor_grants_deny_new_downloads(self, opener):
        document = self.document()
        grant = self.grant()
        revoke = self.request("delete", f"/api/patient/doctor-access/{grant.pk}/", self.patient)
        self.assertEqual(revoke.status_code, 200)
        self.assertEqual(self.download(document, self.doctor_user).status_code, 403)
        self.grant(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.download(document, self.doctor_user).status_code, 403)
        opener.assert_not_called()

    @patch("core.views.open_vault_object")
    def test_binary_headers_exclude_storage_path_and_prevent_caching(self, opener):
        document = self.document()
        opener.return_value.chunks.return_value = iter([b"data"])
        response = self.download(document, self.patient)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.streaming)
        self.assertEqual(response.headers["Content-Length"], "4")
        self.assertEqual(response.headers["Content-Type"], "application/pdf")
        self.assertIn("attachment;", response.headers["Content-Disposition"])
        self.assertIn("private-fixture.pdf", response.headers["Content-Disposition"])
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("private", response.headers["Cache-Control"])
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertIsNone(response.headers.get("Location"))
        self.assertNotIn(document.storage_path, str(response.headers))
        self.assertEqual(b"".join(response.streaming_content), b"data")
        opener.return_value.close.assert_called_once()

    @patch("core.views.open_vault_object")
    def test_report_scope_includes_ecg_and_excludes_bills(self, opener):
        ecg = self.document(MedicalDocument.Category.ECG_REPORT)
        bill = self.document(MedicalDocument.Category.MEDICAL_BILL)
        self.grant(DoctorAccessPermission.Scope.REPORTS_ONLY)
        response = self.request("get", f"/api/doctor/patients/{self.patient.pk}/documents/", self.doctor_user)
        self.assertEqual([row["id"] for row in response.data["documents"]], [ecg.pk])
        self.assertEqual(self.download(bill, self.doctor_user).status_code, 404)
        opener.assert_not_called()
        opener.return_value.chunks.return_value = iter([b"data"])
        response = self.download(ecg, self.doctor_user)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"data")

    @patch("core.views.open_vault_object")
    def test_prescriptions_scope_rejects_bills_and_ecgs(self, opener):
        self.grant(DoctorAccessPermission.Scope.PRESCRIPTIONS_ONLY)
        for category in (MedicalDocument.Category.ECG_REPORT, MedicalDocument.Category.MEDICAL_BILL):
            self.assertEqual(self.download(self.document(category), self.doctor_user).status_code, 404)
        opener.assert_not_called()

    @patch("core.views.open_vault_object", side_effect=VaultStorageError("unavailable"))
    def test_storage_read_failure_returns_safe_noncacheable_error(self, _opener):
        document = self.document()
        response = self.download(document, self.patient)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(document.storage_path, str(response.data))
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.DOCUMENT_TRANSFER_FAILED).exists())

    @patch("core.vault_storage.remove_vault_object")
    def test_reconciliation_dry_run_reports_unknown_objects_without_removing_them(self, remove):
        document = self.document()
        known = generate_vault_storage_path(str(self.patient.supabase_uid), ".pdf")
        operation = VaultStorageOperation.objects.create(
            kind=VaultStorageOperation.Kind.UPLOAD_CLEANUP, storage_path=known,
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "inventory.json"
            path.write_text(json.dumps([known, "unknown-object"]), encoding="utf8")
            output = StringIO()
            call_command("reconcile_vault_storage", "--dry-run", "--inventory", str(path), stdout=output)
            self.assertIn("Active metadata entries missing objects: 1", output.getvalue())
            self.assertIn("Objects without metadata or a pending job: 1", output.getvalue())
            self.assertNotIn(document.storage_path, output.getvalue())
            remove.assert_not_called()
            call_command("reconcile_vault_storage", "--apply", "--inventory", str(path), stdout=StringIO())
        remove.assert_called_once_with(known, retry_missing=False)
        operation.refresh_from_db()
        self.assertIsNotNone(operation.completed_at)

    @patch("core.vault_storage.remove_vault_object")
    def test_reconciliation_refuses_to_remove_an_active_document(self, remove):
        document = self.document()
        job = VaultStorageOperation.objects.create(
            kind=VaultStorageOperation.Kind.UPLOAD_CLEANUP, storage_path=document.storage_path,
        )
        call_command("reconcile_vault_storage", "--apply", stdout=StringIO())
        job.refresh_from_db()
        self.assertTrue(job.manual_review)
        remove.assert_not_called()

    @patch("core.vault_storage.private_storage_bucket")
    def test_storage_upload_rejects_invalid_response_and_uses_no_upsert(self, bucket):
        path = generate_vault_storage_path(str(self.patient.supabase_uid), ".pdf")
        upload = bucket.return_value.__enter__.return_value.upload
        upload.return_value = SimpleNamespace(full_path="unexpected")
        with self.assertRaisesRegex(VaultStorageError, "invalid_response"):
            upload_vault_object(path, b"data", "application/pdf")
        self.assertEqual(upload.call_args.args[2]["x-upsert"], "false")

    @patch("core.vault_storage.storage_client")
    def test_public_bucket_preflight_blocks_upload(self, storage):
        storage.return_value.get_bucket.return_value = SimpleNamespace(id="health-vault", public=True)
        path = generate_vault_storage_path(str(self.patient.supabase_uid), ".pdf")
        with self.assertRaisesRegex(VaultStorageError, "bucket_not_private"):
            upload_vault_object(path, b"data", "application/pdf")
        storage.return_value.from_.assert_not_called()
        storage.return_value.__exit__.assert_called_once()

    @patch("core.vault_storage.storage_client")
    def test_empty_storage_removal_is_verified_against_object_info(self, storage):
        bucket = storage.return_value.from_.return_value
        bucket.remove.return_value = []
        bucket.info.side_effect = StorageApiError("synthetic missing", "NoSuchKey", 404)
        path = generate_vault_storage_path(str(self.patient.supabase_uid), ".pdf")
        remove_vault_object(path)
        bucket.info.assert_called_once_with(path)
        storage.return_value.__exit__.assert_called_once()

    @override_settings(SUPABASE_URL="https://storage.example.test", SUPABASE_SECRET_KEY="local-test-placeholder")
    @patch("core.vault_storage.private_storage_bucket")
    def test_http_stream_uses_authenticated_endpoint_and_enforces_length(self, _bucket):
        document = self.document()

        def handler(request):
            self.assertEqual(request.url.path, "/storage/v1/object/authenticated/health-vault/" + document.storage_path)
            self.assertEqual(request.headers["apikey"], "local-test-placeholder")
            self.assertEqual(request.headers["authorization"], "Bearer local-test-placeholder")
            return httpx.Response(
                200, headers={"Content-Type": "application/pdf", "Content-Length": "4"},
                stream=httpx.ByteStream(b"data"),
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        with patch("core.vault_storage.httpx.Client", return_value=client):
            stream = open_vault_object(document)
            try:
                self.assertEqual(b"".join(stream.chunks()), b"data")
            finally:
                stream.close()
        self.assertTrue(client.is_closed)

    @override_settings(SUPABASE_URL="https://storage.example.test", SUPABASE_SECRET_KEY="local-test-placeholder")
    @patch("core.vault_storage.private_storage_bucket")
    def test_http_stream_rejects_redirect_or_unexpected_length_and_closes_client(self, _bucket):
        document = self.document()
        for response in (
            httpx.Response(302, headers={"Location": "https://other.example.test/"}),
            httpx.Response(200, headers={"Content-Type": "application/pdf", "Content-Length": "9"}),
        ):
            client = httpx.Client(transport=httpx.MockTransport(lambda request: response))
            with patch("core.vault_storage.httpx.Client", return_value=client):
                with self.assertRaises(VaultStorageError):
                    open_vault_object(document)
            self.assertTrue(client.is_closed)

    def test_grant_creation_and_revocation_audited(self):
        response = self.request("post", "/api/patient/doctor-access/", self.patient, {
            "doctor_id": self.doctor.pk, "organization_id": self.org.pk,
            "scope": "REPORTS_ONLY", "expires_in_days": 3,
        })
        self.assertEqual(response.status_code, 201, response.data)
        grant_id = response.data["grant"]["id"]
        self.assertEqual(self.request("delete", f"/api/patient/doctor-access/{grant_id}/", self.patient).status_code, 200)
        self.assertEqual(set(AuditLog.objects.filter(target_id=str(grant_id)).values_list("action", flat=True)),
                         {AuditLog.Action.DOCTOR_ACCESS_GRANT, AuditLog.Action.DOCTOR_ACCESS_REVOKE})

    def test_audit_allowlist_and_peer_address_exclude_sensitive_values(self):
        request = SimpleNamespace(META={
            "REMOTE_ADDR": "192.0.2.20", "HTTP_X_FORWARDED_FOR": "198.51.100.3",
            "HTTP_USER_AGENT": "untrusted token-like value",
        })
        row = log_audit_event(
            AuditLog.Action.DOCUMENT_UPLOAD, actor=self.patient, target_model="MedicalDocument",
            target_id=1, request=request,
            details={"file_name": "private-name.pdf", "description": "private diagnosis",
                     "token": "private token", "scope": "a secret", "file_size": 9,
                     "category": MedicalDocument.Category.ECG_REPORT},
        )
        self.assertEqual(row.details, {"file_size": 9, "category": MedicalDocument.Category.ECG_REPORT})
        self.assertEqual(row.ip_address, "192.0.2.20")
        self.assertEqual(row.user_agent, "")

    def test_audit_failure_is_visible_without_exception_payload_and_preserves_transaction(self):
        with patch.object(AuditLog.objects, "create", side_effect=IntegrityError("private filename")):
            with self.assertLogs("core.clinical_services", "ERROR") as captured:
                self.assertIsNone(log_audit_event(AuditLog.Action.DOCUMENT_UPLOAD_FAILED))
        self.assertIn("could not be written", captured.output[0])
        self.assertNotIn("private filename", str(captured.output))
        self.assertTrue(User.objects.filter(pk=self.patient.pk).exists())

    def test_audit_rows_are_read_only_for_orm_admin_and_http(self):
        row = log_audit_event(AuditLog.Action.DOCUMENT_ARCHIVE, actor=self.patient)
        with self.assertRaises(PermissionDenied):
            AuditLog.objects.filter(pk=row.pk).update(details={"changed": True})
        with self.assertRaises(PermissionDenied):
            row.delete()
        with self.assertRaises(PermissionDenied):
            AuditLog.objects.filter(pk=row.pk).delete()
        with self.assertRaises(PermissionDenied):
            row.save()
        self.assertEqual(self.request("get", "/api/superadmin/audit-logs/", self.patient).status_code, 403)
        self.assertEqual(self.request("post", "/api/superadmin/audit-logs/", self.superadmin).status_code, 405)
        self.client.force_login(self.superadmin)
        self.assertEqual(self.client.get(reverse("admin:core_auditlog_change", args=[row.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse("admin:core_auditlog_change", args=[row.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:core_auditlog_delete", args=[row.pk])).status_code, 403)

    @patch("core.views.open_vault_object")
    def test_audit_distinguishes_authorization_from_stream_completion(self, opener):
        document = self.document()
        opener.return_value.chunks.return_value = iter([b"da", b"ta"])
        response = self.download(document, self.patient)
        events = AuditLog.objects.filter(target_id=str(document.pk)).order_by("pk")
        self.assertEqual(list(events.values_list("action", flat=True)), [
            AuditLog.Action.DOCUMENT_ACCESS_REQUESTED, AuditLog.Action.DOCUMENT_ACCESS_AUTHORIZED,
        ])
        self.assertEqual(b"".join(response.streaming_content), b"data")
        self.assertEqual(list(events.values_list("action", flat=True))[-2:], [
            AuditLog.Action.DOCUMENT_TRANSFER_STARTED, AuditLog.Action.DOCUMENT_TRANSFER_COMPLETED,
        ])
        self.assertEqual(events.last().details["bytes_streamed"], 4)

    @patch("core.views.open_vault_object")
    def test_interrupted_download_records_failed_transfer_and_partial_byte_count(self, opener):
        def interrupted_body():
            yield b"da"
            raise VaultStorageError("interrupted")

        document = self.document()
        opener.return_value.chunks.return_value = interrupted_body()
        response = self.download(document, self.patient)

        with self.assertRaises(VaultStorageError):
            b"".join(response.streaming_content)

        events = AuditLog.objects.filter(
            target_model="MedicalDocument", target_id=str(document.pk),
        ).order_by("pk")
        self.assertEqual(list(events.values_list("action", flat=True)), [
            AuditLog.Action.DOCUMENT_ACCESS_REQUESTED,
            AuditLog.Action.DOCUMENT_ACCESS_AUTHORIZED,
            AuditLog.Action.DOCUMENT_TRANSFER_STARTED,
            AuditLog.Action.DOCUMENT_TRANSFER_FAILED,
        ])
        self.assertEqual(events.last().details["bytes_streamed"], 2)
        self.assertEqual(events.last().details["outcome"], "interrupted")


class PublishingSecurityTests(Phase51BFixtures, TestCase):
    def create(self, **fields):
        return self.request("post", f"/api/organization/{self.org.pk}/stories/", self.admin,
                            {"title": "Synthetic story", "description": "Synthetic story description.", **fields})

    def change(self, story, actor=None, **fields):
        return self.request("patch", f"/api/organization/{story.organization_id}/stories/{story.pk}/",
                            actor or self.admin, fields)

    def story(self, **fields):
        return HealthcareStory.objects.create(**{
            "organization": self.org, "author": self.admin,
            "title": "Synthetic story", "description": "Synthetic story description.", **fields,
        })

    def moderate(self, story, action="APPROVE", **fields):
        return self.request("post", f"/api/superadmin/stories/{story.pk}/moderate/", self.superadmin, {
            "action": action, "review_version": story.updated_at.isoformat(), **fields,
        })

    def public(self, story):
        return self.request("get", f"/api/public/stories/{story.pk}/")

    def test_org_admin_cannot_publish_directly_at_creation_or_update(self):
        self.assertEqual(self.create(status="PUBLISHED").status_code, 400)
        story = self.story()
        self.assertEqual(self.change(story, status="PUBLISHED").status_code, 400)
        self.assertEqual(self.public(story).status_code, 404)

    def test_org_admin_can_submit_but_only_review_makes_story_public(self):
        response = self.create()
        self.assertEqual(response.status_code, 201, response.data)
        story = HealthcareStory.objects.get()
        self.assertEqual(self.change(story, status="PENDING_REVIEW").status_code, 200)
        story.refresh_from_db()
        self.assertEqual(story.status, HealthcareStory.Status.PENDING_REVIEW)
        self.assertEqual(self.public(story).status_code, 404)
        self.assertEqual(self.moderate(story).status_code, 200)
        self.assertEqual(self.public(story).status_code, 200)

    def test_patient_consent_missing_blocks_creation_submission_and_approval(self):
        category = HealthcareStory.Category.PATIENT_SUCCESS_STORY
        self.assertEqual(self.create(category=category).status_code, 400)
        draft = self.story(category=category)
        self.assertEqual(self.change(draft, status="PENDING_REVIEW").status_code, 400)
        pending = self.story(category=category, status=HealthcareStory.Status.PENDING_REVIEW)
        self.assertEqual(self.moderate(pending).status_code, 400)
        self.assertEqual(self.public(pending).status_code, 404)

    def test_invalid_truthy_and_falsy_consent_values_are_rejected(self):
        story = self.story()
        for value in ("true", "false", 1, 0, None):
            with self.subTest(value=value):
                self.assertEqual(self.create(patient_consent_confirmed=value).status_code, 400)
                self.assertEqual(self.change(story, patient_consent_confirmed=value).status_code, 400)

    def test_category_change_requires_fresh_success_story_attestation(self):
        story = self.story(patient_consent_confirmed=True)
        category = HealthcareStory.Category.PATIENT_SUCCESS_STORY
        self.assertEqual(self.change(story, category=category).status_code, 400)
        self.assertEqual(self.change(story, category=category, patient_consent_confirmed=True).status_code, 200)
        story.refresh_from_db()
        self.assertEqual(story.category, category)

    def test_material_edit_removes_publication_and_requires_new_review(self):
        story = self.story(status="PUBLISHED", moderated_by=self.superadmin, published_at=timezone.now())
        self.assertEqual(self.public(story).status_code, 200)
        self.assertEqual(self.change(story, description="Revised synthetic text.").status_code, 200)
        story.refresh_from_db()
        self.assertEqual(story.status, HealthcareStory.Status.DRAFT)
        self.assertIsNone(story.moderated_by_id)
        self.assertEqual(self.public(story).status_code, 404)
        self.assertEqual(self.moderate(story).status_code, 409)

    def test_stale_review_version_cannot_approve_resubmitted_material(self):
        story = self.story(status="PENDING_REVIEW")
        old_version = story.updated_at.isoformat()
        self.assertEqual(self.change(story, description="Revised", status="PENDING_REVIEW").status_code, 200)
        story.refresh_from_db()
        self.assertEqual(self.moderate(story, review_version=old_version).status_code, 409)
        self.assertEqual(self.public(story).status_code, 404)

    def test_consent_withdrawal_archives_story_and_removes_public_visibility(self):
        story = self.story(
            category=HealthcareStory.Category.PATIENT_SUCCESS_STORY, patient_consent_confirmed=True,
            status="PUBLISHED", moderated_by=self.superadmin, published_at=timezone.now(),
        )
        self.assertEqual(self.public(story).status_code, 200)
        response = self.change(story, patient_consent_confirmed=False)
        self.assertEqual(response.data["story"]["status"], HealthcareStory.Status.ARCHIVED)
        self.assertEqual(self.public(story).status_code, 404)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.STORY_CONSENT_WITHDRAW).exists())

    def test_expired_and_archived_stories_excluded_from_all_public_surfaces(self):
        expired = self.story(status="PUBLISHED", moderated_by=self.superadmin, published_at=timezone.now(),
                             expires_at=timezone.now() - timedelta(seconds=1))
        archived = self.story(status="ARCHIVED", moderated_by=self.superadmin, published_at=timezone.now())
        for story in (expired, archived):
            self.assertEqual(self.public(story).status_code, 404)
        self.assertEqual(self.request("get", "/api/public/stories/").data["results"], [])
        self.assertEqual(self.request("get", f"/api/public/hospitals/{self.org.pk}/").data["active_stories"], [])

    def test_expired_pending_story_cannot_be_approved(self):
        story = self.story(status="PENDING_REVIEW", expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.moderate(story).status_code, 400)
        self.assertEqual(self.public(story).status_code, 404)

    def test_suspended_org_cannot_submit_receive_approval_or_appear_public(self):
        pending = self.story(status="PENDING_REVIEW")
        published = self.story(status="PUBLISHED", moderated_by=self.superadmin, published_at=timezone.now())
        self.org.verification_status = Organization.VerificationStatus.SUSPENDED
        self.org.save(update_fields=["verification_status"])
        self.assertEqual(self.public(published).status_code, 404)
        self.assertEqual(self.request("get", "/api/public/stories/").data["results"], [])
        self.assertEqual(self.moderate(pending).status_code, 400)
        self.assertEqual(self.create().status_code, 403)

    def test_public_serializer_excludes_internal_fields_on_all_surfaces(self):
        story = self.story(status="PUBLISHED", moderated_by=self.superadmin, published_at=timezone.now(),
                           moderation_notes="Internal confidential moderation evidence")
        for row in (
            self.public(story).data,
            self.request("get", "/api/public/stories/").data["results"][0],
            self.request("get", f"/api/public/hospitals/{self.org.pk}/").data["active_stories"][0],
        ):
            for key in ("moderation_notes", "moderated_by", "patient_consent_confirmed", "author", "author_name"):
                self.assertNotIn(key, row)
            self.assertNotIn("Internal confidential", str(row))

    def test_cross_tenant_changes_and_unreviewed_legacy_publication_are_denied(self):
        story = self.story(status="PUBLISHED", published_at=timezone.now())
        self.assertEqual(self.public(story).status_code, 404)
        response = self.request("patch", f"/api/organization/{self.other_org.pk}/stories/{story.pk}/",
                                self.other_admin, {"status": "PENDING_REVIEW"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.change(story, status="PENDING_REVIEW").status_code, 200)
