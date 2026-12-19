from django.utils import timezone
from rest_framework import serializers

from .models import CareTask, MedicationAdministration
from .serializers import ClinicalTimestampField, PositiveIdentifierField, PrescriptionMedicineSerializer


class DraftVersionSerializer(serializers.Serializer):
    version = serializers.IntegerField(min_value=0, max_value=2147483646)


class DraftWriteSerializer(DraftVersionSerializer):
    symptoms = serializers.CharField(max_length=10000, allow_blank=True)
    diagnosis = serializers.CharField(max_length=10000, allow_blank=True)
    clinical_observations = serializers.CharField(max_length=10000, allow_blank=True)
    treatment_plan = serializers.CharField(max_length=10000, allow_blank=True)


class PersonalMedicineSerializer(PrescriptionMedicineSerializer):
    name = serializers.CharField(max_length=240)
    dosage = serializers.CharField(max_length=240)
    frequency = serializers.CharField(max_length=240)
    duration = serializers.CharField(max_length=240, allow_blank=True, required=False)
    instructions = serializers.CharField(max_length=2000, allow_blank=True, required=False)


class PrescriptionTemplateWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    medicines = PersonalMedicineSerializer(many=True, allow_empty=False, max_length=30)
    instructions = serializers.CharField(max_length=4000, allow_blank=True, required=False, default="")


class TaskAssignSerializer(serializers.Serializer):
    nurse_id = PositiveIdentifierField()
    instructions = serializers.CharField(max_length=4000)
    priority = serializers.ChoiceField(choices=CareTask.Priority.choices, default=CareTask.Priority.ROUTINE)


class TaskActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=("REASSIGN", "REVIEW"))
    nurse_id = PositiveIdentifierField(required=False)
    instructions = serializers.CharField(max_length=4000, required=False)
    priority = serializers.ChoiceField(choices=CareTask.Priority.choices, required=False)
    review_notes = serializers.CharField(max_length=4000, required=False, allow_blank=True)

    def validate(self, attrs):
        if attrs["action"] == "REASSIGN":
            if "nurse_id" not in attrs:
                raise serializers.ValidationError({"nurse_id": "Choose a nurse."})
            if "review_notes" in attrs:
                raise serializers.ValidationError("Use the review action for review notes.")
        elif {"nurse_id", "instructions", "priority"}.intersection(attrs):
            raise serializers.ValidationError("Use the reassignment action to modify a task.")
        return attrs


class FollowUpWriteSerializer(serializers.Serializer):
    recommended_date = serializers.DateField()
    instructions = serializers.CharField(max_length=4000, required=False, allow_blank=True, default="")


class MedicationOrderWriteSerializer(serializers.Serializer):
    prescription_id = PositiveIdentifierField()
    medicine_index = serializers.IntegerField(min_value=0, max_value=32767)
    dose = serializers.CharField(max_length=240)
    route = serializers.CharField(max_length=120)
    scheduled_at = ClinicalTimestampField(required=False, allow_null=True)


class MedicationAdministrationWriteSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=MedicationAdministration.Status.choices)
    administered_at = ClinicalTimestampField(required=False, allow_null=True)
    observations = serializers.CharField(max_length=4000, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        timestamp = attrs.get("administered_at")
        if attrs["status"] == MedicationAdministration.Status.ADMINISTERED:
            if timestamp is None:
                raise serializers.ValidationError({"administered_at": "Enter the actual administration time."})
            if timestamp > timezone.now():
                raise serializers.ValidationError({"administered_at": "The actual administration time cannot be in the future."})
        elif timestamp is not None:
            raise serializers.ValidationError({"administered_at": "An administration time requires the administered status."})
        return attrs


class ClinicalMessageWriteSerializer(serializers.Serializer):
    body = serializers.CharField(max_length=4000)
    nurse_id = PositiveIdentifierField(required=False)


class ClinicalMessageQuerySerializer(serializers.Serializer):
    nurse_id = PositiveIdentifierField(required=False)
    before_id = PositiveIdentifierField(required=False)


class ClinicalMessageReadSerializer(serializers.Serializer):
    through_id = PositiveIdentifierField()
    nurse_id = PositiveIdentifierField(required=False)
