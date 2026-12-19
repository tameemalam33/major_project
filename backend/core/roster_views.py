from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .clinical_services import log_audit_event
from .models import AuditLog, User
from .roster_models import StaffLeave, StaffShift
from .roster_services import (
    active_memberships, conflict_exists, eligible_memberships, leave_data, local_day_boundary, shift_data, shift_window,
    user_name,
)
from .scheduling import SchedulingError, lock_schedule_accounts, organization_zone
from .views import get_active_local_user, invalid_clinical_payload


class RosterDate(serializers.DateField):
    def to_internal_value(self, value):
        parsed = super().to_internal_value(value)
        if not 1900 <= parsed.year <= 9998:
            raise serializers.ValidationError("The date is outside the supported calendar range.")
        return parsed


class RosterQuery(serializers.Serializer):
    date = RosterDate(required=False)
    view = serializers.ChoiceField(choices=["day", "week"], default="week")


class ShiftInput(serializers.Serializer):
    staff_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    date = RosterDate()
    end_date = RosterDate(required=False)
    start_time = serializers.TimeField(input_formats=["%H:%M"])
    end_time = serializers.TimeField(input_formats=["%H:%M"])
    kind = serializers.ChoiceField(choices=StaffShift.Kind.choices)
    handover = serializers.CharField(max_length=1000, allow_blank=True, required=False)


class LeaveInput(serializers.Serializer):
    date = RosterDate()
    end_date = RosterDate()
    reason = serializers.CharField(max_length=500, allow_blank=True, default="")

    def validate(self, attrs):
        if not attrs["date"] <= attrs["end_date"] <= attrs["date"] + timedelta(days=90):
            raise serializers.ValidationError({"end_date": "Choose an end date up to 90 days after your start date."})
        return attrs


class LeaveDecision(serializers.Serializer):
    status = serializers.ChoiceField(choices=["APPROVED", "REJECTED", "CANCELLED"])


class LeaveQuery(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=1000, default=1)


def roster_context(request, organization_id):
    actor, error = get_active_local_user(request)
    if error is not None:
        return None, None, error
    membership = active_memberships(organization_id).select_related("organization").filter(user=actor).first()
    if membership is None:
        return None, None, Response({"error": "This organization is unavailable."}, status=403)
    return actor, membership, None


def roster_failure(error):
    return Response({"error": str(error)}, status=error.status)


def roster_audit(request, actor, subject, action):
    log_audit_event(
        action, actor=actor, organization=subject.organization, target_model=type(subject).__name__,
        target_id=subject.pk, request=request,
    )


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def staff_roster(request, organization_id):
    actor, membership, error = roster_context(request, organization_id)
    if error is not None:
        return error
    managing = membership.role == User.Role.ORGANIZATION_ADMIN
    if request.method == "POST":
        if not managing:
            return Response({"error": "Only organization administrators can assign shifts."}, status=403)
        return create_shift(request, actor, organization_id)
    query = RosterQuery(data=request.query_params)
    if not query.is_valid():
        return invalid_clinical_payload(query)
    try:
        zone = organization_zone(membership.organization)
        selected = query.validated_data.get("date") or timezone.now().astimezone(zone).date()
        week = query.validated_data["view"] == "week"
        start = selected - timedelta(days=selected.weekday()) if week else selected
        end = start + timedelta(days=7 if week else 1)
        first, last = local_day_boundary(start, zone), local_day_boundary(end, zone)
    except SchedulingError as failure:
        return roster_failure(failure)
    staff = eligible_memberships(organization_id).select_related("user").order_by(
        "user__first_name", "user__last_name", "user_id",
    )
    interval = {"organization_id": organization_id, "starts_at__lt": last, "ends_at__gt": first}
    shifts = StaffShift.objects.filter(cancelled_at__isnull=True, **interval).select_related("staff")
    leave = StaffLeave.objects.filter(**interval).select_related("staff")
    if not managing:
        leave = leave.filter(Q(status=StaffLeave.Status.APPROVED) | Q(staff=actor))
    return Response({
        "organization_id": organization_id, "timezone": zone.key, "view": query.validated_data["view"],
        "start_date": start, "end_date": end - timedelta(days=1), "can_manage": managing,
        "staff": [{"id": row.user_id, "name": user_name(row.user), "role": row.role} for row in staff],
        "shifts": [shift_data(row, actor, managing) for row in shifts],
        "leave": [leave_data(row, actor, managing) for row in leave],
    })


def save_shift(values, shift, organization, staff):
    start, end = shift_window(values, organization)
    compatible_facility = None if values["kind"] == StaffShift.Kind.OFF_DUTY else organization.pk
    if conflict_exists(staff, start, end, organization_id=compatible_facility, shift_id=shift.pk):
        raise SchedulingError("The shift conflicts with an existing staff commitment.", 409)
    shift.kind = values["kind"]
    shift.starts_at, shift.ends_at = start, end
    shift.timezone = organization.scheduling_timezone
    shift.handover = values.get("handover", shift.handover)
    shift.save()


