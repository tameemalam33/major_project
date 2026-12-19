from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .clinical_services import doctor_care_appointments
from .connected_serializers import (
    ClinicalMessageQuerySerializer, ClinicalMessageReadSerializer, ClinicalMessageWriteSerializer,
    DraftVersionSerializer, DraftWriteSerializer, FollowUpWriteSerializer, MedicationAdministrationWriteSerializer,
    MedicationOrderWriteSerializer, PrescriptionTemplateWriteSerializer, TaskActionSerializer, TaskAssignSerializer,
)
from .connected_services import (
    DRAFT_FIELDS, administration_data, audit_encounter, draft_data, eligible_nurses,
    encounter_context, encounter_medications, encounter_messages, encounter_prescriptions, encounter_tasks,
    follow_up_data, follow_up_rows, medication_data, message_data, task_data, workspace_data,
)
from .models import (
    Appointment, AuditLog, CareTask, ConsultationDraft, ConsultationNote, EncounterMessage,
    FollowUpRecommendation, MedicationAdministration, MedicationOrder, PrescriptionTemplate,
)
from .notifications import notify
from .queue_services import queue_timezone
from .serializers import ConsultationNoteSerializer
from .views import get_authenticated_doctor, get_authenticated_patient, invalid_clinical_payload


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def encounter_workspace(request, appointment_id):
    context, error = encounter_context(request, appointment_id)
    if error is not None:
        return error
    audit_encounter(request, context, AuditLog.Action.CLINICAL_RECORD_VIEW, "Appointment", appointment_id)
    return Response(workspace_data(context))


def draft_conflict():
    return Response({"error": "This draft changed. Reload it before submitting your changes."}, status=409)


@never_cache
@api_view(["GET", "PUT"])
@permission_classes([AllowAny])
@transaction.atomic
def consultation_draft(request, appointment_id):
    writing = request.method == "PUT"
    context, error = encounter_context(request, appointment_id, doctor_only=True, lock=writing)
    if error is not None:
        return error
    appointment = context.appointment
    draft = ConsultationDraft.objects.filter(appointment=appointment).first()
    if not writing:
        return Response({"draft": draft_data(draft)})
    if appointment.status != Appointment.Status.CONFIRMED or (draft and draft.final_note_id is not None):
        return Response({"error": "Only an active consultation draft can be edited."}, status=409)

    payload = DraftWriteSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    previous_version = draft.version if draft else 0
    if previous_version != data["version"]:
        return draft_conflict()
    changes = {name: data[name] for name in DRAFT_FIELDS}
    if draft is None:
        draft = ConsultationDraft.objects.create(appointment=appointment, **changes)
    else:
        for name, value in changes.items():
            setattr(draft, name, value)
        draft.version += 1
        draft.save(update_fields=[*DRAFT_FIELDS, "version", "updated_at"])
    return Response({"draft": draft_data(draft)})


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
@transaction.atomic
def complete_consultation(request, appointment_id):
    context, error = encounter_context(request, appointment_id, doctor_only=True, schedule_change=True)
    if error is not None:
        return error
    payload = DraftVersionSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    appointment = context.appointment
    draft = ConsultationDraft.objects.select_related("final_note").filter(appointment=appointment).first()
    if not draft:
        return Response({"error": "Save the consultation draft before completing it."}, status=409)
    version = payload.validated_data["version"]
    if draft.final_note_id is not None and version in (draft.version - 1, draft.version):
        return completed_draft_response(draft)
    if draft.version != version:
        return draft_conflict()
    if appointment.status != Appointment.Status.CONFIRMED:
        return Response({"error": "This consultation can no longer be completed from a draft."}, status=409)
    if not all(getattr(draft, field).strip() for field in ("symptoms", "diagnosis", "treatment_plan")):
        return Response({"error": "Record symptoms, diagnosis and a treatment plan before completion."}, status=400)

    draft.final_note = ConsultationNote.objects.create(
        appointment=appointment, doctor_id=appointment.doctor_id,
        patient_id=appointment.patient_id, organization_id=appointment.organization_id,
        **{field: getattr(draft, field) for field in DRAFT_FIELDS},
    )
    draft.version += 1
    draft.save(update_fields=["version", "final_note", "updated_at"])
    appointment.status = Appointment.Status.COMPLETED
    appointment.save(update_fields=["status", "updated_at"])
    audit_encounter(
        request, context, AuditLog.Action.CONSULTATION_COMPLETE, "ConsultationNote", draft.final_note_id,
    )
    notify(appointment.patient_id, "QUEUE_CHANGED", appointment_id, "consultation-complete")
    notify(appointment.patient_id, "MEDICAL_RECORD_UPDATED", appointment_id, f"note:{draft.final_note_id}")
    return completed_draft_response(draft)


