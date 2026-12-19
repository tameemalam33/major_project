import logging
import re
from ipaddress import ip_address
from typing import Optional, Dict, Any
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from .models import (
    AuditLog,
    DoctorAccessPermission,
    HealthcareStory,
    MedicalDocument,
    User,
    Organization,
    DoctorProfile,
    Appointment,
    CareTask,
    OrganizationMembership,
)

logger = logging.getLogger(__name__)

AUDIT_NUMBER_FIELDS = {
    "patient_id", "appointment_id", "doctor_id", "medicine_count", "file_size", "bytes_streamed",
    "previous_nurse_id", "nurse_id",
}
AUDIT_ENUM_FIELDS = {
    "scope": set(DoctorAccessPermission.Scope.values),
    "category": set(MedicalDocument.Category.values) | set(HealthcareStory.Category.values),
    "status": set(HealthcareStory.Status.values),
    "previous_status": set(Appointment.Status.values),
    "queue_state": {"SCHEDULED", "CHECKED_IN", "WAITING", "VITALS_READY", "IN_CONSULTATION", "NO_SHOW"},
    "previous_queue_state": {"SCHEDULED", "CHECKED_IN", "WAITING", "VITALS_READY", "IN_CONSULTATION", "NO_SHOW"},
    "moderation_action": {"APPROVE", "REJECT", "TAKE_DOWN"},
    "outcome": {
        "unavailable", "missing", "invalid_response", "invalid_path", "conflict", "interrupted", "pending",
        "confirmed_absent", "timeout", "connect_timeout", "pool_timeout", "read_timeout", "write_timeout",
        "connection_failed", "transport_error", "provider_rate_limited", "provider_timeout",
        "provider_unavailable", "provider_rejected", "application_error", "bucket_not_private",
        "database_error", "file_io_error",
    },
    "phase": {"journal", "file_read", "storage_preflight", "storage_write", "metadata", "metadata_commit"},
    "view": {"health_vault_overview", "patient_overview"},
    "record_type": {"all_patient_clinical_records"},
    "file_type": {"application/pdf", "image/jpeg", "image/png"},
}
AUDIT_TARGETS = {
    "Appointment", "CareTask", "ConsultationNote", "DoctorAccessPermission", "HealthcareStory",
    "AppointmentFeedback", "EmergencyProfile", "FollowUpRecommendation", "MedicationAdministration", "MedicationOrder",
    "HealthTimeline", "HealthVault", "MedicalDocument", "Patient", "PatientVitals",
    "PatientComplaint", "Prescription", "VaultStorageOperation",
    "StaffShift", "StaffLeave",
    "StaffInvitation", "OrganizationMembership", "OrganizationAnnouncement",
}


def sanitize_details(details: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Keep only operational fields with known types or enumerated values."""
    if not isinstance(details, dict):
        return {}
    cleaned = {
        key: value for key, value in details.items()
        if key in AUDIT_NUMBER_FIELDS and type(value) is int and 0 <= value < 2**63
    }
    for key, allowed in AUDIT_ENUM_FIELDS.items():
        value = details.get(key)
        if isinstance(value, str) and value in allowed:
            cleaned[key] = value
    if type(details.get("accessed_by_doctor")) is bool:
        cleaned["accessed_by_doctor"] = details["accessed_by_doctor"]
    request_id = details.get("request_id")
    if isinstance(request_id, str) and re.fullmatch(r"[0-9a-f]{32}", request_id):
        cleaned["request_id"] = request_id
    return cleaned


def log_audit_event(
    action: str,
    actor: Optional[User] = None,
    organization: Optional[Organization] = None,
    target_model: str = "",
    target_id: str = "",
    request=None,
    details: Optional[Dict[str, Any]] = None,
) -> Optional[AuditLog]:
    """Append an audit event; report failures without logging exception payloads."""
    peer = None
    if request is not None:
        try:
            peer = str(ip_address(request.META.get("REMOTE_ADDR", "")))
        except ValueError:
            pass
    identity = str(target_id)
    try:
        with transaction.atomic():
            return AuditLog.objects.create(
                action=action,
                actor=actor,
                actor_role=actor.role if actor else "",
                organization=organization,
                target_model=target_model if target_model in AUDIT_TARGETS else "",
                target_id=identity if identity.isascii() and identity.isdecimal() and len(identity) < 20 else "",
                ip_address=peer,
                details=sanitize_details(details),
            )
    except Exception:
        logger.error(
            "Mediqo audit event could not be written.",
            extra={"audit_action": action if action in AuditLog.Action.values else "UNKNOWN"},
        )
        return None


CARE_APPOINTMENT_STATUSES = (Appointment.Status.CONFIRMED, Appointment.Status.COMPLETED)


def active_clinician_memberships(user, role):
    memberships = OrganizationMembership.objects.filter(
        user=user,
        user__role=role,
        user__is_active=True,
        role=role,
        is_active=True,
        organization__verification_status=Organization.VerificationStatus.APPROVED,
    )
    if role == User.Role.DOCTOR:
        return memberships.filter(user__doctor_profile__is_verified=True)
    if role == User.Role.NURSE:
        return memberships.filter(user__nurse_profile__is_verified=True)
    return memberships.none()


def doctor_appointments_in_active_organizations(doctor):
    memberships = active_clinician_memberships(doctor.user, User.Role.DOCTOR)
    return Appointment.objects.filter(
        doctor=doctor,
        organization_id__in=memberships.values("organization_id"),
    )


def doctor_care_appointments(doctor):
    """A direct confirmed or completed encounter in a currently authorized facility."""
    return doctor_appointments_in_active_organizations(doctor).filter(
        status__in=CARE_APPOINTMENT_STATUSES,
        patient__role=User.Role.PATIENT,
    )


def nurse_assigned_tasks(nurse):
    memberships = active_clinician_memberships(nurse.user, User.Role.NURSE)
    return CareTask.objects.filter(
        assigned_nurse=nurse,
        organization_id__in=memberships.values("organization_id"),
        appointment__organization_id=F("organization_id"),
        appointment__status__in=CARE_APPOINTMENT_STATUSES,
        appointment__patient__role=User.Role.PATIENT,
    ).filter(Q(department__isnull=True) | Q(department__organization_id=F("organization_id")))


def records_in_care_encounters(records, appointments, *, include_unlinked=False):
    """Match the record's patient, facility and encounter in the same authorization decision."""
    encounter = appointments.filter(
        patient_id=OuterRef("patient_id"),
        organization_id=OuterRef("organization_id"),
    )
    linked = Exists(encounter.filter(pk=OuterRef("appointment_id")))
    if include_unlinked:
        # Callers restrict unlinked legacy records to the authenticated author.
        return records.filter(Q(linked) | Q(Exists(encounter), appointment__isnull=True))
    return records.filter(linked)
