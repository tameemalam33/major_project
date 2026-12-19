from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from .models import (
    Appointment, Department, DoctorDepartment, DoctorProfile, HealthcareStory,
    NurseProfile, Organization, OrganizationMembership, User,
)


class OrganizationOperationsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = cls.user("org-admin", User.Role.ORGANIZATION_ADMIN, 1)
        cls.doctor = cls.user("doctor", User.Role.DOCTOR, 2)
        cls.patient = cls.user("patient", User.Role.PATIENT, 3)
        cls.nurse = cls.user("nurse", User.Role.NURSE, 4)
        cls.org = cls.organization("One")
        cls.other = cls.organization("Two")
        cls.add_member(cls.admin, cls.org)
        cls.add_member(cls.doctor, cls.org)
        cls.add_member(cls.nurse, cls.org)
        cls.doctor_profile = cls.make_doctor(cls.doctor)
        cls.nurse_profile = NurseProfile.objects.create(
            user=cls.nurse, license_number="N-TEST", qualification="BSN", is_verified=True,
        )
        cls.department = Department.objects.create(organization=cls.org, name="Primary Care")
        DoctorDepartment.objects.create(doctor=cls.doctor_profile, organization=cls.org, department=cls.department)
        other_department = Department.objects.create(organization=cls.other, name="Private Other Department")
        DoctorDepartment.objects.create(doctor=cls.doctor_profile, organization=cls.other, department=other_department)

    def setUp(self):
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION="Bearer synthetic-token")
        self.auth = self.enterContext(patch("core.views.get_supabase_user"))
        self.auth.return_value = SimpleNamespace(id=self.admin.supabase_uid)

    @staticmethod
    def user(username, role, suffix):
        return User.objects.create_user(
            username=username, email=username + "@example.test", first_name=username.title(),
            role=role, supabase_uid=f"00000000-0000-4000-8000-{suffix:012d}",
        )

    @classmethod
    def organization(cls, label):
        return Organization.objects.create(
            name="Synthetic Hospital " + label, organization_type="HOSPITAL",
            registration_number="REG-" + label, email="contact@example.test", phone_number="100100100",
            address_line="Test Road", city="Test City", state="Test State", postal_code="1000",
            created_by=cls.admin, verification_status=Organization.VerificationStatus.APPROVED,
        )

    @staticmethod
    def add_member(user, organization):
        return OrganizationMembership.objects.create(organization=organization, user=user, role=user.role)

    @staticmethod
    def make_doctor(user):
        return DoctorProfile.objects.create(
            user=user, qualification="MD", specialization="Family medicine",
            license_number="L-" + user.username, is_verified=True,
        )

    def path(self, suffix, organization=None):
        return f"/api/organization/{(organization or self.org).id}/{suffix}"

    def test_profile_updates_public_fields_without_changing_registered_identity(self):
        endpoint = self.path("profile/")
        edited = {
            "description": "Synthetic published description.",
            "logo_url": "https://images.example.test/logo.png",
            "facilities_and_services": ["Outpatient care", "Family medicine"],
            "operating_hours": {"Monday": "09:00–17:00"},
            "latitude": "12.345678",
        }
        response = self.client.patch(endpoint, edited, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["operating_hours"], edited["operating_hours"])
        self.assertEqual(response.data["name"], self.org.name)
        public = self.client.get(f"/api/public/hospitals/{self.org.id}/")
        self.assertEqual(public.data["description"], edited["description"])
        self.assertEqual(public.data["facilities_and_services"], edited["facilities_and_services"])
        self.assertNotIn("memberships", response.data)

        blocked = [
            {"name": "Changed"}, {"verification_status": "APPROVED"},
            {"logo_url": "https://sample.supabase.co/storage/v1/object/sign/medical/test.png"},
            {"cover_image_url": "https://user:secret@example.test/cover.png"},
            {"operating_hours": {"Monday": ["09:00", "17:00"]}}, {"latitude": "91.0"},
        ]
        for payload in blocked:
            with self.subTest(payload=payload):
                rejected = self.client.patch(endpoint, payload, format="json")
                self.assertEqual(rejected.status_code, 400, rejected.data)

    def test_profile_rejects_other_organizations_roles_and_inactive_memberships(self):
        endpoint = self.path("profile/")
        self.assertEqual(self.client.get(self.path("profile/", self.other)).status_code, 403)
        self.assertEqual(self.client.patch(self.path("profile/", self.other), {"description": "Denied"}, format="json").status_code, 403)
        self.auth.return_value = SimpleNamespace(id=self.doctor.supabase_uid)
        self.assertEqual(self.client.get(endpoint).status_code, 403)
        self.auth.return_value = SimpleNamespace(id=self.admin.supabase_uid)
        OrganizationMembership.objects.filter(user=self.admin, organization=self.org).update(is_active=False)
        self.assertEqual(self.client.get(endpoint).status_code, 403)

    def test_appointment_operations_excludes_private_fields_and_is_tenant_scoped(self):
        fields = {
            "doctor": self.doctor_profile, "patient": self.patient, "appointment_date": date(2030, 1, 6),
            "start_time": "10:30", "end_time": "11:00", "visit_type": Appointment.VisitType.HOSPITAL,
            "patient_age": 33, "patient_gender": "OTHER", "patient_phone": "199999999", "reason_for_visit": "Private clinical detail",
        }
        for index in range(31):
            Appointment.objects.create(organization=self.org, patient_name=f"Synthetic Person {index}", **fields,
                                       status=Appointment.Status.CANCELLED)
        Appointment.objects.create(organization=self.other, patient_name="Foreign Person", **fields)
        endpoint = self.path("appointments/?view=operations")
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(endpoint + "&search=Synthetic&status=CANCELLED")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["total"], 31)
        self.assertEqual(len(response.data["appointments"]), 30)
        self.assertTrue(response.data["has_next"])
        self.assertEqual(len(queries), 4)
        for item in response.data["appointments"]:
            self.assertEqual(set(item["patient"]), {"name"})
            self.assertNotIn("reason_for_visit", item)
            self.assertNotIn("created_at", item)
        next_page = self.client.get(endpoint + "&page=2")
        self.assertEqual(len(next_page.data["appointments"]), 1)
        self.assertFalse(next_page.data["has_next"])
        self.assertEqual(self.client.get(endpoint + "&search=Foreign").data["total"], 0)

    def test_overview_and_staff_queries_are_bounded_and_counts_are_scoped(self):
        HealthcareStory.objects.create(
            organization=self.org, author=self.admin, title="Draft", description="Synthetic draft",
        )
        HealthcareStory.objects.create(
            organization=self.org, author=self.admin, title="Review", description="Synthetic pending story",
            status=HealthcareStory.Status.PENDING_REVIEW,
        )
        HealthcareStory.objects.create(
            organization=self.org, author=self.admin, title="Legacy", description="Synthetic unpublished legacy story",
            status=HealthcareStory.Status.PUBLISHED,
        )
        for suffix in range(5, 11):
            clinician = self.user(f"doctor-{suffix}", User.Role.DOCTOR, suffix)
            clinician = self.make_doctor(clinician)
            self.add_member(clinician.user, self.org)
            DoctorDepartment.objects.create(doctor=clinician, organization=self.org, department=self.department)
        with CaptureQueriesContext(connection) as overview_queries:
            response = self.client.get(self.path("dashboard/"))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(overview_queries), 6)
        self.assertEqual(response.data["statistics"]["total_doctors"], 7)
        self.assertEqual(response.data["statistics"]["total_nurses"], 1)
        self.assertEqual(response.data["publishing"], {"drafts": 1, "in_review": 1, "rejected": 0, "published": 0})

        with CaptureQueriesContext(connection) as directory_queries:
            response = self.client.get(self.path("doctors/"))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(directory_queries), 4)
        self.assertEqual(len(response.data["doctors"]), 7)
        self.assertTrue(all(entry["departments"] == [{"id": self.department.id, "name": "Primary Care"}]
                            for entry in response.data["doctors"]))

    def test_setup_emails_go_to_the_clinician_and_do_not_return_recovery_links(self):
        endpoint = self.path(f"doctors/{self.doctor_profile.id}/activation-link/")
        provider = MagicMock()
        with patch("core.views.get_supabase_admin_client", return_value=provider):
            response = self.client.post(endpoint, {}, format="json")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(set(response.data), {"message"})
            provider.auth.reset_password_for_email.assert_called_once()
            self.assertEqual(provider.auth.reset_password_for_email.call_args.args[0], self.doctor.email)
            provider.auth.admin.generate_link.assert_not_called()
            self.auth.return_value = SimpleNamespace(id=self.patient.supabase_uid)
            self.assertEqual(self.client.post(endpoint, {}, format="json").status_code, 403)

    def test_onboarding_leaves_clinician_unverified_even_if_setup_email_fails(self):
        provider = MagicMock()
        provider.auth.admin.create_user.return_value.user.id = "00000000-0000-4000-8000-000000000099"
        provider.auth.reset_password_for_email.side_effect = RuntimeError("provider unavailable")
        common = {
            "email": "new-nurse@example.test", "full_name": "Synthetic Nurse", "phone_number": "105555555",
            "license_number": "SYNTHETIC-NURSE", "qualification": "BSN", "experience_years": 3,
        }
        with patch("core.views.get_supabase_admin_client", return_value=provider):
            response = self.client.post(self.path("nurses/"), common, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(response.data["setup_email_requested"])
        self.assertFalse(response.data["nurse"]["is_verified"])
        self.assertNotIn("activation_link", response.data)
        provider.auth.admin.delete_user.assert_not_called()

    def test_membership_status_and_credential_verification_are_independent(self):
        staff_path = self.path(f"nurses/{self.nurse_profile.id}/")
        denied = self.client.patch(staff_path, {"qualification": "Altered credentials"}, format="json")
        self.assertEqual(denied.status_code, 409, denied.data)
        for active in (False, True):
            response = self.client.patch(staff_path + "status/", {"is_active": active}, format="json")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["is_active"], active)
        self.nurse_profile.refresh_from_db()
        self.assertTrue(self.nurse_profile.is_verified)
        self.assertEqual(self.nurse_profile.qualification, "BSN")

    def test_stale_story_edit_and_archive_do_not_replace_newer_versions(self):
        story = HealthcareStory.objects.create(organization=self.org, author=self.admin, title="Old", description="Old draft")
        endpoint = self.path(f"stories/{story.id}/")
        version = story.updated_at.isoformat()
        first = self.client.patch(endpoint, {"title": "New version", "expected_version": version}, format="json")
        self.assertEqual(first.status_code, 200, first.data)
        second = self.client.patch(endpoint, {"status": "PENDING_REVIEW", "expected_version": version}, format="json")
        self.assertEqual(second.status_code, 409, second.data)
        archived = self.client.delete(endpoint, query_params={"expected_version": version})
        self.assertEqual(archived.status_code, 409, archived.data)
        story.refresh_from_db()
        self.assertEqual(story.title, "New version")
        self.assertEqual(story.status, HealthcareStory.Status.DRAFT)
