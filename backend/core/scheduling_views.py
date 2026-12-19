from collections.abc import Mapping
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from . import views
from .clinical_services import active_clinician_memberships, doctor_appointments_in_active_organizations, log_audit_event
from .models import Appointment, AuditLog, DoctorAvailability, DoctorAvailabilityException, DoctorProfile, Organization, User
from .notifications import notify
from .queue_models import InAppNotification
from .queue_services import reset_queue_after_reschedule
from .reception_services import receptionist_memberships
from .scheduling import (
    ACTIVE_APPOINTMENTS, SchedulingError, appointment_interval, appointment_time_data, available_slots, doctor_appointment_data,
    intersects, lock_schedule_accounts, organization_zone, parse_scheduling_date, parse_scheduling_time,
    require_available_slot, require_mutable_appointment, upcoming_appointments,
)


def error_response(error, status=400):
    return Response({"error": str(error)}, status=getattr(error, "status", status))


def positive_id(value):
    if isinstance(value, bool) or not str(value).isascii() or not str(value).isdecimal():
        raise ValueError
    result = int(value)
    if not 0 < result < 2**63:
        raise ValueError
    return result


def approved_organization(organization_id):
    return Organization.objects.filter(
        pk=organization_id, verification_status=Organization.VerificationStatus.APPROVED,
    ).first()


def verified_doctor(doctor_id):
    return DoctorProfile.objects.select_related("user").filter(
        pk=doctor_id, is_verified=True, user__role=User.Role.DOCTOR, user__is_active=True,
    ).first()


def memberships(doctor):
    return active_clinician_memberships(doctor.user, User.Role.DOCTOR)


def selected_slot(slot, value):
    if value is None:
        return
    try:
        instant = parse_datetime(value) if isinstance(value, str) else None
    except ValueError:
        instant = None
    if instant != slot.scheduled_start:
        raise SchedulingError("This appointment slot changed. Refresh availability and select a time again.", 409)


def slot_response(request, patient=None):
    try:
        doctor_id = positive_id(request.query_params.get("doctor_id"))
        organization_id = positive_id(request.query_params.get("organization_id"))
        day = parse_scheduling_date(request.query_params.get("date"))
        raw_appointment_id = request.query_params.get("appointment_id") if patient else None
        exclude_id = positive_id(raw_appointment_id) if raw_appointment_id is not None else None
    except (ValueError, TypeError):
        return error_response("Provide a valid doctor_id, organization_id and date (YYYY-MM-DD).")

    doctor = verified_doctor(doctor_id)
    organization = approved_organization(organization_id)
    if not doctor or not organization:
        return error_response("Doctor or organization not found.", 404)
    if not memberships(doctor).filter(organization=organization).exists():
        return error_response("Doctor is not associated with this organization.", 404)
    if exclude_id and not Appointment.objects.filter(
        pk=exclude_id, patient=patient, doctor=doctor, organization=organization, status__in=ACTIVE_APPOINTMENTS,
    ).exists():
        return error_response("Appointment not found.", 404)

    try:
        slots = [slot.as_dict() for slot in available_slots(
            doctor, organization, day, patient=patient, exclude_id=exclude_id,
        )]
    except SchedulingError as error:
        return error_response(error)
    available = [slot for slot in slots if slot["is_available"]]
    duration = None
    if slots:
        duration = (
            datetime.fromisoformat(slots[0]["scheduled_end"]) - datetime.fromisoformat(slots[0]["scheduled_start"])
        ) // timedelta(minutes=1)
    return Response({
        "doctor_id": doctor.id,
        "doctor_name": doctor.user.get_full_name() or doctor.user.username,
        "organization_id": organization.id,
        "organization_name": organization.name,
        "date": day.isoformat(),
        "timezone": organization.scheduling_timezone,
        "consultation_duration": duration,
        "total_slots": len(slots),
        "available_count": len(available),
        "booked_count": sum(slot["status"] == "BOOKED" for slot in slots),
        "slots": slots,
        "available_slots": available,
    })


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def doctor_available_slots(request):
    return slot_response(request)


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def patient_available_slots(request):
    patient, error = views.get_authenticated_patient(request)
    return error if error is not None else slot_response(request, patient)


