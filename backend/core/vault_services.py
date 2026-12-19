import os
import re
import unicodedata
import uuid
from typing import Any, Dict, List, Tuple

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from PIL import Image
from pypdf import PdfReader

from .models import (
    User,
    Appointment,
    Prescription,
    PatientVitals,
    ConsultationNote,
    MedicalDocument,
    DoctorAccessPermission,
)


HEALTH_VAULT_BUCKET = "health-vault"
MAX_UPLOAD_SIZE = getattr(settings, "HEALTH_VAULT_MAX_FILE_SIZE", 10 * 1024 * 1024)
MAX_IMAGE_PIXELS = 25_000_000
FILE_TYPES = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".jpg": ("image/jpeg", bytes((255, 216, 255))),
    ".jpeg": ("image/jpeg", bytes((255, 216, 255))),
    ".png": ("image/png", bytes((137, 80, 78, 71, 13, 10, 26, 10))),
}
STORAGE_PATH = re.compile(
    r"vault/(?P<owner>[0-9]{1,19}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})/"
    r"[A-Za-z0-9_-]{1,200}\.(?:pdf|jpg|jpeg|png)"
)


def safe_document_name(name):
    name = unicodedata.normalize("NFKC", name)
    stem, extension = os.path.splitext(name)
    if (
        not name or len(name) > 255 or name != name.strip()
        or not re.fullmatch(r"[\w][\w .()-]*", stem)
        or ".." in name or stem.endswith((".", " "))
        or re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", stem.split(".")[0])
        or extension.lower() not in FILE_TYPES
    ):
        return None
    return name


def validate_medical_file(uploaded_file) -> Tuple[bool, str, str, int]:
    """Validate metadata and parse the actual file using the format's reader."""
    if uploaded_file is None:
        return False, "No file provided.", "", 0
    size = uploaded_file.size
    if size > MAX_UPLOAD_SIZE:
        return False, f"File size exceeds the {MAX_UPLOAD_SIZE // (1024 * 1024)} MB limit.", "", size
    if size <= 0:
        return False, "Uploaded file is empty.", "", size

    name = uploaded_file.name or ""
    extension = os.path.splitext(name)[1].lower()
    if extension not in FILE_TYPES:
        return False, "Unsupported file extension. Allowed: .pdf, .jpg, .jpeg, .png.", "", size
    if safe_document_name(name) is None:
        return False, "Use a safe filename without path separators or control characters.", "", size
    content_type, signature = FILE_TYPES[extension]
    declared_type = (uploaded_file.content_type or "").split(";", 1)[0].strip().lower()
    try:
        uploaded_file.seek(0)
        if uploaded_file.read(len(signature)) != signature:
            return False, "File content does not match allowed signatures for its extension.", "", size
        if declared_type not in ("", "application/octet-stream", content_type):
            return False, "Declared content type does not match the file.", "", size

        uploaded_file.seek(0)
        if extension == ".pdf":
            reader = PdfReader(uploaded_file, strict=True)
            if reader.is_encrypted or len(reader.pages) == 0:
                return False, "Provide a readable, unencrypted PDF with at least one page.", "", size
        else:
            expected_format = "PNG" if extension == ".png" else "JPEG"
            with Image.open(uploaded_file, formats=[expected_format]) as image:
                if image.width * image.height > MAX_IMAGE_PIXELS or getattr(image, "n_frames", 1) != 1:
                    return False, "Image dimensions or frame count exceed the allowed limits.", "", size
                image.verify()
            uploaded_file.seek(0)
            with Image.open(uploaded_file, formats=[expected_format]) as image:
                image.load()
    except Exception:
        # Parser exceptions may contain fragments of the uploaded medical file.
        return False, "The file could not be read. Upload a valid, undamaged document.", "", size
    finally:
        uploaded_file.seek(0)
    return True, "", content_type, size


def valid_vault_storage_path(storage_path, patient=None):
    if not isinstance(storage_path, str):
        return False
    match = STORAGE_PATH.fullmatch(storage_path)
    if not match:
        return False
    return patient is None or match["owner"] in {str(patient.id), str(patient.supabase_uid)}


def generate_vault_storage_path(patient_id_or_uid: str, extension: str, *, attempt_id: uuid.UUID | None = None) -> str:
    if extension not in FILE_TYPES:
        raise ValueError("Invalid Health Vault file extension.")
    # Separate replayable attempts from legacy randomly generated object keys.
    key = f"attempt-{attempt_id.hex}" if attempt_id else uuid.uuid4().hex
    path = f"vault/{patient_id_or_uid}/{key}{extension}"
    if not valid_vault_storage_path(path):
        raise ValueError("Invalid Health Vault object key components.")
    return path


