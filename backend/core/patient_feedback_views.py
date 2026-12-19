from django.db import transaction
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .clinical_services import log_audit_event
from .models import Appointment, AuditLog, Organization, OrganizationMembership
from .notifications import notify
from .patient_hub_models import AppointmentFeedback, ComplaintUpdate, PatientComplaint
from .patient_hub_serializers import AppointmentFeedbackSerializer, ComplaintUpdateSerializer, PatientComplaintSerializer
from .views import get_authenticated_organization_admin, get_authenticated_patient, invalid_clinical_payload


def appointment_summary(row):
    doctor = row.doctor.user
    return {
        "id": row.pk, "appointment_id": row.pk, "appointment_date": row.appointment_date, "status": row.status,
        "doctor_name": doctor.get_full_name() or doctor.username,
        "organization_id": row.organization_id, "organization_name": row.organization.name,
    }


def feedback_data(row):
    return {
        **appointment_summary(row.appointment), "id": row.pk, "created_at": row.created_at,
        "service_rating": row.service_rating, "waiting_rating": row.waiting_rating,
        "professionalism_rating": row.professionalism_rating, "comments": row.comments,
    }


def complaint_data(row):
    return {
        "id": row.pk, "appointment_id": row.appointment_id, "organization_id": row.appointment.organization_id,
        "organization_name": row.appointment.organization.name, "subject": row.subject, "description": row.description,
        "status": row.status, "created_at": row.created_at, "updated_at": row.updated_at,
        "updates": [
            {"id": update.pk, "status": update.status, "message": update.message, "created_at": update.created_at}
            for update in row.updates.all()
        ],
    }


def feedback_rows():
    return AppointmentFeedback.objects.select_related("appointment__doctor__user", "appointment__organization")


def complaint_rows():
    return PatientComplaint.objects.select_related("appointment__organization").prefetch_related("updates")


def appointment_options(appointments):
    return appointments.select_related("doctor__user", "organization").order_by("-appointment_date", "-pk")[:100]


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def patient_feedback(request):
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    eligible = Appointment.objects.filter(patient=patient, status=Appointment.Status.COMPLETED)
    if request.method == "GET":
        rows = feedback_rows().filter(appointment__patient=patient)[:100]
        remaining = appointment_options(eligible.filter(patient_feedback__isnull=True))
        return Response({
            "feedback": [feedback_data(row) for row in rows],
            "eligible_appointments": [appointment_summary(row) for row in remaining],
        })
    payload = AppointmentFeedbackSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data.copy()
    appointment_id = data.pop("appointment_id")
    with transaction.atomic():
        appointment = eligible.select_related("doctor__user", "organization").select_for_update(of=("self",)).filter(
            pk=appointment_id,
        ).first()
        if appointment is None:
            return Response({"error": "An eligible completed appointment was not found."}, status=404)
        row, created = AppointmentFeedback.objects.get_or_create(appointment=appointment, defaults=data)
        if not created:
            return Response({"error": "Feedback has already been submitted for this appointment."}, status=409)
        log_audit_event(
            AuditLog.Action.CLINICAL_RECORD_CREATE, actor=patient, organization=appointment.organization,
            target_model="AppointmentFeedback", target_id=str(row.pk), request=request,
        )
    return Response({"feedback": feedback_data(row)}, status=201)


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def patient_complaints(request):
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    appointments = Appointment.objects.filter(patient=patient)
    if request.method == "GET":
        rows = complaint_rows().filter(appointment__patient=patient)[:100]
        return Response({
            "complaints": [complaint_data(row) for row in rows],
            "appointments": [appointment_summary(row) for row in appointment_options(appointments)],
        })
    payload = PatientComplaintSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data.copy()
    appointment_id = data.pop("appointment_id")
    with transaction.atomic():
        appointment = appointments.select_related("organization").select_for_update(of=("self",)).filter(pk=appointment_id).first()
        if appointment is None:
            return Response({"error": "Appointment not found."}, status=404)
        row = PatientComplaint.objects.filter(appointment=appointment, **data).first()
        created = row is None
        if created:
            row = PatientComplaint.objects.create(appointment=appointment, **data)
            log_audit_event(
                AuditLog.Action.CLINICAL_RECORD_CREATE, actor=patient, organization=appointment.organization,
                target_model="PatientComplaint", target_id=str(row.pk), request=request,
            )
    return Response({"complaint": complaint_data(row)}, status=201 if created else 200)


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def organization_feedback(request, organization_id):
    _actor, _membership, error = get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    rows = feedback_rows().filter(appointment__organization_id=organization_id)[:100]
    return Response({"feedback": [feedback_data(row) for row in rows]})


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def organization_complaints(request, organization_id):
    _actor, _membership, error = get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    rows = complaint_rows().filter(appointment__organization_id=organization_id)[:100]
    return Response({"complaints": [complaint_data(row) for row in rows]})


@never_cache
@api_view(["PATCH"])
@permission_classes([AllowAny])
def organization_complaint_detail(request, organization_id, complaint_id):
    actor, membership, error = get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    payload = ComplaintUpdateSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    with transaction.atomic():
        row = PatientComplaint.objects.select_related("appointment__organization").select_for_update(of=("self",)).filter(
            pk=complaint_id, appointment__organization_id=organization_id,
        ).first()
        if row is None:
            return Response({"error": "Complaint not found."}, status=404)
        if not OrganizationMembership.objects.filter(
            pk=membership.pk, user__is_active=True, is_active=True,
            organization__verification_status=Organization.VerificationStatus.APPROVED,
        ).exists():
            return Response({"error": "This organization is unavailable."}, status=403)
        last_update = row.updates.order_by("-id").first()
        if last_update and row.status == data["status"] and last_update.message == data["message"]:
            return Response({"complaint": complaint_data(row)})
        if row.status == PatientComplaint.Status.RESOLVED or (
            row.status == PatientComplaint.Status.ESCALATED and data["status"] == PatientComplaint.Status.IN_REVIEW
        ):
            return Response({"error": "This complaint cannot move to that status."}, status=409)
        update = ComplaintUpdate.objects.create(complaint=row, actor=actor, **data)
        row.status = data["status"]
        row.save(update_fields=["status", "updated_at"])
        log_audit_event(
            AuditLog.Action.CLINICAL_RECORD_UPDATE, actor=actor, organization=row.appointment.organization,
            target_model="PatientComplaint", target_id=str(row.pk), request=request,
        )
        notify(row.appointment.patient_id, "COMPLAINT_UPDATED", row.pk, update.pk)
    return Response({"complaint": complaint_data(row)})
