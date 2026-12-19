"""Encounter records and reusable resources for connected clinical workflows."""

from django.db import models


class ConsultationDraft(models.Model):
    appointment = models.OneToOneField("core.Appointment", on_delete=models.CASCADE, related_name="consultation_draft")
    version = models.PositiveIntegerField(default=1)
    symptoms = models.TextField(blank=True)
    diagnosis = models.TextField(blank=True)
    clinical_observations = models.TextField(blank=True)
    treatment_plan = models.TextField(blank=True)
    final_note = models.OneToOneField(
        "core.ConsultationNote", on_delete=models.PROTECT, null=True, blank=True, related_name="source_draft",
    )
    updated_at = models.DateTimeField(auto_now=True)


class PrescriptionTemplate(models.Model):
    doctor = models.ForeignKey("core.DoctorProfile", on_delete=models.CASCADE, related_name="prescription_templates")
    name = models.CharField(max_length=100)
    medicines = models.JSONField(default=list)
    instructions = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [models.UniqueConstraint(fields=["doctor", "name"], name="unique_doctor_prescription_template_name")]


class FollowUpRecommendation(models.Model):
    class PatientStatus(models.TextChoices):
        OPEN = "OPEN", "Open"
        COMPLETED = "COMPLETED", "Completed"
        DISMISSED = "DISMISSED", "Dismissed"

    appointment = models.ForeignKey("core.Appointment", on_delete=models.PROTECT, related_name="follow_up_recommendations")
    recommended_date = models.DateField()
    instructions = models.TextField(blank=True)
    patient_status = models.CharField(max_length=12, choices=PatientStatus.choices, default=PatientStatus.OPEN)
    closed_at = models.DateTimeField(null=True, blank=True)
    reminder_at = models.DateTimeField(null=True, blank=True)
    reminder_processed_at = models.DateTimeField(null=True, blank=True)
    reminder_version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["recommended_date", "id"]
        indexes = [
            models.Index(
                fields=["reminder_at", "id"],
                condition=models.Q(patient_status="OPEN", reminder_processed_at__isnull=True),
                name="pending_followup_reminder_due",
            ),
        ]


class MedicationOrder(models.Model):
    prescription = models.ForeignKey("core.Prescription", on_delete=models.PROTECT, related_name="medication_orders")
    medicine_index = models.PositiveSmallIntegerField()
    medicine_name = models.CharField(max_length=240)
    dose = models.CharField(max_length=240)
    route = models.CharField(max_length=120)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["scheduled_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["prescription", "medicine_index", "scheduled_at"],
                condition=models.Q(scheduled_at__isnull=False), name="unique_scheduled_medication_order",
            ),
            models.UniqueConstraint(
                fields=["prescription", "medicine_index"], condition=models.Q(scheduled_at__isnull=True),
                name="unique_unscheduled_medication_order",
            ),
        ]


class MedicationAdministration(models.Model):
    class Status(models.TextChoices):
        ADMINISTERED = "ADMINISTERED", "Administered"
        NOT_GIVEN = "NOT_GIVEN", "Not given"
        REFUSED = "REFUSED", "Refused"
        HELD = "HELD", "Held"

    order = models.OneToOneField(MedicationOrder, on_delete=models.PROTECT, related_name="administration")
    recorded_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="medication_administrations")
    status = models.CharField(max_length=20, choices=Status.choices)
    administered_at = models.DateTimeField(null=True, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)
    observations = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(status="ADMINISTERED", administered_at__isnull=False)
                    | (models.Q(status__in=["NOT_GIVEN", "REFUSED", "HELD"]) & models.Q(administered_at__isnull=True))
                ),
                name="medication_administration_time_matches_status",
            ),
        ]


class EncounterMessage(models.Model):
    appointment = models.ForeignKey("core.Appointment", on_delete=models.PROTECT, related_name="clinical_messages")
    nurse = models.ForeignKey("core.NurseProfile", on_delete=models.PROTECT, related_name="clinical_messages")
    sender = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="sent_clinical_messages")
    recipient = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="received_clinical_messages")
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]
        indexes = [
            models.Index(fields=["appointment", "nurse", "id"], name="clinical_msg_encounter_nurse"),
            models.Index(fields=["recipient", "appointment", "read_at"], name="clinical_msg_inbox_read"),
        ]
        constraints = [
            models.CheckConstraint(condition=~models.Q(sender=models.F("recipient")), name="clinical_message_distinct_users"),
        ]