def completed_draft_response(draft):
    return Response({
        "draft": draft_data(draft), "note": ConsultationNoteSerializer(draft.final_note).data,
        "status": Appointment.Status.COMPLETED,
    })


def template_data(template):
    return {
        "id": template.pk, "name": template.name, "medicines": template.medicines,
        "instructions": template.instructions, "updated_at": template.updated_at,
    }


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def prescription_templates(request):
    doctor, error = get_authenticated_doctor(request)
    if error is not None:
        return error
    if request.method == "GET":
        return Response({"templates": [template_data(template) for template in doctor.prescription_templates.all()]})
    payload = PrescriptionTemplateWriteSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    try:
        template = PrescriptionTemplate.objects.create(doctor=doctor, **payload.validated_data)
    except IntegrityError:
        return Response({"error": "You already have a template with this name."}, status=409)
    return Response({"template": template_data(template)}, status=201)


@never_cache
@api_view(["PATCH", "DELETE"])
@permission_classes([AllowAny])
@transaction.atomic
def prescription_template_detail(request, template_id):
    doctor, error = get_authenticated_doctor(request)
    if error is not None:
        return error
    template = doctor.prescription_templates.select_for_update().filter(pk=template_id).first()
    if template is None:
        return Response({"error": "Template not found."}, status=404)
    if request.method == "DELETE":
        template.delete()
        return Response({"message": "Template removed."})
    payload = PrescriptionTemplateWriteSerializer(data=request.data, partial=True)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    for field, value in payload.validated_data.items():
        setattr(template, field, value)
    try:
        with transaction.atomic():
            template.save(update_fields=[*payload.validated_data, "updated_at"])
    except IntegrityError:
        return Response({"error": "You already have a template with this name."}, status=409)
    return Response({"template": template_data(template)})


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
@transaction.atomic
def encounter_care_tasks(request, appointment_id):
    writing = request.method == "POST"
    context, error = encounter_context(request, appointment_id, doctor_only=writing, lock=writing)
    if error is not None:
        return error
    if not writing:
        return Response({"tasks": [task_data(task) for task in encounter_tasks(context)]})
    appointment = context.appointment
    if appointment.status != Appointment.Status.CONFIRMED:
        return Response({"error": "New assignments require an active encounter."}, status=409)
    payload = TaskAssignSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    nurse = eligible_nurses(appointment).filter(pk=data["nurse_id"]).first()
    if nurse is None:
        return Response({"error": "Select an eligible nurse at this organization."}, status=400)
    task = CareTask.objects.create(
        appointment=appointment, organization=appointment.organization, assigned_nurse=nurse, assigned_by=context.user,
        patient_name=appointment.patient_name, task_description=data["instructions"][:255],
        instructions=data["instructions"], priority=data["priority"],
    )
    audit_encounter(request, context, AuditLog.Action.CARE_TASK_ASSIGN, "CareTask", task.pk, nurse_id=nurse.pk)
    notify(nurse.user_id, "TASK_ASSIGNED", appointment.pk, f"{task.pk}:assigned")
    return Response({"task": task_data(task)}, status=201)


@never_cache
@api_view(["PATCH"])
@permission_classes([AllowAny])
@transaction.atomic
def encounter_task_detail(request, appointment_id, task_id):
    context, error = encounter_context(request, appointment_id, doctor_only=True, lock=True)
    if error is not None:
        return error
    payload = TaskActionSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    task = encounter_tasks(context).select_for_update(of=("self",)).filter(pk=task_id).first()
    if task is None:
        return Response({"error": "Care task not found for this encounter."}, status=404)
    data = payload.validated_data
    if data["action"] == "REASSIGN":
        return reassign_task(request, context, task, data)
    if task.status != CareTask.Status.COMPLETED:
        return Response({"error": "The nurse must complete this task before review."}, status=409)
    if task.reviewed_at is not None:
        if task.review_notes == data.get("review_notes", ""):
            return Response({"task": task_data(task)})
        return Response({"error": "This task already has a recorded review."}, status=409)
    task.reviewed_at = timezone.now()
    task.reviewed_by = context.user
    task.review_notes = data.get("review_notes", "")
    task.save(update_fields=["reviewed_at", "reviewed_by", "review_notes", "updated_at"])
    audit_encounter(request, context, AuditLog.Action.CARE_TASK_REVIEW, "CareTask", task.pk)
    return Response({"task": task_data(task)})


