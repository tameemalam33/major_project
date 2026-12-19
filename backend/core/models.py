from django.utils import timezone
from .scheduling_models import DoctorAvailabilityException, validate_scheduling_timezone
from .roster_models import StaffLeave, StaffShift

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import PermissionDenied
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        SUPER_ADMIN = "SUPER_ADMIN", "Super Admin"
        ORGANIZATION_ADMIN = "ORGANIZATION_ADMIN", "Organization Admin"
        DOCTOR = "DOCTOR", "Doctor"
        NURSE = "NURSE", "Nurse"
        RECEPTIONIST = "RECEPTIONIST", "Receptionist"
        PATIENT = "PATIENT", "Patient"

    email = models.EmailField(unique=True)
    supabase_uid = models.UUIDField(
    null=True,
    blank=True,
    unique=True,
    editable=False,
)
    phone_number = models.CharField(max_length=20, blank=True)
    role = models.CharField(
        max_length=30,
        choices=Role.choices,
        default=Role.PATIENT,
    )

    def __str__(self):
        return f"{self.username} ({self.role})"

class Organization(models.Model):
    class OrganizationType(models.TextChoices):
        HOSPITAL = "HOSPITAL", "Hospital"
        CLINIC = "CLINIC", "Clinic"

    class VerificationStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        SUSPENDED = "SUSPENDED", "Suspended"

    name = models.CharField(max_length=200)
    organization_type = models.CharField(
        max_length=20,
        choices=OrganizationType.choices,
    )
    registration_number = models.CharField(
        max_length=100,
        unique=True,
    )
    email = models.EmailField()
    phone_number = models.CharField(max_length=20)
    address_line = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=20)
    latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
    )
    description = models.TextField(blank=True)
    logo_url = models.URLField(max_length=1000, blank=True)
    cover_image_url = models.URLField(max_length=1000, blank=True)
    facilities_and_services = models.JSONField(default=list, blank=True)
    operating_hours = models.JSONField(default=dict, blank=True)
    scheduling_timezone = models.CharField(max_length=64, default="UTC", validators=[validate_scheduling_timezone])
    created_by = models.ForeignKey(
        "core.User",
        on_delete=models.PROTECT,
        related_name="created_organizations",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class OrganizationApplication(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    # Organization details
    organization_name = models.CharField(max_length=200)
    organization_type = models.CharField(
        max_length=20,
        choices=Organization.OrganizationType.choices,
    )
    registration_number = models.CharField(max_length=100, unique=True)
    organization_email = models.EmailField()
    organization_phone = models.CharField(max_length=20)
    address_line = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=20)

    # Organization admin details
    admin_full_name = models.CharField(max_length=150)
    admin_email = models.EmailField()
    admin_phone = models.CharField(max_length=20)

    # Verification document URL (private storage)
    verification_document_url = models.URLField(
        max_length=1000,
        blank=True,
    )

    # Application review
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    rejection_reason = models.TextField(blank=True)

    reviewed_by = models.ForeignKey(
        "core.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_organization_applications",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    organization = models.OneToOneField(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="application",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return (
            f"{self.organization_name} - {self.status}"
        )


class OrganizationMembership(models.Model):
    class MembershipRole(models.TextChoices):
        ORGANIZATION_ADMIN = "ORGANIZATION_ADMIN", "Organization Admin"
        DOCTOR = "DOCTOR", "Doctor"
        NURSE = "NURSE", "Nurse"
        RECEPTIONIST = "RECEPTIONIST", "Receptionist"

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    user = models.ForeignKey(
        "core.User",
        on_delete=models.CASCADE,
        related_name="organization_memberships",
    )
    role = models.CharField(max_length=30, choices=MembershipRole.choices)
    is_active = models.BooleanField(default=True)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user"],
                name="unique_organization_membership",
            )
        ]

    def __str__(self):
        return f"{self.user} - {self.organization}"


class Department(models.Model):
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="departments",
    )
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                name="unique_department_per_organization",
            )
        ]

    def __str__(self):
        return f"{self.name} - {self.organization.name}"


