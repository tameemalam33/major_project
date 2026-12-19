from concurrent.futures import ThreadPoolExecutor
from datetime import time, timedelta
from io import StringIO
import json
from threading import Barrier
from unittest import skipUnless

from django.core.management import call_command
from django.db import connection, connections
from django.test import Client, TestCase, TransactionTestCase
from rest_framework.test import APIClient

from .models import Appointment, AuditLog, ConsultationDraft, OrganizationMembership, User
from .queue_models import InAppNotification
from .roster_models import StaffLeave, StaffShift
from .test_scheduling import SchedulingFixtures


class RosterFixtures(SchedulingFixtures):
    def setUp(self):
        super().setUp()
        self.second_admin = self.account("west-admin", User.Role.ORGANIZATION_ADMIN)
        self.receptionist = self.account("receptionist", User.Role.RECEPTIONIST)
        for user, organization in [(self.second_admin, self.west), (self.receptionist, self.east)]:
            OrganizationMembership.objects.create(user=user, organization=organization, role=user.role)

    def roster(self, organization, shift_id=None):
        path = f"/api/organizations/{organization.pk}/staff-roster/"
        return path if shift_id is None else f"{path}{shift_id}/"

    def leave(self, organization, leave_id=None):
        path = f"/api/organizations/{organization.pk}/staff-leave/"
        return path if leave_id is None else f"{path}{leave_id}/"

    def assign(self, admin, organization, start="09:00", end="10:00", *, kind="MORNING", client=None):
        return (client or self.client).post(self.roster(organization), {
            "staff_id": self.doctor.user_id, "date": self.day.isoformat(), "start_time": start, "end_time": end,
            "kind": kind, "handover": "Synthetic operational handover",
        }, format="json", **self.headers(admin))

    def request_leave(self):
        return self.client.post(self.leave(self.east), {
            "date": self.day.isoformat(), "end_date": self.day.isoformat(), "reason": "Synthetic private reason",
        }, format="json", **self.headers(self.doctor.user))

    def approve(self, leave_id, actor=None):
        return self.client.patch(self.leave(self.east, leave_id), {"status": "APPROVED"},
                                 format="json", **self.headers(actor or self.admin))


