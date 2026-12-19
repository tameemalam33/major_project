"""Patient-managed healthcare, reminders and private service feedback."""

from django.db import models


class MedicationReminderPlan(models.Model):
    prescription = models.ForeignKey("core.Prescription", on_delete=models.CASCADE, related_name="reminder_plans")
    medicine_index = models.PositiveSmallIntegerField()
    timezone = models.CharField(max_length=64)
    start_date = models.DateField()
    end_date = models.DateField()
    times = models.JSONField(default=list)
    weekdays = models.JSONField(default=list)
    enabled = models.BooleanField(default=True)
    confirmed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint(fields=["prescription", "medicine_index"], name="unique_medication_reminder_plan"),
            models.CheckConstraint(condition=models.Q(end_date__gte=models.F("start_date")), name="med_reminder_plan_date_order"),
        ]


class MedicationReminderOccurrence(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        TAKEN = "TAKEN", "Taken"
        SKIPPED = "SKIPPED", "Skipped"
        SNOOZED = "SNOOZED", "Snoozed"

    plan = models.ForeignKey(MedicationReminderPlan, on_delete=models.CASCADE, related_name="occurrences")
    scheduled_at = models.DateTimeField()
    reminder_at = models.DateTimeField()
    reminder_processed_at = models.DateTimeField(null=True, blank=True)
    reminder_version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    status_recorded_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["scheduled_at", "id"]
        indexes = [
            models.Index(
                fields=["reminder_at", "id"], condition=models.Q(reminder_processed_at__isnull=True),
                name="pending_med_reminder_due",
            ),
        ]
        constraints = [
            models.UniqueConstraint(fields=["plan", "scheduled_at"], name="unique_med_reminder_occurrence"),
            models.CheckConstraint(
                condition=models.Q(status="PENDING", status_recorded_at__isnull=True)
                | models.Q(status__in=["TAKEN", "SKIPPED", "SNOOZED"], status_recorded_at__isnull=False),
                name="med_reminder_recorded_status",
            ),
        ]


class EmergencyProfile(models.Model):
    class BloodGroup(models.TextChoices):
        UNKNOWN = "UNKNOWN", "Unknown"
        A_POSITIVE = "A+", "A+"
        A_NEGATIVE = "A-", "A-"
        B_POSITIVE = "B+", "B+"
        B_NEGATIVE = "B-", "B-"
        AB_POSITIVE = "AB+", "AB+"
        AB_NEGATIVE = "AB-", "AB-"
        O_POSITIVE = "O+", "O+"
        O_NEGATIVE = "O-", "O-"

    patient = models.OneToOneField("core.User", on_delete=models.CASCADE, related_name="emergency_profile")
    emergency_contacts = models.JSONField(default=list)
    blood_group = models.CharField(max_length=8, choices=BloodGroup.choices, default=BloodGroup.UNKNOWN)
    allergies = models.JSONField(default=list)
    chronic_conditions = models.JSONField(default=list)
    current_medications = models.JSONField(default=list)
    instructions = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class PatientNotificationPreference(models.Model):
    patient = models.OneToOneField("core.User", on_delete=models.CASCADE, related_name="patient_notification_preference")
    medication_reminders = models.BooleanField(default=True)
    follow_up_reminders = models.BooleanField(default=True)
    medical_record_events = models.BooleanField(default=True)
    vault_permission_events = models.BooleanField(default=True)


class AppointmentFeedback(models.Model):
    appointment = models.OneToOneField("core.Appointment", on_delete=models.PROTECT, related_name="patient_feedback")
    service_rating = models.PositiveSmallIntegerField()
    waiting_rating = models.PositiveSmallIntegerField()
    professionalism_rating = models.PositiveSmallIntegerField()
    comments = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    service_rating__range=(1, 5), waiting_rating__range=(1, 5), professionalism_rating__range=(1, 5),
                ),
                name="feedback_ratings_in_range",
            ),
        ]


class PatientComplaint(models.Model):
    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        IN_REVIEW = "IN_REVIEW", "In review"
        RESOLVED = "RESOLVED", "Resolved"
        ESCALATED = "ESCALATED", "Escalated"

    appointment = models.ForeignKey("core.Appointment", on_delete=models.PROTECT, related_name="patient_complaints")
    subject = models.CharField(max_length=150)
    description = models.TextField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SUBMITTED)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]


class ComplaintUpdate(models.Model):
    complaint = models.ForeignKey(PatientComplaint, on_delete=models.CASCADE, related_name="updates")
    actor = models.ForeignKey("core.User", on_delete=models.SET_NULL, null=True, related_name="complaint_updates")
    status = models.CharField(max_length=12, choices=PatientComplaint.Status.choices)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
