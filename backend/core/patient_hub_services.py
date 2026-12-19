import re
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .connected_models import FollowUpRecommendation
from .notifications import notify
from .patient_hub_models import MedicationReminderOccurrence, MedicationReminderPlan
from .scheduling import local_instant


MEDICATION_LOOKBACK = timedelta(hours=24)
FOLLOW_UP_LOOKBACK = timedelta(days=7)


def prescribed_medicine(prescription, index):
    medicines = prescription.medicines
    if not isinstance(medicines, list) or not 0 <= index < len(medicines):
        return None
    item = medicines[index]
    if not isinstance(item, dict) or any(
        not isinstance(item.get(key), str) or not item[key].strip() for key in ("name", "dosage")
    ):
        return None
    return {
        "medicine_index": index,
        **{
            key: item.get(key, "") if isinstance(item.get(key, ""), str) else ""
            for key in ("name", "dosage", "frequency", "duration", "instructions")
        },
    }


def prescribed_duration_days(duration):
    """Recognize explicit whole days or weeks without interpreting free-text instructions."""
    match = re.fullmatch(r"([1-9][0-9]{0,2})\s+(day|days|week|weeks)", duration.strip(), flags=re.IGNORECASE)
    if not match:
        return None
    return int(match.group(1)) * (7 if match.group(2).lower().startswith("week") else 1)


def plan_occurrences(spec, now):
    zone = ZoneInfo(spec["timezone"])
    start, end = spec["start_date"], spec["end_date"]
    offsets = (end - start).days + 1
    instants = []
    for offset in range(offsets):
        day = start + timedelta(days=offset)
        if day.isoweekday() not in spec["weekdays"]:
            continue
        for clock in spec["times"]:
            instant = local_instant(day, time.fromisoformat(clock), zone)
            if instant is None:
                raise ValueError("A reminder falls in an ambiguous or skipped local time. Choose a different time.")
            instants.append(instant)
    if not instants or not any(instant > now for instant in instants):
        raise ValueError("Choose at least one upcoming reminder time in your treatment dates.")
    return instants


def create_reminder_plan(prescription, spec, instants, now):
    plan = MedicationReminderPlan.objects.create(prescription=prescription, **spec)
    MedicationReminderOccurrence.objects.bulk_create(
        [
            MedicationReminderOccurrence(
                plan=plan, scheduled_at=instant, reminder_at=instant,
                reminder_processed_at=now if instant <= now else None, updated_at=now,
            )
            for instant in instants
        ],
        batch_size=250,
    )
    return plan


def set_plan_enabled(plan, enabled, now):
    if plan.enabled == enabled:
        return
    # Once disabled, already-due alerts are suppressed. Any due during the
    # disabled interval are suppressed at re-enable rather than sent in a burst.
    plan.occurrences.filter(reminder_processed_at__isnull=True, reminder_at__lte=now).update(reminder_processed_at=now)
    plan.enabled = enabled
    plan.save(update_fields=["enabled"])


def display_period(day, zone):
    start = datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone).astimezone(UTC)
    return start, end


def due_medication(now):
    return MedicationReminderOccurrence.objects.filter(
        reminder_processed_at__isnull=True, reminder_at__lte=now,
        status__in=[MedicationReminderOccurrence.Status.PENDING, MedicationReminderOccurrence.Status.SNOOZED],
        plan__enabled=True, plan__prescription__patient__role="PATIENT", plan__prescription__patient__is_active=True,
    )


def deliver_medication(now, limit):
    """Claim rows under their plan lock, in the same order as patient writes."""
    due = due_medication(now)
    plan_ids = list(due.order_by("plan_id").values_list("plan_id", flat=True).distinct()[:limit])
    processed = sent = 0
    for plan_id in plan_ids:
        with transaction.atomic():
            plan = MedicationReminderPlan.objects.select_for_update(skip_locked=True).filter(pk=plan_id, enabled=True).first()
            if not plan:
                continue
            rows = list(due.filter(plan_id=plan_id).values("pk", "reminder_at", "reminder_version", "plan__prescription__patient_id")
                        .order_by("reminder_at", "pk")[:limit - processed])
            for row in rows:
                if row["reminder_at"] >= now - MEDICATION_LOOKBACK:
                    sent += notify(
                        row["plan__prescription__patient_id"], "MEDICATION_REMINDER", row["pk"], row["reminder_version"],
                    ) is not None
            due.filter(pk__in=[row["pk"] for row in rows]).update(reminder_processed_at=now)
            processed += len(rows)
        if processed == limit:
            break
    return processed, sent


def deliver_follow_ups(now, limit):
    due = FollowUpRecommendation.objects.filter(
        patient_status=FollowUpRecommendation.PatientStatus.OPEN, reminder_at__lte=now, reminder_processed_at__isnull=True,
        appointment__patient__role="PATIENT", appointment__patient__is_active=True,
    )
    sent = 0
    with transaction.atomic():
        rows = list(due.select_for_update(of=("self",), skip_locked=True)
                    .values("pk", "reminder_at", "reminder_version", "appointment__patient_id")
                    .order_by("reminder_at", "pk")[:limit])
        for row in rows:
            if row["reminder_at"] >= now - FOLLOW_UP_LOOKBACK:
                sent += notify(
                    row["appointment__patient_id"], "FOLLOW_UP_REMINDER", row["pk"], row["reminder_version"],
                ) is not None
        due.filter(pk__in=[row["pk"] for row in rows]).update(reminder_processed_at=now)
    return len(rows), sent


def adherence_state_range(patient, since, until):
    """Keep completed adherence visible even if a plan is later disabled."""
    return MedicationReminderOccurrence.objects.filter(
        plan__prescription__patient=patient, scheduled_at__gte=since, scheduled_at__lt=until,
    ).filter(
        Q(plan__enabled=True) | Q(status__in=[MedicationReminderOccurrence.Status.TAKEN, MedicationReminderOccurrence.Status.SKIPPED]),
    )
