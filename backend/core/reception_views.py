import re

from django.db.models import Count
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import Appointment, DoctorProfile, OrganizationMembership, User
from .queue_services import queue_payload, queue_scope, queue_timezone
from .reception_services import receptionist_memberships
from .scheduling_views import appointment_times, book_for_patient, error_response, positive_id, slot_response
from .views import get_active_local_user, invalid_clinical_payload


class ReceptionVisitQuery(serializers.Serializer):
    date = serializers.DateField(required=False)
    status = serializers.ChoiceField(choices=Appointment.Status.choices, required=False)
    page = serializers.IntegerField(min_value=1, max_value=1000, default=1)


class ReceptionBookingSerializer(serializers.Serializer):
    patient_email = serializers.EmailField()
    patient_phone = serializers.CharField(max_length=20)
    patient_name = serializers.CharField(max_length=Appointment._meta.get_field("patient_name").max_length)
    patient_age = serializers.IntegerField(min_value=0, max_value=120)
    patient_gender = serializers.CharField(max_length=Appointment._meta.get_field("patient_gender").max_length)
    doctor_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    appointment_date = serializers.CharField(max_length=10)
    start_time = serializers.CharField(max_length=5)
    scheduled_start = serializers.CharField(max_length=40, required=False)

    def validate_patient_phone(self, value):
        digits = phone_digits(value)
        if not 7 <= len(digits) <= 15:
            raise serializers.ValidationError("Enter the phone number on the patient account.")
        return value


def phone_digits(value):
    return re.sub(r"[^0-9]", "", value)


def reception_context(request, organization_id):
    actor, error = get_active_local_user(request, User.Role.RECEPTIONIST)
    if error is not None:
        return None, None, error
    membership = receptionist_memberships(actor).select_related("organization").filter(organization_id=organization_id).first()
    if membership is None:
        return None, None, error_response("This organization is unavailable.", 403)
    return actor, membership.organization, None


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def reception_appointments(request, organization_id):
    actor, organization, error = reception_context(request, organization_id)
    if error is not None:
        return error
    if request.method == "POST":
        payload = ReceptionBookingSerializer(data=request.data)
        if not payload.is_valid():
            return invalid_clinical_payload(payload)
        data = dict(payload.validated_data)
        email = data.pop("patient_email")
        matches = list(User.objects.filter(
            email__iexact=email, role=User.Role.PATIENT, is_active=True, supabase_uid__isnull=False,
        ).only("id", "email", "phone_number")[:2])
        if len(matches) != 1 or phone_digits(matches[0].phone_number) != phone_digits(data["patient_phone"]):
            return error_response("The patient account could not be matched.", 404)
        return book_for_patient(request, matches[0], {
            **data, "organization_id": organization_id, "visit_type": Appointment.VisitType.HOSPITAL,
            "reason_for_visit": "Facility appointment scheduled at the patient's request.",
        }, receptionist=actor)

    payload = ReceptionVisitQuery(data=request.query_params)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    today = timezone.localdate(timezone=queue_timezone(organization.scheduling_timezone))
    day = data.get("date", today)
    visits = queue_scope(actor).filter(organization=organization, appointment_date=day)
    counts = {item["status"]: item["n"] for item in visits.values("status").annotate(n=Count("pk"))}
    if "status" in data:
        visits = visits.filter(status=data["status"])
    offset = (data["page"] - 1) * 50
    rows = list(visits.select_related("doctor__user", "organization", "encounter_queue")
                .order_by("start_time", "pk")[offset:offset + 51])
    return Response({
        "date": day, "timezone": organization.scheduling_timezone, "counts": counts,
        "has_more": len(rows) > 50, "page": data["page"],
        "appointments": [{
            **appointment_times(appointment), "patient_name": appointment.patient_name,
            "doctor_id": appointment.doctor_id, "doctor_name": appointment.doctor.user.get_full_name() or appointment.doctor.user.username,
            "queue": queue_payload(appointment, actor.role),
        } for appointment in rows[:50]],
    })


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def reception_doctors(request, organization_id):
    _actor, organization, error = reception_context(request, organization_id)
    if error is not None:
        return error
    staff = OrganizationMembership.objects.filter(
        organization=organization, role=User.Role.DOCTOR, is_active=True,
    ).values("user_id")
    doctors = DoctorProfile.objects.filter(
        user_id__in=staff, user__role=User.Role.DOCTOR, user__is_active=True, is_verified=True,
    ).select_related("user").order_by("user__first_name", "user__last_name", "pk")
    return Response({"doctors": [{
        "id": doctor.pk, "name": doctor.user.get_full_name() or doctor.user.username,
        "specialization": doctor.specialization,
    } for doctor in doctors]})


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def reception_availability(request, organization_id):
    actor, _organization, error = reception_context(request, organization_id)
    if error is not None:
        return error
    try:
        if positive_id(request.query_params.get("organization_id")) != organization_id:
            raise ValueError
        raw_appointment = request.query_params.get("appointment_id")
        appointment_id = positive_id(raw_appointment) if raw_appointment is not None else None
    except ValueError:
        return error_response("Select a valid organization and appointment.")
    patient = None
    if appointment_id is not None:
        appointment = queue_scope(actor).select_related("patient").filter(pk=appointment_id, organization_id=organization_id).first()
        if appointment is None:
            return error_response("Appointment not found.", 404)
        patient = appointment.patient
    return slot_response(request, patient)
