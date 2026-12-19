from dataclasses import dataclass

from django.db.models import F, Q
from django.utils import timezone
from rest_framework.response import Response

from .clinical_services import (
    doctor_care_appointments, log_audit_event, nurse_assigned_tasks,
    records_in_care_encounters,
)
from .models import (
    Appointment, CareTask, ConsultationDraft, ConsultationNote, DoctorProfile, EncounterMessage,
    FollowUpRecommendation, MedicationOrder, NurseProfile, PatientVitals, Prescription, User,
)
from .scheduling import lock_schedule_accounts
from .queue_services import queue_timezone
from .serializers import ClinicalContextSerializer, ConsultationNoteSerializer, PatientVitalsSerializer, PrescriptionSerializer
from .views import clinician_vital_records, get_active_local_user, invalid_clinical_payload


@dataclass(frozen=True)
class EncounterContext:
    user: User
    appointment: Appointment
    practitioner: DoctorProfile | NurseProfile

    @property
    def is_doctor(self):
        return self.user.role == User.Role.DOCTOR


def display_name(user):
    return user.get_full_name() or user.username


def encounter_context(request, appointment_id, *, doctor_only=False, lock=False, schedule_change=False):
    """Authorize every access against a current approved membership and encounter."""
    actor, error = get_active_local_user(request)
    if error is not None:
        return None, error
    access_denied = Response({"error": "Encounter access is unavailable."}, status=403)
    if actor.role == User.Role.DOCTOR:
        practitioner = DoctorProfile.objects.select_related("user").filter(user=actor, is_verified=True).first()
        if not practitioner:
            return None, access_denied
        appointments = doctor_care_appointments(practitioner)
    elif actor.role == User.Role.NURSE and not doctor_only:
        practitioner = NurseProfile.objects.select_related("user").filter(user=actor, is_verified=True).first()
        if not practitioner:
            return None, access_denied
        appointments = Appointment.objects.filter(pk__in=nurse_assigned_tasks(practitioner).values("appointment_id"))
    else:
        return None, access_denied

    supplied_contexts = [request.query_params]
    if request.method != "GET":
        supplied_contexts.append(request.data)
    appointments = appointments.filter(pk=appointment_id, patient__is_active=True)
    for supplied in supplied_contexts:
        context = ClinicalContextSerializer(data=supplied)
        if not context.is_valid():
            return None, invalid_clinical_payload(context)
        appointments = appointments.filter(**{
            "pk" if field == "appointment_id" else field: value
            for field, value in context.validated_data.items()
        })

    if schedule_change:
        patient_id = appointments.values_list("patient_id", flat=True).first()
        if patient_id is None:
            return None, access_denied
        # Reservation writers lock both accounts before locking the appointment.
        lock_schedule_accounts(actor.pk, patient_id)
        appointments = appointments.filter(patient_id=patient_id)
    if lock or schedule_change:
        identifier = appointments.select_for_update(of=("self",)).values_list("pk", flat=True).first()
        if identifier is None:
            return None, access_denied
        # A reassignment or appointment transition may have committed while the row lock waited.
    appointment = appointments.select_related("doctor__user", "patient", "organization").first()
    if appointment is None:
        return None, access_denied
    return EncounterContext(actor, appointment, practitioner), None


def audit_encounter(request, context, action, model, row_id, **details):
    appointment = context.appointment
    log_audit_event(
        action=action, actor=context.user, organization=appointment.organization,
        target_model=model, target_id=str(row_id), request=request,
        details={"patient_id": appointment.patient_id, "appointment_id": appointment.pk, **details},
    )


DRAFT_FIELDS = ("symptoms", "diagnosis", "clinical_observations", "treatment_plan")


def draft_data(draft):
    if draft is None:
        return None
    return {
        **{name: getattr(draft, name) for name in DRAFT_FIELDS},
        "version": draft.version, "updated_at": draft.updated_at, "finalized": draft.final_note_id is not None,
    }


