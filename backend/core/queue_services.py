from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db.models import Subquery
from django.utils import timezone

from .clinical_services import active_clinician_memberships, log_audit_event, nurse_assigned_tasks
from .models import Appointment, AuditLog, NurseProfile, Organization, PatientVitals, User
from .notifications import notify
from .queue_models import EncounterQueue, InAppNotification
from .reception_services import receptionist_memberships


State = EncounterQueue.State
TERMINAL = {"COMPLETED", "CANCELLED", "NO_SHOW"}
TRANSITIONS = {
    "CHECK_IN": (State.CHECKED_IN, {State.SCHEDULED}, {User.Role.PATIENT, User.Role.DOCTOR, User.Role.RECEPTIONIST}),
    "WAITING": (State.WAITING, {State.CHECKED_IN}, {User.Role.DOCTOR, User.Role.NURSE, User.Role.RECEPTIONIST}),
    "VITALS_READY": (State.VITALS_READY, {State.CHECKED_IN, State.WAITING}, {User.Role.DOCTOR, User.Role.NURSE}),
    "IN_CONSULTATION": (
        State.IN_CONSULTATION, {State.CHECKED_IN, State.WAITING, State.VITALS_READY}, {User.Role.DOCTOR},
    ),
    "NO_SHOW": (State.NO_SHOW, {State.SCHEDULED}, {User.Role.DOCTOR}),
}


def queue_scope(actor):
    appointments = Appointment.objects.all()
    if actor.role == User.Role.PATIENT:
        return appointments.filter(patient=actor)
    if actor.role == User.Role.DOCTOR:
        memberships = active_clinician_memberships(actor, User.Role.DOCTOR)
        return appointments.filter(
            doctor__user=actor, doctor__is_verified=True,
            organization_id__in=memberships.values("organization_id"),
        )
    if actor.role == User.Role.NURSE:
        nurse = NurseProfile.objects.filter(user=actor, is_verified=True).first()
        if nurse:
            return appointments.filter(pk__in=Subquery(nurse_assigned_tasks(nurse).values("appointment_id")))
    if actor.role == User.Role.RECEPTIONIST:
        return appointments.filter(
            organization_id__in=receptionist_memberships(actor).values("organization_id"),
            visit_type=Appointment.VisitType.HOSPITAL,
        )
    return appointments.none()


def encounter_queue_state(appointment):
    queue = getattr(appointment, "encounter_queue", None)
    if appointment.status == Appointment.Status.COMPLETED:
        return "COMPLETED"
    if appointment.status in (Appointment.Status.CANCELLED, Appointment.Status.REJECTED):
        return State.NO_SHOW if queue and queue.state == State.NO_SHOW else "CANCELLED"
    return queue.state if queue else State.SCHEDULED


def reset_queue_after_reschedule(appointment):
    """Called while the scheduling service holds the appointment row lock."""
    queue = getattr(appointment, "encounter_queue", None)
    if queue is not None:
        queue.state = State.SCHEDULED
        queue.checked_in_at = None
        queue.version += 1
        queue.save(update_fields=["state", "checked_in_at", "version", "changed_at"])


def queue_timezone(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return ZoneInfo("UTC")


def queue_actions(appointment, role):
    from .scheduling import appointment_interval

    state = encounter_queue_state(appointment)
    if (
        state in TERMINAL or appointment.status != Appointment.Status.CONFIRMED
        or appointment.organization.verification_status != Organization.VerificationStatus.APPROVED
    ):
        return []
    actions = [action for action, (_, states, roles) in TRANSITIONS.items() if state in states and role in roles]
    if "CHECK_IN" in actions or "NO_SHOW" in actions:
        _start, end = appointment_interval(appointment)
        now = timezone.now()
        if end is None:
            return [action for action in actions if action not in ("CHECK_IN", "NO_SHOW")]
        if "CHECK_IN" in actions and (now.astimezone(queue_timezone(appointment.schedule_timezone)).date() != appointment.appointment_date or now >= end):
            actions.remove("CHECK_IN")
        if "NO_SHOW" in actions and now < end:
            actions.remove("NO_SHOW")
    return actions


def queue_payload(appointment, role):
    from .scheduling import appointment_time_data

    queue = getattr(appointment, "encounter_queue", None)
    return {
        "appointment_id": appointment.pk, "state": encounter_queue_state(appointment),
        "version": queue.version if queue else 0,
        "checked_in_at": queue.checked_in_at if queue else None,
        "actions": queue_actions(appointment, role),
        **appointment_time_data(appointment),
    }


def apply_queue_transition(request, appointment, actor, action):
    """Apply a validated transition under the appointment row lock."""
    state = TRANSITIONS[action][0]
    if action == "VITALS_READY" and not PatientVitals.objects.filter(
        appointment=appointment, patient=appointment.patient, organization=appointment.organization,
    ).exists():
        return None
    previous = encounter_queue_state(appointment)
    queue, _ = EncounterQueue.objects.get_or_create(appointment=appointment)
    queue.version += 1
    queue.state = state
    if action == "CHECK_IN":
        queue.checked_in_at = timezone.now()
    queue.save(update_fields=["state", "version", "checked_in_at", "changed_at"])
    appointment.encounter_queue = queue
    if action == "NO_SHOW":
        appointment.status = Appointment.Status.CANCELLED
        appointment.save(update_fields=["status", "updated_at"])
    log_audit_event(
        AuditLog.Action.QUEUE_TRANSITION, actor=actor, organization=appointment.organization,
        target_model="Appointment", target_id=str(appointment.pk), request=request,
        details={"queue_state": state, "previous_queue_state": previous},
    )
    for recipient_id in {appointment.patient_id, appointment.doctor.user_id} - {actor.pk}:
        notify(recipient_id, InAppNotification.Kind.QUEUE_CHANGED, appointment.pk, queue.version)
    return queue_payload(appointment, actor.role)