def active_manager(organization_id, actor):
    manager = active_memberships(organization_id, managing=True).filter(user_id=actor.pk).select_related(
        "organization",
    ).first()
    if manager is None:
        raise SchedulingError("Shift management is unavailable.", 403)
    return manager


def create_shift(request, actor, organization_id):
    command = ShiftInput(data=request.data)
    if not command.is_valid():
        return invalid_clinical_payload(command)
    values = command.validated_data
    staff_id = values["staff_id"]
    try:
        with transaction.atomic():
            accounts = lock_schedule_accounts(actor.pk, staff_id)
            manager = active_manager(organization_id, actor)
            staff = accounts.get(staff_id)
            if staff is None or not eligible_memberships(organization_id).filter(user_id=staff_id).exists():
                raise SchedulingError("Select an eligible staff member from this organization.")
            shift = StaffShift(organization=manager.organization, staff=staff, assigned_by=accounts[actor.pk])
            save_shift(values, shift, manager.organization, staff)
            roster_audit(request, accounts[actor.pk], shift, AuditLog.Action.STAFF_SHIFT_CREATE)
    except SchedulingError as error:
        return roster_failure(error)
    return Response({"shift": shift_data(shift, actor, True)}, status=201)


@never_cache
@api_view(["PATCH", "DELETE"])
@permission_classes([AllowAny])
def staff_shift_detail(request, organization_id, shift_id):
    actor, membership, error = roster_context(request, organization_id)
    if error is not None:
        return error
    managing = membership.role == User.Role.ORGANIZATION_ADMIN
    source = StaffShift.objects.filter(pk=shift_id, organization_id=organization_id, cancelled_at__isnull=True)
    if not managing:
        source = source.filter(staff=actor)
    staff_id = source.values_list("staff_id", flat=True).first()
    if staff_id is None:
        return Response({"error": "Shift not found."}, status=404)
    if request.method == "DELETE" and not managing:
        return Response({"error": "Only organization administrators can cancel shifts."}, status=403)
    command = ShiftInput(data=request.data, partial=True)
    if request.method == "PATCH" and not command.is_valid():
        return invalid_clinical_payload(command)
    try:
        with transaction.atomic():
            accounts = lock_schedule_accounts(actor.pk, staff_id)
            current = active_memberships(organization_id).filter(user=actor).first()
            if current is None:
                raise SchedulingError("Shift management is unavailable.", 403)
            managing = current.role == User.Role.ORGANIZATION_ADMIN
            shift = source.select_for_update(of=("self",)).select_related("organization", "staff").first()
            if shift is None or shift.staff_id != staff_id or (not managing and shift.staff_id != actor.pk):
                raise SchedulingError("Shift not found.", 404)
            if request.method == "DELETE":
                if not managing or shift.starts_at <= timezone.now():
                    raise SchedulingError("Only upcoming shifts can be cancelled by an administrator.", 409)
                shift.cancelled_at = timezone.now()
                shift.save(update_fields=["cancelled_at", "updated_at"])
                roster_audit(request, accounts[actor.pk], shift, AuditLog.Action.STAFF_SHIFT_CANCEL)
                return Response({"id": shift.pk, "cancelled": True})
            values = command.validated_data
            if not values:
                raise SchedulingError("Provide at least one allowed shift field.")
            if values.keys() == {"handover"}:
                shift.handover = values["handover"]
                shift.save(update_fields=["handover", "updated_at"])
            else:
                if not managing:
                    raise SchedulingError("Only organization administrators can change shift times or type.", 403)
                if shift.starts_at <= timezone.now() or values.get("staff_id", staff_id) != staff_id:
                    raise SchedulingError("Only upcoming shifts can be changed. Create a new shift to change the assignee.", 409)
                if not eligible_memberships(organization_id).filter(user_id=staff_id).exists():
                    raise SchedulingError("The assigned staff member is no longer eligible.", 409)
                previous = shift_data(shift, actor, managing)
                defaults = {key: previous[key] for key in ("date", "end_date", "kind", "handover")}
                zone = organization_zone(shift.organization)
                defaults["start_time"] = shift.starts_at.astimezone(zone).time()
                defaults["end_time"] = shift.ends_at.astimezone(zone).time()
                save_shift({**defaults, **values}, shift, shift.organization, accounts[staff_id])
            roster_audit(request, accounts[actor.pk], shift, AuditLog.Action.STAFF_SHIFT_UPDATE)
    except SchedulingError as failure:
        return roster_failure(failure)
    return Response({"shift": shift_data(shift, actor, managing)})


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def staff_leave(request, organization_id):
    actor, membership, error = roster_context(request, organization_id)
    if error is not None:
        return error
    managing = membership.role == User.Role.ORGANIZATION_ADMIN
    if request.method == "POST":
        command = LeaveInput(data=request.data)
        if not command.is_valid():
            return invalid_clinical_payload(command)
        values = command.validated_data
        try:
            with transaction.atomic():
                actor = lock_schedule_accounts(actor.pk).get(actor.pk)
                current = eligible_memberships(organization_id).filter(user=actor).select_related("organization").first()
                if current is None:
                    raise SchedulingError("Staff leave requests are unavailable for this account.", 403)
                zone = organization_zone(current.organization)
                if values["date"] < timezone.now().astimezone(zone).date():
                    raise SchedulingError("Leave cannot start on a past date.")
                start = local_day_boundary(values["date"], zone)
                end = local_day_boundary(values["end_date"] + timedelta(days=1), zone)
                existing = StaffLeave.objects.filter(
                    staff=actor, status__in=[StaffLeave.Status.PENDING, StaffLeave.Status.APPROVED],
                    starts_at__lt=end, ends_at__gt=start,
                )
                if existing.exists():
                    raise SchedulingError("You already have a leave request for overlapping dates.", 409)
                leave = StaffLeave.objects.create(
                    staff=actor, organization=current.organization, starts_at=start, ends_at=end,
                    timezone=zone.key, **values,
                )
                roster_audit(request, actor, leave, AuditLog.Action.STAFF_LEAVE_REQUEST)
        except SchedulingError as failure:
            return roster_failure(failure)
        return Response({"leave": leave_data(leave, actor, False)}, status=201)
    query = LeaveQuery(data=request.query_params)
    if not query.is_valid():
        return invalid_clinical_payload(query)
    page = query.validated_data["page"]
    items = StaffLeave.objects.filter(organization_id=organization_id).select_related("staff")
    if not managing:
        items = items.filter(staff=actor)
    start = (page - 1) * 50
    rows = list(items.order_by("-created_at", "-pk")[start:start + 51])
    return Response({"leave": [leave_data(row, actor, managing) for row in rows[:50]],
                     "page": page, "has_more": len(rows) > 50, "can_manage": managing})


