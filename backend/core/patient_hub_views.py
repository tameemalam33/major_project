import re
from datetime import UTC, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Count
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .clinical_services import log_audit_event
from .connected_models import FollowUpRecommendation
from .connected_services import follow_up_data, follow_up_rows
from .models import AuditLog, PatientVitals, Prescription
from .notifications import PREFERENCE_FIELDS
from .patient_hub_models import (
    EmergencyProfile, MedicationReminderOccurrence, MedicationReminderPlan, PatientNotificationPreference,
)
from .patient_hub_serializers import (
    AdherenceQuerySerializer, AdherenceRecordSerializer, EmergencyProfileSerializer, FollowUpPatientSerializer,
    NotificationPreferenceSerializer, ReminderEnabledSerializer, ReminderPlanSerializer, TrendQuerySerializer,
)
from .patient_hub_services import (
    MEDICATION_LOOKBACK, adherence_state_range, create_reminder_plan, display_period, plan_occurrences,
    prescribed_duration_days, prescribed_medicine, set_plan_enabled,
)
from .views import get_authenticated_patient, invalid_clinical_payload


MEASUREMENT_UNITS = {
    "systolic_bp": "mmHg",
    "diastolic_bp": "mmHg",
    "heart_rate": "bpm",
    "temperature": "°C",
    "oxygen_saturation": "%",
    "weight": "kg",
    "respiratory_rate": "breaths/min",
    "blood_glucose_mg_dl": "mg/dL",
}


def name_of(user):
    return (user.get_full_name() or user.username) if user else None


def prescription_data(prescription):
    medicines = prescription.medicines
    return {
        "id": prescription.pk, "prescribed_date": prescription.prescribed_date,
        "doctor_name": name_of(prescription.doctor.user), "organization_name": prescription.organization.name,
        "medicines": [
            medicine for index in range(len(medicines) if isinstance(medicines, list) else 0)
            if (medicine := prescribed_medicine(prescription, index)) is not None
        ],
    }


def plan_data(plan):
    return {
        "id": plan.pk, "prescription_id": plan.prescription_id, "medicine_index": plan.medicine_index,
        "medicine": prescribed_medicine(plan.prescription, plan.medicine_index), "timezone": plan.timezone,
        "start_date": plan.start_date, "end_date": plan.end_date, "times": plan.times, "weekdays": plan.weekdays,
        "enabled": plan.enabled, "confirmed_at": plan.confirmed_at,
    }


def occurrence_data(row):
    return {
        "id": row.pk, "plan_id": row.plan_id, "prescription_id": row.plan.prescription_id,
        "medicine_index": row.plan.medicine_index, "medicine": prescribed_medicine(row.plan.prescription, row.plan.medicine_index),
        "timezone": row.plan.timezone, "scheduled_at": row.scheduled_at, "reminder_at": row.reminder_at,
        "status": row.status, "status_recorded_at": row.status_recorded_at,
    }


def adherence_summary(counts):
    taken, skipped = counts.get("TAKEN", 0), counts.get("SKIPPED", 0)
    return {
        "scheduled": sum(counts.values()), "taken": taken, "skipped": skipped,
        "snoozed": counts.get("SNOOZED", 0), "pending": counts.get("PENDING", 0),
        "adherence_percentage": round(100 * taken / (taken + skipped), 1) if taken + skipped else None,
    }


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def medication_plans(request):
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    prescriptions = Prescription.objects.filter(patient=patient)
    if request.method == "GET":
        plans = MedicationReminderPlan.objects.filter(prescription__patient=patient).select_related("prescription")
        return Response({
            "plans": [plan_data(plan) for plan in plans],
            "prescriptions": [
                prescription_data(item) for item in prescriptions.select_related("doctor__user", "organization")[:100]
            ],
        })
    payload = ReminderPlanSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data.copy()
    prescription_id = data.pop("prescription_id")
    data.pop("schedule_confirmed")
    now = timezone.now()
    with transaction.atomic():
        prescription = prescriptions.select_for_update().filter(pk=prescription_id).first()
        if prescription is None:
            return Response({"error": "Prescription not found."}, status=404)
        medicine = prescribed_medicine(prescription, data["medicine_index"])
        if medicine is None:
            return Response({"error": "Choose an available medication from this prescription."}, status=400)
        existing = MedicationReminderPlan.objects.filter(prescription=prescription, medicine_index=data["medicine_index"]).first()
        if existing is not None:
            if all(getattr(existing, key) == value for key, value in data.items()):
                return Response({"plan": plan_data(existing)})
            return Response({"error": "A reminder schedule already exists for this prescribed item."}, status=409)
        duration = prescribed_duration_days(medicine["duration"])
        if data["start_date"] < prescription.prescribed_date:
            return Response({"error": "Treatment cannot start before the prescription date."}, status=400)
        if duration is not None and (data["end_date"] - data["start_date"]).days + 1 != duration:
            return Response({"error": "The confirmed treatment dates must match the duration on the prescription."}, status=400)
        try:
            instants = plan_occurrences(data, now)
        except ValueError as failure:
            return Response({"error": str(failure)}, status=400)
        plan = create_reminder_plan(prescription, data, instants, now)
    return Response({"plan": plan_data(plan)}, status=201)


