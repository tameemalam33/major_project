from core.clinical_services import log_audit_event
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
    Appointment,
    NurseProfile,
    CareTask,
    Prescription,
    PatientVitals,
    ConsultationNote,
    AuditLog,
)


class ClinicalDataAndApiTests(TestCase):
    """
    Automated test suite covering the 12 Phase 3 Clinical Data Architecture requirements:
    Structured clinical records, clinical access control, appointment improvements, and audit logging.
    """

    def setUp(self):
        self.client = APIClient()

        # 1. Super Admin
        self.superadmin = User.objects.create_user(
            username="superadmin_clinical",
            email="superadmin@mediqo.com",
            role=User.Role.SUPER_ADMIN,
            is_staff=True,
            is_active=True,
            supabase_uid="20000000-0000-0000-0000-000000000001",
        )

        # 2. Approved Organization A
        self.org_a = Organization.objects.create(
            name="Apex General Hospital",
            organization_type=Organization.OrganizationType.HOSPITAL,
            registration_number="REG-CLINICAL-001",
            email="contact@apexgen.com",
            phone_number="+919876543101",
            address_line="100 Medical Square",
            city="Hyderabad",
            state="Telangana",
            postal_code="500001",
            verification_status=Organization.VerificationStatus.APPROVED,
            created_by=self.superadmin,
        )

        # 3. Approved Organization B
        self.org_b = Organization.objects.create(
            name="Beacon Health Clinic",
            organization_type=Organization.OrganizationType.CLINIC,
            registration_number="REG-CLINICAL-002",
            email="contact@beaconhealth.com",
            phone_number="+919876543102",
            address_line="200 Beacon Way",
            city="Hyderabad",
            state="Telangana",
            postal_code="500002",
            verification_status=Organization.VerificationStatus.APPROVED,
            created_by=self.superadmin,
        )

        # 4. Department in Org A
        self.dept_cardio = Department.objects.create(
            organization=self.org_a,
            name="Cardiology",
            description="Cardiovascular medicine",
        )

        # 5. Doctor User in Org A
        self.doctor_user = User.objects.create_user(
            username="dr_apex_doc",
            email="doctor.apex@mediqo.com",
            role=User.Role.DOCTOR,
            first_name="Sanjay",
            last_name="Gupta",
            is_active=True,
            supabase_uid="20000000-0000-0000-0000-000000000002",
        )
        self.doctor_profile = DoctorProfile.objects.create(
            user=self.doctor_user,
            specialization="Cardiology",
            qualification="MBBS, MD",
            license_number="LIC-CLINICAL-001",
            experience_years=10,
            consultation_fee=600.00,
            is_verified=True,
        )
        self.doctor_membership = OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.doctor_user,
            role=OrganizationMembership.MembershipRole.DOCTOR,
            is_active=True,
        )

        # 6. Nurse User in Org A
        self.nurse_user = User.objects.create_user(
            username="nurse_apex_user",
            email="nurse.apex@mediqo.com",
            role=User.Role.NURSE,
            first_name="Priya",
            last_name="Sharma",
            is_active=True,
            supabase_uid="20000000-0000-0000-0000-000000000003",
        )
        self.nurse_profile = NurseProfile.objects.create(
            user=self.nurse_user,
            qualification="B.Sc. Nursing",
            license_number="LIC-NURSE-001",
            experience_years=5,
            is_verified=True,
        )
        self.nurse_membership = OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.nurse_user,
            role=OrganizationMembership.MembershipRole.NURSE,
            is_active=True,
        )

        # 7. Org A Admin
        self.admin_a = User.objects.create_user(
            username="admin_apex_org",
            email="admin.apex@mediqo.com",
            role=User.Role.ORGANIZATION_ADMIN,
            is_active=True,
            supabase_uid="20000000-0000-0000-0000-000000000004",
        )
        self.admin_a_membership = OrganizationMembership.objects.create(
            organization=self.org_a,
            user=self.admin_a,
            role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
            is_active=True,
        )

        # 8. Patient 1 (Primary Test Patient)
        self.patient_1 = User.objects.create_user(
            username="patient_one",
            email="patient.one@example.com",
            role=User.Role.PATIENT,
            first_name="Aarav",
            last_name="Kumar",
            phone_number="+919876543111",
            is_active=True,
            supabase_uid="20000000-0000-0000-0000-000000000005",
        )

        # 9. Patient 2 (Isolated Patient)
        self.patient_2 = User.objects.create_user(
            username="patient_two",
            email="patient.two@example.com",
            role=User.Role.PATIENT,
            first_name="Meera",
            last_name="Nair",
            phone_number="+919876543222",
            is_active=True,
            supabase_uid="20000000-0000-0000-0000-000000000006",
        )

        # 10. Doctor recurring availability for all weekdays 09:00 - 17:00 (30 min slots)
        for weekday in range(7):
            DoctorAvailability.objects.create(
                doctor=self.doctor_profile,
                organization=self.org_a,
                weekday=weekday,
                start_time=datetime.time(9, 0),
                end_time=datetime.time(17, 0),
                slot_duration_minutes=30,
                is_active=True,
            )

    def create_care_appointment(self, *, days=0, completed=False):
        return Appointment.objects.create(
            patient=self.patient_1,
            doctor=self.doctor_profile,
            organization=self.org_a,
            appointment_date=timezone.localdate() + datetime.timedelta(days=days),
            start_time=datetime.time(10),
            end_time=datetime.time(10, 30),
            visit_type=Appointment.VisitType.HOSPITAL,
            patient_name=self.patient_1.get_full_name(),
            patient_age=32,
            patient_gender="Male",
            patient_phone=self.patient_1.phone_number,
            reason_for_visit="Synthetic visit",
            status=Appointment.Status.COMPLETED if completed else Appointment.Status.CONFIRMED,
        )

    def assign_triage(self, appointment):
        return CareTask.objects.create(
            appointment=appointment,
            organization=self.org_a,
            assigned_nurse=self.nurse_profile,
            task_description="Check vitals",
        )

    # -------------------------------------------------------------------------
    # Test 1: Patient accessing their own clinical records (200 OK)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_patient_accessing_own_records(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_1.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.patient1.token"}

        # Seed consultation note & vitals for patient 1
        ConsultationNote.objects.create(
            patient=self.patient_1,
            doctor=self.doctor_profile,
            organization=self.org_a,
            symptoms="Mild chest tightness",
            clinical_observations="BP slightly elevated",
            diagnosis="Early Stage Essential Hypertension",
            treatment_plan="Lifestyle modification and low sodium diet",
        )
        PatientVitals.objects.create(
            patient=self.patient_1,
            recorded_by=self.nurse_user,
            organization=self.org_a,
            systolic_bp=135,
            diastolic_bp=88,
            blood_pressure="135/88",
            heart_rate=78,
            temperature=36.8,
            oxygen_saturation=98,
        )

        resp = self.client.get("/api/patient/records/", **headers)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["patient_id"], self.patient_1.id)
        self.assertEqual(len(resp.data["consultation_notes"]), 1)
        self.assertEqual(len(resp.data["vitals"]), 1)
        self.assertEqual(resp.data["consultation_notes"][0]["diagnosis"], "Early Stage Essential Hypertension")
        self.assertEqual(resp.data["vitals"][0]["blood_pressure"], "135/88")

    # -------------------------------------------------------------------------
    # Test 2: Patient accessing another patient's records — Denied (403)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_patient_accessing_another_patients_records_denied(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_1.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.patient1.token"}

        # Patient 1 tries to query Patient 2's vitals
        resp = self.client.get(f"/api/vitals/?patient_id={self.patient_2.id}", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Access denied", resp.data["error"])

    # -------------------------------------------------------------------------
    # Test 3: Doctor accessing an authorized patient record (200 OK)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_doctor_accessing_authorized_patient_record(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.doctor_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.doctor.token"}

        # Establish care relationship via confirmed appointment
        Appointment.objects.create(
            patient=self.patient_1,
            doctor=self.doctor_profile,
            organization=self.org_a,
            appointment_date=timezone.localdate() + datetime.timedelta(days=1),
            start_time=datetime.time(10, 0),
            end_time=datetime.time(10, 30),
            visit_type=Appointment.VisitType.HOSPITAL,
            patient_name=self.patient_1.get_full_name(),
            patient_age=32,
            patient_gender="Male",
            patient_phone=self.patient_1.phone_number,
            reason_for_visit="Routine cardio review",
            status=Appointment.Status.CONFIRMED,
        )

        resp = self.client.get(f"/api/doctor/patients/{self.patient_1.id}/records/", **headers)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["patient"]["id"], self.patient_1.id)

    # -------------------------------------------------------------------------
    # Test 4: Doctor accessing an unauthorized patient record — Denied (403)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_doctor_accessing_unauthorized_patient_record_denied(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.doctor_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.doctor.token"}

        # No appointment or care relationship with Patient 2
        resp = self.client.get(f"/api/doctor/patients/{self.patient_2.id}/records/", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("care relationship", resp.data["error"])

    # -------------------------------------------------------------------------
    # Test 5: Nurse recording authorized vitals (201 Created)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_nurse_recording_authorized_vitals(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.nurse_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.nurse.token"}

        appointment = self.create_care_appointment()
        self.assign_triage(appointment)
        vitals_payload = {
            "appointment_id": appointment.id,
            "patient_id": self.patient_1.id,
            "organization_id": self.org_a.id,
            "systolic_bp": 120,
            "diastolic_bp": 80,
            "heart_rate": 72,
            "temperature": 36.6,
            "oxygen_saturation": 99,
            "height": 175.0,
            "weight": 70.5,
            "notes": "Patient well-hydrated, normal sinus rhythm",
        }

        resp = self.client.post("/api/vitals/", vitals_payload, format="json", **headers)
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data["vitals"]["blood_pressure"], "120/80")
        self.assertEqual(resp.data["vitals"]["heart_rate"], 72)

        # Verify DB entry
        vital_record = PatientVitals.objects.filter(patient=self.patient_1, recorded_by=self.nurse_user).first()
        self.assertIsNotNone(vital_record)
        self.assertEqual(vital_record.systolic_bp, 120)

    # -------------------------------------------------------------------------
    # Test 6: Nurse attempting unauthorized prescription issuance — Denied (403)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_nurse_attempting_unauthorized_prescription_issuance(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.nurse_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.nurse.token"}

        rx_payload = {
            "patient_id": self.patient_1.id,
            "organization_id": self.org_a.id,
            "diagnosis": "Bacterial Infection",
            "medicines": [{"name": "Amoxicillin", "dosage": "500mg"}],
            "instructions": "Take three times daily",
        }

        resp = self.client.post("/api/doctor/prescriptions/", rx_payload, format="json", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    # -------------------------------------------------------------------------
    # Test 7: Doctor issuing a valid prescription (201 Created)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_doctor_issuing_valid_prescription(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.doctor_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.doctor.token"}

        self.create_care_appointment()
        rx_payload = {
            "patient_id": self.patient_1.id,
            "organization_id": self.org_a.id,
            "diagnosis": "Cardiovascular Hypertension",
            "medicines": [
                {"name": "Amlodipine", "dosage": "5mg", "frequency": "Once daily morning"},
                {"name": "Aspirin", "dosage": "75mg", "frequency": "Once daily post meal"},
            ],
            "instructions": "Monitor BP daily in the morning.",
        }

        resp = self.client.post("/api/doctor/prescriptions/", rx_payload, format="json", **headers)
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data["prescription"]["diagnosis"], "Cardiovascular Hypertension")
        self.assertEqual(len(resp.data["prescription"]["medicines"]), 2)

        # Check DB
        rx = Prescription.objects.filter(doctor=self.doctor_profile, patient=self.patient_1).first()
        self.assertIsNotNone(rx)
        self.assertEqual(rx.organization, self.org_a)

    # -------------------------------------------------------------------------
    # Test 8: Organization A admin attempting to access Organization B records (403)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_org_a_attempting_to_access_org_b_records(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.admin_a.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.admina.token"}

        resp = self.client.get(f"/api/organization/{self.org_b.id}/appointments/", **headers)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    # -------------------------------------------------------------------------
    # Test 9: Appointment rescheduling and slot conflict prevention
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_appointment_rescheduling_and_slot_conflicts(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_1.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.patient1.token"}

        target_date = timezone.localdate() + datetime.timedelta(days=2)

        # 1. Create initial appointment for 10:00
        appt = Appointment.objects.create(
            patient=self.patient_1,
            doctor=self.doctor_profile,
            organization=self.org_a,
            appointment_date=target_date,
            start_time=datetime.time(10, 0),
            end_time=datetime.time(10, 30),
            visit_type=Appointment.VisitType.HOSPITAL,
            patient_name=self.patient_1.get_full_name(),
            patient_age=32,
            patient_gender="Male",
            patient_phone=self.patient_1.phone_number,
            reason_for_visit="Consultation",
            status=Appointment.Status.CONFIRMED,
        )

        # 2. Reschedule to 11:00 (valid available slot)
        resched_payload = {
            "new_date": target_date.strftime("%Y-%m-%d"),
            "new_time": "11:00",
            "reason": "Meeting conflict at work",
        }
        resp = self.client.post(f"/api/appointments/{appt.id}/reschedule/", resched_payload, format="json", **headers)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["appointment"]["start_time"], "11:00")

        # 3. Another appointment takes the 14:00 slot
        Appointment.objects.create(
            patient=self.patient_2,
            doctor=self.doctor_profile,
            organization=self.org_a,
            appointment_date=target_date,
            start_time=datetime.time(14, 0),
            end_time=datetime.time(14, 30),
            visit_type=Appointment.VisitType.HOSPITAL,
            patient_name=self.patient_2.get_full_name(),
            patient_age=28,
            patient_gender="Female",
            patient_phone=self.patient_2.phone_number,
            reason_for_visit="Checkup",
            status=Appointment.Status.CONFIRMED,
        )

        # 4. Attempt to reschedule to 14:00 (Double booking collision) -> 409 Conflict
        collision_payload = {
            "new_date": target_date.strftime("%Y-%m-%d"),
            "new_time": "14:00",
        }
        resp_conflict = self.client.post(f"/api/appointments/{appt.id}/reschedule/", collision_payload, format="json", **headers)
        self.assertEqual(resp_conflict.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("already booked", resp_conflict.data["error"])

        # 5. Attempt to reschedule outside doctor hours (e.g. 03:00) -> 400 Bad Request
        offhours_payload = {
            "new_date": target_date.strftime("%Y-%m-%d"),
            "new_time": "03:00",
        }
        resp_offhours = self.client.post(f"/api/appointments/{appt.id}/reschedule/", offhours_payload, format="json", **headers)
        self.assertEqual(resp_offhours.status_code, status.HTTP_400_BAD_REQUEST)

    # -------------------------------------------------------------------------
    # Test 10: Appointment cancellation and status handling
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_appointment_cancellation(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.patient_1.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.patient1.token"}

        appt = Appointment.objects.create(
            patient=self.patient_1,
            doctor=self.doctor_profile,
            organization=self.org_a,
            appointment_date=timezone.localdate() + datetime.timedelta(days=3),
            start_time=datetime.time(15, 0),
            end_time=datetime.time(15, 30),
            visit_type=Appointment.VisitType.HOSPITAL,
            patient_name=self.patient_1.get_full_name(),
            patient_age=32,
            patient_gender="Male",
            patient_phone=self.patient_1.phone_number,
            reason_for_visit="Checkup",
            status=Appointment.Status.CONFIRMED,
        )

        cancel_payload = {"reason": "Traveling out of town"}
        resp = self.client.post(f"/api/patient/appointments/{appt.id}/cancel/", cancel_payload, format="json", **headers)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["appointment"]["status"], Appointment.Status.CANCELLED)

        # Check DB status
        appt.refresh_from_db()
        self.assertEqual(appt.status, Appointment.Status.CANCELLED)

        # Verify audit log exists
        audit = AuditLog.objects.filter(
            action=AuditLog.Action.APPOINTMENT_CANCEL,
            target_id=str(appt.id),
        ).first()
        self.assertIsNotNone(audit)
        self.assertEqual(audit.details.get("previous_status"), Appointment.Status.CONFIRMED)
        self.assertNotIn("cancellation_reason", audit.details)

    # -------------------------------------------------------------------------
    # Test 11: Historical clinical record preservation (append-only)
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_historical_clinical_record_preservation(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.nurse_user.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.nurse.token"}

        earlier = self.create_care_appointment(days=-7, completed=True)
        later = self.create_care_appointment()
        self.assign_triage(earlier)
        self.assign_triage(later)

        # First visit vitals
        response = self.client.post("/api/vitals/", {
            "patient_id": self.patient_1.id,
            "organization_id": self.org_a.id,
            "systolic_bp": 118,
            "diastolic_bp": 76,
            "heart_rate": 70,
            "notes": "Visit 1 intake",
            "appointment_id": earlier.id,
        }, format="json", **headers)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        # Second visit vitals (subsequent visit)
        response = self.client.post("/api/vitals/", {
            "patient_id": self.patient_1.id,
            "organization_id": self.org_a.id,
            "systolic_bp": 124,
            "diastolic_bp": 82,
            "heart_rate": 75,
            "notes": "Visit 2 follow-up",
            "appointment_id": later.id,
        }, format="json", **headers)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        # Verify that both records are preserved intact (append-only)
        vitals_history = PatientVitals.objects.filter(patient=self.patient_1).order_by("created_at")
        self.assertEqual(vitals_history.count(), 2)
        self.assertEqual(vitals_history[0].systolic_bp, 118)
        self.assertEqual(vitals_history[1].systolic_bp, 124)

    # -------------------------------------------------------------------------
    # Test 12: Audit logging and credential sanitization verification
    # -------------------------------------------------------------------------
    @patch("core.views.get_supabase_user")
    def test_audit_logging_and_sanitization(self, mock_get_user):
        mock_user = MagicMock()
        mock_user.id = str(self.superadmin.supabase_uid)
        mock_get_user.return_value = mock_user

        headers = {"HTTP_AUTHORIZATION": "Bearer valid.superadmin.token"}

        # Trigger audit logs
        log_audit_event(
            action=AuditLog.Action.CLINICAL_RECORD_CREATE,
            actor=self.doctor_user,
            organization=self.org_a,
            target_model="ConsultationNote",
            target_id="101",
            details={
                "patient_id": self.patient_1.id,
                "token": "secret_bearer_token_should_be_redacted",
                "diagnosis_summary": "Hypertension",
            },
        )

        resp = self.client.get("/api/superadmin/audit-logs/", **headers)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(resp.data["count"], 1)

        entry = next(row for row in resp.data["audit_logs"] if row["target_id"] == "101")
        self.assertEqual(entry["details"], {"patient_id": self.patient_1.id})
        self.assertNotIn("secret_bearer_token_should_be_redacted", str(resp.data))
        self.assertNotIn("Hypertension", str(resp.data))
