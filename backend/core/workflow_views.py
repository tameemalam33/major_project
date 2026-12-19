from django.db import transaction
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import Appointment, Organization, User
from .queue_models import InAppNotification
from .queue_services import (
    TRANSITIONS, apply_queue_transition, queue_payload, queue_scope, queue_timezone,
)
from .scheduling import SchedulingError, lock_schedule_accounts, require_mutable_appointment
from .views import get_active_local_user, invalid_clinical_payload


class QueueContext(serializers.Serializer):
    organization_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)


class QueueTransition(QueueContext):
    action = serializers.ChoiceField(choices=tuple(TRANSITIONS))
    expected_version = serializers.IntegerField(min_value=0, max_value=2**31 - 1)


class QueueDay(QueueContext):
    organization_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    date = serializers.DateField(required=False)
    page = serializers.IntegerField(min_value=1, max_value=1000, default=1)


@never_cache
@api_view(["GET", "PATCH"])
@permission_classes([AllowAny])
def appointment_queue(request, appointment_id):
    actor, error = get_active_local_user(request)
    if error is not None:
        return error
    query = QueueContext(data=request.query_params)
    if not query.is_valid():
        return invalid_clinical_payload(query)
    organization_id = query.validated_data.get("organization_id")
    data = {}
    if request.method == "PATCH":
        transition = QueueTransition(data=request.data)
        if not transition.is_valid():
            return invalid_clinical_payload(transition)
        data = transition.validated_data
        body_organization = data.get("organization_id")
        if organization_id is not None and body_organization is not None and organization_id != body_organization:
            return Response({"error": "The visit organization does not match."}, status=400)
        organization_id = organization_id or body_organization
    if actor.role in (User.Role.DOCTOR, User.Role.NURSE, User.Role.RECEPTIONIST) and organization_id is None:
        return Response({"error": "Select an organization."}, status=400)
    scope = queue_scope(actor).filter(pk=appointment_id)
    if organization_id is not None:
        scope = scope.filter(organization_id=organization_id)
    detail = scope.select_related("organization", "doctor", "encounter_queue")
    if request.method == "GET":
        appointment = detail.first()
        if appointment is None:
            return Response({"error": "Appointment not found."}, status=404)
        return Response({"queue": queue_payload(appointment, actor.role)})

    with transaction.atomic():
        action = data["action"]
        if actor.role == User.Role.RECEPTIONIST:
            lock_schedule_accounts(actor.pk)
        if action == "NO_SHOW" and actor.role == User.Role.DOCTOR:
            accounts = scope.values_list("patient_id", "doctor__user_id").first()
            if accounts is not None:
                lock_schedule_accounts(*accounts)
        locked = scope.select_for_update(of=("self",)).first()
        # Read the queue after the appointment lock so a waiting request sees the
        # previous transaction's new queue row and version.
        appointment = detail.first() if locked is not None else None
        if appointment is None:
            return Response({"error": "Appointment not found."}, status=404)
        current = queue_payload(appointment, actor.role)
        if actor.role not in TRANSITIONS[action][2]:
            return Response({"error": "This role cannot make that queue change."}, status=403)
        if current["version"] != data["expected_version"]:
            return Response({"error": "The visit status changed. Refresh before trying again.", "queue": current}, status=409)
        if action not in current["actions"]:
            return Response({"error": "That change is unavailable for the current visit status or time.", "queue": current}, status=409)
        if action == "NO_SHOW":
            try:
                require_mutable_appointment(appointment)
            except SchedulingError as error:
                return Response({"error": str(error), "queue": current}, status=error.status)
        updated = apply_queue_transition(request, appointment, actor, action)
        if updated is None:
            return Response({"error": "Record encounter vitals before marking them ready."}, status=409)
    return Response({"queue": updated})


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def doctor_queue(request):
    actor, error = get_active_local_user(request, User.Role.DOCTOR)
    if error is not None:
        return error
    fields = QueueDay(data=request.query_params)
    if not fields.is_valid():
        return invalid_clinical_payload(fields)
    data = fields.validated_data
    membership = actor.organization_memberships.filter(
        role=User.Role.DOCTOR, is_active=True, organization_id=data["organization_id"],
        organization__verification_status=Organization.VerificationStatus.APPROVED,
        user__doctor_profile__is_verified=True,
    ).select_related("organization").first()
    if membership is None:
        return Response({"error": "This organization is unavailable."}, status=403)
    zone = queue_timezone(membership.organization.scheduling_timezone)
    day = data.get("date") or timezone.now().astimezone(zone).date()
    offset = (data["page"] - 1) * 50
    appointments = list(queue_scope(actor).filter(
        organization_id=membership.organization_id, appointment_date=day,
    ).exclude(status=Appointment.Status.REJECTED).select_related(
        "organization", "encounter_queue",
    ).order_by("start_time", "pk")[offset:offset + 51])
    return Response({
        "date": day, "timezone": str(zone), "page": data["page"], "has_more": len(appointments) > 50,
        "visits": [{
            **queue_payload(appointment, actor.role), "patient_id": appointment.patient_id,
            "patient_name": appointment.patient_name, "appointment_status": appointment.status,
            "start_time": appointment.start_time,
        } for appointment in appointments[:50]],
    })


class NotificationQuery(serializers.Serializer):
    before = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    unread = serializers.BooleanField(default=False)
    filter = serializers.ChoiceField(choices=("all", "read", "unread"), required=False)


class NotificationRead(serializers.Serializer):
    through_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)


@never_cache
@api_view(["GET", "PATCH"])
@permission_classes([AllowAny])
def notifications(request):
    user, error = get_active_local_user(request)
    if error is not None:
        return error
    records = InAppNotification.objects.filter(recipient_id=user.pk)
    if request.method == "PATCH":
        read = NotificationRead(data=request.data)
        if not read.is_valid():
            return invalid_clinical_payload(read)
        records.filter(read_at__isnull=True, pk__lte=read.validated_data["through_id"]).update(read_at=timezone.now())
        return Response({"unread_count": records.filter(read_at__isnull=True).count()})
    query = NotificationQuery(data=request.query_params)
    if not query.is_valid():
        return invalid_clinical_payload(query)
    filters = query.validated_data
    unread = records.filter(read_at__isnull=True).count()
    if filters.get("filter") == "read":
        records = records.filter(read_at__isnull=False)
    elif filters.get("filter") == "unread" or ("filter" not in filters and filters.get("unread")):
        records = records.filter(read_at__isnull=True)
    if "before" in filters:
        records = records.filter(pk__lt=filters["before"])
    rows = list(records.order_by("-pk").values("id", "kind", "subject_id", "created_at", "read_at")[:31])
    return Response({"notifications": rows[:30], "unread_count": unread, "has_more": len(rows) > 30})


@never_cache
@api_view(["PATCH"])
@permission_classes([AllowAny])
def notification_read(request, notification_id):
    user, error = get_active_local_user(request)
    if error is not None:
        return error
    records = InAppNotification.objects.filter(recipient_id=user.pk)
    note = records.filter(pk=notification_id)
    if not note.exists():
        return Response({"error": "Notification not found."}, status=404)
    note.filter(read_at__isnull=True).update(read_at=timezone.now())
    return Response({"unread_count": records.filter(read_at__isnull=True).count()})