class DoctorProfile(models.Model):
    user = models.OneToOneField(
        "core.User",
        on_delete=models.CASCADE,
        related_name="doctor_profile",
    )
    specialization = models.CharField(max_length=120)
    qualification = models.CharField(max_length=200)
    license_number = models.CharField(max_length=100, unique=True)
    experience_years = models.PositiveSmallIntegerField(default=0)
    consultation_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
    )
    bio = models.TextField(blank=True)
    profile_picture_url = models.URLField(max_length=1000, blank=True)
    is_verified = models.BooleanField(default=False)

    def __str__(self):
        return f"Dr. {self.user.get_full_name()}"


class NurseProfile(models.Model):
    user = models.OneToOneField(
        "core.User",
        on_delete=models.CASCADE,
        related_name="nurse_profile",
    )
    qualification = models.CharField(max_length=200)
    license_number = models.CharField(max_length=100, unique=True)
    experience_years = models.PositiveSmallIntegerField(default=0)
    is_verified = models.BooleanField(default=False)

    def __str__(self):
        return self.user.get_full_name() or self.user.username


class DoctorAvailability(models.Model):
    """
    Defines a doctor's recurring working hours
    at a particular hospital or clinic.
    """

    class Weekday(models.IntegerChoices):
        MONDAY = 0, "Monday"
        TUESDAY = 1, "Tuesday"
        WEDNESDAY = 2, "Wednesday"
        THURSDAY = 3, "Thursday"
        FRIDAY = 4, "Friday"
        SATURDAY = 5, "Saturday"
        SUNDAY = 6, "Sunday"

    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.CASCADE,
        related_name="availabilities",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="doctor_availabilities",
    )
    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    slot_duration_minutes = models.PositiveSmallIntegerField(default=30)
    breaks = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["weekday", "start_time"]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "doctor",
                    "organization",
                    "weekday",
                    "start_time",
                ],
                name="unique_doctor_availability",
            ),
            models.CheckConstraint(
                condition=models.Q(end_time__gt=models.F("start_time")),
                name="availability_end_after_start",
            ),
            models.CheckConstraint(
                condition=models.Q(slot_duration_minutes__gt=0),
                name="availability_slot_duration_positive",
            ),
        ]

    def __str__(self):
        return (
            f"Dr. {self.doctor.user.get_full_name()} - "
            f"{self.organization.name} - "
            f"{self.get_weekday_display()}"
        )


class DoctorDepartment(models.Model):
    """
    Connects a doctor to one or more departments
    within a specific organization.
    """

    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.CASCADE,
        related_name="department_assignments",
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="doctor_department_assignments",
    )

    department = models.ForeignKey(
        Department,
        on_delete=models.CASCADE,
        related_name="doctor_assignments",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["doctor", "organization", "department"],
                name="unique_doctor_department_assignment",
            )
        ]

    def __str__(self):
        return (
            f"{self.doctor.user.get_full_name()} - "
            f"{self.department.name} - "
            f"{self.organization.name}"
        )