@never_cache
@api_view(["PATCH"])
@permission_classes([AllowAny])
def staff_leave_detail(request, organization_id, leave_id):
    actor, membership, error = roster_context(request, organization_id)
    if error is not None:
        return error
    command = LeaveDecision(data=request.data)
    if not command.is_valid():
        return invalid_clinical_payload(command)
    decision = command.validated_data["status"]
    managing = membership.role == User.Role.ORGANIZATION_ADMIN
    query = StaffLeave.objects.filter(pk=leave_id, organization_id=organization_id)
    if not managing:
        query = query.filter(staff=actor)
        if decision != StaffLeave.Status.CANCELLED:
            return Response({"error": "Only organization administrators can decide leave requests."}, status=403)
    staff_id = query.values_list("staff_id", flat=True).first()
    if staff_id is None:
        return Response({"error": "Leave request not found."}, status=404)
    try:
        with transaction.atomic():
            accounts = lock_schedule_accounts(actor.pk, staff_id)
            actor = accounts.get(actor.pk)
            current = active_memberships(organization_id).filter(user=actor).first()
            if current is None:
                raise SchedulingError("This organization is unavailable.", 403)
            managing = current.role == User.Role.ORGANIZATION_ADMIN
            leave = query.select_for_update(of=("self",)).select_related("staff", "organization").first()
            if leave is None or leave.staff_id != staff_id:
                raise SchedulingError("Leave request not found.", 404)
            if not managing and (leave.staff_id != actor.pk or decision != StaffLeave.Status.CANCELLED):
                raise SchedulingError("Only organization administrators can decide leave requests.", 403)
            if leave.status != StaffLeave.Status.PENDING:
                if leave.status == decision:
                    return Response({"leave": leave_data(leave, actor, managing)})
                raise SchedulingError("This leave request has already been decided.", 409)
            if decision == StaffLeave.Status.APPROVED:
                if not eligible_memberships(organization_id).filter(user_id=staff_id).exists():
                    raise SchedulingError("The staff member is no longer active in this organization.", 409)
                if leave.ends_at <= timezone.now():
                    raise SchedulingError("The requested leave dates have elapsed.", 409)
                if conflict_exists(leave.staff, leave.starts_at, leave.ends_at, leave_id=leave.pk):
                    raise SchedulingError("Leave conflicts with an existing staff commitment.", 409)
            leave.status, leave.decided_by, leave.decided_at = decision, actor, timezone.now()
            leave.save(update_fields=["status", "decided_by", "decided_at"])
            roster_audit(request, actor, leave, AuditLog.Action.STAFF_LEAVE_DECISION)
    except SchedulingError as failure:
        return roster_failure(failure)
    return Response({"leave": leave_data(leave, actor, managing)})