def appointment_times(appointment):
    return {
        "id": appointment.pk, "status": appointment.status,
        "appointment_date": appointment.appointment_date.isoformat(),
        "start_time": appointment.start_time.strftime("%H:%M"), "end_time": appointment.end_time.strftime("%H:%M"),
        **appointment_time_data(appointment),
    }


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
def book_appointment(request):
    patient, error = views.get_authenticated_patient(request)
    if error is not None:
        return error
    return book_for_patient(request, patient, request.data)


def book_for_patient(request, patient, data, *, receptionist=None):
    if not isinstance(data, Mapping):
        return error_response("Provide booking details.")
    required = (
        "doctor_id", "organization_id", "appointment_date", "start_time", "visit_type",
        "patient_name", "patient_age", "patient_gender", "patient_phone", "reason_for_visit",
    )
    missing = [field for field in required if data.get(field) is None or not str(data[field]).strip()]
    if missing:
        return Response({"error": "Please provide all required booking details.", "missing_fields": missing}, status=400)
    try:
        day = parse_scheduling_date(data["appointment_date"])
        start = parse_scheduling_time(data["start_time"])
        doctor_id = positive_id(data["doctor_id"])
        organization_id = positive_id(data["organization_id"])
        age = 0 if str(data["patient_age"]) == "0" else positive_id(data["patient_age"])
        if age > 120:
            raise ValueError
    except (TypeError, ValueError):
        return error_response("Provide a valid doctor, organization, date, time and patient age.")

    visit_type = str(data["visit_type"]).strip().upper()
    if visit_type not in Appointment.VisitType.values:
        return error_response("Visit type must be HOSPITAL or HOME.")
    if receptionist and visit_type != Appointment.VisitType.HOSPITAL:
        return error_response("Receptionist coordination supports facility visits.", 403)
    home_address = str(data.get("home_address") or "").strip()
    if visit_type == Appointment.VisitType.HOME and not home_address:
        return error_response("Home address is required for a home visit.")
    values = {field: str(data[field]).strip() for field in ("patient_name", "patient_gender", "patient_phone")}
    if any(len(value) > Appointment._meta.get_field(field).max_length for field, value in values.items()):
        return error_response("Patient name, gender or phone exceeds the allowed length.")

    doctor = verified_doctor(doctor_id)
    if doctor is None:
        return error_response("Verified doctor or approved organization not found.", 404)
    try:
        with transaction.atomic():
            account_ids = [doctor.user_id, patient.pk]
            if receptionist:
                account_ids.append(receptionist.pk)
            accounts = lock_schedule_accounts(*account_ids)
            active_patient = accounts.get(patient.pk)
            if not active_patient or not active_patient.is_active or active_patient.role != User.Role.PATIENT:
                return error_response("Only active patient accounts can book appointments.", 403)
            if receptionist:
                if not receptionist_memberships(receptionist).filter(organization_id=organization_id).exists():
                    return error_response("This organization is unavailable.", 403)
                if active_patient.email != patient.email or active_patient.phone_number != patient.phone_number:
                    return error_response("The patient account could not be matched.", 404)
            doctor = verified_doctor(doctor_id)
            organization = approved_organization(organization_id)
            if not doctor or not organization:
                return error_response("Verified doctor or approved organization not found.", 404)
            if not memberships(doctor).filter(organization=organization).exists():
                return error_response("Doctor is not associated with this organization.")
            slot = require_available_slot(doctor, organization, day, start, active_patient)
            selected_slot(slot, data.get("scheduled_start"))
            appointment = Appointment.objects.create(
                patient=active_patient, doctor=doctor, organization=organization,
                appointment_date=day, start_time=slot.start, end_time=slot.end,
                scheduled_start=slot.scheduled_start, scheduled_end=slot.scheduled_end,
                schedule_timezone=organization.scheduling_timezone,
                visit_type=visit_type, patient_age=age, **values,
                existing_conditions=str(data.get("existing_conditions") or "").strip(),
                reason_for_visit=str(data["reason_for_visit"]).strip(),
                home_address=home_address if visit_type == Appointment.VisitType.HOME else "",
            )
            if receptionist:
                log_audit_event(
                    action=AuditLog.Action.APPOINTMENT_BOOK, actor=receptionist, organization=organization,
                    target_model="Appointment", target_id=appointment.pk, request=request,
                    details={"appointment_id": appointment.pk, "status": appointment.status},
                )
    except SchedulingError as error:
        return error_response(error)
    except IntegrityError:
        return error_response("This appointment slot was just booked. Please select another time.", 409)
    return Response({
        "message": "Appointment request submitted successfully. Waiting for doctor approval.",
        "appointment": {
            **appointment_times(appointment), "doctor": doctor.user.get_full_name(), "organization": organization.name,
            "date": day.isoformat(), "visit_type": appointment.visit_type,
        },
    }, status=201)


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
def appointment_reschedule(request, appointment_id):
    actor, error = views.get_active_local_user(request)
    if error is not None:
        return error
    if not isinstance(request.data, Mapping):
        return error_response("Provide the new date and time.")
    try:
        day = parse_scheduling_date(request.data.get("new_date"))
        start = parse_scheduling_time(request.data.get("new_time"))
    except (ValueError, TypeError):
        return error_response("Provide new_date (YYYY-MM-DD) and new_time (HH:MM).")
    organization_id, error = views.clinician_organization(request)
    if error is not None:
        return error
    if actor.role == User.Role.RECEPTIONIST:
        if organization_id is None:
            return error_response("Select an organization.")
        if not receptionist_memberships(actor).filter(organization_id=organization_id).exists():
            return error_response("This organization is unavailable.", 403)
    ids = Appointment.objects.filter(pk=appointment_id).values_list(
        "patient_id", "doctor__user_id", "organization_id",
    ).first()
    if ids is None or (organization_id is not None and organization_id != ids[2]):
        return error_response("Appointment not found.", 404)
    patient_id, doctor_user_id, _ = ids

    def has_access(user):
        return user.is_active and (
            (user.role == User.Role.PATIENT and user.pk == patient_id)
            or (user.role == User.Role.DOCTOR and user.pk == doctor_user_id)
            or user.role == User.Role.SUPER_ADMIN
            or (user.role == User.Role.RECEPTIONIST and receptionist_memberships(user).filter(
                organization_id=organization_id,
            ).exists())
        )

    if not has_access(actor):
        log_audit_event(
            action=AuditLog.Action.UNAUTHORIZED_ACCESS_ATTEMPT, actor=actor,
            target_model="Appointment", target_id=appointment_id, request=request,
        )
        return error_response("You are not authorized to reschedule this appointment.", 403)
    try:
        with transaction.atomic():
            accounts = lock_schedule_accounts(patient_id, doctor_user_id, actor.pk)
            current_actor = accounts.get(actor.pk)
            if current_actor is None or not has_access(current_actor):
                return error_response("You are not authorized to reschedule this appointment.", 403)
            appointment = Appointment.objects.select_related("doctor__user", "organization").select_for_update(
                of=("self",),
            ).filter(pk=appointment_id).first()
            if appointment is None or (appointment.patient_id, appointment.doctor.user_id, appointment.organization_id) != ids:
                return error_response("Appointment not found.", 404)
            if current_actor.role == User.Role.RECEPTIONIST and appointment.visit_type != Appointment.VisitType.HOSPITAL:
                return error_response("Receptionist coordination supports facility visits.", 403)
            patient = accounts.get(patient_id)
            if not patient or not patient.is_active or patient.role != User.Role.PATIENT:
                return error_response("This appointment does not have an active patient account.", 403)
            if not memberships(appointment.doctor).filter(organization_id=appointment.organization_id).exists():
                return error_response("This appointment is outside an active doctor membership.", 403)
            if appointment.status not in ACTIVE_APPOINTMENTS:
                return error_response(f"Cannot reschedule appointment with status {appointment.status}.")
            require_mutable_appointment(appointment, future_only=True)
            slot = require_available_slot(
                appointment.doctor, appointment.organization, day, start, patient, exclude_id=appointment.pk,
            )
            selected_slot(slot, request.data.get("scheduled_start"))
            old_day, old_start = appointment.appointment_date, appointment.start_time
            if appointment_interval(appointment) != (slot.scheduled_start, slot.scheduled_end):
                appointment.appointment_date, appointment.start_time, appointment.end_time = day, slot.start, slot.end
                appointment.scheduled_start, appointment.scheduled_end = slot.scheduled_start, slot.scheduled_end
                appointment.schedule_timezone = appointment.organization.scheduling_timezone
                appointment.save(update_fields=[
                    "appointment_date", "start_time", "end_time", "scheduled_start", "scheduled_end",
                    "schedule_timezone", "updated_at",
                ])
                reset_queue_after_reschedule(appointment)
                kind = InAppNotification.Kind.APPOINTMENT_RESCHEDULED
                for recipient_id in (patient_id, doctor_user_id):
                    notify(recipient_id, kind, appointment.pk, appointment.updated_at.isoformat())
                log_audit_event(
                    action=AuditLog.Action.APPOINTMENT_RESCHEDULE, actor=current_actor,
                    organization=appointment.organization, target_model="Appointment", target_id=appointment.pk,
                    request=request, details={"appointment_id": appointment.pk, "status": appointment.status},
                )
    except SchedulingError as error:
        return error_response(error)
    except IntegrityError:
        return error_response("This appointment slot was just booked. Please select another time.", 409)
    return Response({
        "message": "Appointment rescheduled successfully.",
        "appointment": {
            **appointment_times(appointment),
            "previous_date": old_day.isoformat(), "previous_start_time": old_start.strftime("%H:%M"),
        },
    })


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def doctor_calendar(request):
    doctor, error = views.get_authenticated_doctor(request)
    if error is not None:
        return error
    organization_id, error = views.clinician_organization(request)
    if error is not None:
        return error
    if organization_id is None:
        return error_response("Select an organization.")
    membership = memberships(doctor).select_related("organization").filter(organization_id=organization_id).first()
    if not membership:
        return error_response("Organization not found.", 404)
    organization = membership.organization
    duration = request.query_params.get("range", "week")
    if duration not in ("day", "week"):
        return error_response("Calendar range must be day or week.")
    try:
        zone = organization_zone(organization)
        selected = parse_scheduling_date(request.query_params.get("date", timezone.now().astimezone(zone).date().isoformat()))
    except SchedulingError as error:
        return error_response(error)
    except (ValueError, TypeError):
        return error_response("Provide a valid calendar date (YYYY-MM-DD).")
    first = selected - timedelta(days=selected.weekday()) if duration == "week" else selected
    last = first + timedelta(days=6) if duration == "week" else first
    appointments = doctor_appointments_in_active_organizations(doctor).filter(
        organization=organization, appointment_date__range=(first, last),
    ).select_related("organization").order_by("appointment_date", "start_time", "id")
    return Response({
        "organization_id": organization.pk, "timezone": organization.scheduling_timezone,
        "start_date": first.isoformat(), "end_date": last.isoformat(),
        "appointments": [doctor_appointment_data(appointment) for appointment in appointments],
    })


