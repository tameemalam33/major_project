from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from django.test import TestCase
from rest_framework.test import APIClient

from .models import (
    AuditLog, DoctorProfile, HealthcareStory, NurseProfile, Organization,
    OrganizationApplication, OrganizationMembership, User,
)


class SuperAdminWorkspaceTests(TestCase):
    @staticmethod
    def user(name, role, **fields):
        return User.objects.create_user(
            username=name, email=f"{name}@example.test", role=role, supabase_uid=uuid4(), **fields,
        )

    @classmethod
    def setUpTestData(cls):
        cls.admin = cls.user("platform-reviewer", User.Role.SUPER_ADMIN, is_staff=True)
        cls.patient = cls.user("synthetic-patient", User.Role.PATIENT)
        cls.doctor_user = cls.user("synthetic-doctor", User.Role.DOCTOR, first_name="Avery", last_name="Example")
        cls.nurse_user = cls.user("synthetic-nurse", User.Role.NURSE, is_active=False)
        cls.org = Organization.objects.create(
            name="Synthetic Community Clinic", organization_type="CLINIC", registration_number="SYN-ORG-001",
            email="clinic@example.test", city="Pune", created_by=cls.admin, verification_status="APPROVED",
        )
        OrganizationMembership.objects.create(organization=cls.org, user=cls.doctor_user, role=User.Role.DOCTOR)
        cls.doctor = DoctorProfile.objects.create(
            user=cls.doctor_user, qualification="Synthetic qualification",
            specialization="Cardiology", license_number="SYN-DOC-001", experience_years=8,
        )
        cls.nurse = NurseProfile.objects.create(user=cls.nurse_user, qualification="Synthetic nursing", license_number="SYN-NUR-001")
        cls.story = HealthcareStory.objects.create(
            organization=cls.org, author=cls.admin, title="Synthetic health awareness session",
            description="Synthetic story body", status="PENDING_REVIEW",
        )

    def setUp(self):
        self.client = APIClient()

        def verify(token):
            actor = next((user for user in (self.admin, self.patient, self.doctor_user, self.nurse_user) if str(user.supabase_uid) == token), None)
            return SimpleNamespace(id=actor.supabase_uid, email=actor.email, user_metadata={}) if actor else None

        auth = patch("core.views.get_supabase_user", side_effect=verify)
        auth.start()
        self.addCleanup(auth.stop)

    def request(self, method, path, data=None, actor=None):
        user = actor or self.admin
        return getattr(self.client, method)(
            f"/api/{path}", data=data, format="json", HTTP_AUTHORIZATION=f"Bearer {user.supabase_uid}",
        )

    def application(self, **fields):
        return OrganizationApplication.objects.create(**{
            "organization_name": "New Synthetic Hospital", "organization_type": "HOSPITAL",
            "registration_number": "SYN-ORG-NEW", "organization_email": "new-hospital@example.test",
            "address_line": "Synthetic Avenue", "city": "Pune", "state": "Maharashtra", "postal_code": "000000",
            "admin_full_name": "Synthetic Applicant", "admin_email": "synthetic-applicant@example.test",
            "verification_document_url": "https://example.test/evidence/synthetic-registration", **fields,
        })

    def test_platform_stats_remain_constant_query_and_add_review_and_registration_counts(self):
        self.application()
        with self.assertNumQueries(9):
            response = self.request("get", "superadmin/stats/")
        stats = response.json()
        self.assertEqual(stats["approved_organizations"], 1)
        self.assertEqual(stats["pending_applications"], 1)
        self.assertEqual(stats["total_patients"], 1)
        self.assertEqual(stats["active_accounts"], 3)
        self.assertEqual(stats["pending_stories"], 1)
        self.assertEqual(len(stats["recent_accounts"]), 4)
        self.assertNotIn("email", stats["recent_accounts"][0])

    def test_admin_only_routes_reject_other_roles_and_unverified_sessions(self):
        for path in (
            "stats/", "users/", "professionals/", "organization-directory/", "organizations/",
            "stories/", f"stories/{self.story.pk}/", "audit-logs/",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.request("get", f"superadmin/{path}", actor=self.patient).status_code, 403)
                response = self.client.get(f"/api/superadmin/{path}", HTTP_AUTHORIZATION="Bearer expired-token")
                self.assertEqual(response.status_code, 401)
        path = f"superadmin/users/{self.doctor_user.pk}/status/"
        self.assertEqual(self.request("patch", path, {"is_active": False}, actor=self.patient).status_code, 403)
        self.doctor_user.refresh_from_db()
        self.assertTrue(self.doctor_user.is_active)

    def test_directory_paginates_before_loading_organization_affiliations(self):
        other = self.user("another-doctor", User.Role.DOCTOR)
        OrganizationMembership.objects.create(organization=self.org, user=other, role=User.Role.DOCTOR, is_active=False)
        with self.assertNumQueries(3):
            response = self.request("get", "superadmin/users/?role=DOCTOR&status=ACTIVE&limit=1&page=1")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["has_next"])
        self.assertEqual(response.json()["users"][0]["organizations"][0]["is_active"], False)
        response = self.request("get", "superadmin/users/?role=DOCTOR&status=ACTIVE&limit=1&page=2")
        user = response.json()["users"][0]
        self.assertEqual(user["id"], self.doctor_user.pk)
        self.assertEqual(user["organizations"][0]["name"], self.org.name)
        self.assertTrue(user["can_manage_status"])
        self.assertFalse({"password", "supabase_uid", "last_login"}.intersection(user))

    def test_account_status_preserves_role_and_protects_privileged_accounts(self):
        staff = self.user("django-staff", User.Role.PATIENT, is_staff=True)
        peer = self.user("platform-peer", User.Role.SUPER_ADMIN, is_staff=True)
        for target in (self.admin, peer, staff):
            path = f"superadmin/users/{target.pk}/status/"
            self.assertEqual(self.request("patch", path, {"is_active": False}).status_code, 403)
        path = f"superadmin/users/{self.patient.pk}/status/"
        response = self.request("patch", path, {"is_active": False, "expected_is_active": True, "role": "SUPER_ADMIN"})
        self.assertEqual(response.status_code, 200)
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.role, User.Role.PATIENT)
        self.assertFalse(self.patient.is_active)
        self.assertEqual(self.request("post", "profile/sync/", actor=self.patient).status_code, 403)
        self.assertEqual(self.request("patch", path, {"is_active": True, "expected_is_active": True}).status_code, 409)
        self.assertEqual(self.request("patch", path, {"is_active": True, "expected_is_active": False}).status_code, 200)
        audit = self.request("get", "superadmin/audit-logs/?action=ACCOUNT_DEACTIVATE&target_model=User").json()
        self.assertEqual(audit["count"], 1)
        self.assertEqual(audit["audit_logs"][0]["details"], {})
        self.assertIn("ACCOUNT_DEACTIVATE", [option["value"] for option in audit["actions"]])

    def test_professional_details_and_locked_explicit_verification(self):
        details = self.request("get", "superadmin/professionals/?role=DOCTOR&status=UNVERIFIED&search=cardiology").json()
        profile = details["professionals"][0]
        self.assertEqual(profile["license_number"], self.doctor.license_number)
        self.assertEqual(profile["qualification"], self.doctor.qualification)
        self.assertFalse({"password", "supabase_uid", "document_url"}.intersection(profile))
        nurse = self.request("get", "superadmin/professionals/?role=NURSE").json()["professionals"][0]
        self.assertEqual(nurse["license_number"], self.nurse.license_number)
        self.assertFalse(nurse["is_active"])

        path = f"superadmin/doctors/{self.doctor.pk}/verify/"
        data = {"is_verified": True, "expected_is_verified": False}
        self.assertEqual(self.request("post", path, data).status_code, 200)
        self.assertEqual(self.request("post", path, data).status_code, 409)
        self.assertEqual(self.request("post", path, {"is_verified": True}).status_code, 200)
        self.assertEqual(AuditLog.objects.filter(action="PROFESSIONAL_VERIFY", target_model="DoctorProfile").count(), 1)

    def test_review_and_organization_status_are_distinct_authorized_transitions(self):
        application = self.application()
        review = f"superadmin/organizations/{application.pk}/review/"
        self.assertEqual(self.request("post", review, {"action": "APPROVE"}).status_code, 200)
        self.assertEqual(self.request("post", review, {"action": "REJECT", "rejection_reason": "Stale decision"}).status_code, 409)
        application.refresh_from_db()
        listing = self.request("get", "superadmin/organization-directory/?status=APPROVED&search=New+Synthetic").json()
        self.assertEqual(listing["organizations"][0]["verification_document_url"], application.verification_document_url)
        path = f"superadmin/organizations/{application.organization_id}/status/"
        self.assertEqual(self.request("patch", path, {"action": "SUSPEND", "expected_status": "APPROVED"}).status_code, 200)
        self.assertEqual(self.request("patch", path, {"action": "ACTIVATE", "expected_status": "APPROVED"}).status_code, 409)
        self.assertEqual(self.request("patch", path, {"action": "ACTIVATE", "expected_status": "SUSPENDED"}).status_code, 200)
        application.refresh_from_db()
        self.assertEqual(application.status, "APPROVED")

    @patch("core.views.request_staff_setup_email", side_effect=[False, True])
    @patch("core.views.get_supabase_admin_client")
    def test_approved_invitation_retries_safely_without_exposing_recovery_material(self, provider, setup_email):
        application = self.application(organization=self.org, status="APPROVED")
        identity = Mock()
        identity.auth.admin.create_user.return_value.user.id = str(uuid4())
        provider.return_value = identity
        path = f"superadmin/organizations/{application.pk}/invite-admin/"
        override = {"email": "different-account@example.test", "role": "SUPER_ADMIN"}
        self.assertEqual(self.request("post", path, override).status_code, 503)
        self.assertEqual(self.request("post", path, override).status_code, 200)
        user = User.objects.get(email=application.admin_email)
        self.assertEqual(user.role, User.Role.ORGANIZATION_ADMIN)
        self.assertFalse(user.has_usable_password())
        self.assertEqual(OrganizationMembership.objects.filter(organization=self.org, user=user).count(), 1)
        self.assertEqual([call.args for call in setup_email.call_args_list], [(application.admin_email,), (application.admin_email,)])
        self.assertEqual(identity.auth.admin.create_user.call_count, 1)
        identity.auth.admin.generate_link.assert_not_called()
        self.assertEqual(AuditLog.objects.filter(action="ORGANIZATION_ADMIN_PROVISION").count(), 1)

    def test_story_queue_transfers_summary_and_detail_enforces_version(self):
        queue = self.request("get", "superadmin/stories/?status=PENDING_REVIEW&summary=1&page=1").json()["stories"]
        self.assertEqual(queue[0]["organization_name"], self.org.name)
        self.assertNotIn("description", queue[0])
        detail = self.request("get", f"superadmin/stories/{self.story.pk}/").json()["story"]
        self.assertEqual(detail["description"], self.story.description)
        self.story.title = "Updated synthetic story"
        self.story.save()
        path = f"superadmin/stories/{self.story.pk}/moderate/"
        self.assertEqual(self.request("post", path, {"action": "APPROVE", "review_version": detail["updated_at"]}).status_code, 409)
        self.story.refresh_from_db()
        self.assertEqual(self.story.status, "PENDING_REVIEW")
