from django.db import transaction

from .queue_models import InAppNotification


PREFERENCE_FIELDS = {
    InAppNotification.Kind.MEDICATION_REMINDER: "medication_reminders",
    InAppNotification.Kind.FOLLOW_UP_REMINDER: "follow_up_reminders",
    InAppNotification.Kind.MEDICAL_RECORD_UPDATED: "medical_record_events",
    InAppNotification.Kind.VAULT_PERMISSION_CHANGED: "vault_permission_events",
}


def notify(recipient_id, kind, subject_id, event_key):
    """Create a user-scoped event in the transaction that made the change."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Notification creation requires the mutation transaction.")
    if kind not in InAppNotification.Kind.values:
        raise ValueError("Unsupported notification kind.")
    preference = PREFERENCE_FIELDS.get(kind)
    if preference:
        from .patient_hub_models import PatientNotificationPreference

        if PatientNotificationPreference.objects.filter(patient_id=recipient_id, **{preference: False}).exists():
            return None
    return InAppNotification.objects.get_or_create(
        recipient_id=recipient_id, kind=kind, subject_id=subject_id, event_key=str(event_key),
    )[0]
