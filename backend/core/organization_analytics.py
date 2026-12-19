from collections import Counter, defaultdict
from datetime import datetime, time, timedelta

from django.db.models import Count, F, Q
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from . import scheduling, views
from .models import Appointment, CareTask, Department, DoctorAvailability, DoctorAvailabilityException, DoctorDepartment, User
from .organization_operations_serializers import AnalyticsRange
from .organization_operations_services import organization_staff


def within(start, end):
    return Q(scheduled_start__lt=end, scheduled_end__gt=start) | Q(
        scheduled_start__isnull=True,
        appointment_date__range=(start.date() - timedelta(days=1), end.date() + timedelta(days=1)),
    )


def slot_utilization(organization, zone, start, end):
    """Compare current configured capacity with actual local reservation intervals."""
    doctors = dict(organization_staff(organization.pk).filter(
        is_active=True, role=User.Role.DOCTOR, user__is_active=True, user__role=User.Role.DOCTOR,
        user__doctor_profile__is_verified=True,
    ).values_list("user__doctor_profile__pk", "user_id"))
    if not doctors:
        return {"reserved_slots": 0, "available_slots": 0, "total_slots": 0, "rate": None}
    windows = defaultdict(list)
    for row in DoctorAvailability.objects.filter(
        organization=organization, doctor_id__in=doctors, is_active=True,
    ):
        windows[row.doctor_id, row.weekday].append(row)
    exceptions = defaultdict(list)
    for row in DoctorAvailabilityException.objects.filter(
        organization=organization, doctor_id__in=doctors, date__lt=end.date(), end_date__gte=start.date(),
    ):
        exceptions[row.doctor_id].append(row)

    reservations = defaultdict(list)
    for appointment in Appointment.objects.filter(
        doctor_id__in=doctors,
        status__in=(Appointment.Status.PENDING, Appointment.Status.CONFIRMED, Appointment.Status.COMPLETED),
    ).filter(within(start, end)).only(
        "doctor_id", "organization_id", "appointment_date", "start_time", "end_time", "schedule_timezone",
        "scheduled_start", "scheduled_end",
    ):
        first, last = scheduling.appointment_interval(appointment)
        if first is not None and last is not None:
            reservations[appointment.doctor_id].append((first, last, appointment.organization_id))

    commitments = defaultdict(list)
    for staff_id, first, last in scheduling.staff_commitments(doctors.values(), start, end, organization_id=organization.pk):
        commitments[staff_id].append((first, last))

    reserved = available = 0
    for doctor_id, staff_id in doctors.items():
        day = start.date()
        doctor_exceptions = exceptions[doctor_id]
        while day < end.date():
            matching = [row for row in doctor_exceptions if row.date <= day <= row.end_date]
            blocked = [row for row in matching if row.kind == DoctorAvailabilityException.Kind.UNAVAILABLE]
            if not any(row.start_time is None for row in blocked):
                hours = [row for row in matching if row.kind == DoctorAvailabilityException.Kind.AVAILABLE]
                hours = hours or windows[doctor_id, day.weekday()]
                blocked_hours = [(row.start_time, row.end_time) for row in blocked]
                slots = scheduling.schedule_windows(day, zone, hours, blocked_hours)
                for _, _, first, last in set(slots):
                    own_reservation = False
                    excluded = any(scheduling.intersects(first, last, left, right) for left, right in commitments[staff_id])
                    for left, right, booked_organization in reservations[doctor_id]:
                        if scheduling.intersects(first, last, left, right):
                            if booked_organization == organization.pk:
                                own_reservation = True
                            else:
                                excluded = True
                    if not excluded:
                        if own_reservation:
                            reserved += 1
                        else:
                            available += 1
            day += timedelta(days=1)
    total = reserved + available
    return {"reserved_slots": reserved, "available_slots": available, "total_slots": total,
            "rate": round(100 * reserved / total, 1) if total else None}


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def operational_analytics(request, organization_id):
    _, membership, error = views.get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    bounds = AnalyticsRange(data={
        target: request.query_params[source] for source, target in (("from", "start"), ("to", "end"))
        if source in request.query_params
    })
    if not bounds.is_valid():
        return views.invalid_clinical_payload(bounds)
    organization = membership.organization
    try:
        zone = scheduling.organization_zone(organization)
    except scheduling.SchedulingError as error:
        return Response({"error": str(error)}, status=error.status)
    today = timezone.localdate(timezone=zone)
    last = bounds.validated_data.get("end", today)
    if not 1900 <= last.year <= 9998:
        return Response({"error": "Choose dates between 1900 and 9998."}, status=400)
    first = bounds.validated_data.get("start", last - timedelta(days=29))
    if first.year < 1900 or last < first or (last - first).days >= 62:
        return Response({"error": "Choose a date range of one to 62 days between 1900 and 9998."}, status=400)
    start = datetime.combine(first, time.min, tzinfo=zone)
    end = datetime.combine(last + timedelta(days=1), time.min, tzinfo=zone)

    appointments = Appointment.objects.filter(organization=organization, appointment_date__range=(first, last))
    tally = Counter(dict(appointments.values_list("status").annotate(total=Count("pk"))))
    daily = dict(appointments.values_list("appointment_date").annotate(total=Count("pk")))
    doctor_tally = dict(appointments.values_list("doctor_id").annotate(total=Count("pk")))
    tasks = CareTask.objects.filter(
        organization=organization, created_at__gte=start, created_at__lt=end,
    ).filter(Q(appointment__isnull=True) | Q(appointment__organization=organization)).order_by()
    nurse_tally = dict(tasks.values_list("assigned_nurse_id").annotate(total=Count("pk")))
    task_department_tally = dict(tasks.values_list("department_id").annotate(total=Count("pk")))
    appointment_department_tally = Counter()
    for department, doctor in DoctorDepartment.objects.filter(
        organization=organization, department__organization=organization, doctor_id__in=doctor_tally,
    ).values_list("department_id", "doctor_id"):
        appointment_department_tally[department] += doctor_tally[doctor]
    departments = [{
        "id": row.pk, "name": row.name, "is_active": row.is_active,
        "appointments": appointment_department_tally[row.pk], "tasks": task_department_tally.get(row.pk, 0),
    } for row in Department.objects.filter(organization=organization).order_by("name", "pk")]
    staff = [{
        "id": row.user_id, "name": row.user.get_full_name() or row.user.username, "role": row.role,
        "appointments": doctor_tally.get(getattr(getattr(row.user, "doctor_profile", None), "pk", None), 0),
        "tasks": nurse_tally.get(getattr(getattr(row.user, "nurse_profile", None), "pk", None), 0)
        if row.role == User.Role.NURSE else 0,
    } for row in organization_staff(organization_id).filter(user__role=F("role")).select_related(
        "user__doctor_profile", "user__nurse_profile",
    ).order_by("user__first_name", "user__last_name", "pk")]
    total, completed = sum(tally.values()), tally[Appointment.Status.COMPLETED]
    return Response({
        "from": first, "to": last, "timezone": str(zone), "total": total, "completed": completed,
        "completion_rate": round(100 * completed / total, 1) if total else None,
        "status_counts": {value: tally[value] for value in Appointment.Status.values},
        "daily": [{"date": day, "total": daily.get(day, 0)} for day in (
            first + timedelta(days=offset) for offset in range((last - first).days + 1)
        )],
        "departments": departments, "staff": staff, "utilization": slot_utilization(organization, zone, start, end),
    })