def working_interval(start_value, end_value):
    try:
        start, end = parse_scheduling_time(start_value), parse_scheduling_time(end_value)
    except (TypeError, ValueError):
        raise SchedulingError("Provide valid start and end times (HH:MM).") from None
    if start >= end:
        raise SchedulingError("End time must be later than start time.")
    return start, end


def slot_duration(value, start, end):
    try:
        result = positive_id(value)
    except ValueError:
        raise SchedulingError("Slot duration must be a whole number of minutes.") from None
    minutes = (end.hour * 60 + end.minute) - (start.hour * 60 + start.minute)
    if not 5 <= result <= min(240, minutes):
        raise SchedulingError("Slot duration must be 5 to 240 minutes and fit within the working hours.")
    return result


def schedule_data(schedule):
    return {
        "id": schedule.pk, "doctor_id": schedule.doctor_id,
        "doctor_name": schedule.doctor.user.get_full_name() or schedule.doctor.user.username,
        "organization_id": schedule.organization_id, "organization_name": schedule.organization.name,
        "timezone": schedule.organization.scheduling_timezone,
        "weekday": schedule.weekday, "weekday_name": schedule.get_weekday_display(),
        "start_time": schedule.start_time.strftime("%H:%M"), "end_time": schedule.end_time.strftime("%H:%M"),
        "slot_duration_minutes": schedule.slot_duration_minutes, "breaks": schedule.breaks,
        "is_active": schedule.is_active,
    }