@never_cache
@api_view(["PATCH"])
@permission_classes([AllowAny])
def medication_plan(request, plan_id):
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    payload = ReminderEnabledSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    with transaction.atomic():
        plan = MedicationReminderPlan.objects.select_related("prescription").select_for_update(of=("self",)).filter(
            pk=plan_id, prescription__patient=patient,
        ).first()
        if plan is None:
            return Response({"error": "Reminder schedule not found."}, status=404)
        set_plan_enabled(plan, payload.validated_data["enabled"], timezone.now())
    return Response({"plan": plan_data(plan)})


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def medication_adherence(request):
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    payload = AdherenceQuerySerializer(data=request.query_params)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    filters = payload.validated_data
    zone = ZoneInfo(filters["timezone"])
    day = filters.get("date") or timezone.localdate(timezone=zone)
    first_history_day = day - timedelta(days=filters["history_days"] - 1)
    start, end = display_period(day, zone)
    earliest, _ = display_period(first_history_day, zone)
    history = adherence_state_range(patient, earliest, end)
    counts = {row["status"]: row["count"] for row in history.order_by().values("status").annotate(count=Count("id"))}
    week_start = day - timedelta(days=6)
    week_first, _ = display_period(week_start, zone)
    week_counts = {week_start + timedelta(days=offset): {} for offset in range(7)}
    week = adherence_state_range(patient, week_first, end).order_by().annotate(day=TruncDate("scheduled_at", tzinfo=zone))
    for group in week.values("day", "status").annotate(count=Count("id")):
        week_counts[group["day"]][group["status"]] = group["count"]
    daily = history.filter(scheduled_at__gte=start).select_related("plan__prescription")
    past = history.filter(scheduled_at__lte=timezone.now()).select_related("plan__prescription").order_by("-scheduled_at", "-id")
    now = timezone.now()
    upcoming = MedicationReminderOccurrence.objects.filter(
        plan__prescription__patient=patient, plan__enabled=True, reminder_processed_at__isnull=True,
        reminder_at__gt=now, reminder_at__lte=now + timedelta(days=7),
        status__in=(MedicationReminderOccurrence.Status.PENDING, MedicationReminderOccurrence.Status.SNOOZED),
    ).select_related("plan__prescription").order_by("reminder_at", "id")
    daily_limit, history_limit = 250, 1000
    occurrences = list(daily[:daily_limit + 1])
    past_occurrences = list(past[:history_limit + 1])
    return Response({
        "date": day, "timezone": filters["timezone"], "history_days": filters["history_days"],
        "occurrences": [occurrence_data(row) for row in occurrences[:daily_limit]],
        "history": [occurrence_data(row) for row in past_occurrences[:history_limit]],
        "upcoming": [occurrence_data(row) for row in upcoming[:100]],
        "occurrences_truncated": len(occurrences) > daily_limit, "history_truncated": len(past_occurrences) > history_limit,
        "summary": adherence_summary(counts),
        "daily_summary": adherence_summary(week_counts[day]),
        "weekly_summary": [{"date": date, **adherence_summary(counts)} for date, counts in week_counts.items()],
    })


@never_cache
@api_view(["PATCH"])
@permission_classes([AllowAny])
def medication_adherence_record(request, occurrence_id):
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    payload = AdherenceRecordSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    with transaction.atomic():
        plan = MedicationReminderPlan.objects.select_for_update(of=("self",)).filter(
            prescription__patient=patient, occurrences__id=occurrence_id,
        ).first()
        if plan is None:
            return Response({"error": "Medication reminder not found."}, status=404)
        row = plan.occurrences.select_related("plan__prescription").get(pk=occurrence_id)
        now = timezone.now()
        if row.scheduled_at > now:
            return Response({"error": "This medication is not yet due."}, status=409)
        if data["status"] == MedicationReminderOccurrence.Status.SNOOZED:
            if (
                not plan.enabled or now - row.scheduled_at > MEDICATION_LOOKBACK
                or row.status in [MedicationReminderOccurrence.Status.TAKEN, MedicationReminderOccurrence.Status.SKIPPED]
            ):
                return Response({"error": "This medication reminder is unavailable to snooze."}, status=409)
            if row.status == data["status"] and row.reminder_at > now:
                return Response({"occurrence": occurrence_data(row)})
            row.reminder_at = now + timedelta(minutes=data["snooze_minutes"])
            row.reminder_processed_at = None
            row.reminder_version += 1
        elif row.status == data["status"]:
            return Response({"occurrence": occurrence_data(row)})
        else:
            row.reminder_processed_at = now
        row.status = data["status"]
        row.status_recorded_at = now
        row.save(update_fields=[
            "reminder_at", "reminder_processed_at", "reminder_version", "status", "status_recorded_at", "updated_at",
        ])
    return Response({"occurrence": occurrence_data(row)})


