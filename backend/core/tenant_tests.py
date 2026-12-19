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
    DoctorAvailability,
    Appointment,
    NurseProfile,
    CareTask,
    Prescription,
)


class MultiTenantOrganizationTests(TestCase):
    """
    Automated test suite covering the 12 Phase 2 Multi-Tenant Organization requirements:
    Strict tenant isolation, dynamic membership, lifecycle gating, and boundary checks.
    """

    def setUp(self):
        self.client = APIClient()

        # 1. Super Admin
        self.superadmin = User.objects.create_user(
            username="superadmin_tenant",
            email="superadmin@mediqo.com",
            role=User.Role.SUPER_ADMIN,
            is_staff=True,
            is_active=True,
            supabase_uid="10000000-0000-0000-0000-000000000001",
        )

        # 2. Approved Organization A (City Care Hospital)
        self.org_a = Organization.objects.create(
            name="City Care Hospital",
            organization_type=Organization.OrganizationType.HOSPITAL,
            registration_number="REG-TENANT-001",
            email="contact@citycare.com",
            phone_number="+919876543201",
            address_line="100 Health Blvd",
            city="Hyderabad",
            state="Telangana",
            postal_code="500001",
            verification_status=Organization.VerificationStatus.APPROVED,
            created_by=self.superadmin,
        )

        # 3. Approved Organization B (Metro Clinic)
        self.org_b = Organization.objects.create(
            name="Metro Clinic",
            organization_type=Organization.OrganizationType.CLINIC,
            registration_number="REG-TENANT-002",
            email="contact@metroclinic.com",
            phone_number="+919876543202",
            address_line="200 Clinic Lane",
            city="Hyderabad",
            state="Telangana",
            postal_code="500002",
            verification_status=Organization.VerificationStatus.APPROVED,
            created_by=self.superadmin,
        )

        # 4. Pending Organization C (New Health Center)
        self.org_c = Organization.objects.create(
            name="New Health Center",
            organization_type=Organization.OrganizationType.CLINIC,
            registration_number="REG-TENANT-003",
            email="contact@newhealth.com",
            phone_number="+919876543203",
            address_line="300 Future Rd",
            city="Hyderabad",
            state="Telangana",
            postal_code="500003",
            verification_status=Organization.VerificationStatus.PENDING,
            created_by=self.superadmin,
        )

        # 5. Admin for Org A only
        self.admin_a = User.objects.create_user(
            username="admin_tenant_a",
            email="admin.a@citycare.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="10000000-0000-0000-0000-000000000002",
        )
        self.membership_a = OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.admin_a,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        # 6. Admin for Org B only
        self.admin_b = User.objects.create_user(
            username="admin_tenant_b",
            email="admin.b@metroclinic.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="10000000-0000-0000-0000-000000000003",
        )
        self.membership_b = OrganizationMembership.objects.create(
            organization=self.org_b,
            user=self.admin_b,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        # 7. Multi-Org Admin (Member of both Org A and Org B)
        self.multi_admin = User.objects.create_user(
            username="multi_admin_ab",
            email="admin.multi@healthcare.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="10000000-0000-0000-0000-000000000004",
        )
        OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.multi_admin,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )
        OrganizationMembership.objects.create(
            organization=self.org_b,
            user=self.multi_admin,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        # 8. Doctor (Member of Org A only)
        self.doctor_user = User.objects.create_user(
            username="dr_sharma_tenant",
            email="dr.sharma@citycare.com",
            role=User.Role.DOCTOR,
            is_active=True,
            supabase_uid="10000000-0000-0000-0000-000000000005",
        )
        self.doctor_profile = DoctorProfile.objects.create(
            user=self.doctor_user,
            specialization="Cardiology",
            qualification="MD",
            license_number="LIC-TENANT-001",
            consultation_fee=500.00,
            is_verified=True,
        )
        OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.doctor_user,
            role=OrganizationMembership.MembershipRole.DOCTOR,
            is_active=True,
        )

        # 9. Nurse (Member of Org A only)
        self.nurse_user = User.objects.create_user(
            username="nurse_sarah_tenant",
            email="sarah.nurse@citycare.com",
            role=User.Role.NURSE,
            is_active=True,
            supabase_uid="10000000-0000-0000-0000-000000000006",
        )
        self.nurse_profile = NurseProfile.objects.create(
            user=self.nurse_user,
            qualification="B.Sc. Nursing",
            license_number="LIC-TENANT-NURSE-001",
            is_verified=True,
        )
        OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.nurse_user,
            role=OrganizationMembership.MembershipRole.NURSE,
            is_active=True,
        )

        # 10. Patient
        self.patient = User.objects.create_user(
            username="patient_david_tenant",
            email="david.patient@example.com",
            role=User.Role.PATIENT,
            is_active=True,
            supabase_uid="10000000-0000-0000-0000-000000000007",
        )

        # Doctor Availability in Org A (Mondays)
        self.availability_a = DoctorAvailability.objects.create(
            doctor=self.doctor_profile,
            organization=self.org_a,
            weekday=0,
            start_time="09:00:00",
            end_time="17:00:00",
            slot_duration_minutes=30,
            is_active=True,
        )

        # Care Task in Org B (Belonging to Metro Clinic)
        self.task_b = CareTask.objects.create(
            organization=self.org_b,
            patient_name="John Metro",
            task_description="Pre-op vitals",
            status=CareTask.Status.PENDING,
        )

    # -------------------------------------------------------------
    # Test 1: Organization A admin accessing Organization A data — Allowed
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_org_a_admin_accessing_org_a_allowed(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.admin_a.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.admin_a.token"}

        # Read Dashboard
        resp_dash = self.client.get(f"/api/organization/{self.org_a.id}/dashboard/", **headers)
        self.assertEqual(resp_dash.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_dash.data["organization"]["id"], self.org_a.id)

        # Write Department in Org A
        resp_dept = self.client.post(
            f"/api/organization/{self.org_a.id}/departments/",
            {"name": "Cardiology Wing", "description": "Heart care unit"},
            format="json",
            **headers,
        )
        self.assertEqual(resp_dept.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp_dept.data["department"]["name"], "Cardiology Wing")

    # -------------------------------------------------------------
    # Test 2: Organization A admin accessing Organization B data — Denied (403)
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_org_a_admin_accessing_org_b_denied(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.admin_a.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.admin_a.token"}

        # Read Org B
        resp_dash = self.client.get(f"/api/organization/{self.org_b.id}/dashboard/", **headers)
        self.assertEqual(resp_dash.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("do not have access", resp_dash.data.get("error", ""))

        # Write to Org B
        resp_dept = self.client.post(
            f"/api/organization/{self.org_b.id}/departments/",
            {"name": "Hostile Department"},
            format="json",
            **headers,
        )
        self.assertEqual(resp_dept.status_code, status.HTTP_403_FORBIDDEN)

    # -------------------------------------------------------------
    # Test 3: Doctor accessing an organization without membership — Denied
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_doctor_accessing_unauthorized_org_denied(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.doctor_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.doctor.token"}

        # Attempt to create schedule in Org B (where doctor has no membership)
        resp = self.client.post(
            "/api/doctor/availability/",
            {
                "organization_id": self.org_b.id,
                "weekday": 2,
                "start_time": "10:00",
                "end_time": "14:00",
                "slot_duration_minutes": 30,
            },
            format="json",
            **headers,
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("membership", resp.data.get("error", "").lower())

        # Attempt to issue prescription in Org B
        rx_resp = self.client.post(
            "/api/doctor/prescriptions/",
            {
                "organization_id": self.org_b.id,
                "patient_id": self.patient.id,
                "diagnosis": "Unchecked Visit",
                "medicines": [{"name": "Aspirin", "dosage": "75mg", "frequency": "Once daily"}],
            },
            format="json",
            **headers,
        )
        self.assertEqual(rx_resp.status_code, status.HTTP_403_FORBIDDEN)

    # -------------------------------------------------------------
    # Test 4: Nurse accessing an organization without membership — Denied
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_nurse_accessing_unauthorized_org_denied(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.nurse_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.nurse.token"}

        # Nurse is member of Org A only, tries to update CareTask belonging to Org B
        resp = self.client.post(
            f"/api/nurse/tasks/{self.task_b.id}/update/",
            {"status": "IN_PROGRESS", "notes": "Unauthorized entry"},
            format="json",
            **headers,
        )
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)
        self.assertIn("outside your authorized organizations", resp.data.get("error", ""))

    # -------------------------------------------------------------
    # Test 5: User switching to an unauthorized organization — Denied
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_switch_to_unauthorized_org_denied(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.admin_a.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.admin_a.token"}

        # Attempt to access Org C (Pending, no membership)
        resp = self.client.get(f"/api/organization/{self.org_c.id}/dashboard/", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    # -------------------------------------------------------------
    # Test 6: Inactive membership — Denied
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_inactive_membership_denied(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.admin_a.supabase_uid)
        mock_get_user.return_value = mock_user

        # Deactivate Admin A's membership
        self.membership_a.is_active = False
        self.membership_a.save()

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.admin_a.token"}
        resp = self.client.get(f"/api/organization/{self.org_a.id}/dashboard/", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("inactive", resp.data.get("error", "").lower())

    # -------------------------------------------------------------
    # Test 7: Suspended organization — Restricted (403)
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_suspended_organization_restricted(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.admin_a.supabase_uid)
        mock_get_user.return_value = mock_user

        # Suspend Organization A
        self.org_a.verification_status = Organization.VerificationStatus.SUSPENDED
        self.org_a.save()

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.admin_a.token"}
        resp = self.client.get(f"/api/organization/{self.org_a.id}/dashboard/", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("suspended", resp.data.get("error", "").lower())

    # -------------------------------------------------------------
    # Test 8: Pending organization — Restricted from verified operations
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_pending_organization_restricted(self, mock_get_user):
        # Create an admin user for Org C
        admin_c = User.objects.create_user(
            username="admin_c_pending",
            email="admin.c@pending.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="10000000-0000-0000-0000-000000000009",
        )
        OrganizationMembership.objects.create(
            organization=self.org_c,
            user=admin_c,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        mock_user = MagicMock()
        mock_user.id = str(admin_c.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.admin_c.token"}
        resp = self.client.get(f"/api/organization/{self.org_c.id}/dashboard/", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("pending", resp.data.get("error", "").lower())

    # -------------------------------------------------------------
    # Test 9: User with multiple memberships can switch only between authorized orgs
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_multi_org_admin_can_switch_between_authorized_orgs(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.multi_admin.supabase_uid)
        mock_user.email = self.multi_admin.email
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.multi_admin.token"}

        # 1. Profile sync returns both Org A and Org B, but NOT Org C
        sync_resp = self.client.post("/api/profile/sync/", **headers)
        self.assertEqual(sync_resp.status_code, status.HTTP_200_OK)
        org_ids = [o["id"] for o in sync_resp.data.get("organizations", [])]
        self.assertIn(self.org_a.id, org_ids)
        self.assertIn(self.org_b.id, org_ids)
        self.assertNotIn(self.org_c.id, org_ids)

        # 2. Can access Org A
        resp_a = self.client.get(f"/api/organization/{self.org_a.id}/dashboard/", **headers)
        self.assertEqual(resp_a.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_a.data["organization"]["id"], self.org_a.id)

        # 3. Can switch and access Org B
        resp_b = self.client.get(f"/api/organization/{self.org_b.id}/dashboard/", **headers)
        self.assertEqual(resp_b.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_b.data["organization"]["id"], self.org_b.id)

        # 4. Cannot access Org C
        resp_c = self.client.get(f"/api/organization/{self.org_c.id}/dashboard/", **headers)
        self.assertEqual(resp_c.status_code, status.HTTP_403_FORBIDDEN)

    # -------------------------------------------------------------
    # Test 10: Patient attempting organization management — Denied
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_patient_attempting_org_management_denied(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.patient.token"}
        resp = self.client.get(f"/api/organization/{self.org_a.id}/dashboard/", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Organization Admin access denied", resp.data.get("error", ""))

    # -------------------------------------------------------------
    # Test 11: Super Admin organization status management — Allowed
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_superadmin_organization_status_management(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.superadmin.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.superadmin.token"}

        # 1. Suspend Org B
        resp_suspend = self.client.post(
            f"/api/superadmin/organizations/{self.org_b.id}/status/",
            {"action": "SUSPEND"},
            format="json",
            **headers,
        )
        self.assertEqual(resp_suspend.status_code, status.HTTP_200_OK)
        self.org_b.refresh_from_db()
        self.assertEqual(self.org_b.verification_status, Organization.VerificationStatus.SUSPENDED)

        # 2. Reactivate Org B
        resp_activate = self.client.post(
            f"/api/superadmin/organizations/{self.org_b.id}/status/",
            {"action": "ACTIVATE"},
            format="json",
            **headers,
        )
        self.assertEqual(resp_activate.status_code, status.HTTP_200_OK)
        self.org_b.refresh_from_db()
        self.assertEqual(self.org_b.verification_status, Organization.VerificationStatus.APPROVED)

    # -------------------------------------------------------------
    # Test 12: Existing appointment workflows — Preserved
    # -------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_appointment_booking_and_doctor_lifecycle_preserved(self, mock_get_user):
        # 1. Patient books appointment in Org A with Doctor
        mock_user = MagicMock()
        mock_user.id = str(self.patient.supabase_uid)
        mock_get_user.return_value = mock_user

        # Next Monday date
        today = timezone.localdate()
        days_ahead = (0 - today.weekday()) % 7
        if days_ahead == 0:
            days_ahead = 7
        booking_date = today + timezone.timedelta(days=days_ahead)

        headers_patient = {"HTTP_AUTHORIZATION": "Bearer valid.patient.token"}
        booking_payload = {
            "doctor_id": self.doctor_profile.id,
            "organization_id": self.org_a.id,
            "appointment_date": str(booking_date),
            "start_time": "09:00",
            "visit_type": "HOSPITAL",
            "patient_name": "David Patient",
            "patient_age": 35,
            "patient_gender": "Male",
            "patient_phone": "+919876543299",
            "reason_for_visit": "General consultation",
        }

        resp_book = self.client.post("/api/appointments/book/", booking_payload, format="json", **headers_patient)
        self.assertEqual(resp_book.status_code, status.HTTP_201_CREATED)
        appointment_id = resp_book.data["appointment"]["id"]

        # 2. Doctor views appointments
        mock_user.id = str(self.doctor_user.supabase_uid)
        headers_doctor = {"HTTP_AUTHORIZATION": "Bearer valid.doctor.token"}

        resp_list = self.client.get("/api/doctor/appointments/", **headers_doctor)
        self.assertEqual(resp_list.status_code, status.HTTP_200_OK)
        appt_ids = [a["id"] for a in resp_list.data.get("appointments", [])]
        self.assertIn(appointment_id, appt_ids)

        # 3. Doctor accepts appointment
        resp_decision = self.client.post(
            f"/api/doctor/appointments/{appointment_id}/decision/",
            {"action": "ACCEPT"},
            format="json",
            **headers_doctor,
        )
        self.assertEqual(resp_decision.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_decision.data["appointment"]["status"], Appointment.Status.CONFIRMED)