class RosterTests(RosterFixtures, TestCase):
    def test_shift_scopes_handover_and_management_to_authorized_staff(self):
        assigned = self.assign(self.admin, self.east)
        self.assertEqual(assigned.status_code, 201, assigned.data)
        shift_id = assigned.data["shift"]["id"]
        receptionist = self.client.get(self.roster(self.east), {"date": self.day, "view": "day"},
                                       **self.headers(self.receptionist))
        self.assertEqual(receptionist.status_code, 200)
        self.assertNotIn("handover", receptionist.data["shifts"][0])
        self.assertEqual(self.client.get(self.roster(self.west), **self.headers(self.receptionist)).status_code, 403)
        self.assertEqual(self.assign(self.receptionist, self.east).status_code, 403)
        self.assertEqual(self.client.get(self.roster(self.east), **self.headers(self.patient)).status_code, 403)
        changed = self.client.patch(self.roster(self.east, shift_id), {"handover": "Operational update"},
                                    format="json", **self.headers(self.doctor.user))
        self.assertEqual(changed.data["shift"]["handover"], "Operational update")
        forbidden = self.client.patch(self.roster(self.east, shift_id), {"start_time": "08:00"},
                                      format="json", **self.headers(self.doctor.user))
        self.assertEqual(forbidden.status_code, 403)
        deleted = self.client.delete(self.roster(self.east, shift_id), **self.headers(self.admin))
        self.assertTrue(deleted.data["cancelled"])
        self.assertIsNotNone(StaffShift.objects.get(pk=shift_id).cancelled_at)
        self.assertEqual(AuditLog.objects.filter(target_model="StaffShift").count(), 3)

    def test_same_facility_appointments_are_allowed_and_other_facilities_conflict(self):
        self.assertEqual(self.assign(self.admin, self.east).status_code, 201)
        self.assertEqual(self.assign(self.second_admin, self.west, "04:00", "04:30").status_code, 409)
        blocked = self.book(self.patient, self.doctor, self.west, "03:45")
        self.assertEqual(blocked.status_code, 409, blocked.data)
        self.assertEqual(self.book(self.patient, self.doctor, self.east, "09:00").status_code, 201)
        self.assertEqual(self.assign(self.admin, self.east, "10:15", "11:00", kind="OFF_DUTY").status_code, 201)
        self.assertEqual(self.book(self.patient, self.doctor, self.east, "10:15").status_code, 409)

    def test_leave_privacy_conflicts_and_clinic_wide_booking_block(self):
        shift = self.assign(self.admin, self.east).data["shift"]["id"]
        pending = self.request_leave()
        self.assertEqual(pending.status_code, 201, pending.data)
        leave_id = pending.data["leave"]["id"]
        self.assertEqual(self.approve(leave_id, self.receptionist).status_code, 403)
        self.assertEqual(self.approve(leave_id).status_code, 409)
        self.client.delete(self.roster(self.east, shift), **self.headers(self.admin))
        self.assertEqual(self.approve(leave_id).data["leave"]["status"], StaffLeave.Status.APPROVED)
        self.assertEqual(self.approve(leave_id).status_code, 200)
        self.assertEqual(self.assign(self.second_admin, self.west, "06:00", "07:00").status_code, 409)
        self.assertEqual(self.book(self.patient, self.doctor, self.west, "03:45").status_code, 409)
        peer = self.client.get(self.roster(self.east), {"date": self.day, "view": "day"},
                               **self.headers(self.receptionist))
        self.assertNotIn("reason", peer.data["leave"][0])
        self.assertEqual(self.client.get(self.leave(self.east), **self.headers(self.receptionist)).data["leave"], [])

    def test_admin_appointment_edits_are_read_only_and_cancel_respects_drafts(self):
        self.assertEqual(self.book(self.patient, self.doctor, self.east, "09:00").status_code, 201)
        self.assertEqual(self.book(self.other_patient, self.doctor, self.east, "09:30").status_code, 201)
        appointment, active_care = Appointment.objects.order_by("pk")
        ConsultationDraft.objects.create(appointment=active_care, symptoms="Synthetic")
        actor = User.objects.create_superuser(username="scheduling-operator", password="synthetic-admin-password")
        site = Client()
        site.force_login(actor)
        self.assertEqual(site.get("/admin/core/appointment/add/").status_code, 403)
        change = f"/admin/core/appointment/{appointment.pk}/change/"
        self.assertEqual(site.post(change, {"start_time": "12:00", "end_time": "12:30"}).status_code, 403)
        appointment.refresh_from_db()
        self.assertEqual(appointment.start_time, time(9))
        action = site.post("/admin/core/appointment/", {
            "action": "cancel_reservations", "_selected_action": [appointment.pk, active_care.pk],
        })
        self.assertEqual(action.status_code, 302)
        appointment.refresh_from_db()
        active_care.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.CANCELLED)
        self.assertEqual(active_care.status, Appointment.Status.PENDING)
        self.assertEqual(InAppNotification.objects.filter(kind="APPOINTMENT_CANCELLED").count(), 2)
        self.assertEqual(AuditLog.objects.filter(action="APPOINTMENT_CANCEL", actor=actor).count(), 1)

    def test_overlap_preflight_flags_mixed_legacy_and_canonical_rows(self):
        self.book(self.patient, self.doctor, self.east, "09:00")
        legacy = Appointment.objects.create(
            organization=self.west, doctor=self.doctor, patient=self.patient,
            appointment_date=self.day, start_time=time(3, 45), end_time=time(4, 15),
            patient_name="Synthetic", patient_age=30,
        )
        result = StringIO()
        call_command("check_appointment_overlaps", stdout=result)
        data = json.loads(result.getvalue())
        self.assertEqual(data["legacy_reservations"], 1)
        self.assertEqual(data["all_active_overlaps"], {"doctor_pairs": 1, "patient_pairs": 1})
        self.assertEqual(data["canonical_active_overlaps"], {"doctor_pairs": 0, "patient_pairs": 0})
        legacy.refresh_from_db()
        self.assertIsNone(legacy.scheduled_start)


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row locks")
class ConcurrentRosterTests(RosterFixtures, TransactionTestCase):
    def test_parallel_cross_facility_shift_and_booking_cannot_both_commit(self):
        start = Barrier(2, timeout=10)

        def submit(roster):
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET statement_timeout = '15s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pid = cursor.fetchone()[0]
                start.wait()
                client = APIClient()
                result = (self.assign(self.admin, self.east, client=client) if roster else
                          self.book(self.patient, self.doctor, self.west, "03:45", client=client))
                return pid, result.status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(submit, (True, False)))
        self.assertEqual(len({pid for pid, _ in results}), 2)
        self.assertEqual(sorted(status for _, status in results), [201, 409])
        self.assertEqual(StaffShift.objects.count() + Appointment.objects.count(), 1)