def save_schedule(data, doctor, organization, schedule=None):
    if not isinstance(data, Mapping):
        raise SchedulingError("Provide working hours.")
    previous = schedule_data(schedule) if schedule else {}
    values = {**previous, **data}
    weekday = str(values.get("weekday"))
    if weekday not in "0 1 2 3 4 5 6".split():
        raise SchedulingError("Weekday must be between 0 (Monday) and 6 (Sunday).")
    weekday = int(weekday)
    start, end = working_interval(values.get("start_time"), values.get("end_time"))
    duration = slot_duration(values.get("slot_duration_minutes", 30), start, end)
    breaks = values.get("breaks", [])
    if not isinstance(breaks, list) or len(breaks) > 24:
        raise SchedulingError("Enter up to 24 breaks inside the working hours.")
    intervals = []
    for item in breaks:
        if not isinstance(item, Mapping):
            raise SchedulingError("Provide start and end times for each break.")
        first, last = working_interval(item.get("start_time"), item.get("end_time"))
        if first < start or last > end or any(intersects(first, last, *interval) for interval in intervals):
            raise SchedulingError("Breaks must be within working hours and cannot overlap.")
        intervals.append((first, last))
    active = values.get("is_active", True)
    if not isinstance(active, bool):
        raise SchedulingError("is_active must be true or false.")
    other_schedules = DoctorAvailability.objects.filter(
        doctor=doctor, organization=organization, weekday=weekday, is_active=True,
        start_time__lt=end, end_time__gt=start,
    )
    if schedule is not None:
        other_schedules = other_schedules.exclude(pk=schedule.pk)
    if active and other_schedules.exists():
        raise SchedulingError("This schedule overlaps an existing schedule.", 409)
    schedule = schedule or DoctorAvailability(doctor=doctor, organization=organization)
    schedule.weekday, schedule.start_time, schedule.end_time = weekday, start, end
    schedule.slot_duration_minutes, schedule.is_active = duration, active
    schedule.breaks = [
        {"start_time": first.strftime("%H:%M"), "end_time": last.strftime("%H:%M")}
        for first, last in sorted(intervals)
    ]
    schedule.save()
    return schedule


