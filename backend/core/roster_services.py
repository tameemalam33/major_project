from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import F, Q
from django.utils import timezone

from .models import Appointment, Organization, OrganizationMembership, User
from .roster_models import StaffLeave, StaffShift
from .scheduling import (
    SchedulingError, active_roster_assignments, appointment_interval, intersects, local_instant,
    organization_zone, overlapping_appointments,
)


STAFF_ROLES = (User.Role.DOCTOR, User.Role.NURSE, "RECEPTIONIST")


def active_memberships(organization_id, *, managing=False):
    roles = [User.Role.ORGANIZATION_ADMIN] if managing else (*STAFF_ROLES, User.Role.ORGANIZATION_ADMIN)
    return OrganizationMembership.objects.filter(
        organization_id=organization_id, organization__verification_status=Organization.VerificationStatus.APPROVED,
        user__is_active=True, role=F("user__role"), is_active=True, role__in=roles,
    )


def eligible_memberships(organization_id):
    return active_memberships(organization_id).filter(
        Q(role=User.Role.DOCTOR, user__doctor_profile__is_verified=True)
        | Q(role=User.Role.NURSE, user__nurse_profile__is_verified=True)
        | Q(role="RECEPTIONIST")
    )


def user_name(user):
    return user.get_full_name() or user.username


def shift_data(shift, actor, managing):
    zone = ZoneInfo(shift.timezone)
    start = shift.starts_at.astimezone(zone)
    end = shift.ends_at.astimezone(zone)
    return {
        "id": shift.pk, "staff_id": shift.staff_id, "staff_name": user_name(shift.staff),
        "role": shift.staff.role, "kind": shift.kind, "date": start.date(), "end_date": end.date(),
        "start_time": start.strftime("%H:%M"), "end_time": end.strftime("%H:%M"),
        "starts_at": shift.starts_at, "ends_at": shift.ends_at, "timezone": shift.timezone,
        **({"handover": shift.handover} if managing or shift.staff_id == actor.pk else {}),
    }


def leave_data(leave, actor, managing):
    return {
        "id": leave.pk, "staff_id": leave.staff_id, "staff_name": user_name(leave.staff),
        "role": leave.staff.role, "date": leave.date, "end_date": leave.end_date,
        "starts_at": leave.starts_at, "ends_at": leave.ends_at, "timezone": leave.timezone,
        "status": leave.status,
        **({"reason": leave.reason} if managing or leave.staff_id == actor.pk else {}),
    }


def local_day_boundary(day, zone):
    # A small set of IANA zones changed their clocks at midnight. Start a civil day
    # at its earliest valid minute, and fail if the whole civil date was skipped.
    midnight = datetime.combine(day, time.min)
    for minute in range(24 * 60):
        local = midnight + timedelta(minutes=minute)
        instants = [local.replace(tzinfo=zone, fold=fold) for fold in (0, 1)]
        valid = [
            instant for instant in instants
            if instant.astimezone(UTC).astimezone(zone).replace(tzinfo=None) == local
        ]
        if valid:
            return min(instant.astimezone(UTC) for instant in valid)
    raise SchedulingError("A requested calendar date is unavailable because of a clock change.")


def conflict_exists(staff, start, end, *, organization_id=None, shift_id=None, leave_id=None):
    interval = {"staff_id": staff.pk, "starts_at__lt": end, "ends_at__gt": start}
    shifts = active_roster_assignments(StaffShift.objects.filter(cancelled_at__isnull=True, **interval))
    if shift_id is not None:
        shifts = shifts.exclude(pk=shift_id)
    if shifts.exists():
        return True
    approved_leave = active_roster_assignments(StaffLeave.objects.filter(status=StaffLeave.Status.APPROVED, **interval))
    if leave_id is not None:
        approved_leave = approved_leave.exclude(pk=leave_id)
    if approved_leave.exists():
        return True
    if staff.role != User.Role.DOCTOR:
        return False
    appointments = overlapping_appointments(Appointment.objects.filter(doctor__user=staff), start, end)
    if organization_id is not None:
        appointments = appointments.exclude(organization_id=organization_id)
    for appointment in appointments.only(
        "scheduled_start", "scheduled_end", "schedule_timezone", "appointment_date", "start_time", "end_time",
    ):
        other_start, other_end = appointment_interval(appointment)
        if other_start is not None and other_end is not None and intersects(start, end, other_start, other_end):
            return True
    return False


def shift_window(values, organization):
    first, last = values["date"], values.get("end_date", values["date"])
    if not first <= last <= first + timedelta(days=1):
        raise SchedulingError("A shift must end on its start date or the next date.")
    zone = organization_zone(organization)
    start = local_instant(first, values["start_time"], zone)
    end = local_instant(last, values["end_time"], zone)
    if start is None or end is None:
        raise SchedulingError("Select unambiguous shift times outside the clock change.")
    if not timedelta(0) < end - start <= timedelta(days=1):
        raise SchedulingError("A shift must have a positive duration of up to 24 hours.")
    if start <= timezone.now():
        raise SchedulingError("Choose a future shift start time.")
    return start, end
