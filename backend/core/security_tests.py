from unittest.mock import MagicMock, patch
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
    Prescription,
    CareTask,
)


class SecurityAndAuthorizationTests(TestCase):
    """
    Security test suite covering the 10 Phase 1B authentication & authorization checks.
    """

    def setUp(self):
        self.client = APIClient()

        # 1. Create Organization A (Approved)
        self.org_a = Organization.objects.create(
            name="City Care Hospital",
            organization_type=Organization.OrganizationType.HOSPITAL,
            registration_number="REG-SEC-001",
            email="contact@citycare.com",
            phone_number="+919876543210",
            address_line="100 Health Ave",
            city="Metropolis",
            state="Central",
            postal_code="500001",
            verification_status=Organization.VerificationStatus.APPROVED,
            created_by_id=1,  # will assign after creating user
        )

        # 2. Create Organization B (Approved)
        self.org_b = Organization.objects.create(
            name="Metro Specialist Clinic",
            organization_type=Organization.OrganizationType.CLINIC,
            registration_number="REG-SEC-002",
            email="contact@metroclinic.com",
            phone_number="+919876543211",
            address_line="200 Specialist Blvd",
            city="Metropolis",
            state="Central",
            postal_code="500002",
            verification_status=Organization.VerificationStatus.APPROVED,
            created_by_id=1,
        )

        # 3. Super Admin User
        self.superadmin = User.objects.create_user(
            username="super_admin_sec",
            email="superadmin@mediqo.com",
            first_name="Super",
            last_name="Admin",
            role=User.Role.SUPER_ADMIN,
            is_staff=True,
            is_active=True,
            supabase_uid="00000000-0000-0000-0000-000000000001",
        )
        self.org_a.created_by = self.superadmin
        self.org_a.save()
        self.org_b.created_by = self.superadmin
        self.org_b.save()

        # 4. Org A Admin User
        self.org_a_admin = User.objects.create_user(
            username="admin_org_a",
            email="admin_a@citycare.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="00000000-0000-0000-0000-000000000002",
        )
        OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.org_a_admin,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        # 5. Org B Admin User
        self.org_b_admin = User.objects.create_user(
            username="admin_org_b",
            email="admin_b@metroclinic.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="00000000-0000-0000-0000-000000000003",
        )
        OrganizationMembership.objects.create(
            organization=self.org_b,
            user=self.org_b_admin,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        # 6. Doctor User (Member of Org A only)
        self.doctor_user = User.objects.create_user(
            username="dr_rahul_sec",
            email="dr.rahul@citycare.com",
            first_name="Rahul",
            last_name="Sharma",
            role=User.Role.DOCTOR,
            is_active=True,
            supabase_uid="00000000-0000-0000-0000-000000000004",
        )
        self.doctor_profile = DoctorProfile.objects.create(
            user=self.doctor_user,
            specialization="Cardiology",
            qualification="MD, DM",
            license_number="LIC-SEC-DOC-001",
            experience_years=10,
            consultation_fee=1000.00,
            is_verified=True,
        )
        OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.doctor_user,
            role=OrganizationMembership.MembershipRole.DOCTOR,
            is_active=True,
        )

        # 7. Another Doctor (Unrelated Doctor)
        self.other_doctor_user = User.objects.create_user(
            username="dr_other_sec",
            email="dr.other@metroclinic.com",
            first_name="Other",
            last_name="Doctor",
            role=User.Role.DOCTOR,
            is_active=True,
            supabase_uid="00000000-0000-0000-0000-000000000005",
        )
        self.other_doctor_profile = DoctorProfile.objects.create(
            user=self.other_doctor_user,
            specialization="Dermatology",
            qualification="MD",
            license_number="LIC-SEC-DOC-002",
            experience_years=5,
            consultation_fee=800.00,
            is_verified=True,
        )

        # 8. Nurse User
        self.nurse_user = User.objects.create_user(
            username="nurse_sarah_sec",
            email="sarah.nurse@citycare.com",
            first_name="Sarah",
            last_name="Khan",
            role=User.Role.NURSE,
            is_active=True,
            supabase_uid="00000000-0000-0000-0000-000000000006",
        )
        self.nurse_profile = NurseProfile.objects.create(
            user=self.nurse_user,
            qualification="B.Sc. Nursing",
            license_number="LIC-SEC-NURSE-001",
            experience_years=4,
            is_verified=True,
        )
        OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.nurse_user,
            role=OrganizationMembership.MembershipRole.NURSE,
            is_active=True,
        )

        # 9. Patient User
        self.patient_user = User.objects.create_user(
            username="patient_alice_sec",
            email="alice.patient@gmail.com",
            first_name="Alice",
            last_name="Wonder",
            role=User.Role.PATIENT,
            is_active=True,
            supabase_uid="00000000-0000-0000-0000-000000000007",
        )

        # 10. Another Patient
        self.other_patient = User.objects.create_user(
            username="patient_bob_sec",
            email="bob.patient@gmail.com",
            first_name="Bob",
            last_name="Builder",
            role=User.Role.PATIENT,
            is_active=True,
            supabase_uid="00000000-0000-0000-0000-000000000008",
        )

        # Patient Alice's Appointment with Dr. Rahul at Org A
        self.alice_appointment = Appointment.objects.create(
            patient=self.patient_user,
            doctor=self.doctor_profile,
            organization=self.org_a,
            appointment_date=timezone.localdate() + timezone.timedelta(days=2),
            start_time="10:00:00",
            end_time="10:30:00",
            visit_type=Appointment.VisitType.HOSPITAL,
            patient_name="Alice Wonder",
            patient_age=28,
            patient_gender="Female",
            patient_phone="+919123456780",
            reason_for_visit="Cardiac Checkup",
            status=Appointment.Status.CONFIRMED,
        )

        # Prescription for Alice by Dr. Rahul
        self.alice_rx = Prescription.objects.create(
            doctor=self.doctor_profile,
            patient=self.patient_user,
            organization=self.org_a,
            appointment=self.alice_appointment,
            patient_name="Alice Wonder",
            diagnosis="Mild Arrhythmia",
            medicines=[{"name": "Metoprolol", "dosage": "25mg", "frequency": "Once daily", "duration": "14 days"}],
            instructions="Take after breakfast",
        )

    # -------------------------------------------------------------
    # Test 1: Missing token → 401
    # -------------------------------------------------------------
    def test_missing_token_returns_401(self):
        endpoints = [
            "/api/profile/sync/",
            "/api/patient/overview/",
            "/api/doctor/overview/",
            f"/api/organization/{self.org_a.id}/dashboard/",
            "/api/superadmin/stats/",
        ]
        for url in endpoints:
            response = self.client.get(url)
            self.assertEqual(
                response.status_code,
                status.HTTP_401_UNAUTHORIZED,
                f"Expected 401 on {url} without Authorization header, got {response.status_code}",
            )

    # -------------------------------------------------------------
    # Test 2: Invalid token → 401
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user", return_value=None)
    def test_invalid_token_returns_401(self, mock_get_user):
        headers = {"HTTP_AUTHORIZATION": "Bearer invalid.mock.jwt.token"}
        response = self.client.get("/api/patient/overview/", **headers)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn("error", response.data)

    # -------------------------------------------------------------
    # Test 3: Expired token → 401
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user", side_effect=Exception("Token expired"))
    def test_expired_token_returns_401(self, mock_get_user):
        headers = {"HTTP_AUTHORIZATION": "Bearer expired.mock.jwt.token"}
        response = self.client.get("/api/doctor/overview/", **headers)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    # -------------------------------------------------------------
    # Test 4: Patient attempting Super Admin access → 403 Denied
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_patient_attempting_superadmin_access_denied(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.patient.token"}
        response = self.client.get("/api/superadmin/stats/", **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Super Admin access", response.data.get("error", ""))

    # -------------------------------------------------------------
    # Test 5: Doctor attempting unauthorized patient appointment action → Denied
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_doctor_attempting_unauthorized_appointment_action_denied(self, mock_get_user):
        # Dr. Other attempts to decide on Dr. Rahul's appointment
        mock_user = MagicMock()
        mock_user.id = str(self.other_doctor_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.other_doctor.token"}
        url = f"/api/doctor/appointments/{self.alice_appointment.id}/decision/"
        response = self.client.post(url, {"action": "CANCEL"}, format="json", **headers)

        # Must return 404 / access denied since appointment does not belong to other_doctor
        self.assertIn(
            response.status_code,
            [status.HTTP_404_NOT_FOUND, status.HTTP_403_FORBIDDEN],
        )

    # -------------------------------------------------------------
    # Test 6: Nurse attempting unauthorized prescription access → 403 Denied
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_nurse_attempting_prescription_access_denied(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.nurse_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.nurse.token"}

        # Attempt to access doctor prescriptions
        resp_doc_rx = self.client.get("/api/doctor/prescriptions/", **headers)
        self.assertEqual(resp_doc_rx.status_code, status.HTTP_403_FORBIDDEN)

        # Attempt to access patient prescriptions
        resp_pat_rx = self.client.get("/api/patient/prescriptions/", **headers)
        self.assertEqual(resp_pat_rx.status_code, status.HTTP_403_FORBIDDEN)

    # -------------------------------------------------------------
    # Test 7: Organization A attempting to access Organization B data → 403 Denied
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_organization_a_admin_accessing_organization_b_denied(self, mock_get_user):
        # Admin A tries to access Org B's dashboard and departments
        mock_user = MagicMock()
        mock_user.id = str(self.org_a_admin.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.admin_a.token"}

        # Access Org B dashboard
        resp_dash = self.client.get(f"/api/organization/{self.org_b.id}/dashboard/", **headers)
        self.assertEqual(resp_dash.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("do not have access", resp_dash.data.get("error", ""))

        # Access Org B departments
        resp_dept = self.client.get(f"/api/organization/{self.org_b.id}/departments/", **headers)
        self.assertEqual(resp_dept.status_code, status.HTTP_403_FORBIDDEN)

    # -------------------------------------------------------------
    # Test 8: Public doctor directory → accessible without login (200 OK)
    # -------------------------------------------------------------
    def test_public_doctor_directory_accessible_without_login(self):
        response = self.client.get("/api/public/doctors/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("results", response.data)

    # -------------------------------------------------------------
    # Test 9: Public hospital directory → accessible without login (200 OK)
    # -------------------------------------------------------------
    def test_public_hospital_directory_accessible_without_login(self):
        response = self.client.get("/api/public/hospitals/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("results", response.data)

    # -------------------------------------------------------------
    # Test 10: Authenticated profile synchronization → working
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_authenticated_profile_sync_working(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_user.supabase_uid)
        mock_user.email = self.patient_user.email
        mock_user.user_metadata = {"full_name": "Alice Wonder", "phone_number": "+919123456780"}
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.sync.token"}
        response = self.client.post("/api/profile/sync/", **headers)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data.get("email"), self.patient_user.email)
        self.assertEqual(response.data.get("role"), User.Role.PATIENT)
