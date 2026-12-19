import datetime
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
    NurseProfile,
    HealthcareStory,
    AuditLog,
)


class PublicEcosystemAndPublishingTests(TestCase):
    """
    Automated test suite covering the 10 Phase 4 Public Ecosystem & Publishing requirements:
    Public directories, doctor profiles, story publishing lifecycle, moderation, consent, and privacy.
    """

    def setUp(self):
        self.client = APIClient()

        # 1. Super Admin
        self.superadmin = User.objects.create_user(
            username="superadmin_pub",
            email="superadmin.pub@mediqo.com",
            role=User.Role.SUPER_ADMIN,
            is_staff=True,
            is_active=True,
            supabase_uid="30000000-0000-0000-0000-000000000001",
        )

        # 2. Approved Organization A (Apollo Central Hospital)
        self.org_a = Organization.objects.create(
            name="Apollo Central Hospital",
            organization_type=Organization.OrganizationType.HOSPITAL,
            registration_number="REG-PUB-001",
            email="contact@apollocentral.com",
            phone_number="+919876543301",
            address_line="100 Apollo Way",
            city="Hyderabad",
            state="Telangana",
            postal_code="500001",
            description="Leading multi-specialty healthcare institution.",
            verification_status=Organization.VerificationStatus.APPROVED,
            created_by=self.superadmin,
        )

        # 3. Approved Organization B (Metro Health Clinic)
        self.org_b = Organization.objects.create(
            name="Metro Health Clinic",
            organization_type=Organization.OrganizationType.CLINIC,
            registration_number="REG-PUB-002",
            email="contact@metrohealth.com",
            phone_number="+919876543302",
            address_line="200 Metro Road",
            city="Hyderabad",
            state="Telangana",
            postal_code="500002",
            description="Neighborhood community primary care clinic.",
            verification_status=Organization.VerificationStatus.APPROVED,
            created_by=self.superadmin,
        )

        # 4. Pending Organization C (Future Care Clinic)
        self.org_c = Organization.objects.create(
            name="Future Care Clinic",
            organization_type=Organization.OrganizationType.CLINIC,
            registration_number="REG-PUB-003",
            email="contact@futurecare.com",
            phone_number="+919876543303",
            address_line="300 Future Way",
            city="Hyderabad",
            state="Telangana",
            postal_code="500003",
            verification_status=Organization.VerificationStatus.PENDING,
            created_by=self.superadmin,
        )

        # 5. Suspended Organization D (Halt Care Center)
        self.org_d = Organization.objects.create(
            name="Halt Care Center",
            organization_type=Organization.OrganizationType.CLINIC,
            registration_number="REG-PUB-004",
            email="contact@haltcare.com",
            phone_number="+919876543304",
            address_line="400 Halt Rd",
            city="Hyderabad",
            state="Telangana",
            postal_code="500004",
            verification_status=Organization.VerificationStatus.SUSPENDED,
            created_by=self.superadmin,
        )

        # 6. Admin for Org A
        self.admin_a = User.objects.create_user(
            username="admin_pub_a",
            email="admin.a@apollocentral.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="30000000-0000-0000-0000-000000000002",
        )
        self.membership_a = OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.admin_a,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        # 7. Admin for Org B
        self.admin_b = User.objects.create_user(
            username="admin_pub_b",
            email="admin.b@metrohealth.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="30000000-0000-0000-0000-000000000003",
        )
        self.membership_b = OrganizationMembership.objects.create(
            organization=self.org_b,
            user=self.admin_b,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        # 8. Admin for Pending Org C
        self.admin_c = User.objects.create_user(
            username="admin_pub_c",
            email="admin.c@futurecare.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="30000000-0000-0000-0000-000000000004",
        )
        self.membership_c = OrganizationMembership.objects.create(
            organization=self.org_c,
            user=self.admin_c,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        # 9. Admin for Suspended Org D
        self.admin_d = User.objects.create_user(
            username="admin_pub_d",
            email="admin.d@haltcare.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="30000000-0000-0000-0000-000000000005",
        )
        self.membership_d = OrganizationMembership.objects.create(
            organization=self.org_d,
            user=self.admin_d,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        # 10. Verified Doctor in Org A
        self.doctor_user = User.objects.create_user(
            username="dr_ananya_pub",
            email="dr.ananya@apollocentral.com",
            role=User.Role.DOCTOR,
            first_name="Ananya",
            last_name="Rao",
            is_active=True,
            supabase_uid="30000000-0000-0000-0000-000000000006",
        )
        self.doctor_profile = DoctorProfile.objects.create(
            user=self.doctor_user,
            specialization="Neurology",
            qualification="MBBS, DM Neurology",
            license_number="LIC-PUB-DOC-001",
            experience_years=12,
            consultation_fee=850.00,
            bio="Senior Neuroconsultant specializing in migraine and stroke rehabilitation.",
            is_verified=True,
        )
        OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.doctor_user,
            role=OrganizationMembership.MembershipRole.DOCTOR,
            is_active=True,
        )

        # 11. Patient User
        self.patient_user = User.objects.create_user(
            username="patient_pub_user",
            email="patient.pub@example.com",
            role=User.Role.PATIENT,
            first_name="Rohan",
            last_name="Verma",
            is_active=True,
            supabase_uid="30000000-0000-0000-0000-000000000007",
        )

        # 12. Seed Published Healthcare Story in Org A
        self.published_story = HealthcareStory.objects.create(
            organization=self.org_a,
            author=self.admin_a,
            title="Stroke Prevention and Awareness 2026",
            description="Comprehensive guide on identifying stroke symptoms early using the FAST protocol.",
            category=HealthcareStory.Category.HEALTH_AWARENESS,
            status=HealthcareStory.Status.PUBLISHED,
            published_at=timezone.now(),
            moderated_by=self.superadmin,
        )

    # -------------------------------------------------------------------------
    # Test 1: Anonymous visitor accessing public hospital directory (200 OK)
    # -------------------------------------------------------------------------
    def test_anonymous_visitor_accessing_public_hospital_directory(self):
        resp = self.client.get("/api/public/hospitals/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        # Should only list APPROVED facilities (Org A and B, not C or D)
        org_names = [org["name"] for org in resp.data.get("results", [])]
        self.assertIn("Apollo Central Hospital", org_names)
        self.assertIn("Metro Health Clinic", org_names)
        self.assertNotIn("Future Care Clinic", org_names)
        self.assertNotIn("Halt Care Center", org_names)

    # -------------------------------------------------------------------------
    # Test 2: Anonymous visitor accessing public doctor directory (200 OK)
    # -------------------------------------------------------------------------
    def test_anonymous_visitor_accessing_public_doctor_directory(self):
        resp = self.client.get("/api/public/doctors/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        doc_names = [d["name"] for d in resp.data.get("results", [])]
        self.assertIn("Ananya Rao", doc_names)

        # Test individual doctor detail profile
        resp_detail = self.client.get(f"/api/public/doctors/{self.doctor_profile.id}/")
        self.assertEqual(resp_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_detail.data["specialization"], "Neurology")
        self.assertTrue(resp_detail.data["is_license_verified"])

    def test_public_directories_batch_queries_and_preserve_membership_visibility(self):
        Department.objects.create(organization=self.org_a, name="Visible department")
        Department.objects.create(organization=self.org_a, name="Hidden department", is_active=False)
        OrganizationMembership.objects.create(
            organization=self.org_b, user=self.doctor_user, role=User.Role.DOCTOR, is_active=False,
        )
        OrganizationMembership.objects.create(
            organization=self.org_c, user=self.doctor_user, role=User.Role.DOCTOR, is_active=True,
        )
        with self.assertNumQueries(2):
            doctors = self.client.get("/api/public/doctors/").data["results"]
        self.assertEqual([org["id"] for org in doctors[0]["organizations"]], [self.org_a.pk])
        with self.assertNumQueries(2):
            hospitals = self.client.get("/api/public/hospitals/").data["results"]
        by_id = {hospital["id"]: hospital for hospital in hospitals}
        self.assertEqual(by_id[self.org_a.pk]["departments"], ["Visible department"])
        self.assertEqual(by_id[self.org_a.pk]["doctor_count"], 1)
        self.assertEqual(by_id[self.org_b.pk]["doctor_count"], 0)
        self.assertNotIn(self.org_c.pk, by_id)

    def test_public_profiles_require_an_eligible_doctor_membership(self):
        OrganizationMembership.objects.filter(organization=self.org_a, user=self.doctor_user).update(
            role=OrganizationMembership.MembershipRole.NURSE,
        )
        response = self.client.get(f"/api/public/doctors/{self.doctor_profile.pk}/")
        self.assertEqual(response.status_code, 404)
        OrganizationMembership.objects.filter(organization=self.org_a, user=self.doctor_user).update(role=User.Role.DOCTOR)
        self.doctor_user.role = User.Role.NURSE
        self.doctor_user.save(update_fields=["role"])
        response = self.client.get(f"/api/public/hospitals/{self.org_a.pk}/")
        self.assertEqual(response.data["doctors"], [])

    def test_inactive_doctor_is_removed_from_discovery_and_booking(self):
        doctor_url = f"/api/public/doctors/{self.doctor_profile.pk}/"
        hospital_url = f"/api/public/hospitals/{self.org_a.pk}/"
        with self.assertNumQueries(2):
            self.assertEqual(self.client.get(doctor_url).status_code, 200)
        with self.assertNumQueries(4):
            self.assertEqual(self.client.get(hospital_url).status_code, 200)

        self.doctor_user.is_active = False
        self.doctor_user.save(update_fields=["is_active"])
        self.assertEqual(self.client.get("/api/public/doctors/").data["results"], [])
        self.assertEqual(self.client.get(doctor_url).status_code, 404)
        self.assertEqual(self.client.get(hospital_url).data["doctors"], [])
        hospitals = self.client.get("/api/public/hospitals/").data["results"]
        self.assertEqual(next(row["doctor_count"] for row in hospitals if row["id"] == self.org_a.pk), 0)
        response = self.client.get("/api/public/availability/", {
            "doctor_id": self.doctor_profile.pk, "organization_id": self.org_a.pk, "date": timezone.localdate(),
        })
        self.assertEqual(response.status_code, 404)

    # -------------------------------------------------------------------------
    # Test 3: Anonymous visitor accessing published stories (200 OK)
    # -------------------------------------------------------------------------
    def test_anonymous_visitor_accessing_published_stories(self):
        resp = self.client.get("/api/public/stories/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        story_titles = [s["title"] for s in resp.data.get("results", [])]
        self.assertIn("Stroke Prevention and Awareness 2026", story_titles)

        # Individual story detail
        resp_detail = self.client.get(f"/api/public/stories/{self.published_story.id}/")
        self.assertEqual(resp_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_detail.data["organization_name"], "Apollo Central Hospital")

    # -------------------------------------------------------------------------
    # Test 4: Pending organization attempting to publish story — Denied (403)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_pending_organization_attempting_to_publish(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.admin_c.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.adminc.token"}

        payload = {
            "title": "Pending Clinic Announcement",
            "description": "Opening soon in your area",
            "category": "HOSPITAL_ANNOUNCEMENT",
            "status": "PUBLISHED",
        }
        resp = self.client.post(f"/api/organization/{self.org_c.id}/stories/", payload, format="json", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("pending", resp.data["error"].lower())

    # -------------------------------------------------------------------------
    # Test 5: Suspended organization attempting to publish story — Denied (403)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_suspended_organization_attempting_to_publish(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.admin_d.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.admind.token"}

        payload = {
            "title": "Suspended Facility Announcement",
            "description": "We are still functioning",
            "category": "HOSPITAL_ANNOUNCEMENT",
            "status": "PUBLISHED",
        }
        resp = self.client.post(f"/api/organization/{self.org_d.id}/stories/", payload, format="json", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("suspended", resp.data["error"].lower())

    # -------------------------------------------------------------------------
    # Test 6: Unauthorized user (patient) attempting to create story — Denied (403)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_unauthorized_user_attempting_to_create_story(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.patient.token"}

        payload = {
            "title": "Patient Blog Post",
            "description": "My thoughts on healthcare",
            "category": "HEALTH_AWARENESS",
        }
        resp = self.client.post(f"/api/organization/{self.org_a.id}/stories/", payload, format="json", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    # -------------------------------------------------------------------------
    # Test 7: Organization A admin attempting to edit Organization B content — Denied
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_org_a_attempting_to_edit_org_b_content(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.admin_a.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.admina.token"}

        # Seed story owned by Org B
        story_b = HealthcareStory.objects.create(
            organization=self.org_b,
            author=self.admin_b,
            title="Metro Health Community Camp",
            description="Free diabetes screening this weekend.",
            category=HealthcareStory.Category.MEDICAL_CAMP,
            status=HealthcareStory.Status.PUBLISHED,
        )

        # Admin A attempts to PATCH Org B story under Org B endpoint -> 403 Forbidden
        resp = self.client.patch(
            f"/api/organization/{self.org_b.id}/stories/{story_b.id}/",
            {"title": "Compromised Title"},
            format="json",
            **headers,
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

        # Admin A attempts to PATCH Org B story under Org A endpoint -> 404 Not Found (isolated)
        resp_isolated = self.client.patch(
            f"/api/organization/{self.org_a.id}/stories/{story_b.id}/",
            {"title": "Compromised Title"},
            format="json",
            **headers,
        )
        self.assertEqual(resp_isolated.status_code, status.HTTP_404_NOT_FOUND)

    # -------------------------------------------------------------------------
    # Test 8: Super Admin moderation (APPROVE, REJECT, TAKE_DOWN + AuditLog)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_superadmin_story_moderation(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.superadmin.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.superadmin.token"}

        # Seed pending review story
        story_pending = HealthcareStory.objects.create(
            organization=self.org_a,
            author=self.admin_a,
            title="New Advanced Laser Surgery Suite",
            description="Our surgical wing is now upgraded with robotic guidance.",
            category=HealthcareStory.Category.NEW_FACILITY,
            status=HealthcareStory.Status.PENDING_REVIEW,
        )

        # Super Admin approves story
        resp_approve = self.client.post(
            f"/api/superadmin/stories/{story_pending.id}/moderate/",
            {"action": "APPROVE", "review_version": story_pending.updated_at.isoformat(), "reason": "Verified facility credentials and documentation"},
            format="json",
            **headers,
        )
        self.assertEqual(resp_approve.status_code, status.HTTP_200_OK)
        story_pending.refresh_from_db()
        self.assertEqual(story_pending.status, HealthcareStory.Status.PUBLISHED)
        self.assertIsNotNone(story_pending.published_at)

        # Verify AuditLog created
        audit = AuditLog.objects.filter(
            action=AuditLog.Action.STORY_PUBLISH,
            target_id=str(story_pending.id),
        ).first()
        self.assertIsNotNone(audit)
        self.assertEqual(audit.details.get("moderation_action"), "APPROVE")

        # Super Admin takes down inappropriate content
        resp_takedown = self.client.post(
            f"/api/superadmin/stories/{story_pending.id}/moderate/",
            {"action": "TAKE_DOWN", "review_version": story_pending.updated_at.isoformat(), "reason": "Content requires revision"},
            format="json",
            **headers,
        )
        self.assertEqual(resp_takedown.status_code, status.HTTP_200_OK)
        story_pending.refresh_from_db()
        self.assertEqual(story_pending.status, HealthcareStory.Status.ARCHIVED)
        self.assertFalse(story_pending.is_active)

    # -------------------------------------------------------------------------
    # Test 9: Patient consent enforcement for patient success stories
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_patient_consent_enforcement_for_success_stories(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.admin_a.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.admina.token"}

        # Attempt 1: Creating a success story without consent -> Rejected (400 Bad Request)
        payload_no_consent = {
            "title": "Heart Recovery Journey",
            "description": "Patient shared story of recovery.",
            "category": "PATIENT_SUCCESS_STORY",
            "patient_consent_confirmed": False,
            "status": "DRAFT",
        }
        resp_fail = self.client.post(f"/api/organization/{self.org_a.id}/stories/", payload_no_consent, format="json", **headers)
        self.assertEqual(resp_fail.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("consent", resp_fail.data["error"].lower())

        # Attempt 2: Documented explicit consent confirmed -> Accepted (201 Created)
        payload_with_consent = {
            "title": "Heart Recovery Journey",
            "description": "Patient shared story of recovery with explicit permission.",
            "category": "PATIENT_SUCCESS_STORY",
            "patient_consent_confirmed": True,
            "status": "DRAFT",
        }
        resp_ok = self.client.post(f"/api/organization/{self.org_a.id}/stories/", payload_with_consent, format="json", **headers)
        self.assertEqual(resp_ok.status_code, status.HTTP_201_CREATED)
        self.assertTrue(resp_ok.data["story"]["patient_consent_confirmed"])

    # -------------------------------------------------------------------------
    # Test 10: Private data not appearing in public API responses
    # -------------------------------------------------------------------------
    def test_private_data_not_appearing_in_public_api_responses(self):
        # 1. Hospital Detail
        resp_hosp = self.client.get(f"/api/public/hospitals/{self.org_a.id}/")
        self.assertEqual(resp_hosp.status_code, status.HTTP_200_OK)
        # Check no sensitive admin/system fields are leaked
        data_keys = resp_hosp.data.keys()
        self.assertNotIn("password", data_keys)
        self.assertNotIn("supabase_uid", data_keys)
        self.assertNotIn("created_by_id", data_keys)
        self.assertNotIn("secret_key", data_keys)

        # 2. Doctor Detail
        resp_doc = self.client.get(f"/api/public/doctors/{self.doctor_profile.id}/")
        self.assertEqual(resp_doc.status_code, status.HTTP_200_OK)
        doc_keys = resp_doc.data.keys()
        self.assertNotIn("password", doc_keys)
        self.assertNotIn("supabase_uid", doc_keys)
        self.assertNotIn("user_id", doc_keys)
        self.assertNotIn("national_id", doc_keys)
