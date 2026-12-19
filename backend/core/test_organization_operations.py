from concurrent.futures import ThreadPoolExecutor
from datetime import time, timedelta
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.db import connection, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Appointment, Department, DoctorAvailability, DoctorDepartment, DoctorProfile, Organization, OrganizationMembership, User
from .organization_operations_models import OrganizationAnnouncementRead, StaffInvitation
from .organization_operations_services import token_digest
from .roster_models import StaffLeave, StaffShift


class OrganizationOperationsTests(TestCase):
    def setUp(self):
        self.admin = self.user("admin", User.Role.ORGANIZATION_ADMIN)
        self.facility = self.organization("Harbour")
        self.other = self.organization("Riverside")
        OrganizationMembership.objects.create(
            organization=self.facility, user=self.admin, role=self.admin.role,
        )
        self.department = Department.objects.create(organization=self.facility, name="Outpatient")
        self.other_department = Department.objects.create(organization=self.other, name="Other")
        self.receptionist = self.user("receptionist", User.Role.RECEPTIONIST)
        self.staff_membership = OrganizationMembership.objects.create(
            organization=self.facility, user=self.receptionist, role=self.receptionist.role,
        )
        self.now = timezone.now()

    def user(self, name, role):
        return User.objects.create_user(
            username=name, first_name=name.title(), email=f"{name}@example.test", role=role, supabase_uid=uuid4(),
        )

    def organization(self, name):
        return Organization.objects.create(
            name=name, organization_type="CLINIC", registration_number=name, email=f"{name.lower()}@example.test",
            created_by=self.admin, verification_status="APPROVED",
        )

    def endpoint(self, suffix, org=None):
        return f"/api/organization/{(org or self.facility).pk}/{suffix}/"

    def request(self, method, path, actor=None, data=None, *, identity=None):
        if actor is None and identity is None:
            actor = self.admin
        provider = identity or SimpleNamespace(
            id=str(actor.supabase_uid), email=actor.email, email_confirmed_at=self.now, user_metadata={},
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer fixture")
        with patch("core.views.get_supabase_user", return_value=provider):
            return getattr(client, method)(path, data, format="json")

    def invite(self, email, role):
        response = self.request("post", self.endpoint("staff-invitations"), data={"email": email, "role": role})
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def accept(self, invite, **body):
        return self.request("post", "/api/staff-invitations/accept/", **{
            "identity": body.pop("identity"),
            "data": {"token": invite["token"], **body},
        })

    def identity(self, email, uid=None, *, confirmed=True):
        return SimpleNamespace(id=str(uid or uuid4()), email=email, email_confirmed_at=self.now if confirmed else None)

    def test_invitations_require_confirmed_identity_and_remain_single_use(self):
        invite = self.invite("new-doctor@example.test", User.Role.DOCTOR)
        identity = self.identity("new-doctor@example.test")
        row = StaffInvitation.objects.get(pk=invite["invitation"]["id"])
        self.assertNotEqual(row.token_digest, invite["token"])
        self.assertNotContains(self.request("get", self.endpoint("staff-invitations")), invite["token"])
        self.assertEqual(self.accept(invite, identity=self.identity(identity.email, confirmed=False)).status_code, 403)
        self.assertEqual(self.accept(invite, identity=self.identity("wrong@example.test")).status_code, 404)
        self.assertEqual(self.accept(invite, identity=identity).status_code, 400)
        fields = {"full_name": "New Provider", "qualification": "Clinical degree", "license_number": "s3-1",
                  "specialization": "General care"}
        result = self.accept(invite, identity=identity, **fields)
        self.assertEqual(result.status_code, 200, result.data)
        user = User.objects.get(email=identity.email)
        self.assertEqual(user.role, User.Role.DOCTOR)
        self.assertFalse(user.doctor_profile.is_verified)
        self.assertTrue(user.organization_memberships.filter(organization=self.facility, is_active=True).exists())
        self.assertEqual(self.accept(invite, identity=identity, **fields).status_code, 409)

    def test_invitation_expiry_cancel_tenancy_and_role_escalation(self):
        actor = self.user("patient", User.Role.PATIENT)
        invite = self.invite(actor.email, User.Role.RECEPTIONIST)
        path = self.endpoint(f"staff-invitations/{invite['invitation']['id']}")
        self.assertEqual(self.request("delete", path, self.receptionist).status_code, 403)
        self.assertEqual(self.request("get", self.endpoint("staff-invitations", self.other)).status_code, 403)
        self.assertEqual(self.accept(invite, identity=self.identity(actor.email, actor.supabase_uid)).status_code, 409)
        self.assertEqual(self.request("delete", path).status_code, 200)
        self.assertEqual(self.accept(invite, identity=self.identity(actor.email, actor.supabase_uid)).status_code, 409)
        actor.refresh_from_db()
        self.assertEqual(actor.role, User.Role.PATIENT)
        self.assertFalse(actor.organization_memberships.exists())
        expired = self.invite("expiry@example.test", User.Role.NURSE)
        StaffInvitation.objects.filter(pk=expired["invitation"]["id"]).update(expires_at=self.now - timedelta(seconds=1))
        self.assertEqual(self.accept(expired, identity=self.identity("expiry@example.test")).status_code, 409)
        fresh = self.invite("expiry@example.test", User.Role.NURSE)
        self.assertNotEqual(fresh["invitation"]["id"], expired["invitation"]["id"])

    def test_existing_account_membership_and_approval_gate(self):
        actor = self.user("alternate", User.Role.RECEPTIONIST)
        invite = self.invite(actor.email, actor.role)
        identity = self.identity(actor.email, actor.supabase_uid)
        self.facility.verification_status = "SUSPENDED"
        self.facility.save(update_fields=["verification_status"])
        self.assertEqual(self.accept(invite, identity=identity).status_code, 409)
        self.facility.verification_status = "APPROVED"
        self.facility.save(update_fields=["verification_status"])
        self.assertEqual(self.accept(invite, identity=identity, full_name="").status_code, 200)
        self.assertEqual(User.objects.filter(email=actor.email).count(), 1)
        self.assertEqual(actor.organization_memberships.get().organization_id, self.facility.pk)

    def test_department_assignment_and_offboarding_are_scoped_and_preserve_history(self):
        path = self.endpoint(f"staff-memberships/{self.staff_membership.pk}")
        self.assertEqual(self.request("patch", path, data={"department_ids": [self.other_department.pk]}).status_code, 400)
        self.assertEqual(self.request("patch", path, data={"role": "ORGANIZATION_ADMIN"}).status_code, 400)
        result = self.request("patch", path, data={"department_ids": [self.department.pk]})
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["membership"]["department_ids"], [self.department.pk])
        roster = self.request("get", self.endpoint("staff-memberships"), data={"department_id": self.department.pk})
        self.assertEqual(len(roster.data["memberships"]), 1)
        shift = StaffShift.objects.create(
            organization=self.facility, staff=self.receptionist, assigned_by=self.admin, kind="MORNING",
            starts_at=self.now + timedelta(days=1), ends_at=self.now + timedelta(days=1, hours=3), timezone="UTC",
        )
        leave_day = timezone.localdate() + timedelta(days=7)
        leave = StaffLeave.objects.create(
            organization=self.facility, staff=self.receptionist, status="APPROVED", date=leave_day, end_date=leave_day,
            starts_at=self.now + timedelta(days=7), ends_at=self.now + timedelta(days=8), timezone="UTC",
        )
        self.assertEqual(self.request("patch", path, data={"is_active": False}).status_code, 200)
        self.staff_membership.refresh_from_db()
        shift.refresh_from_db()
        leave.refresh_from_db()
        self.assertFalse(self.staff_membership.is_active)
        self.assertIsNotNone(shift.cancelled_at)
        self.assertEqual(leave.status, "CANCELLED")
        self.assertEqual(self.request("delete", self.endpoint(f"departments/{self.department.pk}")).status_code, 200)
        self.assertTrue(self.staff_membership.staff_department_assignments.filter(department=self.department).exists())

    def test_announcements_filter_target_publish_expiry_and_tenant(self):
        path = self.endpoint("announcements")
        items = [
            {"title": "All"},
            {"title": "Wrong role", "target_role": User.Role.NURSE},
            {"title": "Department", "department_id": self.department.pk},
            {"title": "Future", "publish_at": (self.now + timedelta(days=1)).isoformat()},
            {"title": "Expired", "publish_at": (self.now - timedelta(days=2)).isoformat(),
             "expires_at": (self.now - timedelta(days=1)).isoformat()},
        ]
        for item in items:
            response = self.request("post", path, data={"body": "Internal operations", **item})
            self.assertEqual(response.status_code, 201, response.data)
        published = self.request("get", path, self.receptionist).data["announcements"]
        self.assertEqual([post["title"] for post in published], ["All"])
        receipt_path = self.endpoint(f"announcements/{published[0]['id']}/read")
        first = self.request("patch", receipt_path, self.receptionist)
        second = self.request("patch", receipt_path, self.receptionist)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data, second.data)
        self.assertEqual(OrganizationAnnouncementRead.objects.count(), 1)
        self.assertEqual(self.request("get", self.endpoint("announcements", self.other), self.receptionist).status_code, 403)
        self.assertEqual(self.request("post", path, self.receptionist, {"title": "Unauthorized", "body": "Unknown"}).status_code, 403)
        membership_path = self.endpoint(f"staff-memberships/{self.staff_membership.pk}")
        self.assertEqual(self.request("patch", membership_path, data={"department_ids": [self.department.pk]}).status_code, 200)
        after = self.request("get", path, self.receptionist).data["announcements"]
        self.assertEqual({post["title"] for post in after}, {"All", "Department"})

    def test_analytics_aggregates_real_rows_without_clinical_content(self):
        doctor_user = self.user("doctor", User.Role.DOCTOR)
        doctor = DoctorProfile.objects.create(
            user=doctor_user, qualification="Degree", specialization="General", license_number="scientific", is_verified=True,
        )
        OrganizationMembership.objects.create(organization=self.facility, user=doctor_user, role=doctor_user.role)
        DoctorDepartment.objects.create(organization=self.facility, doctor=doctor, department=self.department)
        patient = self.user("patient", User.Role.PATIENT)
        day = timezone.localdate()
        DoctorAvailability.objects.create(
            organization=self.facility, doctor=doctor, weekday=day.weekday(), start_time=time(10), end_time=time(11),
        )
        Appointment.objects.create(
            patient=patient, doctor=doctor, organization=self.facility, appointment_date=day, start_time=time(10),
            end_time=time(10, 30), patient_name="PRIVATE-NAME", patient_age=33, patient_gender="Other",
            patient_phone="12345678", reason_for_visit="PRIVATE-REASON", status=Appointment.Status.COMPLETED,
        )
        url = self.endpoint("operational-analytics")
        filters = {"from": day.isoformat(), "to": day.isoformat()}
        result = self.request("get", url, data=filters)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["completed"], 1)
        self.assertEqual(result.data["departments"][0]["appointments"], 1)
        self.assertEqual(result.data["utilization"]["rate"], 50.0)
        self.assertNotContains(result, "PRIVATE-REASON")
        self.assertNotContains(result, "PRIVATE-NAME")
        self.assertEqual(self.request("get", url, self.receptionist, filters).status_code, 403)