@never_cache
@api_view(["PATCH"])
@permission_classes([AllowAny])
def patient_follow_up_detail(request, follow_up_id):
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    payload = FollowUpPatientSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    with transaction.atomic():
        row = follow_up_rows().select_for_update(of=("self",)).filter(
            pk=follow_up_id, appointment__patient=patient,
        ).first()
        if row is None:
            return Response({"error": "Follow-up recommendation not found."}, status=404)
        if row.patient_status != FollowUpRecommendation.PatientStatus.OPEN:
            if row.patient_status == data.get("status"):
                return Response({"follow_up": follow_up_data(row, include_patient=True)})
            return Response({"error": "This follow-up recommendation is closed."}, status=409)
        if "status" in data:
            row.patient_status = data["status"]
            row.closed_at = timezone.now()
            row.save(update_fields=["patient_status", "closed_at"])
        elif row.reminder_at != data["reminder_at"]:
            row.reminder_at = data["reminder_at"]
            row.reminder_processed_at = None
            row.reminder_version += 1
            row.save(update_fields=["reminder_at", "reminder_processed_at", "reminder_version"])
    return Response({"follow_up": follow_up_data(row, include_patient=True)})


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def health_trends(request):
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    # Convert public query names to serializer names without accepting arbitrary fields.
    filters = {field + "_date": request.query_params[field] for field in ("from", "to") if field in request.query_params}
    payload = TrendQuerySerializer(data=filters)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    first, last = payload.validated_data["from_date"], payload.validated_data["to_date"]
    start, _ = display_period(first, UTC)
    _, end = display_period(last, UTC)
    rows = list(PatientVitals.objects.filter(patient=patient, recorded_at__gte=start, recorded_at__lt=end)
                .select_related("organization", "recorded_by").order_by("-recorded_at", "-pk")[:2001])
    measurements = []
    for record in reversed(rows[:2000]):
        values = {field: getattr(record, field) for field in MEASUREMENT_UNITS if getattr(record, field) is not None}
        if record.systolic_bp is None and record.diastolic_bp is None:
            legacy_bp = re.fullmatch(r"([0-9]{2,3})/([0-9]{2,3})", record.blood_pressure.strip())
            if legacy_bp:
                systolic, diastolic = map(int, legacy_bp.groups())
                if 50 <= systolic <= 260 and 30 <= diastolic <= 160 and diastolic < systolic:
                    values.update(systolic_bp=systolic, diastolic_bp=diastolic)
        if values:
            measurements.append({
                "id": record.pk, "recorded_at": record.recorded_at, "recorded_by_name": name_of(record.recorded_by),
                "source": "CLINICIAN_RECORD", "organization_name": record.organization.name, "values": values,
            })
    log_audit_event(AuditLog.Action.CLINICAL_RECORD_VIEW, actor=patient, target_model="Patient", target_id=str(patient.pk), request=request)
    return Response({"from": first, "to": last, "measurements": measurements, "units": MEASUREMENT_UNITS, "truncated": len(rows) > 2000})


def emergency_data(profile):
    return {
        "source": "PATIENT_REPORTED", "updated_at": profile.updated_at,
        **{field: getattr(profile, field) for field in EmergencyProfileSerializer().fields},
    }


@never_cache
@api_view(["GET", "PATCH"])
@permission_classes([AllowAny])
def emergency_profile(request):
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    profile = EmergencyProfile.objects.filter(patient=patient).first()
    if request.method == "GET":
        return Response({"profile": emergency_data(profile or EmergencyProfile())})
    payload = EmergencyProfileSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    if not payload.validated_data:
        return Response({"error": "Include at least one emergency information field."}, status=400)
    with transaction.atomic():
        profile, created = EmergencyProfile.objects.update_or_create(patient=patient, defaults=payload.validated_data)
        log_audit_event(
            AuditLog.Action.CLINICAL_RECORD_CREATE if created else AuditLog.Action.CLINICAL_RECORD_UPDATE,
            actor=patient, target_model="EmergencyProfile", target_id=str(profile.pk), request=request,
        )
    return Response({"profile": emergency_data(profile)})


@never_cache
@api_view(["GET", "PATCH"])
@permission_classes([AllowAny])
def notification_preferences(request):
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    preferences = PatientNotificationPreference.objects.filter(patient=patient).first()
    if request.method == "PATCH":
        payload = NotificationPreferenceSerializer(data=request.data)
        if not payload.is_valid():
            return invalid_clinical_payload(payload)
        preferences, _created = PatientNotificationPreference.objects.update_or_create(patient=patient, defaults=payload.validated_data)
    return Response({
        "preferences": {
            field: getattr(preferences, field) if preferences else True for field in PREFERENCE_FIELDS.values()
        },
    })