def encounter_tasks(context):
    appointment = context.appointment
    tasks = CareTask.objects.filter(appointment=appointment, organization_id=appointment.organization_id).filter(
        Q(department__isnull=True) | Q(department__organization_id=appointment.organization_id)
    )
    if not context.is_doctor:
        tasks = tasks.filter(assigned_nurse=context.practitioner)
    return tasks.select_related("assigned_nurse__user").order_by("-created_at", "-id")


def eligible_nurses(appointment):
    return NurseProfile.objects.filter(
        is_verified=True, user__is_active=True, user__role=User.Role.NURSE,
        user__organization_memberships__organization_id=appointment.organization_id,
        user__organization_memberships__role=User.Role.NURSE,
        user__organization_memberships__is_active=True,
    ).select_related("user").order_by("user__first_name", "user__last_name", "pk")


def task_data(task):
    return {
        "id": task.pk, "nurse_id": task.assigned_nurse_id,
        "nurse_name": display_name(task.assigned_nurse.user) if task.assigned_nurse_id else None,
        "instructions": task.instructions or task.task_description, "priority": task.priority,
        "status": task.status, "notes": task.notes,
        "reviewed_at": task.reviewed_at, "review_notes": task.review_notes,
    }


def follow_up_rows():
    return FollowUpRecommendation.objects.select_related("appointment__doctor__user", "appointment__organization")


def follow_up_data(row, *, include_patient=False):
    appointment = row.appointment
    data = {
        "id": row.pk, "appointment_id": appointment.pk,
        "doctor_id": appointment.doctor_id, "doctor_name": display_name(appointment.doctor.user),
        "organization_id": appointment.organization_id, "organization_name": appointment.organization.name,
        "recommended_date": row.recommended_date, "instructions": row.instructions, "created_at": row.created_at,
    }
    if include_patient:
        today = timezone.localdate(timezone=queue_timezone(appointment.schedule_timezone))
        state = row.patient_status
        if state == FollowUpRecommendation.PatientStatus.OPEN:
            state = "OVERDUE" if row.recommended_date < today else "UPCOMING"
        data.update(status=state, reminder_at=row.reminder_at, closed_at=row.closed_at)
    return data


def encounter_prescriptions(appointment):
    return Prescription.objects.filter(
        appointment=appointment, doctor_id=appointment.doctor_id,
        patient_id=appointment.patient_id, organization_id=appointment.organization_id,
    ).select_related("doctor__user", "organization")


def encounter_medications(appointment):
    return MedicationOrder.objects.filter(
        prescription__in=encounter_prescriptions(appointment),
    ).select_related("administration__recorded_by")


def administration_data(record):
    if record is None:
        return None
    return {
        "id": record.pk, "status": record.status, "administered_at": record.administered_at,
        "recorded_at": record.recorded_at, "recorded_by_name": display_name(record.recorded_by),
        "observations": record.observations,
    }


def medication_data(order):
    return {
        "id": order.pk, "prescription_id": order.prescription_id, "medicine_index": order.medicine_index,
        "medicine_name": order.medicine_name, "dose": order.dose, "route": order.route,
        "scheduled_at": order.scheduled_at,
        "administration": administration_data(getattr(order, "administration", None)),
    }


def encounter_messages(context, nurse_id=None):
    messages = EncounterMessage.objects.filter(appointment=context.appointment)
    messages = messages.filter(Q(sender=context.user) | Q(recipient=context.user))
    appointed_doctor = context.appointment.doctor.user_id
    if context.is_doctor:
        current_nurses = eligible_nurses(context.appointment).filter(
            pk__in=encounter_tasks(context).values("assigned_nurse_id"),
        )
        messages = messages.filter(nurse_id__in=current_nurses.values("pk")).filter(
            Q(sender_id=appointed_doctor, recipient_id=F("nurse__user_id"))
            | Q(sender_id=F("nurse__user_id"), recipient_id=appointed_doctor)
        )
        if nurse_id is not None:
            messages = messages.filter(nurse_id=nurse_id)
    else:
        messages = messages.filter(nurse=context.practitioner).filter(
            Q(sender_id=appointed_doctor, recipient=context.user)
            | Q(sender=context.user, recipient_id=appointed_doctor)
        )
    return messages