class Appointment(models.Model):
    class VisitType(models.TextChoices):
        HOSPITAL = "HOSPITAL", "Hospital Visit"
        HOME = "HOME", "Home Visit"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        CONFIRMED = "CONFIRMED", "Confirmed"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"
        REJECTED = "REJECTED", "Rejected"

    patient = models.ForeignKey(
        "core.User",
        on_delete=models.PROTECT,
        related_name="patient_appointments",
    )
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.PROTECT,
        related_name="appointments",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="appointments",
    )

    appointment_date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    scheduled_start = models.DateTimeField(null=True, blank=True)
    scheduled_end = models.DateTimeField(null=True, blank=True)
    schedule_timezone = models.CharField(max_length=64, default="UTC", validators=[validate_scheduling_timezone])

    visit_type = models.CharField(
        max_length=20,
        choices=VisitType.choices,
        default=VisitType.HOSPITAL,
    )

    patient_name = models.CharField(max_length=150)
    patient_age = models.PositiveSmallIntegerField()
    patient_gender = models.CharField(max_length=20)
    patient_phone = models.CharField(max_length=20)

    existing_conditions = models.TextField(blank=True)
    reason_for_visit = models.TextField()

    home_address = models.TextField(blank=True)

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-appointment_date", "-start_time"]
        indexes = [
            models.Index(fields=["patient", "scheduled_start"], name="appointment_patient_instant"),
            models.Index(fields=["patient", "appointment_date"], name="appointment_patient_date"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["doctor", "appointment_date", "start_time"],
                condition=models.Q(status__in=["PENDING", "CONFIRMED"], scheduled_start__isnull=True),
                name="unique_active_doctor_appointment_start",
            ),
            models.UniqueConstraint(
                fields=["doctor", "scheduled_start"],
                condition=models.Q(status__in=["PENDING", "CONFIRMED"], scheduled_start__isnull=False),
                name="unique_active_doctor_slot_instant",
            ),
            models.CheckConstraint(
                condition=models.Q(end_time__gt=models.F("start_time")),
                name="appointment_end_after_start",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(scheduled_start__isnull=True, scheduled_end__isnull=True)
                    | models.Q(scheduled_start__isnull=False, scheduled_end__isnull=False,
                               scheduled_end__gt=models.F("scheduled_start"))
                ),
                name="appointment_valid_instants",
            ),
        ]

    def __str__(self):
        return (
            f"{self.patient_name} - "
            f"Dr. {self.doctor.user.get_full_name()} - "
            f"{self.appointment_date}"
        )


class Prescription(models.Model):
    appointment = models.ForeignKey(
        Appointment,
        on_delete=models.CASCADE,
        related_name="prescriptions",
        null=True,
        blank=True,
    )
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.CASCADE,
        related_name="issued_prescriptions",
    )
    patient = models.ForeignKey(
        "core.User",
        on_delete=models.CASCADE,
        related_name="patient_prescriptions",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="prescriptions",
    )
    patient_name = models.CharField(max_length=150, blank=True)
    diagnosis = models.TextField()
    medicines = models.JSONField(default=list)
    instructions = models.TextField(blank=True)
    prescribed_date = models.DateField(default=timezone.localdate)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Rx #{self.id} for {self.patient_name or self.patient.get_full_name()} by Dr. {self.doctor.user.get_full_name()}"


