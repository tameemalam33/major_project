from datetime import date, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone
from rest_framework import serializers

from .connected_models import FollowUpRecommendation
from .notifications import PREFERENCE_FIELDS
from .patient_hub_models import EmergencyProfile, MedicationReminderOccurrence, PatientComplaint
from .serializers import ClinicalTimestampField, PositiveIdentifierField


class SchedulingDateField(serializers.DateField):
    def to_internal_value(self, data):
        parsed = super().to_internal_value(data)
        if not date(1900, 1, 1) <= parsed <= date(9998, 12, 31):
            raise serializers.ValidationError("Enter a supported date.")
        return parsed


class TimeZoneField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(max_length=64, **kwargs)

    def to_internal_value(self, data):
        name = super().to_internal_value(data)
        try:
            ZoneInfo(name)
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise serializers.ValidationError("Choose a valid IANA time zone.") from error
        return name


class ReminderPlanSerializer(serializers.Serializer):
    prescription_id = PositiveIdentifierField()
    medicine_index = serializers.IntegerField(min_value=0, max_value=32767)
    timezone = TimeZoneField()
    start_date = SchedulingDateField()
    end_date = SchedulingDateField()
    times = serializers.ListField(
        child=serializers.RegexField(r"^(?:[01]\d|2[0-3]):[0-5]\d$", max_length=5),
        allow_empty=False, max_length=8,
    )
    weekdays = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=7),
        max_length=7, allow_empty=False, default=lambda: list(range(1, 8)),
    )
    schedule_confirmed = serializers.BooleanField()
    enabled = serializers.BooleanField(default=True)

    def validate(self, attrs):
        if not attrs["schedule_confirmed"]:
            raise serializers.ValidationError({"schedule_confirmed": "Confirm the times and treatment dates before scheduling."})
        local_today = timezone.localdate(timezone=ZoneInfo(attrs["timezone"]))
        if not local_today <= attrs["start_date"] <= local_today + timedelta(days=366):
            raise serializers.ValidationError({"start_date": "Choose today or a start date within the next year."})
        if not 0 <= (attrs["end_date"] - attrs["start_date"]).days < 366:
            raise serializers.ValidationError({"end_date": "Choose an inclusive treatment interval of 1 to 366 days."})
        for key in ("times", "weekdays"):
            values = attrs[key]
            if len(set(values)) != len(values):
                raise serializers.ValidationError({key: "Remove duplicate schedule entries."})
            attrs[key] = sorted(values)
        return attrs


class ReminderEnabledSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()


class AdherenceQuerySerializer(serializers.Serializer):
    date = SchedulingDateField(required=False)
    timezone = TimeZoneField(default="UTC")
    history_days = serializers.IntegerField(min_value=1, max_value=90, default=30)


class AdherenceRecordSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=(
        MedicationReminderOccurrence.Status.TAKEN,
        MedicationReminderOccurrence.Status.SKIPPED,
        MedicationReminderOccurrence.Status.SNOOZED,
    ))
    snooze_minutes = serializers.IntegerField(min_value=5, max_value=180, required=False)

    def validate(self, attrs):
        if (attrs["status"] == MedicationReminderOccurrence.Status.SNOOZED) != ("snooze_minutes" in attrs):
            raise serializers.ValidationError({"snooze_minutes": "Set snooze minutes only with the snoozed status."})
        return attrs


class FollowUpPatientSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=(
        FollowUpRecommendation.PatientStatus.COMPLETED, FollowUpRecommendation.PatientStatus.DISMISSED,
    ), required=False)
    reminder_at = ClinicalTimestampField(allow_null=True, required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Select a follow-up action.")
        if "status" in attrs and "reminder_at" in attrs:
            raise serializers.ValidationError("Change the reminder or close the recommendation in separate actions.")
        reminder_at = attrs.get("reminder_at")
        now = timezone.now()
        if reminder_at is not None and not now < reminder_at <= now + timedelta(days=366):
            raise serializers.ValidationError({"reminder_at": "Choose a future reminder within the next year."})
        return attrs


class TrendQuerySerializer(serializers.Serializer):
    from_date = SchedulingDateField(required=False)
    to_date = SchedulingDateField(required=False)

    def validate(self, attrs):
        last = attrs.get("to_date", timezone.localdate())
        first = attrs.get("from_date", last - timedelta(days=89))
        if not 0 <= (last - first).days < 366:
            raise serializers.ValidationError("Choose a date range of 1 to 366 days.")
        return {"from_date": first, "to_date": last}


class EmergencyContactSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    relationship = serializers.CharField(max_length=80, allow_blank=True, required=False, default="")
    phone = serializers.RegexField(r"^[+0-9(). \-]{5,32}$", max_length=32)

    def validate_phone(self, value):
        digits = sum(character.isdigit() for character in value)
        if not 5 <= digits <= 20:
            raise serializers.ValidationError("Enter a contact telephone number.")
        return value


class EmergencyProfileSerializer(serializers.Serializer):
    emergency_contacts = EmergencyContactSerializer(many=True, required=False, max_length=8)
    blood_group = serializers.ChoiceField(choices=EmergencyProfile.BloodGroup.choices, required=False)
    allergies = serializers.ListField(child=serializers.CharField(max_length=180), max_length=30, required=False)
    chronic_conditions = serializers.ListField(child=serializers.CharField(max_length=180), max_length=30, required=False)
    current_medications = serializers.ListField(child=serializers.CharField(max_length=180), max_length=30, required=False)
    instructions = serializers.CharField(max_length=2000, allow_blank=True, required=False)


class NotificationPreferenceSerializer(serializers.Serializer):
    medication_reminders = serializers.BooleanField(required=False)
    follow_up_reminders = serializers.BooleanField(required=False)
    medical_record_events = serializers.BooleanField(required=False)
    vault_permission_events = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if not attrs or attrs.keys() - set(PREFERENCE_FIELDS.values()):
            raise serializers.ValidationError("Choose a supported notification preference.")
        return attrs


class AppointmentFeedbackSerializer(serializers.Serializer):
    appointment_id = PositiveIdentifierField()
    service_rating = serializers.IntegerField(min_value=1, max_value=5)
    waiting_rating = serializers.IntegerField(min_value=1, max_value=5)
    professionalism_rating = serializers.IntegerField(min_value=1, max_value=5)
    comments = serializers.CharField(max_length=2000, allow_blank=True, default="")


class PatientComplaintSerializer(serializers.Serializer):
    appointment_id = PositiveIdentifierField()
    subject = serializers.CharField(max_length=150)
    description = serializers.CharField(max_length=4000)


class ComplaintUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=(
        PatientComplaint.Status.IN_REVIEW, PatientComplaint.Status.RESOLVED, PatientComplaint.Status.ESCALATED,
    ))
    message = serializers.CharField(max_length=4000)