def message_data(row, user_id):
    return {
        "id": row.pk, "sender_id": row.sender_id, "sender_name": display_name(row.sender),
        "sender_role": User.Role.NURSE if row.sender_id == row.nurse.user_id else User.Role.DOCTOR,
        "nurse_id": row.nurse_id, "body": row.body, "created_at": row.created_at,
        "read_at": row.read_at, "incoming": row.recipient_id == user_id,
    }


def doctor_history(context):
    appointment = context.appointment
    appointments = doctor_care_appointments(context.practitioner).filter(
        patient_id=appointment.patient_id, organization_id=appointment.organization_id,
    ).exclude(pk=appointment.pk)
    # Legacy records with no encounter ID retain their existing author restriction.
    notes = records_in_care_encounters(
        ConsultationNote.objects.filter(doctor=context.practitioner).exclude(appointment=appointment),
        appointments, include_unlinked=True,
    ).select_related("patient", "doctor__user", "organization")
    vitals = clinician_vital_records(
        PatientVitals.objects.filter(patient_id=appointment.patient_id).exclude(appointment=appointment),
        appointments, doctor_user_id=context.user.pk, include_unlinked=True,
    )
    prescriptions = records_in_care_encounters(
        Prescription.objects.filter(doctor=context.practitioner).exclude(appointment=appointment),
        appointments, include_unlinked=True,
    ).select_related("doctor__user", "organization")
    return {
        "notes": ConsultationNoteSerializer(notes[:20], many=True).data,
        "vitals": PatientVitalsSerializer(vitals[:20], many=True).data,
        "prescriptions": PrescriptionSerializer(prescriptions[:20], many=True).data,
    }


def workspace_data(context):
    appointment = context.appointment
    vitals = PatientVitals.objects.filter(
        appointment=appointment, patient_id=appointment.patient_id, organization_id=appointment.organization_id,
    ).select_related("patient", "recorded_by", "organization")
    response = {
        "appointment": {
            "id": appointment.pk, "organization_id": appointment.organization_id,
            "patient_id": appointment.patient_id, "doctor_id": appointment.doctor_id, "status": appointment.status,
            "appointment_date": appointment.appointment_date, "start_time": appointment.start_time,
            "end_time": appointment.end_time,
        },
        "patient": {
            "id": appointment.patient_id, "name": appointment.patient_name or display_name(appointment.patient),
            "age": appointment.patient_age, "gender": appointment.patient_gender,
        },
        "vitals": PatientVitalsSerializer(vitals[:50], many=True).data,
        "notes": [], "prescriptions": [], "draft": None, "nurses": [], "follow_ups": [],
        "history": {"notes": [], "vitals": [], "prescriptions": []},
        "tasks": [task_data(task) for task in encounter_tasks(context)],
        "medications": [medication_data(order) for order in encounter_medications(appointment)],
        "unread_messages": encounter_messages(context).filter(recipient=context.user, read_at__isnull=True).count(),
    }
    if context.is_doctor:
        notes = ConsultationNote.objects.filter(
            appointment=appointment, doctor_id=appointment.doctor_id,
            patient_id=appointment.patient_id, organization_id=appointment.organization_id,
        ).select_related("patient", "doctor__user", "organization")
        response.update(
            notes=ConsultationNoteSerializer(notes, many=True).data,
            prescriptions=PrescriptionSerializer(encounter_prescriptions(appointment), many=True).data,
            history=doctor_history(context),
            draft=draft_data(ConsultationDraft.objects.filter(appointment=appointment).first()),
            nurses=[{"id": nurse.pk, "name": display_name(nurse.user)} for nurse in eligible_nurses(appointment)],
            follow_ups=[follow_up_data(row) for row in follow_up_rows().filter(appointment=appointment)],
        )
    return response
