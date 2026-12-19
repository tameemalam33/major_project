import re
from datetime import timedelta

from rest_framework import serializers
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from .clinical_services import sanitize_details
from .publishing_services import visible_healthcare_stories
from .models import (
    HealthcareStory,
    MedicalDocument,
    DoctorAccessPermission,
    User,
    Organization,
    DoctorProfile,
    Appointment,
    Prescription,
    PatientVitals,
    ConsultationNote,
    AuditLog,
)


class PositiveIdentifierField(serializers.IntegerField):
    def __init__(self, **kwargs):
        super().__init__(min_value=1, max_value=2**63 - 1, **kwargs)

    def to_internal_value(self, data):
        if type(data) is not int and (
            not isinstance(data, str) or not re.fullmatch(r"[0-9]{1,19}", data)
        ):
            self.fail("invalid")
        return super().to_internal_value(data)


class ClinicalContextSerializer(serializers.Serializer):
    patient_id = PositiveIdentifierField(required=False)
    organization_id = PositiveIdentifierField(required=False)
    appointment_id = PositiveIdentifierField(required=False)


class VitalsContextSerializer(ClinicalContextSerializer):
    care_task_id = PositiveIdentifierField(required=False)


class ClinicalTimestampField(serializers.DateTimeField):
    def to_internal_value(self, value):
        if isinstance(value, str):
            try:
                parsed = parse_datetime(value)
            except (OverflowError, ValueError):
                parsed = None
            if parsed is None or timezone.is_naive(parsed):
                raise serializers.ValidationError("Provide a timestamp with its UTC offset.")
        return super().to_internal_value(value)


class ConsultationWriteSerializer(ClinicalContextSerializer):
    symptoms = serializers.CharField()
    clinical_observations = serializers.CharField(required=False, allow_blank=True, default="")
    diagnosis = serializers.CharField()
    treatment_plan = serializers.CharField()
    follow_up_date = serializers.DateField(required=False, allow_null=True)


class PrescriptionMedicineSerializer(serializers.Serializer):
    name = serializers.CharField()
    dosage = serializers.CharField()
    frequency = serializers.CharField()
    duration = serializers.CharField(required=False, allow_blank=True)
    instructions = serializers.CharField(required=False, allow_blank=True)


class PrescriptionWriteSerializer(ClinicalContextSerializer):
    patient_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    diagnosis = serializers.CharField()
    medicines = PrescriptionMedicineSerializer(many=True, allow_empty=False)
    instructions = serializers.CharField(required=False, allow_blank=True, default="")


class DoctorAccessGrantWriteSerializer(serializers.Serializer):
    doctor_id = PositiveIdentifierField()
    organization_id = PositiveIdentifierField(required=False)
    scope = serializers.ChoiceField(choices=DoctorAccessPermission.Scope.choices)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    expires_in_days = PositiveIdentifierField(required=False)
    expires_at = serializers.DateTimeField(required=False)

    def validate(self, attrs):
        now = timezone.now()
        if "expires_in_days" in attrs:
            if "expires_at" in attrs:
                raise serializers.ValidationError({"expires_at": "Specify only one expiry."})
            try:
                attrs["expires_at"] = now + timedelta(days=attrs.pop("expires_in_days"))
            except OverflowError:
                raise serializers.ValidationError({"expires_in_days": "Duration is too large."})
        if "expires_at" in attrs and attrs["expires_at"] <= now:
            raise serializers.ValidationError({"expires_at": "Expiry must be in the future."})
        return attrs