class CareTask(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        COMPLETED = "COMPLETED", "Completed"

    class Priority(models.TextChoices):
        ROUTINE = "ROUTINE", "Routine"
        URGENT = "URGENT", "Urgent"

    appointment = models.ForeignKey(
        Appointment,
        on_delete=models.CASCADE,
        related_name="care_tasks",
        null=True,
        blank=True,
    )
    assigned_nurse = models.ForeignKey(
        NurseProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_tasks",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="care_tasks",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="care_tasks",
    )
    patient_name = models.CharField(max_length=150, blank=True)
    task_description = models.CharField(max_length=255)
    instructions = models.TextField(blank=True)
    priority = models.CharField(max_length=12, choices=Priority.choices, default=Priority.ROUTINE)
    assigned_by = models.ForeignKey(
        "core.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="issued_care_tasks",
    )
    reviewed_by = models.ForeignKey(
        "core.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="reviewed_care_tasks",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.TextField(blank=True)
    vitals = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"CareTask #{self.id} - {self.task_description} ({self.status})"


class PatientVitals(models.Model):
    """
    Structured, append-only vital sign records for patient intake and triage.
    """
    patient = models.ForeignKey(
        "core.User",
        on_delete=models.CASCADE,
        related_name="vital_records",
    )
    recorded_by = models.ForeignKey(
        "core.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recorded_vitals",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="patient_vitals",
    )
    appointment = models.ForeignKey(
        Appointment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vitals_records",
    )
    systolic_bp = models.PositiveSmallIntegerField(null=True, blank=True)
    diastolic_bp = models.PositiveSmallIntegerField(null=True, blank=True)
    blood_pressure = models.CharField(max_length=20, blank=True)
    heart_rate = models.PositiveSmallIntegerField(null=True, blank=True)
    temperature = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    oxygen_saturation = models.PositiveSmallIntegerField(null=True, blank=True)
    respiratory_rate = models.PositiveSmallIntegerField(null=True, blank=True)
    blood_glucose_mg_dl = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    height = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    weight = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    recorded_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-recorded_at"]

    def __str__(self):
        return f"Vitals for {self.patient.get_full_name() or self.patient.username} at {self.recorded_at.strftime('%Y-%m-%d %H:%M')}"


class ConsultationNote(models.Model):
    """
    Structured clinical consultation notes authored by verified doctors.
    """
    patient = models.ForeignKey(
        "core.User",
        on_delete=models.CASCADE,
        related_name="consultation_notes",
    )
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.CASCADE,
        related_name="consultation_notes",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="consultation_notes",
    )
    appointment = models.ForeignKey(
        Appointment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="consultation_notes",
    )
    symptoms = models.TextField()
    clinical_observations = models.TextField(blank=True)
    diagnosis = models.TextField()
    treatment_plan = models.TextField()
    follow_up_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Note for {self.patient.get_full_name() or self.patient.username} by Dr. {self.doctor.user.get_full_name()} ({self.created_at.strftime('%Y-%m-%d')})"


class AuditLogQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise PermissionDenied("Audit events are append-only.")

    def delete(self):
        raise PermissionDenied("Audit events are append-only.")

    def bulk_create(self, objs, batch_size=None, ignore_conflicts=False, update_conflicts=False,
                    update_fields=None, unique_fields=None):
        if update_conflicts:
            raise PermissionDenied("Audit events are append-only.")
        return super().bulk_create(objs, batch_size=batch_size, ignore_conflicts=ignore_conflicts)


class AuditLog(models.Model):
    """
    Security and clinical action audit logging. Never logs raw credentials or secrets.
    """
    class Action(models.TextChoices):
        CLINICAL_RECORD_CREATE = "CLINICAL_RECORD_CREATE", "Clinical Record Create"
        CLINICAL_RECORD_VIEW = "CLINICAL_RECORD_VIEW", "Clinical Record View"
        CLINICAL_RECORD_UPDATE = "CLINICAL_RECORD_UPDATE", "Clinical Record Update"
        PRESCRIPTION_ISSUE = "PRESCRIPTION_ISSUE", "Prescription Issue"
        CONSULTATION_COMPLETE = "CONSULTATION_COMPLETE", "Consultation Completed"
        CARE_TASK_ASSIGN = "CARE_TASK_ASSIGN", "Care Task Assigned"
        CARE_TASK_REASSIGN = "CARE_TASK_REASSIGN", "Care Task Reassigned"
        CARE_TASK_COMPLETE = "CARE_TASK_COMPLETE", "Care Task Completed"
        CARE_TASK_REVIEW = "CARE_TASK_REVIEW", "Care Task Reviewed"
        MEDICATION_ORDER = "MEDICATION_ORDER", "Medication Order Authorized"
        MEDICATION_ADMINISTER = "MEDICATION_ADMINISTER", "Medication Administration Recorded"
        FOLLOW_UP_RECOMMEND = "FOLLOW_UP_RECOMMEND", "Follow-up Recommended"
        APPOINTMENT_RESCHEDULE = "APPOINTMENT_RESCHEDULE", "Appointment Reschedule"
        APPOINTMENT_BOOK = "APPOINTMENT_BOOK", "Appointment Booked"
        APPOINTMENT_CANCEL = "APPOINTMENT_CANCEL", "Appointment Cancel"
        STAFF_SHIFT_CREATE = "STAFF_SHIFT_CREATE", "Staff Shift Created"
        STAFF_SHIFT_UPDATE = "STAFF_SHIFT_UPDATE", "Staff Shift Updated"
        STAFF_SHIFT_CANCEL = "STAFF_SHIFT_CANCEL", "Staff Shift Cancelled"
        STAFF_LEAVE_REQUEST = "STAFF_LEAVE_REQUEST", "Staff Leave Requested"
        STAFF_LEAVE_DECISION = "STAFF_LEAVE_DECISION", "Staff Leave Decision"
        QUEUE_TRANSITION = "QUEUE_TRANSITION", "Clinical Queue Transition"
        UNAUTHORIZED_ACCESS_ATTEMPT = "UNAUTHORIZED_ACCESS_ATTEMPT", "Unauthorized Access Attempt"
        STORY_PUBLISH = "STORY_PUBLISH", "Story Publish"
        STORY_MODERATE = "STORY_MODERATE", "Story Moderate"
        STORY_TAKE_DOWN = "STORY_TAKE_DOWN", "Story Take Down"
        STORY_EDIT = "STORY_EDIT", "Story Draft Edited"
        STORY_SUBMIT = "STORY_SUBMIT", "Story Submitted for Review"
        STORY_CONSENT_WITHDRAW = "STORY_CONSENT_WITHDRAW", "Story Consent Withdrawn"
        DOCUMENT_UPLOAD = "DOCUMENT_UPLOAD", "Document Upload"
        DOCUMENT_UPLOAD_FAILED = "DOCUMENT_UPLOAD_FAILED", "Document Upload Failed"
        DOCUMENT_VIEW = "DOCUMENT_VIEW", "Document View"
        DOCUMENT_DOWNLOAD = "DOCUMENT_DOWNLOAD", "Legacy Document Link Issued"
        DOCUMENT_ACCESS_REQUESTED = "DOCUMENT_ACCESS_REQUESTED", "Document Access Requested"
        DOCUMENT_ACCESS_DENIED = "DOCUMENT_ACCESS_DENIED", "Document Access Denied"
        DOCUMENT_ACCESS_AUTHORIZED = "DOCUMENT_ACCESS_AUTHORIZED", "Document Access Authorized"
        DOCUMENT_TRANSFER_STARTED = "DOCUMENT_TRANSFER_STARTED", "Document Transfer Started"
        DOCUMENT_TRANSFER_COMPLETED = "DOCUMENT_TRANSFER_COMPLETED", "Document Stream Completed"
        DOCUMENT_TRANSFER_FAILED = "DOCUMENT_TRANSFER_FAILED", "Document Transfer Failed"
        DOCUMENT_UPDATE = "DOCUMENT_UPDATE", "Document Update"
        DOCUMENT_DELETE = "DOCUMENT_DELETE", "Legacy Document Removal"
        DOCUMENT_ARCHIVE = "DOCUMENT_ARCHIVE", "Document Archived"
        DOCUMENT_STORAGE_REMOVED = "DOCUMENT_STORAGE_REMOVED", "Document Object Confirmed Absent"
        DOCUMENT_STORAGE_FAILED = "DOCUMENT_STORAGE_FAILED", "Document Storage Cleanup Failed"
        DOCTOR_ACCESS_GRANT = "DOCTOR_ACCESS_GRANT", "Doctor Access Grant"
        DOCTOR_ACCESS_REVOKE = "DOCTOR_ACCESS_REVOKE", "Doctor Access Revoke"
        STAFF_INVITATION_CREATE = "STAFF_INVITATION_CREATE", "Staff Invitation Created"
        STAFF_INVITATION_ACCEPT = "STAFF_INVITATION_ACCEPT", "Staff Invitation Accepted"
        STAFF_INVITATION_CANCEL = "STAFF_INVITATION_CANCEL", "Staff Invitation Cancelled"
        STAFF_MEMBERSHIP_CHANGE = "STAFF_MEMBERSHIP_CHANGE", "Staff Membership Changed"
        ORGANIZATION_ANNOUNCEMENT_CHANGE = "ORGANIZATION_ANNOUNCEMENT_CHANGE", "Organization Announcement Changed"

    action = models.CharField(max_length=50, choices=Action.choices)
    actor = models.ForeignKey(
        "core.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    actor_role = models.CharField(max_length=30, blank=True)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    target_model = models.CharField(max_length=50, blank=True)
    target_id = models.CharField(max_length=50, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = AuditLogQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        base_manager_name = "objects"

    def save(self, **kwargs):
        if not self._state.adding or kwargs.get("force_update") or kwargs.get("update_fields"):
            raise PermissionDenied("Audit events are append-only.")
        kwargs["force_insert"] = True
        return super().save(**kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionDenied("Audit events are append-only.")

    def __str__(self):
        return f"AuditLog [{self.action}] by {self.actor or 'Anonymous'} at {self.created_at.strftime('%Y-%m-%d %H:%M:%S')}"


class HealthcareStory(models.Model):
    """
    Public healthcare stories, announcements, awareness campaigns, and verified patient success stories.
    """
    class Category(models.TextChoices):
        MEDICAL_CAMP = "MEDICAL_CAMP", "Medical Camp"
        HEALTH_AWARENESS = "HEALTH_AWARENESS", "Health Awareness"
        HOSPITAL_ANNOUNCEMENT = "HOSPITAL_ANNOUNCEMENT", "Hospital Announcement"
        DOCTOR_INTRODUCTION = "DOCTOR_INTRODUCTION", "Doctor Introduction"
        NEW_FACILITY = "NEW_FACILITY", "New Facility & Service"
        HEALTHCARE_ACHIEVEMENT = "HEALTHCARE_ACHIEVEMENT", "Healthcare Achievement"
        EDUCATIONAL_CONTENT = "EDUCATIONAL_CONTENT", "Educational Content"
        PATIENT_SUCCESS_STORY = "PATIENT_SUCCESS_STORY", "Patient Success Story"

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        PENDING_REVIEW = "PENDING_REVIEW", "Pending Review"
        PUBLISHED = "PUBLISHED", "Published"
        REJECTED = "REJECTED", "Rejected"
        ARCHIVED = "ARCHIVED", "Archived"

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="healthcare_stories",
    )
    author = models.ForeignKey(
        "core.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="authored_stories",
    )
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=280, blank=True)
    description = models.TextField()
    category = models.CharField(
        max_length=40,
        choices=Category.choices,
        default=Category.HEALTH_AWARENESS,
    )
    cover_image_url = models.URLField(max_length=1000, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    patient_consent_confirmed = models.BooleanField(
        default=False,
        help_text="Explicit confirmation that informed consent was obtained for patient success stories."
    )
    moderation_notes = models.TextField(blank=True)
    moderated_by = models.ForeignKey(
        "core.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderated_stories",
    )
    published_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-published_at", "-created_at"]

    def __str__(self):
        return f"{self.title} ({self.organization.name}) - {self.status}"


class MedicalDocument(models.Model):
    """
    Patient Health Vault document records (prescriptions, lab tests, scans, summaries).
    Binary objects stored in private Supabase Storage; never publicly accessible.
    """
    class Category(models.TextChoices):
        PRESCRIPTION = "PRESCRIPTION", "Prescription"
        BLOOD_TEST = "BLOOD_TEST", "Blood Test Report"
        LAB_REPORT = "LAB_REPORT", "Laboratory Report"
        X_RAY = "X_RAY", "X-ray Image"
        MRI_SCAN = "MRI_SCAN", "MRI Scan"
        CT_SCAN = "CT_SCAN", "CT Scan"
        ULTRASOUND = "ULTRASOUND", "Ultrasound Report"
        ECG_REPORT = "ECG_REPORT", "ECG Report"
        MEDICAL_BILL = "MEDICAL_BILL", "Medical Bill or Invoice"
        DISCHARGE_SUMMARY = "DISCHARGE_SUMMARY", "Discharge Summary"
        MEDICAL_CERTIFICATE = "MEDICAL_CERTIFICATE", "Medical Certificate"
        OTHER = "OTHER", "Other Medical Document"

    patient = models.ForeignKey(
        "core.User",
        on_delete=models.CASCADE,
        related_name="medical_documents",
    )
    uploaded_by = models.ForeignKey(
        "core.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_medical_documents",
    )
    title = models.CharField(max_length=255)
    category = models.CharField(
        max_length=50,
        choices=Category.choices,
        default=Category.OTHER,
    )
    description = models.TextField(blank=True)
    document_date = models.DateField(default=timezone.localdate)

    related_doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="associated_medical_documents",
    )
    related_organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="associated_medical_documents",
    )
    related_appointment = models.ForeignKey(
        Appointment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="medical_documents",
    )

    storage_path = models.CharField(max_length=500, unique=True)
    file_name = models.CharField(max_length=255)
    file_type = models.CharField(max_length=100)
    file_size = models.PositiveIntegerField(help_text="File size in bytes")

    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-document_date", "-created_at"]
        indexes = [
            models.Index(fields=["patient", "category"]),
            models.Index(fields=["patient", "document_date"]),
        ]

    def __str__(self):
        return f"{self.title} ({self.get_category_display()}) - {self.patient.get_full_name() or self.patient.username}"


class VaultStorageOperation(models.Model):
    class Kind(models.TextChoices):
        UPLOAD_CLEANUP = "UPLOAD_CLEANUP", "Incomplete upload cleanup"
        DOCUMENT_DELETE = "DOCUMENT_DELETE", "Archived document deletion"

    storage_path = models.CharField(max_length=500)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    document = models.ForeignKey(MedicalDocument, on_delete=models.SET_NULL, null=True, blank=True)
    ready_after = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=40, blank=True)
    manual_review = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["storage_path", "kind"], name="unique_vault_storage_operation"),
        ]
        indexes = [models.Index(fields=["completed_at", "ready_after"], name="vault_storage_pending_idx")]