VALID_GRANT_SCOPES = {
    DoctorAccessPermission.Scope.FULL_VAULT: tuple(MedicalDocument.Category.values),
    DoctorAccessPermission.Scope.DOCUMENTS_ONLY: tuple(MedicalDocument.Category.values),
    DoctorAccessPermission.Scope.REPORTS_ONLY: (
        MedicalDocument.Category.BLOOD_TEST,
        MedicalDocument.Category.LAB_REPORT,
        MedicalDocument.Category.X_RAY,
        MedicalDocument.Category.MRI_SCAN,
        MedicalDocument.Category.CT_SCAN,
        MedicalDocument.Category.ULTRASOUND,
        MedicalDocument.Category.ECG_REPORT,
    ),
    DoctorAccessPermission.Scope.PRESCRIPTIONS_ONLY: (MedicalDocument.Category.PRESCRIPTION,),
}


def active_vault_grants(grants):
    return grants.filter(
        status=DoctorAccessPermission.Status.ACTIVE,
        revoked_at__isnull=True,
        scope__in=VALID_GRANT_SCOPES,
    ).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()))


def documents_for_grant(grant):
    return MedicalDocument.objects.filter(
        patient_id=grant.patient_id,
        is_archived=False,
        category__in=VALID_GRANT_SCOPES[grant.scope],
    )


def get_patient_timeline(patient: User, *, documents=None) -> List[Dict[str, Any]]:
    """
    Aggregates appointments, consultation notes, prescriptions, recorded vitals,
    and uploaded medical documents into a chronological timeline.
    """
    timeline: List[Dict[str, Any]] = []

    # 1. Appointments
    appts = Appointment.objects.filter(patient=patient).select_related("doctor", "doctor__user", "organization")
    for a in appts:
        timeline.append({
            "id": f"appt_{a.id}",
            "type": "APPOINTMENT",
            "date": str(a.appointment_date),
            "timestamp": f"{a.appointment_date} {a.start_time}",
            "title": f"Appointment with Dr. {a.doctor.user.get_full_name()}",
            "category": a.status,
            "provider": f"Dr. {a.doctor.user.get_full_name()} ({a.organization.name})",
            "summary": a.reason_for_visit,
            "metadata": {
                "status": a.status,
                "visit_type": a.visit_type,
                "time": f"{a.start_time} - {a.end_time}",
            },
        })

    # 2. Consultation Notes
    notes = ConsultationNote.objects.filter(patient=patient).select_related("doctor", "doctor__user", "organization")
    for n in notes:
        timeline.append({
            "id": f"note_{n.id}",
            "type": "CONSULTATION",
            "date": str(n.created_at.date()),
            "timestamp": n.created_at.isoformat(),
            "title": f"Consultation Note: {n.diagnosis}",
            "category": "Clinical Consultation",
            "provider": f"Dr. {n.doctor.user.get_full_name()} ({n.organization.name})",
            "summary": n.treatment_plan,
            "metadata": {
                "symptoms": n.symptoms,
                "diagnosis": n.diagnosis,
                "observations": n.clinical_observations,
                "follow_up_date": str(n.follow_up_date) if n.follow_up_date else None,
            },
        })

    # 3. Prescriptions
    rxs = Prescription.objects.filter(patient=patient).select_related("doctor", "doctor__user", "organization")
    for rx in rxs:
        med_summary = ", ".join([m.get("name", "") for m in rx.medicines if isinstance(m, dict)]) if isinstance(rx.medicines, list) else ""
        timeline.append({
            "id": f"rx_{rx.id}",
            "type": "PRESCRIPTION",
            "date": str(rx.prescribed_date),
            "timestamp": rx.created_at.isoformat(),
            "title": f"Digital Prescription #{rx.id}",
            "category": rx.diagnosis,
            "provider": f"Dr. {rx.doctor.user.get_full_name()} ({rx.organization.name})",
            "summary": med_summary or rx.instructions,
            "metadata": {
                "diagnosis": rx.diagnosis,
                "instructions": rx.instructions,
                "medicine_count": len(rx.medicines) if isinstance(rx.medicines, list) else 0,
            },
        })

    # 4. Patient Vitals
    vitals = PatientVitals.objects.filter(patient=patient).select_related("recorded_by", "organization")
    for v in vitals:
        staff_name = v.recorded_by.get_full_name() if v.recorded_by else "Staff"
        summary_parts = []
        if v.blood_pressure:
            summary_parts.append(f"BP: {v.blood_pressure}")
        if v.heart_rate:
            summary_parts.append(f"Pulse: {v.heart_rate} bpm")
        if v.oxygen_saturation:
            summary_parts.append(f"SpO2: {v.oxygen_saturation}%")
        timeline.append({
            "id": f"vital_{v.id}",
            "type": "VITALS",
            "date": str(v.recorded_at.date()),
            "timestamp": v.recorded_at.isoformat(),
            "title": "Vital Signs Recorded",
            "category": "Triage & Vitals",
            "provider": f"{staff_name} ({v.organization.name})",
            "summary": " • ".join(summary_parts) or "Vitals captured",
            "metadata": {
                "bp": v.blood_pressure,
                "heart_rate": v.heart_rate,
                "temp": str(v.temperature) if v.temperature else None,
                "spo2": v.oxygen_saturation,
                "weight": str(v.weight) if v.weight else None,
            },
        })

    if documents is None:
        documents = MedicalDocument.objects.filter(patient=patient, is_archived=False)
    timeline.extend(get_document_timeline(documents, include_clinical_metadata=True))
    timeline.sort(key=lambda item: item["timestamp"], reverse=True)
    return timeline