def reassign_task(request, context, task, data):
    appointment = context.appointment
    if appointment.status != Appointment.Status.CONFIRMED or task.status == CareTask.Status.COMPLETED:
        return Response({"error": "Only unfinished tasks in an active encounter can be reassigned."}, status=409)
    nurse = eligible_nurses(appointment).filter(pk=data["nurse_id"]).first()
    if nurse is None:
        return Response({"error": "Select an eligible nurse at this organization."}, status=400)
    prior_nurse = task.assigned_nurse_id
    if prior_nurse == nurse.pk:
        if task.instructions == data.get("instructions", task.instructions) and task.priority == data.get("priority", task.priority):
            return Response({"task": task_data(task)})
        return Response({"error": "Choose another nurse to reassign this task."}, status=400)
    task.assigned_nurse = nurse
    task.assigned_by = context.user
    task.instructions = data.get("instructions", task.instructions or task.task_description)
    task.task_description = task.instructions[:255]
    task.priority = data.get("priority", task.priority)
    task.status = CareTask.Status.PENDING
    task.save(update_fields=[
        "assigned_nurse", "assigned_by", "instructions", "task_description", "priority", "status", "updated_at",
    ])
    audit_encounter(
        request, context, AuditLog.Action.CARE_TASK_REASSIGN, "CareTask", task.pk,
        previous_nurse_id=prior_nurse, nurse_id=nurse.pk,
    )
    notify(nurse.user_id, "TASK_ASSIGNED", appointment.pk, f"{task.pk}:{task.updated_at.isoformat()}")
    return Response({"task": task_data(task)})


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
@transaction.atomic
def encounter_follow_ups(request, appointment_id):
    writing = request.method == "POST"
    context, error = encounter_context(request, appointment_id, doctor_only=True, lock=writing)
    if error is not None:
        return error
    if not writing:
        rows = follow_up_rows().filter(appointment=context.appointment)
        return Response({"follow_ups": [follow_up_data(row) for row in rows]})
    payload = FollowUpWriteSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    appointment = context.appointment
    today = timezone.localdate(timezone=queue_timezone(appointment.schedule_timezone))
    if data["recommended_date"] < today:
        return Response({"error": "Choose today or a future date for this recommendation."}, status=400)
    recommendation = FollowUpRecommendation.objects.create(appointment=appointment, **data)
    audit_encounter(request, context, AuditLog.Action.FOLLOW_UP_RECOMMEND, "FollowUpRecommendation", recommendation.pk)
    notify(appointment.patient_id, "FOLLOW_UP", appointment.pk, recommendation.pk)
    return Response({"follow_up": follow_up_data(recommendation)}, status=201)


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def patient_follow_ups(request):
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    rows = follow_up_rows().filter(appointment__patient=patient)
    return Response({"follow_ups": [follow_up_data(row, include_patient=True) for row in rows]})


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
@transaction.atomic
def medication_orders(request, appointment_id):
    writing = request.method == "POST"
    context, error = encounter_context(request, appointment_id, doctor_only=writing, lock=writing)
    if error is not None:
        return error
    appointment = context.appointment
    if not writing:
        return Response({"medications": [medication_data(order) for order in encounter_medications(appointment)]})
    payload = MedicationOrderWriteSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    prescription = encounter_prescriptions(appointment).filter(pk=data["prescription_id"]).first()
    if prescription is None:
        return Response({"error": "Select a prescription issued for this encounter."}, status=404)
    index = data["medicine_index"]
    medicines = prescription.medicines
    medicine = medicines[index] if isinstance(medicines, list) and index < len(medicines) else None
    if not isinstance(medicine, dict) or not medicine.get("name") or len(str(medicine["name"])) > 240:
        return Response({"error": "Select a supported prescription item."}, status=400)
    if data["dose"] != str(medicine.get("dosage", "")).strip():
        return Response({"error": "The authorized dose must match the prescription item."}, status=400)

    order, created = MedicationOrder.objects.get_or_create(
        prescription=prescription, medicine_index=index, scheduled_at=data.get("scheduled_at"),
        defaults={"medicine_name": medicine["name"], "dose": data["dose"], "route": data["route"]},
    )
    if not created and (order.dose != data["dose"] or order.route != data["route"]):
        return Response({"error": "An order already exists for this prescribed item and scheduled time."}, status=409)
    if created:
        audit_encounter(request, context, AuditLog.Action.MEDICATION_ORDER, "MedicationOrder", order.pk)
    return Response({"medication": medication_data(order)}, status=201 if created else 200)


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
@transaction.atomic
def medication_administration(request, appointment_id, order_id):
    context, error = encounter_context(request, appointment_id, lock=True)
    if error is not None:
        return error
    for field in ("dose", "route", "scheduled_at", "medicine_index", "prescription_id"):
        if field in request.data:
            return Response({"error": "Administration cannot change the prescribed order."}, status=400)
    payload = MedicationAdministrationWriteSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    order = encounter_medications(context.appointment).select_for_update(of=("self",)).filter(pk=order_id).first()
    if order is None:
        return Response({"error": "Medication order not found for this encounter."}, status=404)
    if getattr(order, "administration", None) is not None:
        return Response({"error": "This order already has an administration record."}, status=409)
    record = MedicationAdministration.objects.create(order=order, recorded_by=context.user, **payload.validated_data)
    audit_encounter(request, context, AuditLog.Action.MEDICATION_ADMINISTER, "MedicationAdministration", record.pk)
    return Response({"administration": administration_data(record)}, status=201)