class DoctorAccessPermission(models.Model):
    """
    Explicit, patient-controlled access grant allowing a verified doctor to inspect Health Vault documents.
    Immediately revocable at any time by the patient.
    """
    class Scope(models.TextChoices):
        FULL_VAULT = "FULL_VAULT", "Full Health Vault (All documents, records, timeline)"
        DOCUMENTS_ONLY = "DOCUMENTS_ONLY", "Medical Documents Only"
        REPORTS_ONLY = "REPORTS_ONLY", "Lab & Diagnostic Reports Only"
        PRESCRIPTIONS_ONLY = "PRESCRIPTIONS_ONLY", "Prescriptions Only"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        REVOKED = "REVOKED", "Revoked"
        EXPIRED = "EXPIRED", "Expired"

    patient = models.ForeignKey(
        "core.User",
        on_delete=models.CASCADE,
        related_name="granted_doctor_accesses",
    )
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.CASCADE,
        related_name="received_patient_accesses",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="patient_access_grants",
    )
    scope = models.CharField(
        max_length=50,
        choices=Scope.choices,
        default=Scope.FULL_VAULT,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    granted_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        "core.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="revoked_access_grants",
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-granted_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["patient", "doctor"],
                condition=models.Q(status="ACTIVE"),
                name="unique_active_patient_doctor_grant",
            )
        ]

    def __str__(self):
        return f"Access: {self.patient.username} -> Dr. {self.doctor.user.get_full_name()} ({self.status} - {self.scope})"


from .connected_models import (  # noqa: E402,F401
    ConsultationDraft,
    EncounterMessage,
    FollowUpRecommendation,
    MedicationAdministration,
    MedicationOrder,
    PrescriptionTemplate,
)


from .queue_models import EncounterQueue, InAppNotification
from .organization_operations_models import StaffInvitation, StaffDepartment, OrganizationAnnouncement, OrganizationAnnouncementRead
from .patient_hub_models import (
    AppointmentFeedback, ComplaintUpdate, EmergencyProfile, MedicationReminderOccurrence,
    MedicationReminderPlan, PatientComplaint, PatientNotificationPreference,
)