class DocumentWriteSerializer(serializers.Serializer):
    upload_attempt_id = serializers.UUIDField(required=False)
    title = serializers.CharField(max_length=255, required=False)
    category = serializers.ChoiceField(choices=MedicalDocument.Category.choices, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    document_date = serializers.DateField(required=False)
    doctor_id = PositiveIdentifierField(required=False)
    organization_id = PositiveIdentifierField(required=False)
    appointment_id = PositiveIdentifierField(required=False)


class PatientVitalsSerializer(serializers.ModelSerializer):
    patient_name = serializers.SerializerMethodField(read_only=True)
    recorded_by_name = serializers.SerializerMethodField(read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    recorded_at = ClinicalTimestampField(required=False)

    class Meta:
        model = PatientVitals
        fields = [
            "id",
            "patient",
            "patient_name",
            "recorded_by",
            "recorded_by_name",
            "organization",
            "organization_name",
            "appointment",
            "systolic_bp",
            "diastolic_bp",
            "blood_pressure",
            "heart_rate",
            "temperature",
            "oxygen_saturation",
            "respiratory_rate",
            "blood_glucose_mg_dl",
            "height",
            "weight",
            "notes",
            "recorded_at",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def get_patient_name(self, obj):
        return obj.patient.get_full_name() or obj.patient.username

    def get_recorded_by_name(self, obj):
        if obj.recorded_by:
            return obj.recorded_by.get_full_name() or obj.recorded_by.username
        return "Unknown"

    def validate(self, attrs):
        systolic = attrs.get("systolic_bp")
        diastolic = attrs.get("diastolic_bp")
        if systolic is not None and (systolic < 50 or systolic > 260):
            raise serializers.ValidationError({"systolic_bp": "Systolic BP must be between 50 and 260 mmHg."})
        if diastolic is not None and (diastolic < 30 or diastolic > 160):
            raise serializers.ValidationError({"diastolic_bp": "Diastolic BP must be between 30 and 160 mmHg."})
        if systolic is not None and diastolic is not None and diastolic >= systolic:
            raise serializers.ValidationError({"blood_pressure": "Diastolic BP must be less than systolic BP."})

        heart_rate = attrs.get("heart_rate")
        if heart_rate is not None and (heart_rate < 30 or heart_rate > 260):
            raise serializers.ValidationError({"heart_rate": "Heart rate must be between 30 and 260 bpm."})

        temp = attrs.get("temperature")
        if temp is not None and (temp < 30.0 or temp > 45.0):
            raise serializers.ValidationError({"temperature": "Body temperature must be between 30.0°C and 45.0°C."})

        spo2 = attrs.get("oxygen_saturation")
        if spo2 is not None and (spo2 < 50 or spo2 > 100):
            raise serializers.ValidationError({"oxygen_saturation": "Oxygen saturation must be between 50% and 100%."})

        respiratory_rate = attrs.get("respiratory_rate")
        if respiratory_rate is not None and respiratory_rate > 200:
            raise serializers.ValidationError({"respiratory_rate": "Respiratory rate must be between 0 and 200 breaths/min."})
        glucose = attrs.get("blood_glucose_mg_dl")
        if glucose is not None and glucose < 0:
            raise serializers.ValidationError({"blood_glucose_mg_dl": "Blood glucose must be non-negative in mg/dL."})
        observed = attrs.get("recorded_at")
        if observed is not None and observed > timezone.now():
            raise serializers.ValidationError({"recorded_at": "Measurement time cannot be in the future."})

        height = attrs.get("height")
        if height is not None and (height < 20.0 or height > 300.0):
            raise serializers.ValidationError({"height": "Height must be between 20.0 and 300.0 cm."})

        weight = attrs.get("weight")
        if weight is not None and (weight < 0.5 or weight > 500.0):
            raise serializers.ValidationError({"weight": "Weight must be between 0.5 and 500.0 kg."})

        return attrs


class ConsultationNoteSerializer(serializers.ModelSerializer):
    patient_name = serializers.SerializerMethodField(read_only=True)
    doctor_name = serializers.SerializerMethodField(read_only=True)
    doctor_specialization = serializers.CharField(source="doctor.specialization", read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)

    class Meta:
        model = ConsultationNote
        fields = [
            "id",
            "patient",
            "patient_name",
            "doctor",
            "doctor_name",
            "doctor_specialization",
            "organization",
            "organization_name",
            "appointment",
            "symptoms",
            "clinical_observations",
            "diagnosis",
            "treatment_plan",
            "follow_up_date",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_patient_name(self, obj):
        return obj.patient.get_full_name() or obj.patient.username

    def get_doctor_name(self, obj):
        return f"Dr. {obj.doctor.user.get_full_name() or obj.doctor.user.username}"


class PrescriptionSerializer(serializers.ModelSerializer):
    doctor_name = serializers.SerializerMethodField(read_only=True)
    doctor_specialization = serializers.CharField(source="doctor.specialization", read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)

    class Meta:
        model = Prescription
        fields = [
            "id",
            "appointment",
            "doctor",
            "doctor_name",
            "doctor_specialization",
            "patient",
            "patient_name",
            "organization",
            "organization_name",
            "diagnosis",
            "medicines",
            "instructions",
            "prescribed_date",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_doctor_name(self, obj):
        return f"Dr. {obj.doctor.user.get_full_name() or obj.doctor.user.username}"


class AuditLogSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField(read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    details = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "action",
            "actor",
            "actor_name",
            "actor_role",
            "organization",
            "organization_name",
            "target_model",
            "target_id",
            "ip_address",
            "details",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def get_actor_name(self, obj):
        if obj.actor:
            return obj.actor.get_full_name() or obj.actor.username
        return "System"

    def get_details(self, obj):
        return sanitize_details(obj.details)


class HealthcareStorySerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    organization_type = serializers.CharField(source="organization.organization_type", read_only=True)
    organization_city = serializers.CharField(source="organization.city", read_only=True)
    author_name = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = HealthcareStory
        fields = [
            "id",
            "organization",
            "organization_name",
            "organization_type",
            "organization_city",
            "author",
            "author_name",
            "title",
            "slug",
            "description",
            "category",
            "cover_image_url",
            "status",
            "patient_consent_confirmed",
            "moderation_notes",
            "moderated_by",
            "published_at",
            "expires_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "slug", "created_at", "updated_at", "moderated_by"]

    def get_author_name(self, obj):
        if obj.author:
            return obj.author.get_full_name() or obj.author.username
        return "Editorial Team"


class PublicHealthcareStorySerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source="organization.name")
    organization_city = serializers.CharField(source="organization.city")

    class Meta:
        model = HealthcareStory
        fields = [
            "id", "title", "description", "category", "cover_image_url",
            "organization_name", "organization_city", "published_at",
        ]


class StrictConsentField(serializers.Field):
    def to_internal_value(self, data):
        if type(data) is not bool:
            raise serializers.ValidationError("Consent must be a JSON boolean.")
        return data


class StoryWriteSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255)
    description = serializers.CharField()
    category = serializers.ChoiceField(choices=HealthcareStory.Category.choices, required=False)
    cover_image_url = serializers.URLField(max_length=1000, required=False, allow_blank=True)
    expires_at = serializers.DateTimeField(required=False, allow_null=True)
    patient_consent_confirmed = StrictConsentField(required=False)
    expected_version = serializers.DateTimeField(required=False, write_only=True)
    status = serializers.ChoiceField(
        choices=[HealthcareStory.Status.DRAFT, HealthcareStory.Status.PENDING_REVIEW], required=False,
    )


class StoryModerationSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["APPROVE", "REJECT", "TAKE_DOWN"])
    review_version = serializers.DateTimeField()
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class OrganizationPublicProfileSerializer(serializers.ModelSerializer):
    facilities_and_services = serializers.ListField(
        child=serializers.CharField(max_length=150), max_length=40, required=False,
    )
    operating_hours = serializers.DictField(
        child=serializers.CharField(max_length=120), required=False,
    )

    class Meta:
        model = Organization
        fields = (
            "id", "name", "organization_type", "registration_number", "verification_status",
            "description", "logo_url", "cover_image_url", "email", "phone_number", "address_line",
            "city", "state", "postal_code", "latitude", "longitude", "facilities_and_services", "operating_hours",
            "scheduling_timezone",
        )
        read_only_fields = ("id", "name", "organization_type", "registration_number", "verification_status")

    def validate_description(self, value):
        if len(value) > 10000:
            raise serializers.ValidationError("Keep the public description to 10,000 characters.")
        return value

    def validate_logo_url(self, value):
        return self._validate_public_media_url(value)

    def validate_cover_image_url(self, value):
        return self._validate_public_media_url(value)

    @staticmethod
    def _validate_public_media_url(value):
        from urllib.parse import unquote, urlsplit

        if not value:
            return value
        url = urlsplit(value)
        path = unquote(url.path).lower()
        if (
            url.scheme.lower() != "https" or url.username or url.password
            or "/storage/v1/object/authenticated/" in path or "/storage/v1/object/sign/" in path
            or "/storage/v1/render/image/authenticated/" in path or "/storage/v1/render/image/sign/" in path
            or "/health-vault/" in path
        ):
            raise serializers.ValidationError("Enter a public HTTPS image URL.")
        return value

    def validate_operating_hours(self, value):
        if len(value) > 14 or any(not key.strip() or len(key) > 40 for key in value):
            raise serializers.ValidationError("Enter up to 14 short day or service labels.")
        return value


class PublicOrganizationDetailSerializer(serializers.ModelSerializer):
    departments = serializers.SerializerMethodField(read_only=True)
    doctors = serializers.SerializerMethodField(read_only=True)
    active_stories = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Organization
        fields = [
            "id",
            "name",
            "organization_type",
            "registration_number",
            "email",
            "phone_number",
            "address_line",
            "city",
            "state",
            "postal_code",
            "latitude",
            "longitude",
            "verification_status",
            "description",
            "logo_url",
            "cover_image_url",
            "facilities_and_services",
            "operating_hours",
            "departments",
            "doctors",
            "active_stories",
        ]

    def get_departments(self, obj):
        return [
            {"id": d.id, "name": d.name, "description": d.description}
            for d in obj.public_departments
        ]

    def get_doctors(self, obj):
        results = []
        for m in obj.public_doctor_memberships:
            doc = getattr(m.user, "doctor_profile", None)
            if doc:
                results.append({
                    "id": doc.id,
                    "name": m.user.get_full_name() or m.user.username,
                    "specialization": doc.specialization,
                    "qualification": doc.qualification,
                    "experience_years": doc.experience_years,
                    "consultation_fee": str(doc.consultation_fee),
                    "bio": doc.bio,
                    "profile_picture_url": doc.profile_picture_url,
                })
        return results

    def get_active_stories(self, obj):
        stories = visible_healthcare_stories(obj.healthcare_stories.all())[:5]
        return PublicHealthcareStorySerializer(stories, many=True).data


class PublicDoctorDetailSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField(read_only=True)
    organizations = serializers.SerializerMethodField(read_only=True)
    is_license_verified = serializers.BooleanField(source="is_verified", read_only=True)

    class Meta:
        model = DoctorProfile
        fields = [
            "id",
            "name",
            "specialization",
            "qualification",
            "license_number",
            "is_license_verified",
            "experience_years",
            "consultation_fee",
            "bio",
            "profile_picture_url",
            "organizations",
        ]

    def get_name(self, obj):
        return obj.user.get_full_name() or obj.user.username

    def get_organizations(self, obj):
        return [
            {
                "id": m.organization.id,
                "name": m.organization.name,
                "type": m.organization.organization_type,
                "city": m.organization.city,
                "state": m.organization.state,
                "address": m.organization.address_line,
                "phone": m.organization.phone_number,
            }
            for m in obj.user.public_doctor_memberships
        ]


class MedicalDocumentSerializer(serializers.ModelSerializer):
    category_display = serializers.CharField(source="get_category_display", read_only=True)
    doctor_name = serializers.SerializerMethodField(read_only=True)
    organization_name = serializers.CharField(source="related_organization.name", read_only=True)
    patient_name = serializers.SerializerMethodField(read_only=True)
    formatted_file_size = serializers.SerializerMethodField(read_only=True)

    def get_fields(self):
        fields = super().get_fields()
        if self.context.get("restricted_vault"):
            for name in (
                "description", "related_doctor", "doctor_name",
                "related_organization", "organization_name", "related_appointment",
            ):
                fields.pop(name)
        return fields

    class Meta:
        model = MedicalDocument
        fields = [
            "id",
            "patient",
            "patient_name",
            "title",
            "category",
            "category_display",
            "description",
            "document_date",
            "related_doctor",
            "doctor_name",
            "related_organization",
            "organization_name",
            "related_appointment",
            "file_name",
            "file_type",
            "file_size",
            "formatted_file_size",
            "is_archived",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "patient",
            "file_name",
            "file_type",
            "file_size",
            "created_at",
            "updated_at",
        ]

    def get_doctor_name(self, obj):
        if obj.related_doctor:
            return f"Dr. {obj.related_doctor.user.get_full_name() or obj.related_doctor.user.username}"
        return None

    def get_patient_name(self, obj):
        return obj.patient.get_full_name() or obj.patient.username

    def get_formatted_file_size(self, obj):
        kb = obj.file_size / 1024
        if kb < 1024:
            return f"{kb:.1f} KB"
        return f"{kb / 1024:.1f} MB"


class DoctorAccessPermissionSerializer(serializers.ModelSerializer):
    doctor_name = serializers.SerializerMethodField(read_only=True)
    doctor_specialization = serializers.CharField(source="doctor.specialization", read_only=True)
    doctor_qualification = serializers.CharField(source="doctor.qualification", read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    scope_display = serializers.CharField(source="get_scope_display", read_only=True)
    status = serializers.SerializerMethodField()

    class Meta:
        model = DoctorAccessPermission
        fields = [
            "id",
            "patient",
            "doctor",
            "doctor_name",
            "doctor_specialization",
            "doctor_qualification",
            "organization",
            "organization_name",
            "scope",
            "scope_display",
            "status",
            "granted_at",
            "expires_at",
            "revoked_at",
            "notes",
        ]
        read_only_fields = ["id", "patient", "status", "granted_at", "revoked_at"]

    def get_doctor_name(self, obj):
        return f"Dr. {obj.doctor.user.get_full_name() or obj.doctor.user.username}"

    def get_status(self, obj):
        if (
            obj.status == DoctorAccessPermission.Status.ACTIVE
            and obj.expires_at is not None
            and obj.expires_at <= timezone.now()
        ):
            return DoctorAccessPermission.Status.EXPIRED
        return obj.status