def edit_schedule(request, doctor, organization, schedule_id=None):
    try:
        with transaction.atomic():
            lock_schedule_accounts(doctor.user_id)
            schedule = None
            if schedule_id is not None:
                schedule = DoctorAvailability.objects.filter(
                    pk=schedule_id, doctor=doctor, organization=organization,
                ).select_related("doctor__user", "organization").first()
                if schedule is None:
                    return error_response("Availability schedule not found or access denied.", 404)
            if request.method == "DELETE":
                schedule.is_active = False
                schedule.save(update_fields=["is_active"])
                retained = upcoming_appointments(Appointment.objects.filter(
                    organization=organization, doctor=doctor, status=Appointment.Status.CONFIRMED,
                )).count()
                return Response({
                    "message": "Availability schedule deactivated. Confirmed appointments remain active.",
                    "id": schedule.pk, "is_active": False, "retained_confirmed_appointments": retained,
                })
            if not memberships(doctor).filter(organization=organization).exists():
                return error_response("Doctor does not have an active membership at this organization.", 403)
            schedule = save_schedule(request.data, doctor, organization, schedule)
    except SchedulingError as error:
        return error_response(error)
    except IntegrityError:
        return error_response("This schedule conflicts with an existing schedule.", 409)
    return Response({
        "message": "Availability schedule saved successfully.", "schedule": schedule_data(schedule),
    }, status=201 if schedule_id is None else 200)