class ConcurrentInvitationTests(TransactionTestCase):
    def test_parallel_acceptance_creates_one_account_and_membership(self):
        if connection.vendor != "postgresql":
            self.skipTest("Exercise PostgreSQL row locking")
        admin = User.objects.create_user(username="admin", email="admin@example.test", role=User.Role.ORGANIZATION_ADMIN)
        organization = Organization.objects.create(
            name="Harbour", organization_type="CLINIC", registration_number="parallel-invite",
            email="harbour@example.test", created_by=admin, verification_status="APPROVED",
        )
        token = "Q" * 43
        identity = SimpleNamespace(id=str(uuid4()), email="invitee@example.test", email_confirmed_at=timezone.now())
        row = StaffInvitation.objects.create(
            organization=organization, created_by=admin, email=identity.email, role=User.Role.RECEPTIONIST,
            token_digest=token_digest(token), expires_at=timezone.now() + timedelta(days=1),
        )
        barrier = Barrier(2, timeout=15)

        def submit():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    pid, = cursor.fetchone()
                barrier.wait()
                response = APIClient().post(
                    "/api/staff-invitations/accept/", {"token": token, "full_name": "Synthetic invitee"},
                    format="json", HTTP_AUTHORIZATION="Bearer fixture",
                )
                return pid, response.status_code
            finally:
                connections.close_all()

        with patch("core.views.get_supabase_user", return_value=identity), ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _index: submit(), range(2)))
        self.assertEqual(len({pid for pid, _ in results}), 2)
        self.assertEqual(sorted(status for _, status in results), [200, 409])
        self.assertEqual(User.objects.filter(email=identity.email).count(), 1)
        self.assertEqual(OrganizationMembership.objects.filter(organization=organization, user__email=identity.email).count(), 1)
        row.refresh_from_db()
        self.assertEqual(row.state, StaffInvitation.State.ACCEPTED)