def get_document_timeline(documents, *, include_clinical_metadata=False):
    timeline = []
    for doc in documents.select_related("related_doctor__user", "related_organization"):
        timeline.append({
            "id": f"doc_{doc.id}",
            "type": "DOCUMENT",
            "date": str(doc.document_date),
            "timestamp": doc.created_at.isoformat(),
            "title": doc.title,
            "category": doc.get_category_display(),
            "metadata": {
                "file_type": doc.file_type,
                "file_size": doc.file_size,
                "document_id": doc.id,
            },
        })
        if include_clinical_metadata:
            provider = "Patient Upload"
            if doc.related_doctor:
                provider = f"Dr. {doc.related_doctor.user.get_full_name()}"
            elif doc.related_organization:
                provider = doc.related_organization.name
            timeline[-1].update(provider=provider, summary=doc.description or f"File: {doc.file_name}")

    timeline.sort(key=lambda item: item["timestamp"], reverse=True)
    return timeline


def get_patient_health_summary(patient: User, *, documents=None) -> Dict[str, Any]:
    """Generates an authorized high-level health summary for the patient."""
    total_appts = Appointment.objects.filter(patient=patient).count()
    upcoming_appt = (
        Appointment.objects.filter(
            patient=patient,
            appointment_date__gte=timezone.localdate(),
            status__in=[Appointment.Status.PENDING, Appointment.Status.CONFIRMED],
        )
        .order_by("appointment_date", "start_time")
        .first()
    )

    if documents is None:
        documents = MedicalDocument.objects.filter(patient=patient, is_archived=False)
    total_docs = documents.count()
    latest_vitals = PatientVitals.objects.filter(patient=patient).order_by("-recorded_at").first()
    latest_rx = Prescription.objects.filter(patient=patient).order_by("-created_at").first()
    latest_note = ConsultationNote.objects.filter(patient=patient).order_by("-created_at").first()

    return {
        "patient": {
            "id": patient.id,
            "name": patient.get_full_name() or patient.username,
            "email": patient.email,
        },
        "stats": {
            "total_appointments": total_appts,
            "total_documents": total_docs,
            "has_upcoming_appointment": upcoming_appt is not None,
        },
        "upcoming_appointment": {
            "id": upcoming_appt.id,
            "doctor_name": f"Dr. {upcoming_appt.doctor.user.get_full_name()}",
            "organization_name": upcoming_appt.organization.name,
            "date": str(upcoming_appt.appointment_date),
            "time": str(upcoming_appt.start_time),
            "status": upcoming_appt.status,
        } if upcoming_appt else None,
        "latest_vitals": {
            "blood_pressure": latest_vitals.blood_pressure,
            "heart_rate": latest_vitals.heart_rate,
            "temperature": str(latest_vitals.temperature) if latest_vitals and latest_vitals.temperature else None,
            "oxygen_saturation": latest_vitals.oxygen_saturation,
            "recorded_at": latest_vitals.recorded_at.strftime("%Y-%m-%d %H:%M") if latest_vitals else None,
        } if latest_vitals else None,
        "latest_prescription": {
            "id": latest_rx.id,
            "diagnosis": latest_rx.diagnosis,
            "prescribed_date": str(latest_rx.prescribed_date),
            "doctor_name": f"Dr. {latest_rx.doctor.user.get_full_name()}",
        } if latest_rx else None,
        "latest_consultation": {
            "diagnosis": latest_note.diagnosis,
            "follow_up_date": str(latest_note.follow_up_date) if latest_note and latest_note.follow_up_date else None,
            "date": str(latest_note.created_at.date()) if latest_note else None,
        } if latest_note else None,
    }