@never_cache
@api_view(["GET", "POST"])
def organization_doctor_availability(request, organization_id):
    _, membership, error = views.get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    organization = membership.organization
    if request.method == "GET":
        schedules = DoctorAvailability.objects.filter(organization=organization).select_related(
            "doctor__user", "organization",
        ).order_by("weekday", "start_time")
        doctor_id = request.query_params.get("doctor_id")
        if doctor_id is not None:
            try:
                schedules = schedules.filter(doctor_id=positive_id(doctor_id))
            except ValueError:
                return error_response("Invalid doctor ID.")
        results = [schedule_data(schedule) for schedule in schedules]
        payload = {
            "organization_id": organization.pk, "timezone": organization.scheduling_timezone,
            "count": len(results), "schedules": results,
        }
        if request.query_params.get("include") == "doctors":
            doctors = DoctorProfile.objects.filter(
                user__organization_memberships__organization=organization,
                user__organization_memberships__role=User.Role.DOCTOR,
                user__organization_memberships__is_active=True,
                user__role=User.Role.DOCTOR, user__is_active=True, is_verified=True,
            ).select_related("user").order_by("user__first_name", "user__last_name", "id")
            payload["doctors"] = [{"id": item.pk, "name": item.user.get_full_name() or item.user.username} for item in doctors]
        return Response(payload)
    try:
        doctor = verified_doctor(positive_id(request.data.get("doctor_id"))) if isinstance(request.data, Mapping) else None
    except ValueError:
        doctor = None
    if doctor is None:
        return error_response("Verified doctor not found.", 404)
    return edit_schedule(request, doctor, organization)


@never_cache
@api_view(["PATCH", "DELETE"])
def organization_doctor_availability_detail(request, organization_id, availability_id):
    _, membership, error = views.get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    row = DoctorAvailability.objects.filter(
        pk=availability_id, organization_id=organization_id,
    ).select_related("doctor__user").first()
    if row is None:
        return error_response("Availability schedule not found.", 404)
    return edit_schedule(request, row.doctor, membership.organization, availability_id)


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def doctor_availability(request):
    doctor, error = views.get_authenticated_doctor(request)
    if error is not None:
        return error
    organization_id, error = views.clinician_organization(request)
    if error is not None:
        return error
    if request.method == "GET":
        assigned = memberships(doctor)
        schedules = DoctorAvailability.objects.filter(
            doctor=doctor, organization_id__in=assigned.values("organization_id"),
        ).select_related("organization", "doctor__user").order_by("organization", "weekday", "start_time")
        selected_zone = None
        if organization_id is not None:
            schedules = schedules.filter(organization_id=organization_id)
            selected_zone = assigned.filter(organization_id=organization_id).values_list(
                "organization__scheduling_timezone", flat=True,
            ).first()
        data = [schedule_data(schedule) for schedule in schedules]
        return Response({"doctor_id": doctor.pk, "count": len(data), "timezone": selected_zone, "schedules": data})
    if organization_id is None:
        return error_response("Please select an organization.")
    organization = approved_organization(organization_id)
    if organization is None:
        return error_response("Approved organization not found.", 404)
    return edit_schedule(request, doctor, organization)


@never_cache
@api_view(["PATCH", "DELETE"])
@permission_classes([AllowAny])
def doctor_availability_detail(request, availability_id):
    doctor, error = views.get_authenticated_doctor(request)
    if error is not None:
        return error
    organization_id, error = views.clinician_organization(request)
    if error is not None:
        return error
    schedules = DoctorAvailability.objects.filter(
        pk=availability_id, doctor=doctor, organization_id__in=memberships(doctor).values("organization_id"),
    ).select_related("organization")
    if organization_id is not None:
        schedules = schedules.filter(organization_id=organization_id)
    schedule = schedules.first()
    if schedule is None:
        return error_response("Availability schedule not found or access denied.", 404)
    return edit_schedule(request, doctor, schedule.organization, availability_id)


def exception_data(item):
    return {
        "id": item.pk, "organization_id": item.organization_id, "timezone": item.organization.scheduling_timezone,
        "date": item.date.isoformat(), "end_date": item.end_date.isoformat(), "kind": item.kind, "reason": item.reason,
        "start_time": item.start_time.strftime("%H:%M") if item.start_time is not None else None,
        "end_time": item.end_time.strftime("%H:%M") if item.end_time is not None else None,
        "slot_duration_minutes": item.slot_duration_minutes,
    }


