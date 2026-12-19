from django.db import models


class EncounterQueue(models.Model):
    class State(models.TextChoices):
        SCHEDULED = "SCHEDULED", "Scheduled"
        CHECKED_IN = "CHECKED_IN", "Checked in"
        WAITING = "WAITING", "Waiting"
        VITALS_READY = "VITALS_READY", "Vitals ready"
        IN_CONSULTATION = "IN_CONSULTATION", "In consultation"
        NO_SHOW = "NO_SHOW", "No-show"

    appointment = models.OneToOneField("core.Appointment", on_delete=models.CASCADE, related_name="encounter_queue")
    state = models.CharField(max_length=20, choices=State.choices, default=State.SCHEDULED)
    version = models.PositiveIntegerField(default=0)
    changed_at = models.DateTimeField(auto_now=True)
    checked_in_at = models.DateTimeField(null=True, blank=True)


class InAppNotification(models.Model):
    class Kind(models.TextChoices):
        APPOINTMENT_CONFIRMED = "APPOINTMENT_CONFIRMED", "Appointment confirmed"
        APPOINTMENT_CANCELLED = "APPOINTMENT_CANCELLED", "Appointment cancelled"
        APPOINTMENT_RESCHEDULED = "APPOINTMENT_RESCHEDULED", "Appointment rescheduled"
        QUEUE_CHANGED = "QUEUE_CHANGED", "Visit status updated"
        TASK_ASSIGNED = "TASK_ASSIGNED", "Care task assigned"
        TASK_COMPLETED = "TASK_COMPLETED", "Care task completed"
        PRESCRIPTION_ISSUED = "PRESCRIPTION_ISSUED", "New prescription"
        FOLLOW_UP = "FOLLOW_UP", "Follow-up recommendation"
        CLINICAL_MESSAGE = "CLINICAL_MESSAGE", "New encounter message"
        MEDICATION_REMINDER = "MEDICATION_REMINDER", "Medication reminder"
        FOLLOW_UP_REMINDER = "FOLLOW_UP_REMINDER", "Follow-up reminder"
        MEDICAL_RECORD_UPDATED = "MEDICAL_RECORD_UPDATED", "Medical record updated"
        VAULT_PERMISSION_CHANGED = "VAULT_PERMISSION_CHANGED", "Vault permission changed"
        COMPLAINT_UPDATED = "COMPLAINT_UPDATED", "Complaint response"

    recipient = models.ForeignKey("core.User", on_delete=models.CASCADE, related_name="in_app_notifications")
    kind = models.CharField(max_length=32, choices=Kind.choices)
    subject_id = models.PositiveBigIntegerField()
    event_key = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["recipient", "-id"], name="notify_recipient_order_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["recipient", "kind", "subject_id", "event_key"], name="unique_notification_delivery",
            ),
        ]