def messages_response(context, query):
    messages = encounter_messages(context, query.get("nurse_id"))
    unread = messages.filter(recipient=context.user, read_at__isnull=True).count()
    if query.get("before_id") is not None:
        messages = messages.filter(pk__lt=query["before_id"])
    messages = list(messages.select_related("sender", "nurse").order_by("-id")[:51])
    return Response({
        "messages": [message_data(row, context.user.pk) for row in reversed(messages[:50])],
        "unread_count": unread, "has_more": len(messages) > 50,
    })


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
@transaction.atomic
def clinical_messages(request, appointment_id):
    writing = request.method == "POST"
    context, error = encounter_context(request, appointment_id, lock=writing)
    if error is not None:
        return error
    serializer = ClinicalMessageWriteSerializer if writing else ClinicalMessageQuerySerializer
    payload = serializer(data=request.data if writing else request.query_params)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    if not context.is_doctor and data.get("nurse_id", context.practitioner.pk) != context.practitioner.pk:
        return Response({"error": "Message thread access is unavailable."}, status=403)
    if not writing:
        return messages_response(context, data)

    appointment = context.appointment
    if context.is_doctor:
        nurse = eligible_nurses(appointment).filter(
            pk=data.get("nurse_id"), pk__in=encounter_tasks(context).values("assigned_nurse_id"),
        ).first()
        if nurse is None:
            return Response({"error": "Choose a nurse currently assigned to this encounter."}, status=400)
        recipient = nurse.user_id
    else:
        nurse = context.practitioner
        recipient = appointment.doctor.user_id
        if (
            not appointment.doctor.is_verified or not appointment.doctor.user.is_active
            or not doctor_care_appointments(appointment.doctor).filter(pk=appointment_id).exists()
        ):
            return Response({"error": "The encounter doctor is unavailable for this message."}, status=409)
    message = EncounterMessage.objects.create(
        appointment=appointment, nurse=nurse, sender=context.user, recipient_id=recipient, body=data["body"],
    )
    notify(recipient, "CLINICAL_MESSAGE", appointment_id, message.pk)
    return Response({"message": message_data(message, context.user.pk)}, status=201)


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
@transaction.atomic
def mark_clinical_messages_read(request, appointment_id):
    context, error = encounter_context(request, appointment_id, lock=True)
    if error is not None:
        return error
    payload = ClinicalMessageReadSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    if not context.is_doctor and data.get("nurse_id", context.practitioner.pk) != context.practitioner.pk:
        return Response({"error": "Message thread access is unavailable."}, status=403)
    unread = encounter_messages(context, data.get("nurse_id")).filter(recipient=context.user, read_at__isnull=True)
    updated = unread.filter(pk__lte=data["through_id"]).update(read_at=timezone.now())
    return Response({"marked_read": updated, "unread_count": unread.count()})