def save_exception(data, doctor, organization, item=None):
    if not isinstance(data, Mapping):
        raise SchedulingError("Provide the availability exception details.")
    previous = exception_data(item) if item else {}
    values = {**previous, **data}
    try:
        day = parse_scheduling_date(values.get("date"))
        default_end = previous.get("end_date") if item and item.date != item.end_date else day.isoformat()
        last = parse_scheduling_date(data.get("end_date") or default_end)
    except (ValueError, TypeError):
        raise SchedulingError("Provide valid exception dates (YYYY-MM-DD).") from None
    kind = values.get("kind")
    if last < day or kind not in DoctorAvailabilityException.Kind.values:
        raise SchedulingError("Provide a valid exception kind and date range.")
    reason = values.get("reason", "")
    if not isinstance(reason, str) or len(reason) > 200:
        raise SchedulingError("Keep the exception reason to 200 characters.")
    start = end = duration = None
    if kind == DoctorAvailabilityException.Kind.AVAILABLE or values.get("start_time") or values.get("end_time"):
        if day != last:
            raise SchedulingError("Exceptions with working hours must apply to one date.")
        start, end = working_interval(values.get("start_time"), values.get("end_time"))
        if kind == DoctorAvailabilityException.Kind.AVAILABLE:
            duration = slot_duration(values.get("slot_duration_minutes"), start, end)
            special = DoctorAvailabilityException.objects.filter(
                doctor=doctor, organization=organization, kind=kind, date=day,
                start_time__lt=end, end_time__gt=start,
            )
            if item is not None:
                special = special.exclude(pk=item.pk)
            if special.exists():
                raise SchedulingError("These special hours overlap an existing exception.", 409)
    item = item or DoctorAvailabilityException(doctor=doctor, organization=organization)
    item.date, item.end_date, item.kind, item.reason = day, last, kind, reason.strip()
    item.start_time, item.end_time, item.slot_duration_minutes = start, end, duration
    item.save()
    return item


def mutate_exception(request, doctor, organization, exception_id=None):
    try:
        with transaction.atomic():
            lock_schedule_accounts(doctor.user_id)
            if not memberships(doctor).filter(organization=organization).exists():
                return error_response("Availability exceptions are outside an active doctor membership.", 403)
            item = None
            if exception_id is not None:
                item = DoctorAvailabilityException.objects.filter(
                    pk=exception_id, doctor=doctor, organization=organization,
                ).first()
                if item is None:
                    return error_response("Availability exception not found.", 404)
            if request.method == "DELETE":
                item.delete()
                return Response({"id": exception_id, "deleted": True})
            item = save_exception(request.data, doctor, organization, item)
    except SchedulingError as error:
        return error_response(error)
    return Response({"exception": exception_data(item)}, status=201 if exception_id is None else 200)


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def doctor_availability_exceptions(request):
    doctor, error = views.get_authenticated_doctor(request)
    if error is not None:
        return error
    organization_id, error = views.clinician_organization(request)
    if error is not None:
        return error
    if organization_id is None:
        return error_response("Select an organization.")
    membership = memberships(doctor).select_related("organization").filter(organization_id=organization_id).first()
    if membership is None:
        return error_response("Organization not found.", 404)
    organization = membership.organization
    if request.method == "POST":
        return mutate_exception(request, doctor, organization)
    exceptions = DoctorAvailabilityException.objects.filter(
        organization=organization, doctor=doctor,
    ).select_related("organization")
    return Response({
        "organization_id": organization.pk, "timezone": organization.scheduling_timezone,
        "exceptions": [exception_data(item) for item in exceptions],
    })


@never_cache
@api_view(["PATCH", "DELETE"])
@permission_classes([AllowAny])
def doctor_availability_exception_detail(request, exception_id):
    doctor, error = views.get_authenticated_doctor(request)
    if error is not None:
        return error
    organization_id, error = views.clinician_organization(request)
    if error is not None:
        return error
    exceptions = DoctorAvailabilityException.objects.filter(
        pk=exception_id, doctor=doctor, organization_id__in=memberships(doctor).values("organization_id"),
    ).select_related("organization")
    if organization_id is not None:
        exceptions = exceptions.filter(organization_id=organization_id)
    item = exceptions.first()
    if item is None:
        return error_response("Availability exception not found.", 404)
    return mutate_exception(request, doctor, item.organization, exception_id)
