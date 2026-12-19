import datetime
from unittest.mock import MagicMock, patch
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from core.models import (
    User,
    Organization,
    OrganizationMembership,
    Department,
    DoctorProfile,
    NurseProfile,
    Appointment,
    ConsultationNote,
    Prescription,
    PatientVitals,
    MedicalDocument,
    DoctorAccessPermission,
    AuditLog,
)
from core.vault_services import (
    validate_medical_file,
    generate_vault_storage_path,
    HEALTH_VAULT_BUCKET,
)


class HealthVaultSecurityTests(TestCase):
    """
    Phase 5: Automated Security & Access Control Test Suite.
    Enforces all 16 required test scenarios for the Patient Health Vault & Medical Document Management.
    """

    def setUp(self):
        self.client = APIClient()

        # 0. Creator / Super Admin
        self.creator = User.objects.create_user(
            username="superadmin_vault",
            email="superadmin.vault@mediqo.com",
            role=User.Role.SUPER_ADMIN,
            is_staff=True,
            is_active=True,
            supabase_uid="40000000-0000-0000-0000-000000000000",
        )

        # 1. Organization
        self.org = Organization.objects.create(
            name="Apex General Hospital",
            organization_type=Organization.OrganizationType.HOSPITAL,
            registration_number="REG-VAULT-001",
            email="contact@apexgeneral.com",
            phone_number="+919876543401",
            address_line="500 Health Avenue",
            city="Hyderabad",
            state="Telangana",
            postal_code="500001",
            verification_status=Organization.VerificationStatus.APPROVED,
            created_by=self.creator,
        )

        # 2. Patients
        self.patient_a = User.objects.create_user(
            username="patient_alice",
            email="alice@example.com",
            role=User.Role.PATIENT,
            first_name="Alice",
            last_name="Smith",
            is_active=True,
            supabase_uid="40000000-0000-0000-0000-000000000001",
        )
        self.patient_b = User.objects.create_user(
            username="patient_bob",
            email="bob@example.com",
            role=User.Role.PATIENT,
            first_name="Bob",
            last_name="Jones",
            is_active=True,
            supabase_uid="40000000-0000-0000-0000-000000000002",
        )

        # 3. Doctors
        self.doctor_user_a = User.objects.create_user(
            username="dr_charlie",
            email="dr.charlie@apexgeneral.com",
            role=User.Role.DOCTOR,
            first_name="Charlie",
            last_name="Brown",
            is_active=True,
            supabase_uid="40000000-0000-0000-0000-000000000003",
        )
        self.doctor_profile_a = DoctorProfile.objects.create(
            user=self.doctor_user_a,
            specialization="Cardiology",
            qualification="MBBS, MD Cardiology",
            license_number="LIC-VAULT-DOC-A",
            experience_years=10,
            consultation_fee=750.00,
            is_verified=True,
        )
        OrganizationMembership.objects.create(
            organization=self.org,
            user=self.doctor_user_a,
            role=OrganizationMembership.MembershipRole.DOCTOR,
            is_active=True,
        )

        self.doctor_user_b = User.objects.create_user(
            username="dr_diana",
            email="dr.diana@apexgeneral.com",
            role=User.Role.DOCTOR,
            first_name="Diana",
            last_name="Prince",
            is_active=True,
            supabase_uid="40000000-0000-0000-0000-000000000004",
        )
        self.doctor_profile_b = DoctorProfile.objects.create(
            user=self.doctor_user_b,
            specialization="Dermatology",
            qualification="MBBS, MD Dermatology",
            license_number="LIC-VAULT-DOC-B",
            experience_years=7,
            consultation_fee=600.00,
            is_verified=True,
        )
        OrganizationMembership.objects.create(
            organization=self.org,
            user=self.doctor_user_b,
            role=OrganizationMembership.MembershipRole.DOCTOR,
            is_active=True,
        )

        # 4. Nurse
        self.nurse_user = User.objects.create_user(
            username="nurse_nancy",
            email="nurse.nancy@apexgeneral.com",
            role=User.Role.NURSE,
            first_name="Nancy",
            last_name="Drew",
            is_active=True,
            supabase_uid="40000000-0000-0000-0000-000000000005",
        )
        self.nurse_profile = NurseProfile.objects.create(
            user=self.nurse_user,
            qualification="B.Sc Nursing",
            license_number="LIC-VAULT-NURSE",
            experience_years=5,
            is_verified=True,
        )
        OrganizationMembership.objects.create(
            organization=self.org,
            user=self.nurse_user,
            role=OrganizationMembership.MembershipRole.NURSE,
            is_active=True,
        )

        # 5. Organization Admin
        self.admin_user = User.objects.create_user(
            username="admin_arthur",
            email="admin.arthur@apexgeneral.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="40000000-0000-0000-0000-000000000006",
        )
        OrganizationMembership.objects.create(
            organization=self.org,
            user=self.admin_user,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        # 6. Sample Documents
        self.doc_a = MedicalDocument.objects.create(
            patient=self.patient_a,
            uploaded_by=self.patient_a,
            title="Blood Test CBC Report",
            category=MedicalDocument.Category.BLOOD_TEST,
            description="Routine complete blood count panel",
            document_date=datetime.date(2026, 1, 15),
            storage_path=f"vault/{self.patient_a.supabase_uid}/doc_a.pdf",
            file_name="cbc_report.pdf",
            file_type="application/pdf",
            file_size=1024 * 150,  # 150 KB
        )

        self.doc_b = MedicalDocument.objects.create(
            patient=self.patient_b,
            uploaded_by=self.patient_b,
            title="Chest X-Ray Scan",
            category=MedicalDocument.Category.X_RAY,
            description="Chest posterior-anterior view",
            document_date=datetime.date(2026, 2, 10),
            storage_path=f"vault/{self.patient_b.supabase_uid}/doc_b.png",
            file_name="chest_xray.png",
            file_type="image/png",
            file_size=1024 * 500,  # 500 KB
        )

        # 7. Care relationship between Doctor Charlie and Patient Alice
        self.appointment_a = Appointment.objects.create(
            patient=self.patient_a,
            doctor=self.doctor_profile_a,
            organization=self.org,
            appointment_date=datetime.date(2026, 3, 1),
            start_time=datetime.time(10, 0),
            end_time=datetime.time(10, 30),
            visit_type=Appointment.VisitType.HOSPITAL,
            patient_name=self.patient_a.get_full_name(),
            patient_age=28,
            patient_gender="FEMALE",
            patient_phone="+919876543001",
            status=Appointment.Status.CONFIRMED,
        )

    def _auth_headers(self, user):
        return {"HTTP_AUTHORIZATION": f"Bearer mock-token-{user.id}"}

    # -------------------------------------------------------------------------
    # Test 1: Patient A cannot list Patient B's documents
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_01_patient_a_cannot_list_patient_b_documents(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_a.supabase_uid)
        mock_get_user.return_value = mock_user

        resp = self.client.get("/api/patient/documents/", **self._auth_headers(self.patient_a))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

        doc_titles = [d["title"] for d in resp.data.get("documents", [])]
        self.assertIn("Blood Test CBC Report", doc_titles)
        self.assertNotIn("Chest X-Ray Scan", doc_titles)

    # -------------------------------------------------------------------------
    # Test 2: Patient A cannot download Patient B's document
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_02_patient_a_cannot_download_patient_b_document(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_a.supabase_uid)
        mock_get_user.return_value = mock_user

        resp = self.client.get(
            f"/api/patient/documents/{self.doc_b.id}/download/",
            **self._auth_headers(self.patient_a),
        )
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    # -------------------------------------------------------------------------
    # Test 3: Patient A cannot delete Patient B's document
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_03_patient_a_cannot_delete_patient_b_document(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_a.supabase_uid)
        mock_get_user.return_value = mock_user

        resp = self.client.delete(
            f"/api/patient/documents/{self.doc_b.id}/",
            **self._auth_headers(self.patient_a),
        )
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)
        self.doc_b.refresh_from_db()
        self.assertFalse(self.doc_b.is_archived)

    # -------------------------------------------------------------------------
    # Test 4: Unauthorized doctor cannot access patient documents without grant
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_04_unauthorized_doctor_cannot_access_patient_documents(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.doctor_user_b.supabase_uid)
        mock_get_user.return_value = mock_user

        resp = self.client.get(
            f"/api/doctor/patients/{self.patient_a.id}/documents/",
            **self._auth_headers(self.doctor_user_b),
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Access denied", resp.data.get("error", ""))

    # -------------------------------------------------------------------------
    # Test 5: Authorized doctor can access only permitted documents
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_05_authorized_doctor_can_access_permitted_documents(self, mock_get_user):
        DoctorAccessPermission.objects.create(
            patient=self.patient_a,
            doctor=self.doctor_profile_a,
            organization=self.org,
            scope=DoctorAccessPermission.Scope.DOCUMENTS_ONLY,
            status=DoctorAccessPermission.Status.ACTIVE,
            expires_at=timezone.now() + datetime.timedelta(days=7),
        )

        mock_user = MagicMock()
        mock_user.id = str(self.doctor_user_a.supabase_uid)
        mock_get_user.return_value = mock_user

        resp = self.client.get(
            f"/api/doctor/patients/{self.patient_a.id}/documents/",
            **self._auth_headers(self.doctor_user_a),
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        doc_titles = [d["title"] for d in resp.data.get("documents", [])]
        self.assertIn("Blood Test CBC Report", doc_titles)

    # -------------------------------------------------------------------------
    # Test 6: Revoked doctor cannot continue accessing documents
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_06_revoked_doctor_cannot_continue_accessing_documents(self, mock_get_user):
        permission = DoctorAccessPermission.objects.create(
            patient=self.patient_a,
            doctor=self.doctor_profile_a,
            organization=self.org,
            scope=DoctorAccessPermission.Scope.FULL_VAULT,
            status=DoctorAccessPermission.Status.ACTIVE,
            expires_at=timezone.now() + datetime.timedelta(days=7),
        )

        # Patient revokes permission
        permission.status = DoctorAccessPermission.Status.REVOKED
        permission.revoked_at = timezone.now()
        permission.revoked_by = self.patient_a
        permission.save()

        mock_user = MagicMock()
        mock_user.id = str(self.doctor_user_a.supabase_uid)
        mock_get_user.return_value = mock_user

        resp = self.client.get(
            f"/api/doctor/patients/{self.patient_a.id}/documents/",
            **self._auth_headers(self.doctor_user_a),
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Access denied", resp.data.get("error", ""))

    # -------------------------------------------------------------------------
    # Test 7: Expired permission cannot be used
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_07_expired_permission_cannot_be_used(self, mock_get_user):
        DoctorAccessPermission.objects.create(
            patient=self.patient_a,
            doctor=self.doctor_profile_a,
            organization=self.org,
            scope=DoctorAccessPermission.Scope.FULL_VAULT,
            status=DoctorAccessPermission.Status.ACTIVE,
            expires_at=timezone.now() - datetime.timedelta(days=1),  # Expired yesterday
        )

        mock_user = MagicMock()
        mock_user.id = str(self.doctor_user_a.supabase_uid)
        mock_get_user.return_value = mock_user

        resp = self.client.get(
            f"/api/doctor/patients/{self.patient_a.id}/documents/",
            **self._auth_headers(self.doctor_user_a),
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Access denied", resp.data.get("error", ""))

    # -------------------------------------------------------------------------
    # Test 8: Organization Admin cannot access private medical documents without authorization
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_08_organization_admin_cannot_access_private_documents(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.admin_user.supabase_uid)
        mock_get_user.return_value = mock_user

        # Attempting patient endpoint
        resp = self.client.get(
            "/api/patient/documents/",
            **self._auth_headers(self.admin_user),
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

        # Attempting doctor endpoint
        resp_doc = self.client.get(
            f"/api/doctor/patients/{self.patient_a.id}/documents/",
            **self._auth_headers(self.admin_user),
        )
        self.assertEqual(resp_doc.status_code, status.HTTP_403_FORBIDDEN)

    # -------------------------------------------------------------------------
    # Test 9: Nurse cannot access documents beyond assigned permissions
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_09_nurse_cannot_access_vault_documents(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.nurse_user.supabase_uid)
        mock_get_user.return_value = mock_user

        resp = self.client.get(
            f"/api/doctor/patients/{self.patient_a.id}/documents/",
            **self._auth_headers(self.nurse_user),
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    # -------------------------------------------------------------------------
    # Test 10: Anonymous users cannot access private records
    # -------------------------------------------------------------------------
    def test_10_anonymous_users_cannot_access_private_records(self):
        get_endpoints = [
            "/api/patient/health-vault/",
            "/api/patient/documents/",
            f"/api/patient/documents/{self.doc_a.id}/",
            f"/api/patient/documents/{self.doc_a.id}/download/",
            "/api/patient/health-timeline/",
            "/api/patient/health-summary/",
            "/api/patient/doctor-access/",
            "/api/patient/access-history/",
            f"/api/doctor/patients/{self.patient_a.id}/health-vault/",
            f"/api/doctor/patients/{self.patient_a.id}/documents/",
            f"/api/doctor/patients/{self.patient_a.id}/documents/{self.doc_a.id}/download/",
            f"/api/doctor/patients/{self.patient_a.id}/timeline/",
        ]
        for url in get_endpoints:
            resp = self.client.get(url)
            self.assertEqual(
                resp.status_code,
                status.HTTP_401_UNAUTHORIZED,
                f"GET {url} should require authentication",
            )

        # POST upload endpoint without authentication
        upload_resp = self.client.post("/api/patient/documents/upload/", {})
        self.assertEqual(
            upload_resp.status_code,
            status.HTTP_401_UNAUTHORIZED,
            "POST /api/patient/documents/upload/ should require authentication",
        )

    # -------------------------------------------------------------------------
    # Test 11: Invalid file types are rejected
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_11_invalid_file_types_rejected(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_a.supabase_uid)
        mock_get_user.return_value = mock_user

        # Create executable/script disguised as PDF
        bad_file = SimpleUploadedFile(
            "exploit.exe",
            b"MZ\x90\x00\x03\x00\x00\x00This is an executable binary",
            content_type="application/octet-stream",
        )

        resp = self.client.post(
            "/api/patient/documents/upload/",
            {
                "file": bad_file,
                "title": "Malicious Executable",
                "category": "OTHER",
            },
            format="multipart",
            **self._auth_headers(self.patient_a),
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Unsupported file extension", resp.data.get("error", ""))

        # Also test with fake extension (.pdf) but invalid header content
        spoofed_file = SimpleUploadedFile(
            "spoofed.pdf",
            b"<script>alert('xss')</script>",
            content_type="application/pdf",
        )
        resp_spoof = self.client.post(
            "/api/patient/documents/upload/",
            {
                "file": spoofed_file,
                "title": "Spoofed PDF",
                "category": "OTHER",
            },
            format="multipart",
            **self._auth_headers(self.patient_a),
        )
        self.assertEqual(resp_spoof.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("File content does not match", resp_spoof.data.get("error", ""))

    # -------------------------------------------------------------------------
    # Test 12: Oversized files (>10MB) are rejected
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_12_oversized_files_rejected(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_a.supabase_uid)
        mock_get_user.return_value = mock_user

        # 11 MB simulated file
        oversized_content = b"%PDF-1.4\n" + b"0" * (11 * 1024 * 1024)
        oversized_file = SimpleUploadedFile(
            "huge_scan.pdf",
            oversized_content,
            content_type="application/pdf",
        )

        resp = self.client.post(
            "/api/patient/documents/upload/",
            {
                "file": oversized_file,
                "title": "Huge MRI",
                "category": "MRI_SCAN",
            },
            format="multipart",
            **self._auth_headers(self.patient_a),
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("File size exceeds", resp.data.get("error", ""))

    # -------------------------------------------------------------------------
    # Test 13: Storage paths cannot be manipulated to access another patient's files
    # -------------------------------------------------------------------------
    def test_13_storage_paths_isolated_and_validated(self):
        # Generator builds unguessable path scoped strictly to patient UUID
        path = generate_vault_storage_path(str(self.patient_a.supabase_uid), ".pdf")
        self.assertTrue(path.startswith(f"vault/{self.patient_a.supabase_uid}/"))
        self.assertTrue(path.endswith(".pdf"))
        # Cannot navigate directories (no path traversal)
        self.assertNotIn("..", path)

    # -------------------------------------------------------------------------
    # Test 14: Unauthorized document deletion is rejected
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_14_unauthorized_document_deletion_rejected(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.doctor_user_a.supabase_uid)
        mock_get_user.return_value = mock_user

        resp = self.client.delete(
            f"/api/patient/documents/{self.doc_a.id}/",
            **self._auth_headers(self.doctor_user_a),
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.doc_a.refresh_from_db()
        self.assertFalse(self.doc_a.is_archived)

    # -------------------------------------------------------------------------
    # Test 15: Sensitive values do not appear in API responses or audit logs
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_15_sensitive_values_not_exposed_in_responses_or_audit_logs(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_a.supabase_uid)
        mock_get_user.return_value = mock_user

        resp = self.client.get("/api/patient/documents/", **self._auth_headers(self.patient_a))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

        # Check response content for leaks
        response_str = str(resp.data)
        self.assertNotIn("password", response_str)
        self.assertNotIn("token", response_str)
        self.assertNotIn("secret", response_str)
        # Ensure direct storage_path is not leaked in client serializer
        for doc in resp.data.get("documents", []):
            self.assertNotIn("storage_path", doc)

        # Check AuditLog table
        audit_logs = AuditLog.objects.filter(actor=self.patient_a)
        for log in audit_logs:
            details_str = str(log.details)
            self.assertNotIn("Bearer", details_str)
            self.assertNotIn("password", details_str)
            self.assertNotIn("token", details_str)

    # -------------------------------------------------------------------------
    # Test 16: Existing clinical permissions continue to work
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_16_existing_clinical_permissions_continue_to_work(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.doctor_user_a.supabase_uid)
        mock_get_user.return_value = mock_user

        vitals_resp = self.client.post(
            "/api/vitals/",
            {
                "patient_id": self.patient_a.id,
                "organization_id": self.org.id,
                "systolic_bp": 120,
                "diastolic_bp": 80,
                "heart_rate": 72,
                "temperature_f": 98.6,
                "oxygen_saturation": 99,
                "height_cm": 175.0,
                "weight_kg": 70.0,
            },
            format="json",
            **self._auth_headers(self.doctor_user_a),
        )
        self.assertEqual(vitals_resp.status_code, status.HTTP_201_CREATED)

        notes_resp = self.client.post(
            "/api/doctor/consultations/",
            {
                "patient_id": self.patient_a.id,
                "organization_id": self.org.id,
                "appointment_id": self.appointment_a.id,
                "symptoms": "Mild headaches",
                "diagnosis": "Tension headache",
                "treatment_plan": "Rest, hydration, and observation",
            },
            format="json",
            **self._auth_headers(self.doctor_user_a),
        )
        self.assertEqual(notes_resp.status_code, status.HTTP_201_CREATED)

        # Verify Patient Alice can see them in her unified timeline
        mock_user.id = str(self.patient_a.supabase_uid)
        timeline_resp = self.client.get(
            "/api/patient/health-timeline/",
            **self._auth_headers(self.patient_a),
        )
        self.assertEqual(timeline_resp.status_code, status.HTTP_200_OK)
        types = [item["type"] for item in timeline_resp.data.get("timeline", [])]
        self.assertIn("VITALS", types)
        self.assertIn("CONSULTATION", types)
