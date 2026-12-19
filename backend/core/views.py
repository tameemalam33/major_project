import logging
import re
import os
from collections.abc import Mapping
from datetime import datetime
import secrets
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Count, Prefetch, Q, Subquery
from django.http import StreamingHttpResponse
from django.utils.http import content_disposition_header
from django.utils import timezone
from django.views.decorators.cache import never_cache

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from supabase_auth.errors import AuthApiError, AuthRetryableError, AuthUnknownError

from decimal import Decimal, InvalidOperation
from django.core.validators import validate_email
from django.core.exceptions import ValidationError

from .models import (
    DoctorProfile,
    NurseProfile,
    Department,
    Organization,
    OrganizationApplication,
    OrganizationMembership,
    DoctorAvailability,
    Appointment,
    DoctorDepartment,
    Prescription,
    CareTask,
    PatientVitals,
    ConsultationNote,
    AuditLog,
    HealthcareStory,
    MedicalDocument,
    DoctorAccessPermission,
    VaultStorageOperation,
)
from .serializers import (
    PatientVitalsSerializer,
    ConsultationNoteSerializer,
    PrescriptionSerializer,
    AuditLogSerializer,
    HealthcareStorySerializer,
    PublicHealthcareStorySerializer,
    StoryWriteSerializer,
    StoryModerationSerializer,
    PublicOrganizationDetailSerializer,
    OrganizationPublicProfileSerializer,
    PublicDoctorDetailSerializer,
    MedicalDocumentSerializer,
    DoctorAccessPermissionSerializer,
    ClinicalContextSerializer,
    VitalsContextSerializer,
    ConsultationWriteSerializer,
    PrescriptionWriteSerializer,
    DoctorAccessGrantWriteSerializer,
    DocumentWriteSerializer,
)
from .vault_services import (
    FILE_TYPES,
    validate_medical_file,
    generate_vault_storage_path,
    safe_document_name,
    active_vault_grants,
    documents_for_grant,
    get_document_timeline,
    get_patient_timeline,
    get_patient_health_summary,
)
from .publishing_services import publication_error, visible_healthcare_stories
from .notifications import notify
from .supabase_client import create_supabase_client
from .vault_storage import (
    RETRY_DELAY, VaultStorageError, mark_storage_failure, open_vault_object,
    reconcile_storage_operation, upload_vault_object,
)
from .vault_upload_diagnostics import active_upload, note_upload_failure, provider_failure, trace_vault_upload, upload_stage
from .clinical_services import (
    CARE_APPOINTMENT_STATUSES,
    log_audit_event,
    active_clinician_memberships,
    doctor_appointments_in_active_organizations,
    doctor_care_appointments,
    nurse_assigned_tasks,
    records_in_care_encounters,
)
from .notifications import notify
from .queue_models import InAppNotification
from .scheduling import (
    ACTIVE_APPOINTMENTS, SchedulingError, appointment_interval, appointment_time_data, doctor_appointment_data,
    cancel_locked_appointment, lock_schedule_accounts, organization_zone, require_mutable_appointment, upcoming_filter,
)


def get_supabase_admin_client():
    return create_supabase_client(
        settings.SUPABASE_URL,
        settings.SUPABASE_SECRET_KEY,
    )

logger = logging.getLogger(__name__)
User = get_user_model()

_supabase_client = None


def get_supabase_client():
    """
    Singleton Supabase client for token validation.
    Reuses the HTTP connection pool across incoming requests.
    """
    global _supabase_client
    if _supabase_client is None:
        supabase_url = getattr(settings, "SUPABASE_URL", "")
        supabase_key = getattr(settings, "SUPABASE_PUBLISHABLE_KEY", "")

        if not supabase_url or not supabase_key:
            raise RuntimeError(
                "Supabase environment variables are not configured."
            )
        _supabase_client = create_supabase_client(supabase_url, supabase_key)
    return _supabase_client


class AuthenticationUnavailable(Exception):
    """Supabase could not confirm whether the bearer session is active."""

    def __init__(self, reason="provider_unavailable"):
        self.reason = reason
        super().__init__(reason)


def authentication_unavailable():
    return Response(
        {"error": "Authentication is temporarily unavailable. Please try again."},
        status=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


def get_supabase_user(access_token):
    """
    Validate the Supabase access token and return the authenticated user.
    Rejects missing, empty, or dummy tokens immediately before contacting Supabase.
    """
    if not access_token or str(access_token).strip() in ("", "null", "undefined"):
        return None

    client = get_supabase_client()
    try:
        response = client.auth.get_user(str(access_token).strip())
    except (AuthRetryableError, AuthUnknownError) as error:
        upstream_status = getattr(error, "status", None)
        if not upstream_status:
            upstream_status = getattr(getattr(error.__cause__, "response", None), "status_code", None)
        reason = provider_failure(error.__cause__, upstream_status)
        if reason == "invalid_response" and isinstance(error, AuthRetryableError):
            reason = "provider_unavailable"
        raise AuthenticationUnavailable(reason) from None
    except AuthApiError as error:
        if error.status == 429 or error.status >= 500:
            raise AuthenticationUnavailable(provider_failure(error, error.status)) from None
        if error.status in (400, 401, 403, 404):
            return None
        raise

    if not response or not response.user:
        return None

    return response.user


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def sync_profile(request):
    """
    Synchronize the authenticated Supabase user with Django's User model.
    The Supabase access token must be sent in the Authorization header.
    """

    # 1. Read the access token from the request
    auth_header = request.headers.get("Authorization", "")

    if not auth_header.startswith("Bearer "):
        return Response(
            {"error": "Missing Bearer access token."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    access_token = auth_header.split(" ", 1)[1].strip()

    if not access_token:
        return Response(
            {"error": "Missing access token."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    # 2. Validate the token with Supabase
    try:
        auth_user = get_supabase_user(access_token)

    except AuthenticationUnavailable:
        return authentication_unavailable()

    except RuntimeError:
        logger.exception("Supabase configuration error.")

        return Response(
            {"error": "Authentication service is not configured."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    except Exception:
        logger.warning("Supabase access-token validation failed.")

        return Response(
            {"error": "Invalid or expired access token."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    if auth_user is None:
        return Response(
            {"error": "Invalid or expired access token."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    # 3. Extract authenticated user information
    supabase_uid = str(auth_user.id)
    email = (auth_user.email or "").strip().lower()

    if not email:
        return Response(
            {"error": "The Supabase account has no email address."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    metadata = auth_user.user_metadata or {}

    full_name = str(metadata.get("full_name") or "").strip()
    phone_number = str(metadata.get("phone_number") or "").strip()

    # 4. Create or update the Django user
    try:
        with transaction.atomic():

            # First, find the user by Supabase UID
            user = User.objects.select_for_update().filter(
                supabase_uid=supabase_uid
            ).first()

            # If not found, try matching by email
            if user is None:
                email_matches = list(
                    User.objects.select_for_update().filter(email__iexact=email).order_by("pk")[:2]
                )
                if len(email_matches) > 1:
                    return Response(
                        {"error": "This email could not be linked to a Mediqo account."},
                        status=status.HTTP_409_CONFLICT,
                    )
                if email_matches:
                    user = email_matches[0]
                    if user.supabase_uid is not None and str(user.supabase_uid) != supabase_uid:
                        return Response(
                            {"error": "This email could not be linked to a Mediqo account."},
                            status=status.HTTP_409_CONFLICT,
                        )

            if user is not None and not user.is_active:
                return Response(
                    {"error": "This Mediqo account is inactive."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            # Django owns editable patient and clinician details after account linking.
            editable_roles = (User.Role.PATIENT, User.Role.DOCTOR, User.Role.NURSE)
            initialize_profile = user is None or user.supabase_uid is None or user.role not in editable_roles

            # Create a new Django user if necessary
            if user is None:
                base_username = email.split("@", 1)[0][:120] or "patient"
                username = base_username
                suffix = 1

                while User.objects.filter(username=username).exists():
                    username = f"{base_username[:110]}_{suffix}"
                    suffix += 1

                user = User(
                    username=username,
                    email=email,
                    role=User.Role.PATIENT,
                )

                user.set_unusable_password()

            # Link the Django account to Supabase
            user.supabase_uid = supabase_uid
            user.email = email

            # Update name when supplied
            if initialize_profile and full_name:
                user.first_name = full_name[:150]

            # Update phone number when supplied
            if initialize_profile and phone_number:
                user.phone_number = phone_number[:20]

            user.save()

    except IntegrityError:
        logger.exception(
            "Could not synchronize the Mediqo user profile."
        )

        return Response(
            {
                "error": (
                    "Could not synchronize the user profile. "
                    "Please retry."
                )
            },
            status=status.HTTP_409_CONFLICT,
        )

    except Exception:
        logger.exception("Unexpected error during profile synchronization.")

        return Response(
            {"error": "An unexpected profile synchronization error occurred."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    # 5. Fetch user's organization memberships
    memberships = (
        OrganizationMembership.objects.filter(
            user=user,
            is_active=True,
        )
        .select_related("organization")
        .order_by("organization__name")
    )

    memberships = list(memberships)
    departments_by_org = {}
    if memberships and user.role == User.Role.DOCTOR and hasattr(user, "doctor_profile"):
        department_rows = DoctorDepartment.objects.filter(
            doctor=user.doctor_profile, organization_id__in=[member.organization_id for member in memberships],
        ).values_list("organization_id", "department__name")
        for organization_id, department in department_rows:
            departments_by_org.setdefault(organization_id, []).append(department)

    org_list = []
    for m in memberships:
        org = m.organization
        org_list.append({
            "id": org.id,
            "name": org.name,
            "type": org.organization_type,
            "city": org.city,
            "state": org.state,
            "role": m.role,
            "verification_status": org.verification_status,
            "is_active": m.is_active,
            "departments": departments_by_org.get(org.pk, []),
        })

    # 6. Return the synchronized profile
    return Response(
        {
            "id": user.id,
            "supabase_uid": str(user.supabase_uid),
            "email": user.email,
            "full_name": user.get_full_name(),
            "phone_number": user.phone_number,
            "role": user.role,
            "organizations": org_list,
        },
        status=status.HTTP_200_OK,
    )
#public doctor directory
@api_view(["GET"])
@permission_classes([AllowAny])
def public_doctors(request):
    """
    Public directory of verified doctors belonging to
    approved hospitals or clinics.
    """

    doctors = (
        DoctorProfile.objects
        .filter(
            is_verified=True,
            user__role="DOCTOR",
            user__is_active=True,
            user__organization_memberships__is_active=True,
            user__organization_memberships__role="DOCTOR",
            user__organization_memberships__organization__verification_status="APPROVED",
        )
        .select_related("user")
        .prefetch_related(Prefetch(
            "user__organization_memberships",
            queryset=OrganizationMembership.objects.filter(
                is_active=True,
                role="DOCTOR",
                organization__verification_status="APPROVED",
            ).select_related("organization"),
            to_attr="public_doctor_memberships",
        ))
        .distinct()
    )

    # Search by doctor name or specialization
    search = request.query_params.get("search", "").strip()

    if search:
        doctors = doctors.filter(
            Q(user__first_name__icontains=search)
            | Q(user__last_name__icontains=search)
            | Q(user__username__icontains=search)
            | Q(specialization__icontains=search)
        )

    # Filter by specialization
    specialization = request.query_params.get(
        "specialization", ""
    ).strip()

    if specialization:
        doctors = doctors.filter(
            specialization__icontains=specialization
        )

    # Filter by city
    city = request.query_params.get("city", "").strip()

    if city:
        doctors = doctors.filter(
            user__organization_memberships__organization__city__icontains=city
        )

    # Filter by minimum consultation fee
    min_fee = request.query_params.get("min_fee")

    if min_fee:
        try:
            doctors = doctors.filter(
                consultation_fee__gte=float(min_fee)
            )
        except ValueError:
            return Response(
                {"error": "Invalid minimum fee."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    # Filter by maximum consultation fee
    max_fee = request.query_params.get("max_fee")

    if max_fee:
        try:
            doctors = doctors.filter(
                consultation_fee__lte=float(max_fee)
            )
        except ValueError:
            return Response(
                {"error": "Invalid maximum fee."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    results = []

    for doctor in doctors:
        user = doctor.user

        organizations = []

        for membership in user.public_doctor_memberships:
            organization = membership.organization

            organizations.append({
                "id": organization.id,
                "name": organization.name,
                "type": organization.organization_type,
                "city": organization.city,
                "state": organization.state,
            })

        results.append({
            "id": doctor.id,
            "name": user.get_full_name() or user.username,
            "specialization": doctor.specialization,
            "qualification": doctor.qualification,
            "experience_years": doctor.experience_years,
            "consultation_fee": str(doctor.consultation_fee),
            "bio": doctor.bio,
            "organizations": organizations,
        })

    return Response({
        "count": len(results),
        "results": results,
    })

#public hospital and clinic directory
@api_view(["GET"])
@permission_classes([AllowAny])
def public_hospitals(request):
    """
    Public directory of approved hospitals and clinics.
    """

    organizations = (
        Organization.objects
        .filter(
            verification_status="APPROVED"
        )
        .prefetch_related(Prefetch(
            "departments",
            queryset=Department.objects.filter(is_active=True),
            to_attr="public_departments",
        ))
        .annotate(public_doctor_count=Count(
            "memberships",
            filter=Q(
                memberships__role="DOCTOR",
                memberships__is_active=True,
                memberships__user__role="DOCTOR",
                memberships__user__is_active=True,
                memberships__user__doctor_profile__is_verified=True,
            ),
        ))
        .order_by("name")
    )

    # Search by hospital or clinic name
    search = request.query_params.get("search", "").strip()

    if search:
        organizations = organizations.filter(
            Q(name__icontains=search)
            | Q(city__icontains=search)
            | Q(state__icontains=search)
        )

    # Filter by city
    city = request.query_params.get("city", "").strip()

    if city:
        organizations = organizations.filter(
            city__icontains=city
        )

    # Filter by organization type
    organization_type = request.query_params.get(
        "type", ""
    ).strip().upper()

    if organization_type:
        if organization_type not in ["HOSPITAL", "CLINIC"]:
            return Response(
                {"error": "Type must be HOSPITAL or CLINIC."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        organizations = organizations.filter(
            organization_type=organization_type
        )

    results = []

    for organization in organizations:
        results.append({
            "id": organization.id,
            "name": organization.name,
            "type": organization.organization_type,
            "address": organization.address_line,
            "city": organization.city,
            "state": organization.state,
            "postal_code": organization.postal_code,
            "latitude": (
                str(organization.latitude)
                if organization.latitude is not None
                else None
            ),
            "longitude": (
                str(organization.longitude)
                if organization.longitude is not None
                else None
            ),
            "departments": [
                department.name
                for department in organization.public_departments
            ],
            "doctor_count": organization.public_doctor_count,
        })

    return Response({
        "count": len(results),
        "results": results,
    })




#superadmin function

def get_authenticated_superadmin(request):
    """
    Authenticate the request and allow only Super Admin users.
    """

    auth_header = request.headers.get("Authorization", "")

    if not auth_header.startswith("Bearer "):
        return None, Response(
            {"error": "Authentication required."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    access_token = auth_header.split(" ", 1)[1].strip()

    if not access_token:
        return None, Response(
            {"error": "Missing access token."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    try:
        auth_user = get_supabase_user(access_token)
    except AuthenticationUnavailable:
        return None, authentication_unavailable()
    except Exception:
        logger.warning("Super Admin authentication failed.")
        return None, Response(
            {"error": "Invalid or expired login session."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    if auth_user is None:
        return None, Response(
            {"error": "Invalid or expired login session."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    admin = User.objects.filter(
        supabase_uid=auth_user.id,
        role=User.Role.SUPER_ADMIN,
        is_active=True,
        is_staff=True,
    ).first()

    if admin is None:
        return None, Response(
            {"error": "Super Admin access denied."},
            status=status.HTTP_403_FORBIDDEN,
        )

    return admin, None


@api_view(["GET"])
def organization_dashboard_overview(request, organization_id):
    """
    Return dashboard statistics for an authenticated
    Organization Admin belonging to the requested organization.
    """

    admin, membership, error_response = (
        get_authenticated_organization_admin(
            request,
            organization_id,
        )
    )

    if error_response:
        return error_response

    organization = membership.organization

    staff = OrganizationMembership.objects.filter(
        organization=organization,
        is_active=True,
        user__is_active=True,
    ).aggregate(
        total_doctors=Count("id", filter=Q(role=User.Role.DOCTOR, user__role=User.Role.DOCTOR, user__doctor_profile__isnull=False)),
        total_nurses=Count("id", filter=Q(role=User.Role.NURSE, user__role=User.Role.NURSE, user__nurse_profile__isnull=False)),
    )

    appointments = Appointment.objects.filter(organization=organization).aggregate(
        total_appointments=Count("id"),
        **{
            f"{value.lower()}_appointments": Count("id", filter=Q(status=value))
            for value in Appointment.Status.values
        },
    )
    stories = HealthcareStory.objects.filter(organization=organization)
    publishing = stories.aggregate(
        drafts=Count("id", filter=Q(status=HealthcareStory.Status.DRAFT)),
        in_review=Count("id", filter=Q(status=HealthcareStory.Status.PENDING_REVIEW)),
        rejected=Count("id", filter=Q(status=HealthcareStory.Status.REJECTED)),
        published=Count("id", filter=Q(pk__in=visible_healthcare_stories(stories).order_by().values("pk"))),
    )

    return Response(
        {
            "organization": {
                "id": organization.id,
                "name": organization.name,
                "type": organization.organization_type,
                "email": organization.email,
                "phone_number": organization.phone_number,
                "address": organization.address_line,
                "city": organization.city,
                "state": organization.state,
                "postal_code": organization.postal_code,
                "verification_status": organization.verification_status,
            },
            "statistics": {
                "total_departments": organization.departments.filter(is_active=True).count(),
                **staff,
                **appointments,
            },
            "publishing": publishing,
        },
        status=status.HTTP_200_OK,
    )


def get_authenticated_organization_admin(request, organization_id):
    """
    Authenticate an Organization Admin and verify active
    membership in the requested organization.

    Returns (user, membership, error_response).
    """

    auth_header = request.headers.get("Authorization", "")

    if not auth_header.startswith("Bearer "):
        return None, None, Response(
            {"error": "Authentication required."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    access_token = auth_header.split(" ", 1)[1].strip()

    if not access_token:
        return None, None, Response(
            {"error": "Missing access token."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    try:
        auth_user = get_supabase_user(access_token)
    except AuthenticationUnavailable:
        return None, None, authentication_unavailable()
    except Exception:
        logger.warning("Organization Admin authentication failed.")
        return None, None, Response(
            {"error": "Invalid or expired login session."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    if auth_user is None:
        return None, None, Response(
            {"error": "Invalid or expired login session."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    user = User.objects.filter(
        supabase_uid=auth_user.id,
        role=User.Role.ORGANIZATION_ADMIN,
        is_active=True,
    ).first()

    if user is None:
        return None, None, Response(
            {"error": "Organization Admin access denied."},
            status=status.HTTP_403_FORBIDDEN,
        )

    try:
        org_id_int = int(organization_id)
    except (ValueError, TypeError):
        return None, None, Response(
            {"error": "Invalid organization ID."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    membership_any = OrganizationMembership.objects.filter(
        user=user,
        organization_id=org_id_int,
        role=OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN,
    ).select_related("organization").first()

    if membership_any is None:
        return None, None, Response(
            {"error": "You do not have access to this organization."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not membership_any.is_active:
        return None, None, Response(
            {"error": "Your administrator membership in this organization is inactive."},
            status=status.HTTP_403_FORBIDDEN,
        )

    org = membership_any.organization
    if org.verification_status == Organization.VerificationStatus.PENDING:
        return None, None, Response(
            {"error": "This organization is pending Super Admin review. Operational features are not available yet."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if org.verification_status == Organization.VerificationStatus.REJECTED:
        return None, None, Response(
            {"error": "This organization application was rejected."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if org.verification_status == Organization.VerificationStatus.SUSPENDED:
        return None, None, Response(
            {"error": "This organization is currently suspended. Operational features are disabled."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if org.verification_status != Organization.VerificationStatus.APPROVED:
        return None, None, Response(
            {"error": "This organization is not approved for operations."},
            status=status.HTTP_403_FORBIDDEN,
        )

    return user, membership_any, None


@api_view(["GET", "PATCH"])
@never_cache
def organization_public_profile(request, organization_id):
    _, membership, error = get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    if request.method == "GET":
        return Response(OrganizationPublicProfileSerializer(membership.organization).data)

    with transaction.atomic():
        organization = Organization.objects.select_for_update().get(pk=membership.organization_id)
        if organization.verification_status != Organization.VerificationStatus.APPROVED:
            return Response({"error": "Only approved organizations may update a public profile."}, status=403)
        payload = OrganizationPublicProfileSerializer(organization, data=request.data, partial=True)
        if not payload.is_valid():
            return invalid_clinical_payload(payload)
        fields = payload.validated_data
        if not fields or set(request.data) != set(fields):
            return Response({"error": "Provide supported public profile fields only."}, status=400)
        if any(abs(fields[key]) > limit for key, limit in (("latitude", 90), ("longitude", 180))
               if fields.get(key) is not None):
            return Response({"error": "Enter valid latitude and longitude coordinates."}, status=400)
        for field, value in fields.items():
            setattr(organization, field, value)
        organization.save(update_fields=[*fields, "updated_at"])

    return Response(OrganizationPublicProfileSerializer(organization).data)



# ==========================================
# ORGANIZATION DEPARTMENT MANAGEMENT
# ==========================================

@api_view(["GET", "POST"])
def organization_departments(request, organization_id):
    """
    GET: List departments belonging to the organization.
    POST: Create a new department.
    """

    admin, membership, error_response = (
        get_authenticated_organization_admin(
            request,
            organization_id,
        )
    )

    if error_response:
        return error_response

    organization = membership.organization

    if request.method == "GET":
        departments = Department.objects.filter(
            organization=organization
        ).order_by("name")

        results = [
            {
                "id": department.id,
                "name": department.name,
                "description": department.description,
                "is_active": department.is_active,
            }
            for department in departments
        ]

        return Response({
            "organization_id": organization.id,
            "organization_name": organization.name,
            "count": len(results),
            "departments": results,
        }, status=status.HTTP_200_OK)

    name = str(request.data.get("name", "")).strip()
    description = str(
        request.data.get("description", "")
    ).strip()

    if not name:
        return Response(
            {"error": "Department name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if len(name) > 120:
        return Response(
            {"error": "Department name cannot exceed 120 characters."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if Department.objects.filter(
        organization=organization,
        name__iexact=name,
    ).exists():
        return Response(
            {"error": "This department already exists."},
            status=status.HTTP_409_CONFLICT,
        )

    department = Department.objects.create(
        organization=organization,
        name=name,
        description=description,
        is_active=True,
    )

    return Response({
        "message": "Department created successfully.",
        "department": {
            "id": department.id,
            "name": department.name,
            "description": department.description,
            "is_active": department.is_active,
        },
    }, status=status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE"])
def organization_department_detail(
    request,
    organization_id,
    department_id,
):
    """
    PATCH: Update department name, description or active status.
    DELETE: Soft-deactivate the department.
    """

    admin, membership, error_response = (
        get_authenticated_organization_admin(
            request,
            organization_id,
        )
    )

    if error_response:
        return error_response

    try:
        department = Department.objects.get(
            id=department_id,
            organization=membership.organization,
        )
    except Department.DoesNotExist:
        return Response(
            {"error": "Department not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "DELETE":
        department.is_active = False
        department.save(update_fields=["is_active"])

        return Response({
            "message": "Department deactivated successfully.",
            "department_id": department.id,
            "is_active": False,
        }, status=status.HTTP_200_OK)

    if "name" in request.data:
        name = str(request.data.get("name", "")).strip()

        if not name:
            return Response(
                {"error": "Department name cannot be empty."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if len(name) > 120:
            return Response(
                {"error": "Department name cannot exceed 120 characters."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        duplicate = Department.objects.filter(
            organization=membership.organization,
            name__iexact=name,
        ).exclude(id=department.id).exists()

        if duplicate:
            return Response(
                {"error": "Another department already has this name."},
                status=status.HTTP_409_CONFLICT,
            )

        department.name = name

    if "description" in request.data:
        department.description = str(
            request.data.get("description") or ""
        ).strip()

    if "is_active" in request.data:
        if not isinstance(request.data["is_active"], bool):
            return Response(
                {"error": "is_active must be true or false."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        department.is_active = request.data["is_active"]

    department.save()

    return Response({
        "message": "Department updated successfully.",
        "department": {
            "id": department.id,
            "name": department.name,
            "description": department.description,
            "is_active": department.is_active,
        },
    }, status=status.HTTP_200_OK)



# ==========================================
# DOCTOR DASHBOARD - APPOINTMENT MANAGEMENT
# ==========================================

def get_active_local_user(request, role=None):
    """Resolve a Supabase bearer token to an active local account by UID."""
    auth_header = request.headers.get("Authorization", "")
    scheme, _, token = auth_header.partition(" ")
    if scheme != "Bearer" or not token.strip():
        return None, Response(
            {"error": "Authentication required."}, status=status.HTTP_401_UNAUTHORIZED
        )
    try:
        auth_user = get_supabase_user(token.strip())
    except AuthenticationUnavailable as error:
        note_upload_failure("auth", error.reason)
        return None, authentication_unavailable()
    except Exception:
        logger.warning("Supabase authentication failed.")
        if active_upload.get() is not None:
            note_upload_failure("auth", "application_error")
            return None, authentication_unavailable()
        auth_user = None
    if auth_user is None or not auth_user.id:
        return None, Response(
            {"error": "Invalid or expired login session."}, status=status.HTTP_401_UNAUTHORIZED
        )

    users = User.objects.filter(supabase_uid=auth_user.id, is_active=True)
    if role is not None:
        users = users.filter(role=role)
    with upload_stage("account_lookup"):
        user = users.first()
    if user is None:
        return None, Response(
            {"error": "Access denied: active account with the required role not found."},
            status=status.HTTP_403_FORBIDDEN,
        )
    return user, None


def get_authenticated_doctor(request):
    user, error_response = get_active_local_user(request, User.Role.DOCTOR)
    if error_response:
        return None, error_response
    doctor = DoctorProfile.objects.select_related("user").filter(user=user, is_verified=True).first()
    if doctor is None:
        return None, Response(
            {"error": "Verified doctor profile not found."},
            status=status.HTTP_403_FORBIDDEN,
        )
    return doctor, None


def clinician_organization(request):
    """Optional workspace context. Each caller still applies its own authorized queryset."""
    fields = request.query_params if request.method == "GET" else request.data
    if not isinstance(fields, Mapping) or "organization_id" not in fields:
        return None, None
    context = ClinicalContextSerializer(data={"organization_id": fields.get("organization_id")})
    if not context.is_valid():
        return None, invalid_clinical_payload(context)
    return context.validated_data["organization_id"], None


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def doctor_appointments(request):
    """
    Return appointments belonging only to the authenticated doctor.
    Optional query parameter: ?status=PENDING
    """

    doctor, error_response = get_authenticated_doctor(request)

    if error_response:
        return error_response

    appointments = (
        doctor_appointments_in_active_organizations(doctor)
        .select_related("organization")
        .order_by("appointment_date", "start_time")
    )
    organization_id, error = clinician_organization(request)
    if error is not None:
        return error
    if organization_id is not None:
        appointments = appointments.filter(organization_id=organization_id)

    status_filter = request.query_params.get("status", "").upper().strip()

    if status_filter:
        if status_filter not in Appointment.Status.values:
            return Response(
                {"error": "Invalid appointment status."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        appointments = appointments.filter(status=status_filter)

    results = [doctor_appointment_data(appointment) for appointment in appointments]

    return Response({
        "doctor_id": doctor.id,
        "doctor_name": (
            doctor.user.get_full_name() or doctor.user.username
        ),
        "count": len(results),
        "appointments": results,
    }, status=status.HTTP_200_OK)


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
def doctor_appointment_decision(request, appointment_id):
    """
    Allow the authenticated doctor to accept or reject
    their own pending appointment requests.
    """

    doctor, error_response = get_authenticated_doctor(request)

    if error_response:
        return error_response

    action = str(request.data.get("action", "")).upper().strip() if isinstance(request.data, Mapping) else ""

    allowed_actions = {
        "ACCEPT": Appointment.Status.CONFIRMED,
        "REJECT": Appointment.Status.REJECTED,
        "COMPLETE": Appointment.Status.COMPLETED,
        "CANCEL": Appointment.Status.CANCELLED,
    }

    if action not in allowed_actions:
        return Response(
            {"error": "Action must be ACCEPT, REJECT, COMPLETE, or CANCEL."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    organization_id, error = clinician_organization(request)
    if error is not None:
        return error
    appointments = doctor_appointments_in_active_organizations(doctor)
    if organization_id is not None:
        appointments = appointments.filter(organization_id=organization_id)
    appointments = appointments.filter(id=appointment_id)
    try:
        with transaction.atomic():
            patient_id = appointments.values_list("patient_id", flat=True).first()
            if patient_id is None:
                return Response(
                    {"error": "Appointment not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            lock_schedule_accounts(doctor.user_id, patient_id)
            appointment = appointments.select_related("organization").select_for_update(of=("self",)).first()
            if appointment is None or appointment.patient_id != patient_id:
                return Response({"error": "Appointment not found."}, status=404)

            if action in ["ACCEPT", "REJECT"] and appointment.status != Appointment.Status.PENDING:
                return Response(
                    {
                        "error": "Only pending appointments can be accepted or rejected.",
                        "current_status": appointment.status,
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            if action == "COMPLETE" and appointment.status != Appointment.Status.CONFIRMED:
                return Response(
                    {
                        "error": "Only confirmed appointments can be marked as completed.",
                        "current_status": appointment.status,
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            if action == "CANCEL" and appointment.status not in ACTIVE_APPOINTMENTS:
                return Response(
                    {
                        "error": "Only pending or confirmed appointments can be cancelled.",
                        "current_status": appointment.status,
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            kind = InAppNotification.Kind
            if action == "CANCEL":
                cancel_locked_appointment(appointment, doctor.user, [patient_id], request=request)
            else:
                if action == "COMPLETE":
                    require_mutable_appointment(appointment)
                appointment.status = allowed_actions[action]
                appointment.save(update_fields=["status", "updated_at"])
                if action == "ACCEPT":
                    notify(patient_id, kind.APPOINTMENT_CONFIRMED, appointment.pk, appointment.updated_at.isoformat())

    except SchedulingError as error:
        return Response({"error": str(error)}, status=error.status)
    except DatabaseError:
        logger.exception("Could not update doctor appointment.")
        return Response(
            {"error": "Could not update appointment. Please retry."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    messages = {
        "ACCEPT": "Appointment accepted successfully.",
        "REJECT": "Appointment rejected successfully.",
        "COMPLETE": "Appointment marked as completed.",
        "CANCEL": "Appointment cancelled successfully.",
    }

    return Response({
        "message": messages.get(action, "Appointment updated successfully."),
        "appointment": {
            "id": appointment.id,
            "status": appointment.status,
        },
    }, status=status.HTTP_200_OK)



@api_view(["POST"])
@permission_classes([AllowAny])
def register_organization(request):
    """
    Submit a hospital or clinic application for Super Admin review.
    Does not create a login account or an active organization.
    """

    data = request.data

    required_fields = [
        "organization_name",
        "organization_type",
        "registration_number",
        "organization_email",
        "organization_phone",
        "address_line",
        "city",
        "state",
        "postal_code",
        "admin_full_name",
        "admin_email",
        "admin_phone",
    ]

    missing_fields = [
        field for field in required_fields
        if not str(data.get(field, "")).strip()
    ]

    if missing_fields:
        return Response(
            {
                "error": "Please complete all required fields.",
                "missing_fields": missing_fields,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    organization_type = str(
        data["organization_type"]
    ).strip().upper()

    if organization_type not in Organization.OrganizationType.values:
        return Response(
            {"error": "Organization type must be HOSPITAL or CLINIC."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    organization_email = str(
        data["organization_email"]
    ).strip().lower()

    admin_email = str(
        data["admin_email"]
    ).strip().lower()

    registration_number = str(
        data["registration_number"]
    ).strip()

    # Validate email addresses.
    from django.core.validators import validate_email
    from django.core.exceptions import ValidationError

    try:
        validate_email(organization_email)
        validate_email(admin_email)
    except ValidationError:
        return Response(
            {"error": "Please provide valid email addresses."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Prevent duplicate organization applications.
    if OrganizationApplication.objects.filter(
        registration_number__iexact=registration_number
    ).exists() or Organization.objects.filter(
        registration_number__iexact=registration_number
    ).exists():
        return Response(
            {"error": "This organization registration number already exists."},
            status=status.HTTP_409_CONFLICT,
        )

    # Do not allow an existing patient or staff account to be
    # silently converted into an organization admin account.
    if User.objects.filter(email__iexact=admin_email).exists():
        return Response(
            {
                "error": (
                    "This admin email is already associated with a Mediqo account. "
                    "Please use a different email address."
                )
            },
            status=status.HTTP_409_CONFLICT,
        )

    try:
        application = OrganizationApplication.objects.create(
            organization_name=str(data["organization_name"]).strip(),
            organization_type=organization_type,
            registration_number=registration_number,
            organization_email=organization_email,
            organization_phone=str(data["organization_phone"]).strip(),
            address_line=str(data["address_line"]).strip(),
            city=str(data["city"]).strip(),
            state=str(data["state"]).strip(),
            postal_code=str(data["postal_code"]).strip(),
            admin_full_name=str(data["admin_full_name"]).strip(),
            admin_email=admin_email,
            admin_phone=str(data["admin_phone"]).strip(),
            verification_document_url=str(
                data.get("verification_document_url") or ""
            ).strip(),
            status=OrganizationApplication.Status.PENDING,
        )

    except IntegrityError:
        return Response(
            {"error": "An application with these details already exists."},
            status=status.HTTP_409_CONFLICT,
        )

    return Response(
        {
            "message": (
                "Organization application submitted successfully. "
                "Your application is waiting for Super Admin verification."
            ),
            "application": {
                "id": application.id,
                "organization_name": application.organization_name,
                "status": application.status,
                "submitted_at": application.created_at,
            },
        },
        status=status.HTTP_201_CREATED,
    )

@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def superadmin_organization_applications(request):
    """
    Return organization applications to authenticated Super Admins.

    Optional filter: ?status=PENDING
    """

    admin, error_response = get_authenticated_superadmin(request)

    if error_response:
        return error_response

    status_filter = request.query_params.get(
        "status", "PENDING"
    ).upper().strip()

    allowed_statuses = OrganizationApplication.Status.values

    if status_filter not in allowed_statuses:
        return Response(
            {"error": "Invalid application status."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    applications = (
        OrganizationApplication.objects
        .filter(status=status_filter)
        .select_related("reviewed_by", "organization")
        .order_by("-created_at", "-id")
    )
    applications = admin_directory_search(
        applications, request, "organization_name", "registration_number", "city", "organization_email",
    )
    page = {}
    if "page" in request.query_params:
        applications, page = admin_page(applications, request)

    results = []

    for application in applications:
        results.append({
            "id": application.id,
            "organization_name": application.organization_name,
            "organization_type": application.organization_type,
            "registration_number": application.registration_number,
            "organization_email": application.organization_email,
            "organization_phone": application.organization_phone,
            "address_line": application.address_line,
            "city": application.city,
            "state": application.state,
            "postal_code": application.postal_code,
            "admin_full_name": application.admin_full_name,
            "admin_email": application.admin_email,
            "admin_phone": application.admin_phone,
            "verification_document_url": (
                application.verification_document_url
            ),
            "status": application.status,
            "rejection_reason": application.rejection_reason,
            "reviewed_by": (
                application.reviewed_by.get_full_name()
                if application.reviewed_by else None
            ),
            "reviewed_at": (
                application.reviewed_at.isoformat()
                if application.reviewed_at else None
            ),
            "created_at": application.created_at.isoformat(),
            "organization_id": application.organization_id,
            "organization_status": application.organization.verification_status if application.organization else None,
        })

    return Response({
        "status": status_filter,
        "count": len(results),
        "applications": results,
        **page,
    }, status=status.HTTP_200_OK)

@api_view(["POST"])
def review_organization_application(request, application_id):
    # 1. Authenticate Super Admin
    admin, error_response = get_authenticated_superadmin(request)

    if error_response:
        return error_response

    # 2. Validate action
    if not isinstance(request.data, Mapping):
        return Response({"error": "Provide a review decision."}, status=400)
    action = request.data.get("action", "")
    rejection_reason = request.data.get("rejection_reason", "")
    action = action.strip().upper() if isinstance(action, str) else ""
    rejection_reason = rejection_reason.strip() if isinstance(rejection_reason, str) else ""

    if action not in ["APPROVE", "REJECT"]:
        return Response(
            {"error": "Action must be APPROVE or REJECT."},
            status=400,
        )

    if action == "REJECT" and not rejection_reason:
        return Response(
            {"error": "Please provide a rejection reason."},
            status=400,
        )
    if len(rejection_reason) > 2000:
        return Response({"error": "Review reasons are limited to 2,000 characters."}, status=400)

    try:
        with transaction.atomic():
            application = OrganizationApplication.objects.select_for_update().filter(pk=application_id).first()
            if application is None:
                return Response({"error": "Organization application not found."}, status=404)
            if application.status != OrganizationApplication.Status.PENDING:
                return Response({"error": f"Application is already {application.status.lower()}."}, status=409)

            if action == "APPROVE":

                # Prevent duplicate organization creation
                if Organization.objects.filter(
                    registration_number=application.registration_number
                ).exists():
                    return Response(
                        {"error": "An organization with this registration number already exists."},
                        status=400,
                    )

                organization = Organization.objects.create(
                    name=application.organization_name,
                    organization_type=application.organization_type,
                    registration_number=application.registration_number,
                    email=application.organization_email,
                    phone_number=application.organization_phone,
                    address_line=application.address_line,
                    city=application.city,
                    state=application.state,
                    postal_code=application.postal_code,
                    verification_status=Organization.VerificationStatus.APPROVED,
                    created_by=admin,
                )

                application.organization = organization
                application.status = OrganizationApplication.Status.APPROVED
                application.rejection_reason = ""

            else:
                application.status = OrganizationApplication.Status.REJECTED
                application.rejection_reason = rejection_reason

            application.reviewed_by = admin
            application.reviewed_at = timezone.now()
            application.save()
            record_admin_decision(
                "ORGANIZATION_APPLICATION_APPROVE" if action == "APPROVE" else "ORGANIZATION_APPLICATION_REJECT",
                admin, "OrganizationApplication", application.pk, application.organization,
            )

        return Response(
            {
                "message": (
                    "Organization application approved successfully."
                    if action == "APPROVE"
                    else "Organization application rejected successfully."
                ),
                "application_id": application.id,
                "organization_name": application.organization_name,
                "status": application.status,
                "organization_id": (
                    application.organization.id
                    if application.organization
                    else None
                ),
            },
            status=200,
        )

    except IntegrityError:
        return Response({"error": "The application conflicts with an existing organization."}, status=409)
    except DatabaseError:
        return Response(
            {"error": "Something went wrong while reviewing the application."},
            status=500,
        )

# ==========================================
# ORGANIZATION DOCTOR MANAGEMENT
# ==========================================

@api_view(["GET", "POST"])
def organization_doctors(request, organization_id):
    """
    GET: List doctors belonging to this organization.
    POST: Add a new doctor or associate an existing doctor.
    """

    admin, membership, error_response = (
        get_authenticated_organization_admin(request, organization_id)
    )

    if error_response:
        return error_response

    organization = membership.organization

    # --------------------------------------
    # GET: LIST ORGANIZATION DOCTORS
    # --------------------------------------
    if request.method == "GET":

        doctor_memberships = (
            OrganizationMembership.objects
            .filter(
                organization=organization,
                role=OrganizationMembership.MembershipRole.DOCTOR,
            )
            .select_related("user", "user__doctor_profile")
            .prefetch_related(Prefetch(
                "user__doctor_profile__department_assignments",
                queryset=DoctorDepartment.objects.filter(
                    organization=organization, department__organization=organization, department__is_active=True,
                ).select_related("department"),
                to_attr="organization_departments",
            ))
            .order_by("user__first_name")
        )

        results = []

        for doctor_membership in doctor_memberships:
            user = doctor_membership.user

            try:
                profile = user.doctor_profile
            except DoctorProfile.DoesNotExist:
                continue

            results.append({
                "id": profile.id,
                "user_id": user.id,
                "name": user.get_full_name() or user.username,
                "email": user.email,
                "phone_number": user.phone_number,
                "specialization": profile.specialization,
                "qualification": profile.qualification,
                "license_number": profile.license_number,
                "experience_years": profile.experience_years,
                "consultation_fee": str(profile.consultation_fee),
                "bio": profile.bio,
                "is_verified": profile.is_verified,
                "is_active": doctor_membership.is_active,
                "account_active": user.is_active and user.role == User.Role.DOCTOR,
                "departments": [
                    {
                        "id": assignment.department.id,
                        "name": assignment.department.name,
                    }
                    for assignment in profile.organization_departments
                ],
            })

        return Response({
            "organization_id": organization.id,
            "organization_name": organization.name,
            "count": len(results),
            "doctors": results,
        }, status=status.HTTP_200_OK)

    # --------------------------------------
    # POST: ADD DOCTOR
    # --------------------------------------

    data = request.data

    required_fields = [
        "email",
        "full_name",
        "phone_number",
        "specialization",
        "qualification",
        "license_number",
        "experience_years",
        "consultation_fee",
        "department_ids",
    ]

    missing_fields = [
        field for field in required_fields
        if field not in data or data[field] is None
        or str(data[field]).strip() == ""
    ]

    if missing_fields:
        return Response({
            "error": "Please provide all required doctor details.",
            "missing_fields": missing_fields,
        }, status=status.HTTP_400_BAD_REQUEST)

    email = str(data["email"]).strip().lower()
    full_name = str(data["full_name"]).strip()
    phone_number = str(data["phone_number"]).strip()
    specialization = str(data["specialization"]).strip()
    qualification = str(data["qualification"]).strip()
    license_number = str(data["license_number"]).strip()
    bio = str(data.get("bio") or "").strip()

    # Validate email
    try:
        validate_email(email)
    except ValidationError:
        return Response(
            {"error": "Please provide a valid email address."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if len(full_name) > 150:
        return Response(
            {"error": "Doctor name cannot exceed 150 characters."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if len(phone_number) > 20:
        return Response(
            {"error": "Phone number cannot exceed 20 characters."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not license_number:
        return Response(
            {"error": "Medical license number is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Validate experience and consultation fee
    try:
        experience_years = int(data["experience_years"])
        consultation_fee = Decimal(str(data["consultation_fee"]))

        if experience_years < 0 or experience_years > 100:
            raise ValueError

        if not consultation_fee.is_finite() or consultation_fee < 0:
            raise ValueError

    except (ValueError, TypeError, InvalidOperation):
        return Response(
            {"error": "Invalid experience or consultation fee."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Validate department IDs
    department_ids = data["department_ids"]

    if not isinstance(department_ids, list) or not department_ids:
        return Response(
            {"error": "Select at least one department."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        department_ids = list(dict.fromkeys(
            int(department_id) for department_id in department_ids
        ))
    except (ValueError, TypeError):
        return Response(
            {"error": "Department IDs must be valid numbers."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    departments = Department.objects.filter(
        organization=organization,
        id__in=department_ids,
        is_active=True,
    )

    if departments.count() != len(department_ids):
        return Response(
            {"error": "One or more departments are invalid or inactive."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Find an existing Mediqo account by email.
    existing_user = User.objects.filter(email__iexact=email).first()

    if existing_user and existing_user.role != User.Role.DOCTOR:
        return Response(
            {
                "error": (
                    "This email already belongs to another Mediqo account. "
                    "Please use a different email."
                )
            },
            status=status.HTTP_409_CONFLICT,
        )

    if existing_user and not existing_user.is_active:
        return Response(
            {"error": "This doctor account is inactive. Contact platform support."},
            status=status.HTTP_409_CONFLICT,
        )

    if existing_user and not existing_user.supabase_uid:
        return Response(
            {"error": "The existing doctor account is not linked to Supabase."},
            status=status.HTTP_409_CONFLICT,
        )

    # Check whether the license number is already used by another profile.
    existing_profile = (
        DoctorProfile.objects.filter(user=existing_user).first()
        if existing_user else None
    )

    license_owner = DoctorProfile.objects.filter(
        license_number__iexact=license_number
    ).first()

    if license_owner and (
        existing_profile is None or license_owner.id != existing_profile.id
    ):
        return Response(
            {"error": "This medical license number is already registered."},
            status=status.HTTP_409_CONFLICT,
        )

    # Split doctor's name.
    name_parts = full_name.split(maxsplit=1)
    first_name = name_parts[0]
    last_name = name_parts[1] if len(name_parts) > 1 else ""

    supabase_admin = None
    created_supabase_uid = None

    try:
        # Create a Supabase account only for a new doctor.
        if existing_user is None:
            supabase_admin = get_supabase_admin_client()

            temporary_password = secrets.token_urlsafe(32)

            created_user = supabase_admin.auth.admin.create_user({
                "email": email,
                "password": temporary_password,
                "email_confirm": True,
                "user_metadata": {
                    "full_name": full_name,
                    "phone_number": phone_number,
                    "role": "DOCTOR",
                },
            })

            if not created_user.user:
                raise Exception("Supabase doctor account creation failed.")

            created_supabase_uid = created_user.user.id

        # Create or update Django records.
        with transaction.atomic():

            if existing_user is None:
                base_username = email.split("@")[0][:140]
                username = base_username
                suffix = 1

                while User.objects.filter(username=username).exists():
                    username = f"{base_username[:130]}_{suffix}"
                    suffix += 1

                doctor_user = User.objects.create(
                    username=username,
                    email=email,
                    first_name=first_name,
                    last_name=last_name,
                    phone_number=phone_number,
                    role=User.Role.DOCTOR,
                    supabase_uid=created_supabase_uid,
                    is_active=True,
                )
                doctor_user.set_unusable_password()
                doctor_user.save(update_fields=["password"])

            else:
                doctor_user = existing_user

            # Create profile for a new doctor, or an existing doctor
            # whose account does not yet have a profile.
            if existing_profile is None:
                doctor_profile = DoctorProfile.objects.create(
                    user=doctor_user,
                    specialization=specialization,
                    qualification=qualification,
                    license_number=license_number,
                    experience_years=experience_years,
                    consultation_fee=consultation_fee,
                    bio=bio,
                    is_verified=False,
                )
            else:
                doctor_profile = existing_profile

            # Create or reactivate organization membership.
            doctor_membership, membership_created = (
                OrganizationMembership.objects.get_or_create(
                    organization=organization,
                    user=doctor_user,
                    defaults={
                        "role": OrganizationMembership.MembershipRole.DOCTOR,
                        "is_active": True,
                    },
                )
            )

            if doctor_membership.role != OrganizationMembership.MembershipRole.DOCTOR:
                raise ValueError(
                    "This account already has a different role in this organization."
                )

            if not doctor_membership.is_active:
                doctor_membership.is_active = True
                doctor_membership.save(update_fields=["is_active"])

            # Assign the doctor to the selected departments.
            for department in departments:
                DoctorDepartment.objects.get_or_create(
                    doctor=doctor_profile,
                    organization=organization,
                    department=department,
                )

    except IntegrityError:
        if created_supabase_uid and supabase_admin:
            try:
                supabase_admin.auth.admin.delete_user(
                    str(created_supabase_uid)
                )
            except Exception:
                logger.exception("Could not clean up Supabase doctor account.")

        logger.exception("Doctor creation encountered a database conflict.")

        return Response(
            {"error": "Doctor could not be added because of a database conflict."},
            status=status.HTTP_409_CONFLICT,
        )

    except Exception:
        if created_supabase_uid and supabase_admin:
            try:
                supabase_admin.auth.admin.delete_user(
                    str(created_supabase_uid)
                )
            except Exception:
                logger.exception("Could not clean up Supabase doctor account.")

        logger.exception("Doctor onboarding failed.")

        return Response(
            {"error": "Doctor onboarding failed. Check backend logs."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    setup_email_requested = request_staff_setup_email(email, supabase_admin) if created_supabase_uid else None
    return Response({
        "message": (
            "Doctor added successfully."
            if existing_user is None
            else "Existing doctor added to this organization successfully."
        ),
        "doctor": {
            "id": doctor_profile.id,
            "user_id": doctor_user.id,
            "name": doctor_user.get_full_name() or doctor_user.username,
            "email": doctor_user.email,
            "specialization": doctor_profile.specialization,
            "qualification": doctor_profile.qualification,
            "license_number": doctor_profile.license_number,
            "experience_years": doctor_profile.experience_years,
            "consultation_fee": str(doctor_profile.consultation_fee),
            "is_verified": doctor_profile.is_verified,
            "organization_id": organization.id,
            "departments": [
                {"id": department.id, "name": department.name}
                for department in departments
            ],
        },
        "account_created": existing_user is None,
        "setup_email_requested": setup_email_requested,
    }, status=status.HTTP_201_CREATED)

@api_view(["POST"])
def invite_organization_admin(request, application_id):
    admin, error_response = get_authenticated_superadmin(request)
    if error_response:
        return error_response

    admin_role = OrganizationMembership.MembershipRole.ORGANIZATION_ADMIN
    supabase_admin = None
    created_supabase_uid = None
    try:
        with transaction.atomic():
            application = OrganizationApplication.objects.select_for_update().filter(pk=application_id).first()
            if application is None:
                return Response({"error": "Application not found."}, status=404)
            if application.status != OrganizationApplication.Status.APPROVED or application.organization_id is None:
                return Response({"error": "Only approved applications can receive setup emails."}, status=400)

            organization = Organization.objects.select_for_update().filter(pk=application.organization_id).first()
            if organization is None or organization.verification_status != Organization.VerificationStatus.APPROVED:
                return Response({"error": "The organization must be approved."}, status=400)

            admin_email = application.admin_email.strip().lower()
            admin_user = User.objects.filter(email__iexact=admin_email).first()
            memberships = OrganizationMembership.objects.filter(organization=organization, role=admin_role, is_active=True)
            if admin_user is not None:
                # Retry only for the applicant's existing organization-admin binding.
                if (not admin_user.is_active or not admin_user.supabase_uid or admin_user.role != User.Role.ORGANIZATION_ADMIN
                        or not memberships.filter(user_id=admin_user.pk).exists()):
                    return Response({"error": "This email is already associated with a different account or membership."}, status=409)
            else:
                if memberships.exists():
                    return Response({"error": "This organization already has an active administrator."}, status=409)
                supabase_admin = get_supabase_admin_client()
                created_user = supabase_admin.auth.admin.create_user({
                    "email": admin_email, "password": secrets.token_urlsafe(32), "email_confirm": True,
                    "user_metadata": {"full_name": application.admin_full_name, "role": "ORGANIZATION_ADMIN", "organization_id": organization.pk},
                })
                if not created_user.user:
                    raise RuntimeError("The identity provider did not create an account.")
                created_supabase_uid = created_user.user.id

                names = application.admin_full_name.split(maxsplit=1)
                first_name = names[0] if names else ""
                last_name = names[1] if len(names) > 1 else ""
                base_username = admin_email.split("@")[0][:140]
                username, suffix = base_username, 1
                while User.objects.filter(username=username).exists():
                    username = f"{base_username[:130]}_{suffix}"
                    suffix += 1
                admin_user = User.objects.create_user(
                    username=username, email=admin_email, first_name=first_name, last_name=last_name,
                    phone_number=application.admin_phone, role=User.Role.ORGANIZATION_ADMIN,
                    supabase_uid=created_supabase_uid, is_active=True,
                )
                OrganizationMembership.objects.create(organization=organization, user=admin_user, role=admin_role, is_active=True)
                record_admin_decision("ORGANIZATION_ADMIN_PROVISION", admin, "User", admin_user.pk, organization)
    except Exception:
        if created_supabase_uid and supabase_admin is not None:
            try:
                supabase_admin.auth.admin.delete_user(str(created_supabase_uid))
            except Exception:
                logger.error("Could not clean up the organization administrator identity.")
        logger.error("Organization administrator account provisioning failed.")
        return Response({"error": "Could not provision the organization administrator account."}, status=503)

    created = created_supabase_uid is not None
    if not request_staff_setup_email(admin_email):
        return Response({
            "error": "The administrator account is ready. The setup email could not be confirmed. You can request it again.",
            "invitation_sent": False,
        }, status=503)
    return Response({
        "message": "Setup email requested for the organization administrator.",
        "admin_email": admin_email, "organization": organization.name,
        "organization_id": organization.pk, "admin_user_id": admin_user.pk,
        "membership_role": admin_role, "invitation_sent": True,
    }, status=201 if created else 200)


# ==========================================
# EDIT DOCTOR PROFILE
# ==========================================

@api_view(["PATCH"])
@transaction.atomic
def organization_doctor_detail(request, organization_id, doctor_id):

    admin, membership, error_response = (
        get_authenticated_organization_admin(
            request, organization_id
        )
    )

    if error_response:
        return error_response

    organization = membership.organization

    # Find doctor belonging to this organization
    doctor_membership = (
        OrganizationMembership.objects
        .filter(
            organization=organization,
            role=OrganizationMembership.MembershipRole.DOCTOR,
            user__doctor_profile__id=doctor_id,
        )
        .select_related("user", "user__doctor_profile")
        .first()
    )

    if doctor_membership is None:
        return Response(
            {"error": "Doctor not found in this organization."},
            status=status.HTTP_404_NOT_FOUND,
        )

    doctor_user = doctor_membership.user
    doctor_profile = DoctorProfile.objects.select_for_update().get(user=doctor_user)
    data = request.data
    if _org_staff_verified_credentials_changed(doctor_user, doctor_profile, data):
        return Response({"error": "Platform review is required before changing verified credentials."}, status=409)

    # Update doctor's name
    if "full_name" in data:
        full_name = str(data["full_name"]).strip()

        if not full_name or len(full_name) > 150:
            return Response(
                {"error": "Enter a valid doctor name."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        name_parts = full_name.split(maxsplit=1)
        doctor_user.first_name = name_parts[0]
        doctor_user.last_name = (
            name_parts[1] if len(name_parts) > 1 else ""
        )

    # Update phone number
    if "phone_number" in data:
        phone_number = str(data["phone_number"]).strip()

        if not phone_number or len(phone_number) > 20:
            return Response(
                {"error": "Enter a valid phone number."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        doctor_user.phone_number = phone_number

    # Update professional details
    if "specialization" in data:
        specialization = str(data["specialization"]).strip()

        if not specialization or len(specialization) > 120:
            return Response(
                {"error": "Enter a valid specialization."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        doctor_profile.specialization = specialization

    if "qualification" in data:
        qualification = str(data["qualification"]).strip()

        if not qualification or len(qualification) > 200:
            return Response(
                {"error": "Enter a valid qualification."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        doctor_profile.qualification = qualification

    if "license_number" in data:
        license_number = str(data["license_number"]).strip()

        if not license_number or len(license_number) > 100:
            return Response(
                {"error": "Enter a valid medical license number."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        duplicate = DoctorProfile.objects.filter(
            license_number__iexact=license_number
        ).exclude(id=doctor_profile.id).exists()

        if duplicate:
            return Response(
                {"error": "This medical license number is already registered."},
                status=status.HTTP_409_CONFLICT,
            )

        doctor_profile.license_number = license_number

    if "experience_years" in data:
        try:
            experience = int(data["experience_years"])

            if experience < 0 or experience > 100:
                raise ValueError

            doctor_profile.experience_years = experience

        except (ValueError, TypeError):
            return Response(
                {"error": "Experience must be between 0 and 100."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    if "consultation_fee" in data:
        try:
            fee = Decimal(str(data["consultation_fee"]))

            if not fee.is_finite() or fee < 0:
                raise ValueError

            doctor_profile.consultation_fee = fee

        except (ValueError, TypeError, InvalidOperation):
            return Response(
                {"error": "Enter a valid consultation fee."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    if "bio" in data:
        doctor_profile.bio = str(data["bio"]).strip()

    # Save changes
    try:
        with transaction.atomic():
            doctor_user.save()
            doctor_profile.save()

    except IntegrityError:
        logger.exception("Doctor profile update failed.")

        return Response(
            {"error": "Could not update doctor profile."},
            status=status.HTTP_409_CONFLICT,
        )

    return Response({
        "message": "Doctor profile updated successfully.",
        "doctor": {
            "id": doctor_profile.id,
            "user_id": doctor_user.id,
            "name": doctor_user.get_full_name(),
            "email": doctor_user.email,
            "phone_number": doctor_user.phone_number,
            "specialization": doctor_profile.specialization,
            "qualification": doctor_profile.qualification,
            "license_number": doctor_profile.license_number,
            "experience_years": doctor_profile.experience_years,
            "consultation_fee": str(doctor_profile.consultation_fee),
            "bio": doctor_profile.bio,
            "is_verified": doctor_profile.is_verified,
        },
    }, status=status.HTTP_200_OK)


# ==========================================
# DOCTOR DEPARTMENT ASSIGNMENT MANAGEMENT
# ==========================================

@api_view(["POST"])
def assign_doctor_departments(request, organization_id, doctor_id):
    """
    Assign one or more departments to a doctor
    within the authenticated organization.
    """

    admin, membership, error_response = (
        get_authenticated_organization_admin(
            request, organization_id
        )
    )

    if error_response:
        return error_response

    organization = membership.organization

    doctor_membership = OrganizationMembership.objects.filter(
        organization=organization,
        user__doctor_profile__id=doctor_id,
        role=OrganizationMembership.MembershipRole.DOCTOR,
        is_active=True,
    ).select_related("user", "user__doctor_profile").first()

    if doctor_membership is None:
        return Response(
            {"error": "Active doctor not found in this organization."},
            status=status.HTTP_404_NOT_FOUND,
        )

    department_ids = request.data.get("department_ids")

    if not isinstance(department_ids, list) or not department_ids:
        return Response(
            {"error": "Provide at least one department ID."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        department_ids = list(dict.fromkeys(
            int(item) for item in department_ids
        ))
    except (ValueError, TypeError):
        return Response(
            {"error": "Department IDs must be valid numbers."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    departments = Department.objects.filter(
        organization=organization,
        id__in=department_ids,
        is_active=True,
    )

    if departments.count() != len(department_ids):
        return Response(
            {"error": "One or more departments are invalid or inactive."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    doctor_profile = doctor_membership.user.doctor_profile

    created_count = 0

    with transaction.atomic():
        for department in departments:
            _, created = DoctorDepartment.objects.get_or_create(
                doctor=doctor_profile,
                organization=organization,
                department=department,
            )

            if created:
                created_count += 1

    assignments = DoctorDepartment.objects.filter(
        doctor=doctor_profile,
        organization=organization,
        department__is_active=True,
    ).select_related("department")

    return Response({
        "message": "Doctor department assignments updated successfully.",
        "doctor_id": doctor_profile.id,
        "new_assignments": created_count,
        "departments": [
            {
                "id": item.department.id,
                "name": item.department.name,
            }
            for item in assignments
        ],
    }, status=status.HTTP_200_OK)


@api_view(["DELETE"])
def remove_doctor_department(
    request, organization_id, doctor_id, department_id
):
    """
    Remove a doctor's assignment to one department.
    Does not remove the doctor from the organization.
    """

    admin, membership, error_response = (
        get_authenticated_organization_admin(
            request, organization_id
        )
    )

    if error_response:
        return error_response

    doctor_membership = OrganizationMembership.objects.filter(
        organization=membership.organization,
        user__doctor_profile__id=doctor_id,
        role=OrganizationMembership.MembershipRole.DOCTOR,
        is_active=True,
    ).select_related("user", "user__doctor_profile").first()

    if doctor_membership is None:
        return Response(
            {"error": "Active doctor not found in this organization."},
            status=status.HTTP_404_NOT_FOUND,
        )

    assignment = DoctorDepartment.objects.filter(
        doctor=doctor_membership.user.doctor_profile,
        organization=membership.organization,
        department_id=department_id,
    ).select_related("department").first()

    if assignment is None:
        return Response(
            {"error": "Doctor is not assigned to this department."},
            status=status.HTTP_404_NOT_FOUND,
        )

    department_name = assignment.department.name
    assignment.delete()

    return Response({
        "message": "Doctor removed from department successfully.",
        "doctor_id": doctor_id,
        "department_id": department_id,
        "department_name": department_name,
    }, status=status.HTTP_200_OK)

# ==========================================
# DOCTOR MEMBERSHIP STATUS MANAGEMENT
# ==========================================

@api_view(["PATCH"])
def organization_doctor_status(request, organization_id, doctor_id):
    """
    Activate or deactivate a doctor's membership
    in a specific organization.
    """

    admin, membership, error_response = (
        get_authenticated_organization_admin(
            request, organization_id
        )
    )

    if error_response:
        return error_response

    staff_scope = OrganizationMembership.objects.filter(
        organization=membership.organization,
        user__doctor_profile__id=doctor_id,
        role=OrganizationMembership.MembershipRole.DOCTOR,
    )
    doctor_membership, error = _change_organization_staff_status(request, admin, staff_scope, organization_id, "Doctor")
    if error is not None:
        return error
    is_active = doctor_membership.is_active

    return Response({
        "message": (
            "Doctor membership activated successfully."
            if is_active
            else "Doctor membership deactivated successfully."
        ),
        "doctor_id": doctor_id,
        "user_id": doctor_membership.user.id,
        "organization_id": organization_id,
        "is_active": doctor_membership.is_active,
    }, status=status.HTTP_200_OK)



# ==========================================
# ORGANIZATION NURSE MANAGEMENT
# ==========================================

@api_view(["GET", "POST"])
def organization_nurses(request, organization_id):

    admin, membership, error_response = (
        get_authenticated_organization_admin(
            request, organization_id
        )
    )

    if error_response:
        return error_response

    organization = membership.organization

    # GET: LIST NURSES
    if request.method == "GET":

        nurse_memberships = OrganizationMembership.objects.filter(
            organization=organization,
            role=OrganizationMembership.MembershipRole.NURSE,
        ).select_related("user", "user__nurse_profile").order_by("-joined_at")

        nurses = []

        for item in nurse_memberships:
            nurse = getattr(item.user, "nurse_profile", None)

            if not nurse:
                continue

            nurses.append({
                "id": nurse.id,
                "user_id": item.user.id,
                "name": item.user.get_full_name(),
                "email": item.user.email,
                "phone_number": item.user.phone_number,
                "qualification": nurse.qualification,
                "license_number": nurse.license_number,
                "experience_years": nurse.experience_years,
                "is_verified": nurse.is_verified,
                "is_active": item.is_active,
                "account_active": item.user.is_active and item.user.role == User.Role.NURSE,
            })

        return Response({
            "organization_id": organization.id,
            "organization_name": organization.name,
            "count": len(nurses),
            "nurses": nurses,
        }, status=status.HTTP_200_OK)

    # POST: CREATE OR ADD EXISTING NURSE
    data = request.data

    full_name = str(data.get("full_name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    phone_number = str(data.get("phone_number", "")).strip()
    qualification = str(data.get("qualification", "")).strip()
    license_number = str(data.get("license_number", "")).strip()
    experience_years = data.get("experience_years")

    required_fields = {
        "full_name": full_name,
        "email": email,
        "phone_number": phone_number,
        "qualification": qualification,
        "license_number": license_number,
        "experience_years": experience_years,
    }

    missing = [
        field for field, value in required_fields.items()
        if value is None or value == ""
    ]

    if missing:
        return Response({
            "error": "Missing required fields.",
            "fields": missing,
        }, status=status.HTTP_400_BAD_REQUEST)

    try:
        validate_email(email)
        experience_years = int(experience_years)

        if experience_years < 0:
            raise ValueError

    except (ValidationError, ValueError, TypeError):
        return Response({
            "error": "Provide a valid email and non-negative experience."
        }, status=status.HTTP_400_BAD_REQUEST)

    if User.objects.filter(
        email__iexact=email
    ).exclude(role=User.Role.NURSE).exists():
        return Response({
            "error": "This email already belongs to another user role."
        }, status=status.HTTP_409_CONFLICT)

    if NurseProfile.objects.filter(
        license_number__iexact=license_number
    ).exists():
        return Response({
            "error": "This nursing license number is already registered."
        }, status=status.HTTP_409_CONFLICT)

    existing_user = User.objects.filter(email__iexact=email).first()

    if existing_user:
        if not existing_user.is_active:
            return Response({
                "error": "This nurse account is inactive."
            }, status=status.HTTP_400_BAD_REQUEST)

        if not existing_user.supabase_uid:
            return Response({
                "error": "Nurse account is not linked to Supabase."
            }, status=status.HTTP_400_BAD_REQUEST)

        if hasattr(existing_user, "nurse_profile"):
            return Response({
                "error": "Nurse profile already exists. Use the existing profile."
            }, status=status.HTTP_409_CONFLICT)

        with transaction.atomic():
            existing_user.first_name = full_name.split()[0]
            existing_user.last_name = " ".join(full_name.split()[1:])
            existing_user.phone_number = phone_number
            existing_user.role = User.Role.NURSE
            existing_user.save()

            nurse = NurseProfile.objects.create(
                user=existing_user,
                qualification=qualification,
                license_number=license_number,
                experience_years=experience_years,
                is_verified=False,
            )

            OrganizationMembership.objects.create(
                organization=organization,
                user=existing_user,
                role=OrganizationMembership.MembershipRole.NURSE,
            )

        return Response({
            "message": "Existing nurse added to organization successfully.",
            "account_created": False,
            "nurse": {
                "id": nurse.id,
                "user_id": existing_user.id,
                "name": existing_user.get_full_name(),
                "email": existing_user.email,
                "is_verified": nurse.is_verified,
            },
        }, status=status.HTTP_201_CREATED)

    # CREATE NEW SUPABASE ACCOUNT
    supabase = get_supabase_admin_client()

    try:
        auth_response = supabase.auth.admin.create_user({
            "email": email,
            "password": secrets.token_urlsafe(32),
            "email_confirm": True,
            "user_metadata": {
                "full_name": full_name,
                "role": "NURSE",
            },
        })

        supabase_user = auth_response.user

        if not supabase_user:
            raise ValueError("Supabase account creation failed.")

        supabase_uid = supabase_user.id

        with transaction.atomic():
            user = User.objects.create(
                username=email,
                email=email,
                first_name=full_name.split()[0],
                last_name=" ".join(full_name.split()[1:]),
                phone_number=phone_number,
                role=User.Role.NURSE,
                supabase_uid=supabase_uid,
                is_active=True,
            )
            user.set_unusable_password()
            user.save()

            nurse = NurseProfile.objects.create(
                user=user,
                qualification=qualification,
                license_number=license_number,
                experience_years=experience_years,
                is_verified=False,
            )

            OrganizationMembership.objects.create(
                organization=organization,
                user=user,
                role=OrganizationMembership.MembershipRole.NURSE,
            )

    except Exception:
        if "supabase_uid" in locals():
            try:
                supabase.auth.admin.delete_user(supabase_uid)
            except Exception:
                pass

        return Response({
            "error": "Unable to create nurse account.",
        }, status=status.HTTP_502_BAD_GATEWAY)

    return Response({
        "message": "Nurse created successfully.",
        "account_created": True,
        "setup_email_requested": request_staff_setup_email(email, supabase),
        "nurse": {
            "id": nurse.id,
            "user_id": user.id,
            "name": user.get_full_name(),
            "email": user.email,
            "qualification": nurse.qualification,
            "license_number": nurse.license_number,
            "experience_years": nurse.experience_years,
            "is_verified": nurse.is_verified,
        },
    }, status=status.HTTP_201_CREATED)

# ==========================================
# EDIT NURSE PROFILE
# ==========================================

@api_view(["PATCH"])
@transaction.atomic
def organization_nurse_detail(request, organization_id, nurse_id):

    admin, membership, error_response = (
        get_authenticated_organization_admin(
            request, organization_id
        )
    )

    if error_response:
        return error_response

    nurse_membership = OrganizationMembership.objects.filter(
        organization=membership.organization,
        user__nurse_profile__id=nurse_id,
        role=OrganizationMembership.MembershipRole.NURSE,
        is_active=True,
    ).select_related("user", "user__nurse_profile").first()

    if nurse_membership is None:
        return Response(
            {"error": "Active nurse not found in this organization."},
            status=status.HTTP_404_NOT_FOUND,
        )

    user = nurse_membership.user
    nurse = NurseProfile.objects.select_for_update().get(user=user)
    data = request.data
    if _org_staff_verified_credentials_changed(user, nurse, data):
        return Response({"error": "Platform review is required before changing verified credentials."}, status=409)

    # Update name
    if "full_name" in data:
        full_name = str(data["full_name"]).strip()

        if not full_name:
            return Response(
                {"error": "Name cannot be empty."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        name_parts = full_name.split()
        user.first_name = name_parts[0]
        user.last_name = " ".join(name_parts[1:])

    # Update phone
    if "phone_number" in data:
        phone = str(data["phone_number"]).strip()

        if not phone:
            return Response(
                {"error": "Phone number cannot be empty."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.phone_number = phone

    # Update qualification
    if "qualification" in data:
        qualification = str(data["qualification"]).strip()

        if not qualification:
            return Response(
                {"error": "Qualification cannot be empty."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        nurse.qualification = qualification

    # Update license
    if "license_number" in data:
        license_number = str(data["license_number"]).strip()

        if not license_number:
            return Response(
                {"error": "License number cannot be empty."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if NurseProfile.objects.filter(
            license_number__iexact=license_number
        ).exclude(id=nurse.id).exists():
            return Response(
                {"error": "This license number is already registered."},
                status=status.HTTP_409_CONFLICT,
            )

        nurse.license_number = license_number

    # Update experience
    if "experience_years" in data:
        try:
            experience = int(data["experience_years"])

            if experience < 0:
                raise ValueError

            nurse.experience_years = experience

        except (ValueError, TypeError):
            return Response(
                {"error": "Experience must be a non-negative number."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    with transaction.atomic():
        user.save()
        nurse.save()

    return Response({
        "message": "Nurse profile updated successfully.",
        "nurse": {
            "id": nurse.id,
            "user_id": user.id,
            "name": user.get_full_name(),
            "email": user.email,
            "phone_number": user.phone_number,
            "qualification": nurse.qualification,
            "license_number": nurse.license_number,
            "experience_years": nurse.experience_years,
            "is_verified": nurse.is_verified,
        },
    }, status=status.HTTP_200_OK)


# ==========================================
# NURSE MEMBERSHIP STATUS MANAGEMENT
# ==========================================

@api_view(["PATCH"])
def organization_nurse_status(request, organization_id, nurse_id):

    admin, membership, error_response = (
        get_authenticated_organization_admin(
            request, organization_id
        )
    )

    if error_response:
        return error_response

    staff_scope = OrganizationMembership.objects.filter(
        organization=membership.organization,
        user__nurse_profile__id=nurse_id,
        role=OrganizationMembership.MembershipRole.NURSE,
    )
    nurse_membership, error = _change_organization_staff_status(request, admin, staff_scope, organization_id, "Nurse")
    if error is not None:
        return error
    is_active = nurse_membership.is_active

    return Response({
        "message": (
            "Nurse membership activated successfully."
            if is_active
            else "Nurse membership deactivated successfully."
        ),
        "nurse_id": nurse_id,
        "user_id": nurse_membership.user.id,
        "organization_id": organization_id,
        "is_active": nurse_membership.is_active,
    }, status=status.HTTP_200_OK)


def _change_organization_staff_status(request, actor, staff_scope, organization_id, label):
    from .organization_operations_services import active_membership, lock_approved_organization, set_staff_membership_active

    staff_id = staff_scope.values_list("user_id", flat=True).first()
    not_found = Response({"error": f"{label} not found in this organization."}, status=404)
    if staff_id is None:
        return None, not_found
    active = request.data.get("is_active")
    if not isinstance(active, bool):
        return None, Response({"error": "is_active must be true or false."}, status=400)
    with transaction.atomic():
        lock_schedule_accounts(actor.pk, staff_id)
        organization = lock_approved_organization(organization_id)
        if organization is None or not active_membership(organization_id, actor).exists():
            return None, Response({"error": "Organization access denied."}, status=403)
        member = staff_scope.select_related("user").first()
        if member is None:
            return None, not_found
        if active and (not member.user.is_active or member.user.role != member.role):
            return None, Response({"error": f"This {label.lower()} account is not active."}, status=409)
        set_staff_membership_active(member, active)
        log_audit_event(
            AuditLog.Action.STAFF_MEMBERSHIP_CHANGE, actor=actor, organization=organization,
            target_model="OrganizationMembership", target_id=member.pk, request=request,
        )
    return member, None


# ==========================================
# ORGANIZATION APPOINTMENT MANAGEMENT
# ==========================================

def _org_staff_verified_credentials_changed(user, profile, data):
    credentials = {
        "full_name": user.get_full_name(), "qualification": profile.qualification, "license_number": profile.license_number,
    }
    if isinstance(profile, DoctorProfile):
        credentials["specialization"] = profile.specialization
    return profile.is_verified and any(key in data and str(data[key]).strip() != value for key, value in credentials.items())


@api_view(["GET"])
@never_cache
def organization_appointments(request, organization_id):

    admin, membership, error_response = (
        get_authenticated_organization_admin(
            request, organization_id
        )
    )

    if error_response:
        return error_response

    organization = membership.organization

    appointments = Appointment.objects.filter(
        organization=organization
    ).select_related(
        "patient",
        "doctor",
        "doctor__user",
    ).only(
        "id", "patient_name", "patient__id", "patient__first_name", "patient__last_name",
        "doctor__id", "doctor__specialization", "doctor__user__first_name", "doctor__user__last_name",
        "doctor__user__username", "appointment_date", "start_time", "end_time", "visit_type", "status", "created_at",
        "schedule_timezone", "scheduled_start", "scheduled_end",
    ).order_by("-appointment_date", "-start_time", "-id")

    operations_view = request.query_params.get("view") == "operations"

    # Filter by status
    appointment_status = request.query_params.get("status")

    if appointment_status:
        valid_statuses = [
            choice[0] for choice in Appointment.Status.choices
        ]

        if appointment_status not in valid_statuses:
            return Response(
                {"error": "Invalid appointment status."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        appointments = appointments.filter(
            status=appointment_status
        )

    # Filter by date
    appointment_date = request.query_params.get("date")

    if appointment_date:
        try:
            datetime.strptime(appointment_date, "%Y-%m-%d")
        except ValueError:
            return Response(
                {"error": "Date must use YYYY-MM-DD format."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        appointments = appointments.filter(
            appointment_date=appointment_date
        )

    # Filter by doctor
    doctor_id = request.query_params.get("doctor_id")

    if doctor_id:
        if not doctor_id.isdigit():
            return Response(
                {"error": "Doctor ID must be a valid number."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        appointments = appointments.filter(
            doctor_id=doctor_id
        )

    pagination = {}
    if operations_view:
        query = request.query_params.get("search", "").strip()
        if len(query) > 120:
            return Response({"error": "Enter a shorter appointment search."}, status=400)
        if query:
            patient_name = Q(patient_name__icontains=query)
            fallback_patient = Q(patient_name="") & _appointment_person_search("patient", query)
            appointments = appointments.filter(patient_name | fallback_patient | _appointment_person_search("doctor__user", query))
        page = request.query_params.get("page", "1")
        if not page.isascii() or not page.isdigit() or len(page) > 7 or int(page) < 1:
            return Response({"error": "Enter a valid appointment page."}, status=400)
        page = int(page)
        page_size = 30
        total = appointments.count()
        start = (page - 1) * page_size
        appointments = appointments[start:start + page_size]
        pagination = {"page": page, "total": total, "has_next": start + page_size < total}

    results = []

    for appointment in appointments:
        doctor = appointment.doctor
        patient = appointment.patient

        results.append({
            "id": appointment.id,
            "patient": {
                "name": appointment.patient_name or patient.get_full_name() or "Patient",
            },
            "doctor": {
                "id": doctor.id,
                "name": doctor.user.get_full_name() or doctor.user.username,
                "specialization": doctor.specialization,
            },
            "appointment_date": str(appointment.appointment_date),
            "start_time": str(appointment.start_time),
            "end_time": str(appointment.end_time),
            "visit_type": appointment.visit_type,
            "status": appointment.status,
            **appointment_time_data(appointment),
            **({} if operations_view else {"created_at": appointment.created_at}),
        })

    return Response({
        "organization_id": organization.id,
        "organization_name": organization.name,
        "count": len(results),
        "appointments": results,
        **pagination,
    }, status=status.HTTP_200_OK)


def _appointment_person_search(prefix, query):
    search = Q(**{f"{prefix}__username__icontains": query})
    name = Q()
    for part in query.split():
        name &= Q(**{f"{prefix}__first_name__icontains": part}) | Q(**{f"{prefix}__last_name__icontains": part})
    return search | name


# ==========================================
# DOCTOR ACCOUNT ACTIVATION LINK
# ==========================================

def request_staff_setup_email(email, client=None):
    try:
        client = client if client is not None else get_supabase_admin_client()
        client.auth.reset_password_for_email(
            email, {"redirect_to": os.getenv("FRONTEND_INVITE_REDIRECT_URL", "http://localhost:5173/")},
        )
        return True
    except Exception:
        logger.warning("Supabase did not confirm an account setup email request.")
        return False


def _request_organization_staff_setup_email(request, organization_id, profile_id, role):
    _, organization_membership, error = get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    member = OrganizationMembership.objects.filter(
        organization=organization_membership.organization, role=role, is_active=True,
        user__role=role, user__is_active=True,
        **{f"user__{role.lower()}_profile__id": profile_id},
    ).select_related("user").first()
    if member is None:
        return Response({"error": "Active clinician membership not found."}, status=404)
    if not member.user.supabase_uid or not member.user.email:
        return Response({"error": "This clinician has no linked account email."}, status=409)
    if not request_staff_setup_email(member.user.email):
        return Response({"error": "The setup email request could not be confirmed. Try again later."}, status=502)
    return Response({"message": "Account setup email requested for the clinician."})


@api_view(["POST"])
def regenerate_doctor_activation_link(request, organization_id, doctor_id):
    return _request_organization_staff_setup_email(request, organization_id, doctor_id, User.Role.DOCTOR)


@api_view(["POST"])
def request_nurse_setup_email(request, organization_id, nurse_id):
    return _request_organization_staff_setup_email(request, organization_id, nurse_id, User.Role.NURSE)



# ==========================================
# DOCTOR DASHBOARD & SELF-SERVICE MANAGEMENT
# ==========================================

@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def doctor_overview(request):
    """Return overview statistics and today's schedule for authenticated doctor."""
    doctor, error_response = get_authenticated_doctor(request)
    if error_response:
        return error_response

    now = timezone.now()
    today = timezone.localdate(now)
    schedule_timezone = None
    appointments = doctor_appointments_in_active_organizations(doctor)
    organization_id, error = clinician_organization(request)
    if error is not None:
        return error
    availability = DoctorAvailability.objects.filter(
        doctor=doctor, is_active=True,
        organization_id__in=active_clinician_memberships(doctor.user, User.Role.DOCTOR).values("organization_id"),
    )
    if organization_id is not None:
        appointments = appointments.filter(organization_id=organization_id)
        availability = availability.filter(organization_id=organization_id)
        membership = active_clinician_memberships(doctor.user, User.Role.DOCTOR).filter(
            organization_id=organization_id,
        ).select_related("organization").first()
        if membership is not None:
            try:
                zone = organization_zone(membership.organization)
            except SchedulingError as error:
                return Response({"error": str(error)}, status=error.status)
            schedule_timezone = zone.key
            today = now.astimezone(zone).date()
    stats = appointments.aggregate(
        total_appointments=Count("pk"), today_appointments=Count("pk", filter=Q(appointment_date=today)),
        pending_appointments=Count("pk", filter=Q(status=Appointment.Status.PENDING)),
        completed_appointments=Count("pk", filter=Q(status=Appointment.Status.COMPLETED)),
        upcoming_consultations=Count("pk", filter=upcoming_filter(now) & Q(status=Appointment.Status.CONFIRMED)),
    )
    stats["availability_status"] = availability.exists()

    today_list = (
        appointments.filter(appointment_date=today)
        .select_related("organization")
        .order_by("start_time")
    )

    today_results = []
    for app in today_list:
        today_results.append({
            "id": app.id,
            "patient_id": app.patient_id,
            "patient_name": app.patient_name,
            "patient_age": app.patient_age,
            "patient_gender": app.patient_gender,
            "patient_phone": app.patient_phone,
            "start_time": app.start_time.strftime("%H:%M"),
            "end_time": app.end_time.strftime("%H:%M"),
            "visit_type": app.visit_type,
            "status": app.status,
            "reason_for_visit": app.reason_for_visit,
            "existing_conditions": app.existing_conditions,
            "home_address": app.home_address if app.visit_type == Appointment.VisitType.HOME else "",
            "organization_name": app.organization.name,
            "organization_id": app.organization.id,
            **appointment_time_data(app),
        })

    response = {
        "doctor": {
            "id": doctor.id,
            "name": doctor.user.get_full_name() or doctor.user.username,
            "specialization": doctor.specialization,
            "is_verified": doctor.is_verified,
        },
        "stats": stats,
        "today_appointments": today_results,
        "timezone": schedule_timezone,
    }
    if request.query_params.get("include") == "activity":
        encounters = appointments.filter(status__in=CARE_APPOINTMENT_STATUSES, patient__role=User.Role.PATIENT)
        activity = []
        for model, kind in ((ConsultationNote, "CONSULTATION"), (Prescription, "PRESCRIPTION")):
            items = records_in_care_encounters(model.objects.filter(doctor=doctor), encounters).order_by("-created_at", "-pk")
            for item in items.values("id", "appointment_id", "patient_id", "created_at", "appointment__patient_name")[:4]:
                item["kind"] = kind
                item["patient_name"] = item.pop("appointment__patient_name")
                activity.append(item)
        response["recent_activity"] = sorted(activity, key=lambda item: item["created_at"], reverse=True)[:4]
    return Response(response)


@api_view(["GET", "PATCH"])
@permission_classes([AllowAny])
def doctor_profile(request):
    """Retrieve or update profile details for the authenticated doctor."""
    doctor, error_response = get_authenticated_doctor(request)
    if error_response:
        return error_response

    if request.method == "GET":
        memberships = (
            OrganizationMembership.objects
            .filter(
                user=doctor.user,
                role=OrganizationMembership.MembershipRole.DOCTOR,
                is_active=True,
            )
            .select_related("organization")
        )

        orgs_data = []
        for m in memberships:
            orgs_data.append({
                "id": m.organization.id,
                "name": m.organization.name,
                "type": m.organization.organization_type,
                "city": m.organization.city,
                "state": m.organization.state,
                "verification_status": m.organization.verification_status,
            })

        dept_assignments = (
            DoctorDepartment.objects
            .filter(doctor=doctor)
            .select_related("department", "organization")
        )

        depts_data = []
        for d in dept_assignments:
            depts_data.append({
                "id": d.department.id,
                "name": d.department.name,
                "organization_id": d.organization.id,
                "organization_name": d.organization.name,
            })

        return Response({
            "id": doctor.id,
            "user_id": doctor.user.id,
            "full_name": doctor.user.get_full_name() or doctor.user.username,
            "email": doctor.user.email,
            "phone_number": doctor.user.phone_number,
            "specialization": doctor.specialization,
            "qualification": doctor.qualification,
            "license_number": doctor.license_number,
            "experience_years": doctor.experience_years,
            "consultation_fee": str(doctor.consultation_fee),
            "bio": doctor.bio,
            "profile_picture_url": doctor.profile_picture_url,
            "is_verified": doctor.is_verified,
            "assigned_organizations": orgs_data,
            "assigned_departments": depts_data,
        }, status=status.HTTP_200_OK)

    # PATCH
    data = request.data
    user = doctor.user

    if "license_number" in data:
        return Response(
            {"error": "Medical license number cannot be modified directly."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if "is_verified" in data:
        return Response(
            {"error": "Verification status cannot be self-modified."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if "bio" in data:
        doctor.bio = str(data["bio"]).strip()

    if "experience_years" in data:
        try:
            exp = int(data["experience_years"])
            if exp < 0 or exp > 70:
                raise ValueError
            doctor.experience_years = exp
        except (ValueError, TypeError):
            return Response(
                {"error": "Experience must be a valid number of years between 0 and 70."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    if "consultation_fee" in data:
        try:
            fee = Decimal(str(data["consultation_fee"]).strip())
            if fee < 0:
                raise InvalidOperation
            doctor.consultation_fee = fee
        except (InvalidOperation, TypeError, ValueError):
            return Response(
                {"error": "Consultation fee must be a valid positive amount."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    if "phone_number" in data:
        user.phone_number = str(data["phone_number"]).strip()
        user.save(update_fields=["phone_number"])

    if "full_name" in data:
        name_parts = str(data["full_name"]).strip().split(" ", 1)
        user.first_name = name_parts[0]
        user.last_name = name_parts[1] if len(name_parts) > 1 else ""
        user.save(update_fields=["first_name", "last_name"])

    doctor.save()

    return Response({
        "message": "Doctor profile updated successfully.",
        "profile": {
            "id": doctor.id,
            "full_name": user.get_full_name() or user.username,
            "email": user.email,
            "phone_number": user.phone_number,
            "specialization": doctor.specialization,
            "qualification": doctor.qualification,
            "license_number": doctor.license_number,
            "experience_years": doctor.experience_years,
            "consultation_fee": str(doctor.consultation_fee),
            "bio": doctor.bio,
            "is_verified": doctor.is_verified,
        }
    }, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([AllowAny])
def doctor_organizations(request):
    """List approved organizations where doctor holds an active membership."""
    doctor, error_response = get_authenticated_doctor(request)
    if error_response:
        return error_response

    memberships = (
        OrganizationMembership.objects
        .filter(
            user=doctor.user,
            role=OrganizationMembership.MembershipRole.DOCTOR,
            is_active=True,
            organization__verification_status=Organization.VerificationStatus.APPROVED,
        )
        .select_related("organization")
    )

    results = []
    for m in memberships:
        org = m.organization
        results.append({
            "id": org.id,
            "name": org.name,
            "type": org.organization_type,
            "city": org.city,
            "state": org.state,
            "address": org.address_line,
        })

    return Response({
        "doctor_id": doctor.id,
        "count": len(results),
        "organizations": results,
    }, status=status.HTTP_200_OK)


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def doctor_patients(request):
    """List patients who have appointments with the authenticated doctor."""
    doctor, error_response = get_authenticated_doctor(request)
    if error_response:
        return error_response

    appointments = (
        doctor_care_appointments(doctor)
        .select_related("organization")
        .order_by("-appointment_date", "-start_time")
    )
    organization_id, error = clinician_organization(request)
    if error is not None:
        return error
    if organization_id is not None:
        appointments = appointments.filter(organization_id=organization_id)

    patients_map = {}
    for app in appointments:
        pid = app.patient_id
        if pid not in patients_map:
            patients_map[pid] = {
                "patient_id": pid,
                "name": app.patient_name,
                "age": app.patient_age,
                "gender": app.patient_gender,
                "phone": app.patient_phone,
                "existing_conditions": app.existing_conditions,
                "total_visits": 0,
                "last_visit_date": str(app.appointment_date),
                "last_visit_status": app.status,
                "appointments": [],
            }
        patients_map[pid]["total_visits"] += 1
        patients_map[pid]["appointments"].append({
            "id": app.id,
            "date": str(app.appointment_date),
            "time": app.start_time.strftime("%H:%M"),
            "visit_type": app.visit_type,
            "status": app.status,
            "reason": app.reason_for_visit,
            "organization_name": app.organization.name,
            "organization_id": app.organization_id,
        })

    return Response({
        "doctor_id": doctor.id,
        "count": len(patients_map),
        "patients": list(patients_map.values()),
    }, status=status.HTTP_200_OK)


# ==========================================
# PATIENT PORTAL MANAGEMENT & APPOINTMENTS
# ==========================================

def get_authenticated_patient(request):
    return get_active_local_user(request, User.Role.PATIENT)


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def patient_overview(request):
    """Overview statistics and upcoming appointment summary for authenticated patient."""
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    appointments = (
        Appointment.objects.filter(patient=patient)
        .select_related("doctor", "doctor__user", "organization")
        .order_by("appointment_date", "start_time")
    )

    upcoming = upcoming_filter()
    stats = appointments.aggregate(
        total_appointments=Count("pk"),
        upcoming_appointments=Count("pk", filter=upcoming),
        completed_appointments=Count("pk", filter=Q(status=Appointment.Status.COMPLETED)),
        pending_appointments=Count("pk", filter=Q(status=Appointment.Status.PENDING)),
        cancelled_appointments=Count("pk", filter=Q(status__in=[Appointment.Status.CANCELLED, Appointment.Status.REJECTED])),
    )

    candidates = appointments.filter(upcoming)
    next_booked = candidates.filter(scheduled_start__isnull=False).order_by("scheduled_start", "pk").values("pk")[:1]
    next_legacy = candidates.filter(scheduled_start__isnull=True).order_by("appointment_date", "start_time", "pk").values("pk")[:1]
    next_options = (
        (appointment_interval(appointment)[0], appointment)
        for appointment in appointments.filter(pk__in=(Subquery(next_booked), Subquery(next_legacy)))
    )
    _, next_appointment = min(
        ((start, appointment) for start, appointment in next_options if start is not None),
        key=lambda option: (option[0], option[1].pk),
        default=(None, None),
    )
    next_data = None
    if next_appointment:
        next_data = {
            "id": next_appointment.id,
            "doctor_name": next_appointment.doctor.user.get_full_name() or next_appointment.doctor.user.username,
            "specialization": next_appointment.doctor.specialization,
            "organization_name": next_appointment.organization.name,
            "date": str(next_appointment.appointment_date),
            "start_time": next_appointment.start_time.strftime("%H:%M"),
            "end_time": next_appointment.end_time.strftime("%H:%M"),
            "visit_type": next_appointment.visit_type,
            "status": next_appointment.status,
            **appointment_time_data(next_appointment),
        }

    if request.query_params.get("include") == "health":
        return Response({"stats": stats, "next_appointment": next_data, "health": patient_overview_health(request, patient)})

    recent_list = []
    for app in appointments.order_by("-appointment_date", "-start_time")[:4]:
        recent_list.append({
            "id": app.id,
            "doctor_name": app.doctor.user.get_full_name() or app.doctor.user.username,
            "specialization": app.doctor.specialization,
            "organization_name": app.organization.name,
            "date": str(app.appointment_date),
            "start_time": app.start_time.strftime("%H:%M"),
            "visit_type": app.visit_type,
            "status": app.status,
            "reason_for_visit": app.reason_for_visit,
        })

    return Response({
        "patient": {
            "id": patient.id,
            "name": patient.get_full_name() or patient.username,
            "email": patient.email,
            "phone_number": patient.phone_number,
        },
        "stats": stats,
        "next_appointment": next_data,
        "recent_appointments": recent_list,
    }, status=status.HTTP_200_OK)


def patient_overview_health(request, patient):
    documents = list(MedicalDocument.objects.filter(patient=patient, is_archived=False)
        .order_by("-created_at", "-pk").values("id", "title", "category", "created_at")[:3])
    prescriptions = list(Prescription.objects.filter(patient=patient).order_by("-created_at", "-pk")
        .values("id", "prescribed_date", "created_at", "organization__name", "doctor__user__first_name",
                "doctor__user__last_name", "doctor__user__username")[:3])
    for prescription in prescriptions:
        first = prescription.pop("doctor__user__first_name")
        last = prescription.pop("doctor__user__last_name")
        username = prescription.pop("doctor__user__username")
        prescription["doctor_name"] = f"{first} {last}".strip() or username
        prescription["organization_name"] = prescription.pop("organization__name")
    latest_vitals = PatientVitals.objects.filter(patient=patient).order_by("-recorded_at", "-pk").values(
        "systolic_bp", "diastolic_bp", "heart_rate", "temperature", "oxygen_saturation", "recorded_at",
    ).first()
    latest_consultation = ConsultationNote.objects.filter(patient=patient).order_by("-created_at", "-pk").values(
        "id", "created_at",
    ).first()
    active_grants = active_vault_grants(DoctorAccessPermission.objects.filter(patient=patient)).count()
    log_audit_event(action=AuditLog.Action.CLINICAL_RECORD_VIEW, actor=patient,
                    target_model="HealthVault", target_id=str(patient.pk), request=request,
                    details={"view": "patient_overview"})
    return {
        "recent_documents": documents, "recent_prescriptions": prescriptions,
        "latest_vitals": latest_vitals, "latest_consultation": latest_consultation,
        "active_grants": active_grants,
    }


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def patient_appointments(request):
    """Retrieve all appointments belonging to the authenticated patient."""
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    appointments = (
        Appointment.objects.filter(patient=patient)
        .select_related("doctor", "doctor__user", "organization")
        .order_by("-appointment_date", "-start_time")
    )

    status_filter = request.query_params.get("status", "").upper().strip()
    if status_filter == "UPCOMING":
        appointments = appointments.filter(upcoming_filter())
    elif status_filter in Appointment.Status.values:
        appointments = appointments.filter(status=status_filter)

    results = []
    for app in appointments:
        results.append({
            "id": app.id,
            "doctor": {
                "id": app.doctor.id,
                "name": app.doctor.user.get_full_name() or app.doctor.user.username,
                "specialization": app.doctor.specialization,
                "qualification": app.doctor.qualification,
                "consultation_fee": str(app.doctor.consultation_fee),
            },
            "organization": {
                "id": app.organization.id,
                "name": app.organization.name,
                "type": app.organization.organization_type,
                "city": app.organization.city,
                "address": app.organization.address_line,
            },
            "appointment_date": str(app.appointment_date),
            "start_time": app.start_time.strftime("%H:%M"),
            "end_time": app.end_time.strftime("%H:%M"),
            "visit_type": app.visit_type,
            "patient_name": app.patient_name,
            "patient_age": app.patient_age,
            "patient_gender": app.patient_gender,
            "patient_phone": app.patient_phone,
            "reason_for_visit": app.reason_for_visit,
            "existing_conditions": app.existing_conditions,
            "home_address": app.home_address if app.visit_type == Appointment.VisitType.HOME else "",
            "status": app.status,
            "created_at": app.created_at.isoformat(),
            **appointment_time_data(app),
        })

    return Response({
        "patient_id": patient.id,
        "count": len(results),
        "appointments": results,
    }, status=status.HTTP_200_OK)


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
def patient_cancel_appointment(request, appointment_id):
    """Allow patient to cancel their own pending or confirmed appointment."""
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    try:
        with transaction.atomic():
            appointments = Appointment.objects.filter(id=appointment_id, patient=patient)
            doctor_user_id = appointments.values_list("doctor__user_id", flat=True).first()
            if doctor_user_id is None:
                return Response({"error": "Appointment not found or access denied."}, status=404)
            accounts = lock_schedule_accounts(doctor_user_id, patient.pk)
            patient = accounts.get(patient.pk)
            if not patient or not patient.is_active or patient.role != User.Role.PATIENT:
                return Response({"error": "Only active patient accounts can cancel appointments."}, status=403)
            appointment = appointments.select_related("organization", "doctor").select_for_update(of=("self",)).first()

            if appointment is None or appointment.doctor.user_id != doctor_user_id:
                return Response(
                    {"error": "Appointment not found or access denied."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if appointment.status not in ACTIVE_APPOINTMENTS:
                return Response(
                    {
                        "error": f"Cannot cancel an appointment with status {appointment.status}.",
                        "current_status": appointment.status,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            cancel_locked_appointment(appointment, patient, [doctor_user_id], request=request, future_only=True)

    except SchedulingError as error:
        return Response({"error": str(error)}, status=error.status)
    except DatabaseError:
        logger.exception("Could not cancel patient appointment.")
        return Response(
            {"error": "Could not cancel appointment. Please retry."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    return Response({
        "message": "Appointment cancelled successfully.",
        "appointment": {
            "id": appointment.id,
            "status": appointment.status,
        },
    }, status=status.HTTP_200_OK)


@api_view(["GET", "PATCH"])
@permission_classes([AllowAny])
def patient_profile(request):
    """View and update patient profile information."""
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    if request.method == "GET":
        return Response({
            "id": patient.id,
            "full_name": patient.get_full_name() or patient.username,
            "email": patient.email,
            "phone_number": patient.phone_number,
            "role": patient.role,
            "date_joined": patient.date_joined.strftime("%Y-%m-%d"),
        }, status=status.HTTP_200_OK)

    # PATCH
    data = request.data
    if "phone_number" in data:
        patient.phone_number = str(data["phone_number"]).strip()

    if "full_name" in data:
        parts = str(data["full_name"]).strip().split(" ", 1)
        patient.first_name = parts[0]
        patient.last_name = parts[1] if len(parts) > 1 else ""

    patient.save(update_fields=["phone_number", "first_name", "last_name"])

    return Response({
        "message": "Profile updated successfully.",
        "profile": {
            "id": patient.id,
            "full_name": patient.get_full_name() or patient.username,
            "email": patient.email,
            "phone_number": patient.phone_number,
            "role": patient.role,
        },
    }, status=status.HTTP_200_OK)


# ==========================================
# NURSE DASHBOARD & CARE MANAGEMENT
# ==========================================

def get_authenticated_nurse(request):
    user, error_response = get_active_local_user(request, User.Role.NURSE)
    if error_response:
        return None, None, error_response
    nurse = NurseProfile.objects.select_related("user").filter(user=user, is_verified=True).first()
    if nurse is None:
        return None, None, Response(
            {"error": "Verified nurse profile not found."},
            status=status.HTTP_403_FORBIDDEN,
        )
    memberships = active_clinician_memberships(user, User.Role.NURSE).select_related("organization")
    return nurse, memberships, None


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def nurse_overview(request):
    """
    Overview statistics and active assignments for the authenticated nurse.
    """
    nurse, memberships, error_response = get_authenticated_nurse(request)
    if error_response:
        return error_response

    today = timezone.localdate()
    tasks = nurse_assigned_tasks(nurse).select_related("appointment", "organization", "department")
    organization_id, error = clinician_organization(request)
    if error is not None:
        return error
    if organization_id is not None:
        tasks = tasks.filter(organization_id=organization_id)
        memberships = memberships.filter(organization_id=organization_id)
    today_appointments = Appointment.objects.filter(
        pk__in=tasks.values("appointment_id"),
        appointment_date=today,
    ).select_related("doctor__user", "organization")

    tasks_list = []
    for t in tasks.order_by("-created_at")[:6]:
        tasks_list.append({
            "id": t.id,
            "patient_name": t.patient_name or (t.appointment.patient_name if t.appointment else "Patient"),
            "task_description": t.task_description,
            "status": t.status,
            "organization_name": t.organization.name,
            "department_name": t.department.name if t.department else "General Ward",
            "vitals": t.vitals,
            "notes": t.notes,
            "created_at": t.created_at.strftime("%Y-%m-%d %H:%M"),
        })

    today_list = []
    for a in today_appointments[:5]:
        today_list.append({
            "id": a.id,
            "patient_name": a.patient_name,
            "patient_gender": a.patient_gender,
            "patient_age": a.patient_age,
            "time": a.start_time.strftime("%H:%M"),
            "doctor_name": a.doctor.user.get_full_name(),
            "reason": a.reason_for_visit,
            "status": a.status,
        })

    orgs_info = [
        {"id": m.organization.id, "name": m.organization.name, "type": m.organization.organization_type}
        for m in memberships
    ]
    stats = tasks.aggregate(
        total_assigned_tasks=Count("pk"),
        pending_tasks=Count("pk", filter=Q(status=CareTask.Status.PENDING)),
        in_progress_tasks=Count("pk", filter=Q(status=CareTask.Status.IN_PROGRESS)),
        completed_tasks=Count("pk", filter=Q(status=CareTask.Status.COMPLETED)),
        completed_today=Count("pk", filter=Q(status=CareTask.Status.COMPLETED, updated_at__date=today)),
        assigned_patients=Count("appointment__patient_id", distinct=True),
    )
    stats["active_patients_today"] = today_appointments.count()

    return Response({
        "nurse": {
            "id": nurse.id,
            "name": nurse.user.get_full_name() or nurse.user.username,
            "email": nurse.user.email,
            "qualification": nurse.qualification,
            "license_number": nurse.license_number,
            "experience_years": nurse.experience_years,
            "is_verified": nurse.is_verified,
        },
        "organizations": orgs_info,
        "stats": stats,
        "recent_tasks": tasks_list,
        "today_patients": today_list,
    }, status=status.HTTP_200_OK)


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def nurse_assignments(request):
    """
    List care tasks for the nurse's organizations with status filter.
    """
    nurse, _, error_response = get_authenticated_nurse(request)
    if error_response:
        return error_response

    tasks = nurse_assigned_tasks(nurse).select_related(
        "appointment__doctor__user", "organization", "department"
    ).order_by("-created_at")
    organization_id, error = clinician_organization(request)
    if error is not None:
        return error
    if organization_id is not None:
        tasks = tasks.filter(organization_id=organization_id)

    status_filter = request.query_params.get("status", "").strip().upper()
    if status_filter in CareTask.Status.values:
        tasks = tasks.filter(status=status_filter)

    results = []
    for t in tasks:
        results.append({
            "id": t.id,
            "appointment_id": t.appointment_id,
            "patient_id": t.appointment.patient_id,
            "organization_id": t.organization_id,
            "appointment_date": t.appointment.appointment_date,
            "appointment_time": t.appointment.start_time.strftime("%H:%M"),
            "doctor_name": t.appointment.doctor.user.get_full_name() or t.appointment.doctor.user.username,
            "patient_name": t.patient_name or (t.appointment.patient_name if t.appointment else "Patient"),
            "task_description": t.task_description,
            "instructions": t.instructions or t.task_description,
            "priority": t.priority,
            "reviewed_at": t.reviewed_at,
            "status": t.status,
            "organization_name": t.organization.name,
            "department_name": t.department.name if t.department else "Outpatient Dept",
            "vitals": t.vitals,
            "notes": t.notes,
            "assigned_to_me": (t.assigned_nurse_id == nurse.id),
            "created_at": t.created_at.strftime("%Y-%m-%d %H:%M"),
        })

    return Response({
        "nurse_id": nurse.id,
        "count": len(results),
        "assignments": results,
    }, status=status.HTTP_200_OK)


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
def nurse_task_update(request, task_id):
    """Update an already assigned task attached to an authorized encounter."""
    nurse, _, error_response = get_authenticated_nurse(request)
    if error_response:
        return error_response

    data = request.data
    if not isinstance(data, Mapping):
        return Response({"error": "Expected a task update object."}, status=status.HTTP_400_BAD_REQUEST)
    task_status = data.get("status")
    if task_status is not None:
        if not isinstance(task_status, str) or task_status.strip().upper() not in CareTask.Status.values:
            return Response({"error": "Invalid task status."}, status=status.HTTP_400_BAD_REQUEST)
        task_status = task_status.strip().upper()
    if "vitals" in data and not isinstance(data["vitals"], dict):
        return Response({"error": "Task vitals must be an object."}, status=status.HTTP_400_BAD_REQUEST)
    if "notes" in data and not isinstance(data["notes"], str):
        return Response({"error": "Task notes must be text."}, status=status.HTTP_400_BAD_REQUEST)

    tasks = nurse_assigned_tasks(nurse).filter(pk=task_id, appointment__patient__is_active=True)
    for supplied in (request.query_params, data):
        context = ClinicalContextSerializer(data=supplied)
        if not context.is_valid():
            return invalid_clinical_payload(context)
        tasks = tasks.filter(**{
            "appointment__patient_id" if field == "patient_id" else field: value
            for field, value in context.validated_data.items()
        })
    with transaction.atomic():
        encounter = Appointment.objects.select_for_update(of=("self",)).filter(
            pk__in=tasks.values("appointment_id"),
        ).select_related("organization", "doctor").first()
        task = tasks.select_for_update(of=("self",)).filter(appointment=encounter).first() if encounter else None
        if task is None:
            return Response(
                {"error": "Care task not found or outside your authorized organizations or assignments."},
                status=status.HTTP_404_NOT_FOUND,
            )
        was_completed = task.status == CareTask.Status.COMPLETED
        if was_completed and task_status not in (None, CareTask.Status.COMPLETED):
            return Response({"error": "A completed task cannot be reopened."}, status=status.HTTP_409_CONFLICT)
        if task.reviewed_at is not None and ("vitals" in data or data.get("notes", "").strip()):
            return Response({"error": "A reviewed task cannot be edited."}, status=status.HTTP_409_CONFLICT)
        if task_status is not None:
            task.status = task_status
        if "vitals" in data:
            task.vitals = {**(task.vitals or {}), **data["vitals"]}
        if "notes" in data and data["notes"].strip():
            note = data["notes"].strip()
            task.notes = f"{task.notes}\n[{timezone.localtime():%H:%M}] {note}" if task.notes else note
        task.save(update_fields=["status", "vitals", "notes", "updated_at"])
        if not was_completed and task.status == CareTask.Status.COMPLETED:
            log_audit_event(
                action=AuditLog.Action.CARE_TASK_COMPLETE,
                actor=nurse.user,
                organization=encounter.organization,
                target_model="CareTask",
                target_id=str(task.pk),
                request=request,
                details={"patient_id": encounter.patient_id, "appointment_id": encounter.pk},
            )
            notify(encounter.doctor.user_id, "TASK_COMPLETED", encounter.pk, task.pk)

    return Response({
        "message": "Care task updated successfully.",
        "task": {
            "id": task.id,
            "status": task.status,
            "vitals": task.vitals,
            "notes": task.notes,
        },
    })


@api_view(["GET"])
@permission_classes([AllowAny])
def nurse_schedule(request):
    """
    Get the nurse's weekly assigned shifts.
    """
    nurse, memberships, error_response = get_authenticated_nurse(request)
    if error_response:
        return error_response

    shifts = []
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    shift_types = ["Morning (07:00 - 15:00)", "Evening (15:00 - 23:00)", "Night (23:00 - 07:00)"]

    for idx, day in enumerate(days):
        org = memberships[0].organization if memberships.exists() else None
        shifts.append({
            "weekday": idx,
            "day": day,
            "shift": shift_types[idx % len(shift_types)],
            "organization_name": org.name if org else "General Hospital",
            "department": "Inpatient Nursing Care",
            "status": "Scheduled" if idx < 5 else "Rest Day",
        })

    return Response({
        "nurse_id": nurse.id,
        "schedule": shifts,
    }, status=status.HTTP_200_OK)


@api_view(["GET", "PATCH"])
@permission_classes([AllowAny])
def nurse_profile(request):
    """
    View and update nurse qualifications and profile info.
    """
    nurse, memberships, error_response = get_authenticated_nurse(request)
    if error_response:
        return error_response

    if request.method == "GET":
        return Response({
            "id": nurse.id,
            "name": nurse.user.get_full_name() or nurse.user.username,
            "email": nurse.user.email,
            "phone_number": nurse.user.phone_number,
            "qualification": nurse.qualification,
            "license_number": nurse.license_number,
            "experience_years": nurse.experience_years,
            "is_verified": nurse.is_verified,
            "organizations": [m.organization.name for m in memberships],
        }, status=status.HTTP_200_OK)

    data = request.data
    if "qualification" in data:
        nurse.qualification = str(data["qualification"]).strip()
    if "experience_years" in data:
        try:
            exp = int(data["experience_years"])
            if exp >= 0:
                nurse.experience_years = exp
        except (ValueError, TypeError):
            pass

    if "phone_number" in data:
        nurse.user.phone_number = str(data["phone_number"]).strip()
        nurse.user.save(update_fields=["phone_number"])

    nurse.save()

    return Response({
        "message": "Nurse profile updated successfully.",
        "profile": {
            "id": nurse.id,
            "qualification": nurse.qualification,
            "experience_years": nurse.experience_years,
            "phone_number": nurse.user.phone_number,
        }
    }, status=status.HTTP_200_OK)


# ==========================================
# DIGITAL PRESCRIPTION MANAGEMENT
# ==========================================

def invalid_clinical_payload(serializer):
    return Response(
        {"error": "Invalid request data.", "fields": serializer.errors},
        status=status.HTTP_400_BAD_REQUEST,
    )


def clinical_access_denied(request, actor, patient_id):
    log_audit_event(
        action=AuditLog.Action.UNAUTHORIZED_ACCESS_ATTEMPT,
        actor=actor,
        target_model="Patient",
        target_id=str(patient_id) if patient_id else "",
        request=request,
        details={"reason": "No authorized clinical care relationship for this operation"},
    )
    return Response(
        {"error": "Access denied: an authorized care relationship and organization membership are required."},
        status=status.HTTP_403_FORBIDDEN,
    )


def resolve_clinical_appointment(request, actor, appointments, context, *, task_supplied=False):
    """Resolve and lock one eligible encounter, applying every supplied reference."""
    appointment_id = context.get("appointment_id")
    patient_id = context.get("patient_id")
    organization_id = context.get("organization_id")
    if not appointment_id and not task_supplied and not (patient_id and organization_id):
        return None, Response(
            {"error": "Provide an appointment or both patient and organization."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    appointments = appointments.filter(patient__is_active=True)
    if appointment_id is not None:
        appointments = appointments.filter(pk=appointment_id)
    if patient_id is not None:
        appointments = appointments.filter(patient_id=patient_id)
    if organization_id is not None:
        appointments = appointments.filter(organization_id=organization_id)
    locked_ids = list(appointments.select_for_update(of=("self",)).order_by("pk").values_list("pk", flat=True)[:2])
    matches = list(appointments.filter(pk__in=locked_ids).select_related("patient", "organization").order_by("pk"))
    if not matches:
        return None, clinical_access_denied(request, actor, patient_id)
    if len(matches) > 1:
        return None, Response(
            {"error": "Select the specific appointment for this encounter."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return matches[0], None


@never_cache
@api_view(["POST", "GET"])
@permission_classes([AllowAny])
def doctor_prescriptions(request):
    """
    List or issue digital prescriptions by the authenticated doctor.
    """
    doctor, error_response = get_authenticated_doctor(request)
    if error_response:
        return error_response
    context = ClinicalContextSerializer(data=request.query_params)
    if not context.is_valid():
        return invalid_clinical_payload(context)

    if request.method == "GET":
        prescriptions = records_in_care_encounters(
            Prescription.objects.filter(doctor=doctor, **context.validated_data),
            doctor_care_appointments(doctor),
            include_unlinked=True,
        ).select_related("patient", "organization").order_by("-created_at")

        results = []
        for p in prescriptions:
            results.append({
                "id": p.id,
                "appointment_id": p.appointment_id,
                "patient_id": p.patient_id,
                "patient_name": p.patient_name or p.patient.get_full_name() or p.patient.username,
                "organization_name": p.organization.name,
                "diagnosis": p.diagnosis,
                "medicines": p.medicines,
                "instructions": p.instructions,
                "prescribed_date": str(p.prescribed_date),
                "created_at": p.created_at.strftime("%Y-%m-%d %H:%M"),
            })

        return Response({
            "doctor_id": doctor.id,
            "count": len(results),
            "prescriptions": results,
        }, status=status.HTTP_200_OK)

    payload = PrescriptionWriteSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    for field, value in context.validated_data.items():
        if field in data and data[field] != value:
            return clinical_access_denied(request, doctor.user, data.get("patient_id"))
        data[field] = value
    with transaction.atomic():
        appointment, error = resolve_clinical_appointment(
            request, doctor.user, doctor_care_appointments(doctor), data
        )
        if error is not None:
            return error
        organization = appointment.organization
        prescription = Prescription.objects.create(
            doctor=doctor,
            patient=appointment.patient,
            organization=organization,
            appointment=appointment,
            patient_name=appointment.patient_name or appointment.patient.get_full_name(),
            diagnosis=data["diagnosis"],
            medicines=data["medicines"],
            instructions=data["instructions"],
        )
        log_audit_event(
            action=AuditLog.Action.PRESCRIPTION_ISSUE,
            actor=doctor.user,
            organization=organization,
            target_model="Prescription",
            target_id=str(prescription.id),
            request=request,
            details={
                "patient_id": appointment.patient_id,
                "appointment_id": appointment.id,
                "medicine_count": len(prescription.medicines),
            },
        )
        notify(appointment.patient_id, "PRESCRIPTION_ISSUED", appointment.pk, prescription.pk)

    return Response({
        "message": "Prescription created successfully.",
        "prescription": {
            "id": prescription.id,
            "patient_name": prescription.patient_name,
            "doctor_name": f"Dr. {doctor.user.get_full_name()}",
            "organization_name": organization.name,
            "diagnosis": prescription.diagnosis,
            "medicines": prescription.medicines,
            "instructions": prescription.instructions,
            "prescribed_date": str(prescription.prescribed_date),
        }
    }, status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([AllowAny])
def patient_prescriptions(request):
    """
    List prescriptions belonging to the authenticated patient.
    """
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    prescriptions = Prescription.objects.filter(
        patient=patient
    ).select_related("doctor", "doctor__user", "organization").order_by("-created_at")

    results = []
    for p in prescriptions:
        results.append({
            "id": p.id,
            "doctor_name": f"Dr. {p.doctor.user.get_full_name()}",
            "doctor_specialization": p.doctor.specialization,
            "organization_name": p.organization.name,
            "diagnosis": p.diagnosis,
            "medicines": p.medicines,
            "instructions": p.instructions,
            "prescribed_date": str(p.prescribed_date),
            "created_at": p.created_at.strftime("%Y-%m-%d %H:%M"),
            "appointment": p.appointment_id,
        })

    return Response({
        "patient_id": patient.id,
        "count": len(results),
        "prescriptions": results,
    }, status=status.HTTP_200_OK)


# ==========================================
# SUPERADMIN VERIFICATION & STATS
# ==========================================

ADMIN_AUDIT_ACTIONS = {
    "ACCOUNT_ACTIVATE": "Account activated",
    "ACCOUNT_DEACTIVATE": "Account deactivated",
    "PROFESSIONAL_VERIFY": "Professional verified",
    "PROFESSIONAL_UNVERIFY": "Professional verification removed",
    "ORGANIZATION_APPLICATION_APPROVE": "Organization application approved",
    "ORGANIZATION_APPLICATION_REJECT": "Organization application rejected",
    "ORGANIZATION_ADMIN_PROVISION": "Organization administrator provisioned",
    "ORGANIZATION_SUSPEND": "Organization suspended",
    "ORGANIZATION_REACTIVATE": "Organization reactivated",
}


def record_admin_decision(action, admin, target_model, target_id, organization=None):
    # Append inside the mutation transaction. Review reasons stay on the reviewed record.
    AuditLog.objects.create(
        action=action, actor=admin, actor_role=admin.role,
        target_model=target_model, target_id=str(target_id), organization=organization,
    )


def admin_directory_search(queryset, request, *fields):
    search = request.query_params.get("search", "").strip()[:200]
    if not search:
        return queryset
    filters = Q()
    for field in fields:
        filters |= Q(**{f"{field}__icontains": search})
    return queryset.filter(filters)


def admin_page(queryset, request, default_size=25):
    def positive_int(key, default, maximum):
        try:
            return min(max(1, int(request.query_params.get(key, default))), maximum)
        except ValueError:
            return default

    page = positive_int("page", 1, 100_000)
    size = positive_int("limit", default_size, 100)
    offset = (page - 1) * size
    results = list(queryset[offset:offset + size + 1])
    return results[:size], {"page": page, "has_next": len(results) > size}


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def superadmin_stats(request):
    """
    Platform statistics for Super Admin dashboard.
    """
    admin, error_response = get_authenticated_superadmin(request)
    if error_response:
        return error_response

    organizations = Organization.objects.aggregate(
        total_organizations=Count("pk"),
        approved_organizations=Count("pk", filter=Q(verification_status=Organization.VerificationStatus.APPROVED)),
    )
    doctors = DoctorProfile.objects.aggregate(total_doctors=Count("pk"), verified_doctors=Count("pk", filter=Q(is_verified=True)))
    nurses = NurseProfile.objects.aggregate(total_nurses=Count("pk"), verified_nurses=Count("pk", filter=Q(is_verified=True)))
    accounts = User.objects.aggregate(
        active_accounts=Count("pk", filter=Q(is_active=True)),
        total_accounts=Count("pk"),
        total_patients=Count("pk", filter=Q(role=User.Role.PATIENT)),
    )
    stories = HealthcareStory.objects.aggregate(
        pending_stories=Count("pk", filter=Q(status=HealthcareStory.Status.PENDING_REVIEW, is_active=True)),
        published_stories=Count("pk", filter=Q(status=HealthcareStory.Status.PUBLISHED, is_active=True)),
    )
    recent_accounts = [
        {"id": user.pk, "name": user.get_full_name() or user.username, "role": user.role, "date_joined": user.date_joined.isoformat()}
        for user in User.objects.only("first_name", "last_name", "username", "role", "date_joined").order_by("-date_joined", "-id")[:5]
    ]
    return Response({
        **organizations, **doctors, **nurses, **accounts, **stories,
        "pending_applications": OrganizationApplication.objects.filter(status=OrganizationApplication.Status.PENDING).count(),
        "total_appointments": Appointment.objects.count(),
        "recent_accounts": recent_accounts,
    }, status=status.HTTP_200_OK)


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def superadmin_users(request):
    """
    List platform users with optional role filtering.
    """
    admin, error_response = get_authenticated_superadmin(request)
    if error_response:
        return error_response

    users = User.objects.only(
        "first_name", "last_name", "username", "email", "role", "phone_number",
        "is_active", "is_staff", "is_superuser", "date_joined",
    ).order_by("-date_joined", "-id")
    role_filter = request.query_params.get("role", "").strip().upper()
    if role_filter in User.Role.values:
        users = users.filter(role=role_filter)

    active_filter = request.query_params.get("status", "").strip().upper()
    if active_filter not in ("", "ACTIVE", "INACTIVE"):
        return Response({"error": "Invalid account status."}, status=400)
    if active_filter:
        users = users.filter(is_active=active_filter == "ACTIVE")
    users = admin_directory_search(users, request, "first_name", "last_name", "username", "email")
    users, page = admin_page(users, request, default_size=50)
    affiliations = {}
    memberships = OrganizationMembership.objects.filter(user_id__in=[user.pk for user in users]).order_by("organization__name", "id")
    for row in memberships.values("user_id", "organization_id", "organization__name", "role", "is_active"):
        affiliations.setdefault(row["user_id"], []).append({
            "id": row["organization_id"], "name": row["organization__name"],
            "role": row["role"], "is_active": row["is_active"],
        })

    results = []
    for u in users:
        results.append({
            "id": u.id,
            "name": u.get_full_name() or u.username,
            "email": u.email,
            "role": u.role,
            "phone_number": u.phone_number,
            "is_active": u.is_active,
            "date_joined": u.date_joined.strftime("%Y-%m-%d"),
            "can_manage_status": can_manage_account_status(admin, u),
            "organizations": affiliations.get(u.pk, []),
        })

    return Response({"count": len(results), "users": results, **page}, status=status.HTTP_200_OK)


def can_manage_account_status(admin, user):
    return user.pk != admin.pk and user.role != User.Role.SUPER_ADMIN and not user.is_staff and not user.is_superuser


@api_view(["PATCH"])
@permission_classes([AllowAny])
@transaction.atomic
def superadmin_user_status(request, user_id):
    admin, error_response = get_authenticated_superadmin(request)
    if error_response:
        return error_response

    if not isinstance(request.data, Mapping):
        return Response({"error": "Provide an account status."}, status=400)
    desired = request.data.get("is_active")
    if type(desired) is not bool:
        return Response({"error": "is_active must be true or false."}, status=400)
    user = User.objects.select_for_update().filter(pk=user_id).first()
    if user is None:
        return Response({"error": "Account not found."}, status=404)
    if not can_manage_account_status(admin, user):
        return Response({"error": "This account's access cannot be changed here."}, status=403)
    expected = request.data.get("expected_is_active", user.is_active)
    if type(expected) is not bool:
        return Response({"error": "Expected account status must be true or false."}, status=400)
    if user.is_active != expected:
        return Response({"error": "The account status changed. Reload the account before reviewing."}, status=409)
    if user.is_active != desired:
        user.is_active = desired
        user.save(update_fields=["is_active"])
        record_admin_decision("ACCOUNT_ACTIVATE" if desired else "ACCOUNT_DEACTIVATE", admin, "User", user.pk)
    text = "Account activated." if desired else "Account deactivated."
    return Response({"message": text, "user_id": user.pk, "is_active": user.is_active})


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def superadmin_professionals(request):
    _, error_response = get_authenticated_superadmin(request)
    if error_response:
        return error_response

    role = request.query_params.get("role", "DOCTOR").strip().upper()
    profiles = {User.Role.DOCTOR: DoctorProfile, User.Role.NURSE: NurseProfile}.get(role)
    if profiles is None:
        return Response({"error": "Select doctor or nurse."}, status=400)
    verification = request.query_params.get("status", "").strip().upper()
    if verification not in ("", "VERIFIED", "UNVERIFIED"):
        return Response({"error": "Invalid professional verification status."}, status=400)
    fields = ["qualification", "license_number", "experience_years", "is_verified", "user__first_name",
              "user__last_name", "user__username", "user__email", "user__is_active"]
    if role == User.Role.DOCTOR:
        fields.append("specialization")
    queryset = profiles.objects.filter(user__role=role).select_related("user").only(*fields).order_by("user__last_name", "user__first_name", "id")
    if verification:
        queryset = queryset.filter(is_verified=verification == "VERIFIED")
    searchable = ["user__first_name", "user__last_name", "user__email", "qualification", "license_number"]
    if role == User.Role.DOCTOR:
        searchable.append("specialization")
    queryset = admin_directory_search(queryset, request, *searchable)
    queryset, page = admin_page(queryset, request)
    results = [{
        "id": profile.pk,
        "name": profile.user.get_full_name() or profile.user.username,
        "email": profile.user.email,
        "qualification": profile.qualification,
        "specialization": getattr(profile, "specialization", ""),
        "license_number": profile.license_number,
        "experience_years": profile.experience_years,
        "is_verified": profile.is_verified,
        "is_active": profile.user.is_active,
    } for profile in queryset]
    return Response({"count": len(results), "role": role, "professionals": results, **page})


@api_view(["POST"])
@permission_classes([AllowAny])
def superadmin_verify_doctor(request, doctor_id):
    """
    Verify or unverify a doctor profile.
    """
    return superadmin_set_professional_verification(request, DoctorProfile, "Doctor", doctor_id)


@api_view(["POST"])
@permission_classes([AllowAny])
def superadmin_verify_nurse(request, nurse_id):
    """
    Verify or unverify a nurse profile.
    """
    return superadmin_set_professional_verification(request, NurseProfile, "Nurse", nurse_id)


@transaction.atomic
def superadmin_set_professional_verification(request, model, label, profile_id):
    admin, error_response = get_authenticated_superadmin(request)
    if error_response:
        return error_response

    if not isinstance(request.data, Mapping):
        return Response({"error": "Provide a verification status."}, status=400)
    profile = model.objects.select_for_update().filter(pk=profile_id, user__role=label.upper()).first()
    if profile is None:
        return Response({"error": f"{label} not found."}, status=404)
    desired = request.data.get("is_verified", not profile.is_verified)
    expected = request.data.get("expected_is_verified", profile.is_verified)
    if type(desired) is not bool or type(expected) is not bool:
        return Response({"error": "Verification statuses must be true or false."}, status=400)
    if profile.is_verified != expected:
        return Response({"error": "The verification status changed. Reload the profile before reviewing."}, status=409)
    if profile.is_verified != desired:
        profile.is_verified = desired
        profile.save(update_fields=["is_verified"])
        record_admin_decision("PROFESSIONAL_VERIFY" if desired else "PROFESSIONAL_UNVERIFY", admin, model.__name__, profile.pk)
    return Response({
        "message": f"{label} marked {'verified' if desired else 'unverified'}.",
        f"{label.lower()}_id": profile.pk,
        "is_verified": profile.is_verified,
    })


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def superadmin_organization_directory(request):
    _, error_response = get_authenticated_superadmin(request)
    if error_response:
        return error_response

    status_filter = request.query_params.get("status", "").strip().upper()
    if status_filter and status_filter not in Organization.VerificationStatus.values:
        return Response({"error": "Invalid organization status."}, status=400)
    organizations = Organization.objects.select_related("application", "application__reviewed_by").order_by("name", "id")
    if status_filter:
        organizations = organizations.filter(verification_status=status_filter)
    organizations = admin_directory_search(organizations, request, "name", "city", "registration_number")
    organizations, page = admin_page(organizations, request)
    results = []
    for org in organizations:
        application = getattr(org, "application", None)
        results.append({
            "id": org.pk, "name": org.name, "organization_type": org.organization_type,
            "registration_number": org.registration_number, "email": org.email, "phone_number": org.phone_number,
            "address_line": org.address_line, "city": org.city, "state": org.state, "postal_code": org.postal_code,
            "verification_status": org.verification_status,
            "verification_document_url": application.verification_document_url if application else "",
            "reviewed_at": application.reviewed_at.isoformat() if application and application.reviewed_at else None,
            "reviewed_by": application.reviewed_by.get_full_name() if application and application.reviewed_by else None,
        })
    return Response({"count": len(results), "organizations": results, **page})


@api_view(["POST", "PATCH"])
@permission_classes([AllowAny])
@transaction.atomic
def superadmin_organization_status(request, organization_id):
    """
    Super Admin endpoint to suspend or reactivate an organization.
    """
    admin, error_response = get_authenticated_superadmin(request)
    if error_response:
        return error_response
    if not isinstance(request.data, Mapping):
        return Response({"error": "Provide an organization status action."}, status=400)

    org = Organization.objects.select_for_update().filter(id=organization_id).first()
    if not org:
        return Response({"error": "Organization not found."}, status=status.HTTP_404_NOT_FOUND)

    action = str(request.data.get("action", "")).upper().strip()
    expected = request.data.get("expected_status", org.verification_status)
    if expected != org.verification_status:
        return Response({"error": "The organization status changed. Reload the directory."}, status=409)
    if org.verification_status not in (Organization.VerificationStatus.APPROVED, Organization.VerificationStatus.SUSPENDED):
        return Response({"error": "Only approved or suspended organizations are eligible for this change."}, status=409)
    if action in ("SUSPEND", "SUSPENDED"):
        if org.verification_status != Organization.VerificationStatus.SUSPENDED:
            org.verification_status = Organization.VerificationStatus.SUSPENDED
            org.save(update_fields=["verification_status", "updated_at"])
            record_admin_decision("ORGANIZATION_SUSPEND", admin, "Organization", org.pk, org)
        return Response({
            "message": f"Organization '{org.name}' has been suspended.",
            "organization_id": org.id,
            "verification_status": org.verification_status,
        }, status=status.HTTP_200_OK)
    elif action in ("ACTIVATE", "APPROVE", "APPROVED"):
        if org.verification_status != Organization.VerificationStatus.APPROVED:
            org.verification_status = Organization.VerificationStatus.APPROVED
            org.save(update_fields=["verification_status", "updated_at"])
            record_admin_decision("ORGANIZATION_REACTIVATE", admin, "Organization", org.pk, org)
        return Response({
            "message": f"Organization '{org.name}' has been activated/approved.",
            "organization_id": org.id,
            "verification_status": org.verification_status,
        }, status=status.HTTP_200_OK)
    else:
        return Response({
            "error": "Invalid action. Supported actions: SUSPEND, ACTIVATE."
        }, status=status.HTTP_400_BAD_REQUEST)


# ==========================================
# PHASE 3: CLINICAL DATA & RECORD MANAGEMENT
# ==========================================

@api_view(["GET"])
@permission_classes([AllowAny])
def patient_clinical_records(request):
    """
    Returns the authenticated patient's complete clinical record history
    including consultation notes, vital signs, and prescriptions.
    Strictly isolated: Patients can never view other patients' records.
    """
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    consultation_notes = (
        ConsultationNote.objects.filter(patient=patient)
        .select_related("doctor__user", "organization", "patient")
        .order_by("-created_at")
    )
    vitals = (
        PatientVitals.objects.filter(patient=patient)
        .select_related("recorded_by", "organization", "patient")
        .order_by("-recorded_at")
    )
    prescriptions = (
        Prescription.objects.filter(patient=patient)
        .select_related("doctor", "doctor__user", "organization")
        .order_by("-created_at")
    )

    notes_serializer = ConsultationNoteSerializer(consultation_notes, many=True)
    vitals_serializer = PatientVitalsSerializer(vitals, many=True)
    rx_serializer = PrescriptionSerializer(prescriptions, many=True)

    log_audit_event(
        action=AuditLog.Action.CLINICAL_RECORD_VIEW,
        actor=patient,
        target_model="Patient",
        target_id=str(patient.id),
        request=request,
        details={"record_type": "all_patient_clinical_records"},
    )

    return Response({
        "patient_id": patient.id,
        "consultation_notes": notes_serializer.data,
        "vitals": vitals_serializer.data,
        "prescriptions": rx_serializer.data,
        "counts": {
            "notes": len(notes_serializer.data),
            "vitals": len(vitals_serializer.data),
            "prescriptions": len(rx_serializer.data),
        },
    }, status=status.HTTP_200_OK)


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def doctor_consultation_notes(request):
    """Read own in-scope notes, or author a note for one authorized encounter."""
    doctor, error_response = get_authenticated_doctor(request)
    if error_response:
        return error_response
    appointments = doctor_care_appointments(doctor)

    if request.method == "GET":
        context = ClinicalContextSerializer(data=request.query_params)
        if not context.is_valid():
            return invalid_clinical_payload(context)
        appointments = appointments.filter(**{
            "pk" if field == "appointment_id" else field: value
            for field, value in context.validated_data.items()
        })
        if context.validated_data and not appointments.exists():
            return clinical_access_denied(request, doctor.user, context.validated_data.get("patient_id"))
        notes = records_in_care_encounters(
            ConsultationNote.objects.filter(doctor=doctor), appointments,
            include_unlinked="appointment_id" not in context.validated_data,
        ).select_related("patient", "doctor__user", "organization", "appointment").order_by("-created_at")
        data = ConsultationNoteSerializer(notes, many=True).data
        return Response({"doctor_id": doctor.id, "count": len(data), "notes": data})

    payload = ConsultationWriteSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data

    with transaction.atomic():
        appointment, error = resolve_clinical_appointment(request, doctor.user, appointments, data)
        if error is not None:
            return error
        note = ConsultationNote.objects.create(
            patient=appointment.patient,
            doctor=doctor,
            organization=appointment.organization,
            appointment=appointment,
            symptoms=data["symptoms"],
            clinical_observations=data["clinical_observations"],
            diagnosis=data["diagnosis"],
            treatment_plan=data["treatment_plan"],
            follow_up_date=data.get("follow_up_date"),
        )
        log_audit_event(
            action=AuditLog.Action.CLINICAL_RECORD_CREATE,
            actor=doctor.user,
            organization=appointment.organization,
            target_model="ConsultationNote",
            target_id=str(note.id),
            request=request,
            details={"patient_id": appointment.patient_id, "appointment_id": appointment.id},
        )
        notify(appointment.patient_id, "MEDICAL_RECORD_UPDATED", appointment.pk, f"note:{note.pk}")
    return Response(
        {"message": "Consultation note recorded successfully.", "note": ConsultationNoteSerializer(note).data},
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def doctor_patient_records(request, patient_id):
    """Read records in the doctor's authorized encounters with this patient."""
    doctor, error_response = get_authenticated_doctor(request)
    if error_response:
        return error_response

    context = ClinicalContextSerializer(data=request.query_params)
    if not context.is_valid():
        return invalid_clinical_payload(context)
    filters = context.validated_data.copy()
    if filters.pop("patient_id", patient_id) != patient_id:
        return clinical_access_denied(request, doctor.user, patient_id)
    appointment_id = filters.pop("appointment_id", None)
    appointments = doctor_care_appointments(doctor).filter(patient_id=patient_id, **filters)
    if appointment_id is not None:
        appointments = appointments.filter(pk=appointment_id)
    encounter = appointments.select_related("patient").first()
    if encounter is None:
        return clinical_access_denied(request, doctor.user, patient_id)
    patient = encounter.patient

    notes = records_in_care_encounters(
        ConsultationNote.objects.filter(doctor=doctor), appointments,
        include_unlinked=appointment_id is None,
    ).select_related("patient", "doctor__user", "organization")
    vitals = clinician_vital_records(
        PatientVitals.objects.filter(patient=patient), appointments,
        doctor_user_id=doctor.user_id, include_unlinked=appointment_id is None,
    )
    prescriptions = records_in_care_encounters(
        Prescription.objects.filter(doctor=doctor), appointments,
        include_unlinked=appointment_id is None,
    ).select_related("patient", "doctor__user", "organization")

    log_audit_event(
        action=AuditLog.Action.CLINICAL_RECORD_VIEW,
        actor=doctor.user,
        target_model="Patient",
        target_id=str(patient_id),
        request=request,
        details={"viewed_sections": ["notes", "vitals", "prescriptions"]},
    )
    return Response({
        "patient": {
            "id": patient.id,
            "name": patient.get_full_name() or patient.username,
            "email": patient.email,
            "phone_number": patient.phone_number,
        },
        "consultation_notes": ConsultationNoteSerializer(notes, many=True).data,
        "vitals": PatientVitalsSerializer(vitals, many=True).data,
        "prescriptions": PrescriptionSerializer(prescriptions, many=True).data,
    })


def clinician_vital_records(records, appointments, *, doctor_user_id=None, include_unlinked=False):
    linked = records_in_care_encounters(records, appointments)
    if include_unlinked and doctor_user_id is not None:
        own_legacy = records_in_care_encounters(
            records.filter(appointment__isnull=True, recorded_by_id=doctor_user_id),
            appointments,
            include_unlinked=True,
        )
        linked = linked | own_legacy
    return linked.select_related("patient", "recorded_by", "organization")


@never_cache
@api_view(["POST", "GET"])
@permission_classes([AllowAny])
def clinical_vitals(request):
    """Patients read their own vitals; clinicians use authorized encounters and assignments."""
    actor, error = get_active_local_user(request)
    if error is not None:
        return error
    read = request.method == "GET"
    context = VitalsContextSerializer(data=request.query_params if read else request.data)
    if not context.is_valid():
        return invalid_clinical_payload(context)
    data = context.validated_data
    if not read:
        query_context = VitalsContextSerializer(data=request.query_params)
        if not query_context.is_valid():
            return invalid_clinical_payload(query_context)
        for field, value in query_context.validated_data.items():
            if field in data and data[field] != value:
                return clinical_access_denied(request, actor, data.get("patient_id"))
            data[field] = value
    patient_id = data.get("patient_id")
    organization_id = data.get("organization_id")
    appointment_id = data.get("appointment_id")
    task_id = data.get("care_task_id")

    if actor.role == User.Role.PATIENT:
        if not read or task_id is not None or (patient_id is not None and patient_id != actor.id):
            return clinical_access_denied(request, actor, patient_id)
        records = PatientVitals.objects.filter(patient=actor).select_related(
            "patient", "recorded_by", "organization"
        )
        if organization_id is not None:
            records = records.filter(organization_id=organization_id)
        if appointment_id is not None:
            records = records.filter(appointment_id=appointment_id)
        return vitals_response(actor.id, records)

    doctor = None
    tasks = None
    if actor.role == User.Role.DOCTOR and task_id is None:
        doctor = DoctorProfile.objects.filter(user=actor, is_verified=True).first()
    if doctor is not None:
        appointments = doctor_care_appointments(doctor)
    elif actor.role == User.Role.NURSE:
        nurse = NurseProfile.objects.filter(user=actor, is_verified=True).first()
        if nurse is None:
            return clinical_access_denied(request, actor, patient_id)
        tasks = nurse_assigned_tasks(nurse)
        if task_id is not None:
            tasks = tasks.filter(pk=task_id)
        appointments = Appointment.objects.filter(pk__in=tasks.values("appointment_id"))
    else:
        return clinical_access_denied(request, actor, patient_id)

    if read:
        if patient_id is None:
            return Response({"error": "patient_id is required."}, status=status.HTTP_400_BAD_REQUEST)
        appointments = appointments.filter(patient_id=patient_id)
        if organization_id is not None:
            appointments = appointments.filter(organization_id=organization_id)
        if appointment_id is not None:
            appointments = appointments.filter(pk=appointment_id)
        if not appointments.exists():
            return clinical_access_denied(request, actor, patient_id)
        records = clinician_vital_records(
            PatientVitals.objects.filter(patient_id=patient_id), appointments,
            doctor_user_id=actor.id if doctor is not None else None,
            include_unlinked=appointment_id is None,
        )
        return vitals_response(patient_id, records)

    with transaction.atomic():
        appointment, error = resolve_clinical_appointment(
            request, actor, appointments, data, task_supplied=task_id is not None
        )
        if error is not None:
            return error
        task = None
        if tasks is not None:
            assigned = list(tasks.select_for_update(of=("self",)).filter(
                appointment=appointment
            ).order_by("pk")[:2])
            if not assigned:
                return clinical_access_denied(request, actor, appointment.patient_id)
            if len(assigned) > 1:
                return Response(
                    {"error": "Select the care task for this encounter."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            task = assigned[0]

        body = request.data
        observations = PatientVitalsSerializer(data={
            "patient": appointment.patient_id,
            "organization": appointment.organization_id,
            "appointment": appointment.id,
            "recorded_by": actor.id,
            "systolic_bp": body.get("systolic_bp"),
            "diastolic_bp": body.get("diastolic_bp"),
            "blood_pressure": body.get("blood_pressure") or (
                f"{body['systolic_bp']}/{body['diastolic_bp']}"
                if body.get("systolic_bp") and body.get("diastolic_bp") else ""
            ),
            "heart_rate": body.get("heart_rate", body.get("pulse")),
            "temperature": body.get("temperature", body.get("temp")),
            "oxygen_saturation": body.get("oxygen_saturation", body.get("spo2")),
            "respiratory_rate": body.get("respiratory_rate"),
            "blood_glucose_mg_dl": body.get("blood_glucose_mg_dl"),
            "height": body.get("height"),
            "weight": body.get("weight"),
            "notes": body.get("notes", ""),
            **({"recorded_at": body["recorded_at"]} if "recorded_at" in body else {}),
        })
        if not observations.is_valid():
            return invalid_clinical_payload(observations)
        vital_record = observations.save()
        if task is not None and task.reviewed_at is None:
            measurements = {
                "bp": vital_record.blood_pressure, "pulse": vital_record.heart_rate,
                "temp": vital_record.temperature, "spo2": vital_record.oxygen_saturation,
                "respiratory_rate": vital_record.respiratory_rate,
                "blood_glucose_mg_dl": vital_record.blood_glucose_mg_dl,
            }
            task.vitals = {
                **(task.vitals or {}),
                **{key: str(value) for key, value in measurements.items() if value not in (None, "")},
            }
            task.save(update_fields=["vitals", "updated_at"])
        log_audit_event(
            action=AuditLog.Action.CLINICAL_RECORD_CREATE,
            actor=actor,
            organization=appointment.organization,
            target_model="PatientVitals",
            target_id=str(vital_record.id),
            request=request,
            details={"patient_id": appointment.patient_id, "appointment_id": appointment.id},
        )

        notify(appointment.patient_id, "MEDICAL_RECORD_UPDATED", appointment.pk, f"vitals:{vital_record.pk}")
    return Response(
        {"message": "Vital signs recorded successfully.", "vitals": observations.data},
        status=status.HTTP_201_CREATED,
    )


def vitals_response(patient_id, records):
    data = PatientVitalsSerializer(records.order_by("-recorded_at"), many=True).data
    return Response({"patient_id": patient_id, "count": len(data), "vitals": data})


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def superadmin_audit_logs(request):
    """
    Query system audit logs for administrative oversight and compliance tracking.
    Accessible exclusively to verified Super Admins.
    """
    superadmin, error_response = get_authenticated_superadmin(request)
    if error_response:
        return error_response

    queryset = AuditLog.objects.all().select_related("actor", "organization").order_by("-created_at")

    action_filter = request.query_params.get("action")
    if action_filter:
        queryset = queryset.filter(action=action_filter)

    target_filter = request.query_params.get("target_model")
    if target_filter:
        queryset = queryset.filter(target_model=target_filter)

    try:
        limit = max(1, min(int(request.query_params.get("limit", 100)), 500))
    except (ValueError, TypeError):
        limit = 100

    logs = queryset[:limit]
    serializer = AuditLogSerializer(logs, many=True)
    return Response({
        "count": len(serializer.data),
        "audit_logs": serializer.data,
        "actions": [
            {"value": value, "label": label}
            for value, label in [*AuditLog.Action.choices, *ADMIN_AUDIT_ACTIONS.items()]
        ],
    }, status=status.HTTP_200_OK)


# ==========================================
# PHASE 4: PUBLIC HEALTHCARE ECOSYSTEM & STORIES
# ==========================================

@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def public_hospital_detail(request, organization_id):
    """
    Public profile of an approved hospital or clinic.
    Exposes verified public info, departments, available doctors, and stories.
    Never exposes internal administrative credentials or records.
    """
    organization = (
        Organization.objects.filter(
            id=organization_id,
            verification_status=Organization.VerificationStatus.APPROVED,
        )
        .prefetch_related(
            Prefetch("departments", queryset=Department.objects.filter(is_active=True), to_attr="public_departments"),
            Prefetch(
                "memberships",
                queryset=OrganizationMembership.objects.filter(
                    role=User.Role.DOCTOR, is_active=True, user__role=User.Role.DOCTOR,
                    user__is_active=True, user__doctor_profile__is_verified=True,
                ).select_related("user__doctor_profile"),
                to_attr="public_doctor_memberships",
            ),
        )
        .first()
    )

    if organization is None:
        return Response(
            {"error": "Approved healthcare organization not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    serializer = PublicOrganizationDetailSerializer(organization)
    return Response(serializer.data, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([AllowAny])
def public_doctor_detail(request, doctor_id):
    """
    Public profile of a verified doctor.
    Exposes professional credentials, specialization, affiliated hospitals, and consultation fee.
    """
    doctor = (
        DoctorProfile.objects.filter(
            id=doctor_id,
            is_verified=True,
            user__role=User.Role.DOCTOR,
            user__is_active=True,
            user__organization_memberships__is_active=True,
            user__organization_memberships__role=OrganizationMembership.MembershipRole.DOCTOR,
            user__organization_memberships__organization__verification_status=Organization.VerificationStatus.APPROVED,
        )
        .select_related("user")
        .prefetch_related(Prefetch(
            "user__organization_memberships",
            queryset=OrganizationMembership.objects.filter(
                role=User.Role.DOCTOR, is_active=True,
                organization__verification_status=Organization.VerificationStatus.APPROVED,
            ).select_related("organization"),
            to_attr="public_doctor_memberships",
        ))
        .first()
    )

    if doctor is None:
        return Response(
            {"error": "Verified doctor profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    serializer = PublicDoctorDetailSerializer(doctor)
    return Response(serializer.data, status=status.HTTP_200_OK)


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def public_healthcare_stories(request):
    stories = visible_healthcare_stories(HealthcareStory.objects.select_related("organization"))
    category = request.query_params.get("category", "").strip().upper()
    if category:
        stories = stories.filter(category=category)
    organization_id = request.query_params.get("organization_id")
    if organization_id:
        context = ClinicalContextSerializer(data={"organization_id": organization_id})
        if not context.is_valid():
            return invalid_clinical_payload(context)
        stories = stories.filter(organization_id=context.validated_data["organization_id"])
    search = request.query_params.get("search", "").strip()
    if search:
        stories = stories.filter(Q(title__icontains=search) | Q(description__icontains=search))
    result = PublicHealthcareStorySerializer(stories[:50], many=True).data
    return Response({"count": len(result), "results": result})


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def public_healthcare_story_detail(request, story_id):
    story = visible_healthcare_stories(
        HealthcareStory.objects.select_related("organization")
    ).filter(pk=story_id).first()
    if story is None:
        return Response({"error": "Published healthcare story not found."}, status=404)
    return Response(PublicHealthcareStorySerializer(story).data)


def story_audit(request, actor, story, action, **details):
    log_audit_event(
        action=action, actor=actor, organization=story.organization, target_model="HealthcareStory",
        target_id=story.pk, request=request,
        details={"category": story.category, "status": story.status, **details},
    )


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
@transaction.atomic
def organization_stories(request, organization_id):
    actor, membership, error = get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    if request.method == "GET":
        stories = HealthcareStory.objects.filter(organization_id=organization_id).select_related("organization", "author")
        result = HealthcareStorySerializer(stories, many=True).data
        return Response({"count": len(result), "stories": result})

    organization = Organization.objects.select_for_update().get(pk=membership.organization_id)
    if organization.verification_status != Organization.VerificationStatus.APPROVED:
        return Response({"error": "Only approved organizations may create stories."}, status=403)
    payload = StoryWriteSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data.copy()
    if data.pop("expected_version", None) is not None:
        return Response({"error": "Create a draft before passing an existing story version."}, status=400)
    if data.pop("status", HealthcareStory.Status.DRAFT) != HealthcareStory.Status.DRAFT:
        return Response({"error": "Save a draft before requesting review."}, status=400)
    if data.get("category") == HealthcareStory.Category.PATIENT_SUCCESS_STORY and data.get("patient_consent_confirmed") is not True:
        return Response({"error": "Explicit patient consent must be confirmed for patient success stories."}, status=400)
    story = HealthcareStory.objects.create(organization=organization, author=actor, **data)
    story_audit(request, actor, story, AuditLog.Action.STORY_EDIT)
    return Response({"message": "Draft created.", "story": HealthcareStorySerializer(story).data}, status=201)


@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([AllowAny])
@transaction.atomic
def organization_story_detail(request, organization_id, story_id):
    actor, membership, error = get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    stories = HealthcareStory.objects.filter(organization_id=organization_id)
    if request.method != "GET":
        organization = Organization.objects.select_for_update().get(pk=membership.organization_id)
        if organization.verification_status != Organization.VerificationStatus.APPROVED:
            return Response({"error": "Only approved organizations may manage stories."}, status=403)
        stories = stories.select_for_update()
    story = stories.filter(pk=story_id).first()
    if story is None:
        return Response({"error": "Story not found."}, status=404)
    if request.method == "GET":
        return Response(HealthcareStorySerializer(story).data)
    if request.method == "DELETE":
        expected = request.query_params.get("expected_version")
        if expected:
            version = StoryWriteSerializer(data={"expected_version": expected}, partial=True)
            if not version.is_valid():
                return invalid_clinical_payload(version)
            if story.updated_at != version.validated_data["expected_version"]:
                return Response({"error": "The story changed. Reload it before archiving."}, status=409)
        if story.status != HealthcareStory.Status.ARCHIVED:
            story.status = HealthcareStory.Status.ARCHIVED
            story.is_active = False
            story.save(update_fields=["status", "is_active", "updated_at"])
            story_audit(request, actor, story, AuditLog.Action.STORY_TAKE_DOWN)
        return Response({"message": "Story archived."})
    if story.status == HealthcareStory.Status.ARCHIVED:
        return Response({"error": "An archived story cannot be edited or resubmitted."}, status=409)

    payload = StoryWriteSerializer(data=request.data, partial=True)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    fields = payload.validated_data.copy()
    if story.updated_at != fields.pop("expected_version", story.updated_at):
        return Response({"error": "The story changed. Reload it before making changes."}, status=409)
    desired = fields.pop("status", None)
    consent = fields.get("patient_consent_confirmed")
    success_story = HealthcareStory.Category.PATIENT_SUCCESS_STORY
    if story.category == success_story and consent is False:
        story.patient_consent_confirmed = False
        story.status = HealthcareStory.Status.ARCHIVED
        story.is_active = False
        story.save(update_fields=["patient_consent_confirmed", "status", "is_active", "updated_at"])
        story_audit(request, actor, story, AuditLog.Action.STORY_CONSENT_WITHDRAW)
        return Response({"message": "Consent withdrawn and story archived.", "story": HealthcareStorySerializer(story).data})

    category = fields.get("category", story.category)
    if category == success_story and (
        (story.category != success_story and consent is not True)
        or not fields.get("patient_consent_confirmed", story.patient_consent_confirmed)
    ):
        return Response({"error": "Explicit patient consent must be confirmed for patient success stories."}, status=400)

    changed = any(getattr(story, field) != value for field, value in fields.items())
    for field, value in fields.items():
        setattr(story, field, value)
    unreviewed_legacy = story.status == HealthcareStory.Status.PUBLISHED and story.moderated_by_id is None
    if changed or desired == HealthcareStory.Status.DRAFT or (
        unreviewed_legacy and desired == HealthcareStory.Status.PENDING_REVIEW
    ):
        story.status = HealthcareStory.Status.DRAFT
        story.published_at = None
        story.moderated_by = None
        story.moderation_notes = ""

    action = AuditLog.Action.STORY_EDIT
    if desired == HealthcareStory.Status.PENDING_REVIEW:
        if story.status not in (HealthcareStory.Status.DRAFT, HealthcareStory.Status.REJECTED):
            return Response({"error": "Only a draft or rejected story can be submitted."}, status=409)
        problem = publication_error(story)
        if problem:
            return Response({"error": problem}, status=400)
        story.status = HealthcareStory.Status.PENDING_REVIEW
        story.moderated_by = None
        story.moderation_notes = ""
        action = AuditLog.Action.STORY_SUBMIT
    story.save()
    story_audit(request, actor, story, action)
    return Response({"message": "Story updated.", "story": HealthcareStorySerializer(story).data})


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def superadmin_stories(request):
    _, error = get_authenticated_superadmin(request)
    if error is not None:
        return error
    stories = HealthcareStory.objects.select_related("organization", "author").order_by("-updated_at", "-id")
    status_filter = request.query_params.get("status")
    if status_filter:
        stories = stories.filter(status=status_filter)
    stories = admin_directory_search(stories, request, "title", "organization__name")
    if request.query_params.get("summary") == "1":
        summaries = stories.values("id", "title", "category", "status", "updated_at", "organization__name")
        rows, page = admin_page(summaries, request)
        for row in rows:
            row["organization_name"] = row.pop("organization__name")
        return Response({"count": len(rows), "stories": rows, **page})
    result = HealthcareStorySerializer(stories[:100], many=True).data
    return Response({"count": len(result), "stories": result})


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def superadmin_story_detail(request, story_id):
    _, error = get_authenticated_superadmin(request)
    if error is not None:
        return error
    story = HealthcareStory.objects.select_related("organization", "author").filter(pk=story_id).first()
    if story is None:
        return Response({"error": "Story not found."}, status=404)
    return Response({"story": HealthcareStorySerializer(story).data})


@api_view(["POST"])
@permission_classes([AllowAny])
@transaction.atomic
def superadmin_story_moderate(request, story_id):
    actor, error = get_authenticated_superadmin(request)
    if error is not None:
        return error
    payload = StoryModerationSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data
    if len(data["reason"]) > 2000:
        return Response({"error": "Review reasons are limited to 2,000 characters."}, status=400)
    organization_id = HealthcareStory.objects.filter(pk=story_id).values_list("organization_id", flat=True).first()
    organization = Organization.objects.select_for_update().filter(pk=organization_id).first()
    story = HealthcareStory.objects.select_for_update().filter(pk=story_id, organization=organization).first()
    if story is None:
        return Response({"error": "Story not found."}, status=404)
    if story.updated_at != data["review_version"]:
        return Response({"error": "The story changed. Reload it before moderating."}, status=409)

    action = data["action"]
    if action == "TAKE_DOWN":
        if story.status != HealthcareStory.Status.PUBLISHED:
            return Response({"error": "Only a published story can be taken down."}, status=409)
        story.status = HealthcareStory.Status.ARCHIVED
        story.is_active = False
        event = AuditLog.Action.STORY_TAKE_DOWN
    else:
        if story.status != HealthcareStory.Status.PENDING_REVIEW or not story.is_active:
            return Response({"error": "Only an active submitted story can be moderated."}, status=409)
        event = AuditLog.Action.STORY_MODERATE
        if action == "APPROVE":
            problem = publication_error(story)
            if problem:
                return Response({"error": problem}, status=400)
            story.status = HealthcareStory.Status.PUBLISHED
            story.published_at = timezone.now()
            event = AuditLog.Action.STORY_PUBLISH
        else:
            story.status = HealthcareStory.Status.REJECTED
            story.published_at = None
    story.moderated_by = actor
    story.moderation_notes = data["reason"]
    story.save()
    story_audit(request, actor, story, event, moderation_action=action)
    return Response({"message": "Moderation decision recorded.", "story": HealthcareStorySerializer(story).data})


@api_view(["GET"])
@permission_classes([AllowAny])
def patient_health_vault_overview(request):
    """
    Overview of patient's Health Vault: stats, recent documents, active doctor access.
    """
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    docs = MedicalDocument.objects.filter(patient=patient, is_archived=False)
    total_docs = docs.count()

    categories_count = {}
    for cat, label in MedicalDocument.Category.choices:
        c = docs.filter(category=cat).count()
        if c > 0:
            categories_count[cat] = {"label": label, "count": c}

    recent_docs = docs.order_by("-document_date", "-created_at")[:6]
    doc_serializer = MedicalDocumentSerializer(recent_docs, many=True)

    active_grants = active_vault_grants(
        DoctorAccessPermission.objects.filter(patient=patient)
    ).select_related("doctor__user", "organization")
    grant_serializer = DoctorAccessPermissionSerializer(active_grants, many=True)

    summary = get_patient_health_summary(patient)

    log_audit_event(
        action=AuditLog.Action.CLINICAL_RECORD_VIEW,
        actor=patient,
        target_model="HealthVault",
        target_id=str(patient.id),
        request=request,
        details={"view": "health_vault_overview"},
    )

    return Response({
        "patient_id": patient.id,
        "total_documents": total_docs,
        "categories_breakdown": categories_count,
        "recent_documents": doc_serializer.data,
        "active_doctor_grants": grant_serializer.data,
        "health_summary": summary,
    }, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([AllowAny])
def patient_documents(request):
    """
    List patient's medical documents with search and category filters.
    """
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    docs = MedicalDocument.objects.filter(patient=patient, is_archived=False).select_related(
        "patient", "related_doctor__user", "related_organization",
    )

    category = request.query_params.get("category", "").strip().upper()
    if category:
        docs = docs.filter(category=category)

    search = request.query_params.get("search", "").strip()
    if search:
        docs = docs.filter(
            Q(title__icontains=search)
            | Q(description__icontains=search)
            | Q(file_name__icontains=search)
        )

    serializer = MedicalDocumentSerializer(docs, many=True)
    return Response({
        "count": len(serializer.data),
        "documents": serializer.data,
    }, status=status.HTTP_200_OK)


def replay_document_upload(operation, patient):
    if operation.completed_at is None:
        note_upload_failure("replay", "pending")
        return Response({
            "error": "This upload is still being resolved.",
            "upload_status": "pending",
        }, status=409)
    document = MedicalDocument.objects.filter(pk=operation.document_id, patient=patient, is_archived=False).first()
    if document is not None:
        note_upload_failure("replay", "replayed")
        return Response({
            "message": "Medical document uploaded to Health Vault.",
            "document": MedicalDocumentSerializer(document).data,
        }, status=200)
    note_upload_failure("replay", "retry_allowed")
    return Response({
        "error": "There is no active document for this upload. You can submit the file again.",
        "upload_status": "retry_allowed",
    }, status=409)


@transaction.non_atomic_requests
@never_cache
@trace_vault_upload
@api_view(["POST"])
@permission_classes([AllowAny])
def patient_document_upload(request):
    trace_id = active_upload.get().request_id
    audit_ref = {"request_id": trace_id}
    with upload_stage("auth"):
        patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    with upload_stage("validation"):
        if "storage_path" in request.data:
            return Response({"error": "The server assigns the storage path."}, status=400)
        uploaded_file = request.FILES.get("file")
        valid, message, content_type, file_size = validate_medical_file(uploaded_file)
        if not valid:
            return Response({"error": message}, status=400)
        metadata = DocumentWriteSerializer(data=request.data)
        if not metadata.is_valid():
            return invalid_clinical_payload(metadata)
    data = metadata.validated_data
    appointment = None
    doctor_id = data.get("doctor_id")
    organization_id = data.get("organization_id")
    if "appointment_id" in data:
        appointment = Appointment.objects.filter(pk=data["appointment_id"], patient=patient).first()
        if appointment is None or (
            doctor_id is not None and doctor_id != appointment.doctor_id
        ) or (
            organization_id is not None and organization_id != appointment.organization_id
        ):
            return Response({"error": "The document references an invalid appointment."}, status=400)
        doctor_id, organization_id = appointment.doctor_id, appointment.organization_id
    else:
        if doctor_id is not None and not DoctorProfile.objects.filter(
            pk=doctor_id, is_verified=True, user__is_active=True,
        ).exists():
            return Response({"error": "The selected doctor is unavailable."}, status=400)
        if organization_id is not None and not Organization.objects.filter(
            pk=organization_id, verification_status=Organization.VerificationStatus.APPROVED,
        ).exists():
            return Response({"error": "The selected organization is unavailable."}, status=400)

    filename = safe_document_name(uploaded_file.name)
    attempt_id = data.get("upload_attempt_id")
    owner = str(patient.supabase_uid or patient.id)
    storage_path = generate_vault_storage_path(
        owner, os.path.splitext(filename)[1].lower(), attempt_id=attempt_id,
    )
    # The committed intent survives an interrupted upload or metadata transaction.
    kind = VaultStorageOperation.Kind.UPLOAD_CLEANUP
    ready_after = timezone.now() + RETRY_DELAY
    try:
        with upload_stage("journal"):
            if attempt_id:
                # The key extension describes the stored file. A replay shares the
                # patient's original reservation even if its extension changes.
                with transaction.atomic(durable=True):
                    if lock_vault_patient(patient.pk) is None:
                        return Response({"error": "Active patient account required."}, status=403)
                    variants = [generate_vault_storage_path(owner, extension, attempt_id=attempt_id) for extension in FILE_TYPES]
                    operation = VaultStorageOperation.objects.filter(kind=kind, storage_path__in=variants).order_by("pk").first()
                    created = operation is None
                    if created:
                        operation = VaultStorageOperation.objects.create(kind=kind, storage_path=storage_path, ready_after=ready_after)
                if not created:
                    with upload_stage("replay"):
                        return replay_document_upload(operation, patient)
            else:
                operation = VaultStorageOperation.objects.create(
                    kind=kind, storage_path=storage_path, ready_after=ready_after,
                )
    except DatabaseError:
        note_upload_failure("journal", "database_error")
        log_audit_event(action=AuditLog.Action.DOCUMENT_UPLOAD_FAILED, actor=patient,
                        target_model="MedicalDocument", request=request,
                        details={**audit_ref, "outcome": "database_error", "phase": "journal"})
        return Response({"error": "The upload service is temporarily unavailable.", "upload_status": "pending"}, status=503)

    stored = False
    phase = "journal"
    try:
        with upload_stage("transaction"), transaction.atomic(durable=True):
            with upload_stage("journal_lock"):
                operation = VaultStorageOperation.objects.select_for_update().get(pk=operation.pk)
                if operation.completed_at is not None:
                    # Cleanup finished before this request acquired the operation lock.
                    return replay_document_upload(operation, patient)
            phase = "file_read"
            with upload_stage(phase):
                contents = uploaded_file.read()
            phase = "storage_write"
            upload_vault_object(storage_path, contents, content_type)
            stored = True
            phase = "metadata"
            with upload_stage(phase):
                document = MedicalDocument.objects.create(
                    patient=patient, uploaded_by=patient,
                    title=data.get("title", filename), category=data.get("category", MedicalDocument.Category.OTHER),
                    description=data.get("description", ""), document_date=data.get("document_date", timezone.localdate()),
                    related_doctor_id=doctor_id, related_organization_id=organization_id, related_appointment=appointment,
                    storage_path=storage_path, file_name=filename, file_type=content_type, file_size=file_size,
                )
                operation.document = document
                operation.completed_at = timezone.now()
                operation.save(update_fields=["document", "completed_at"])
            phase = "metadata_commit"
    except (DatabaseError, VaultStorageError, OSError) as error:
        outcome = "file_io_error" if isinstance(error, OSError) else "database_error"
        if isinstance(error, VaultStorageError):
            outcome = error.code
            phase = error.phase or phase
        before_write = phase == "file_read" or (isinstance(error, VaultStorageError) and error.before_write)
        upload_status = "pending"
        try:
            with upload_stage("cleanup"):
                mark_storage_failure(operation.pk, outcome, before_write=before_write)
                if before_write:
                    upload_status = "retry_allowed"
                if stored and not reconcile_storage_operation(operation.pk, immediate=True):
                    log_audit_event(action=AuditLog.Action.DOCUMENT_STORAGE_FAILED, actor=patient,
                                    target_model="VaultStorageOperation", target_id=operation.pk, request=request,
                                    details={**audit_ref, "outcome": "pending"})
        except DatabaseError:
            logger.error("Vault upload cleanup remains pending. request_id=%s", trace_id)
        note_upload_failure(phase, outcome)
        with upload_stage("audit"):
            log_audit_event(action=AuditLog.Action.DOCUMENT_UPLOAD_FAILED, actor=patient,
                            target_model="VaultStorageOperation", target_id=operation.pk, request=request,
                            details={**audit_ref, "outcome": outcome, "phase": phase})
        return Response({
            "error": (
                "The upload stopped before the file reached Storage. Please try again in a moment."
                if upload_status == "retry_allowed" else "The upload could not be confirmed."
            ),
            "upload_status": upload_status,
        }, status=503)

    with upload_stage("audit"):
        log_audit_event(action=AuditLog.Action.DOCUMENT_UPLOAD, actor=patient, target_model="MedicalDocument",
                        target_id=document.pk, request=request,
                        details={**audit_ref, "category": document.category, "file_size": file_size, "file_type": content_type})
    return Response({
        "message": "Medical document uploaded to Health Vault.",
        "document": MedicalDocumentSerializer(document).data,
    }, status=201)


@transaction.non_atomic_requests
@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([AllowAny])
def patient_document_detail(request, document_id):
    """
    GET: Retrieve document details.
    PATCH: Edit document metadata (title, category, description, date).
    DELETE: Soft-archive and remove from private storage.
    """
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    if request.method == "DELETE":
        return archive_patient_document(request, patient, document_id)

    doc = MedicalDocument.objects.filter(id=document_id, patient=patient, is_archived=False).first()
    if doc is None:
        return Response({"error": "Document not found or access denied."}, status=status.HTTP_404_NOT_FOUND)

    if request.method == "GET":
        log_audit_event(
            action=AuditLog.Action.DOCUMENT_VIEW,
            actor=patient,
            target_model="MedicalDocument",
            target_id=str(doc.id),
            request=request,
            details={"category": doc.category},
        )
        serializer = MedicalDocumentSerializer(doc)
        return Response(serializer.data, status=status.HTTP_200_OK)

    # PATCH
    data = request.data
    if "title" in data:
        t = str(data["title"]).strip()
        if t:
            doc.title = t

    if "category" in data:
        c = str(data["category"]).strip().upper()
        if c in MedicalDocument.Category.values:
            doc.category = c

    if "description" in data:
        doc.description = str(data["description"]).strip()

    if "document_date" in data:
        try:
            doc.document_date = datetime.strptime(str(data["document_date"]), "%Y-%m-%d").date()
        except ValueError:
            pass

    doc.save()
    log_audit_event(
        action=AuditLog.Action.DOCUMENT_UPDATE,
        actor=patient,
        target_model="MedicalDocument",
        target_id=str(doc.id),
        request=request,
        details={"category": doc.category},
    )

    serializer = MedicalDocumentSerializer(doc)
    return Response({
        "message": "Document metadata updated successfully.",
        "document": serializer.data,
    }, status=status.HTTP_200_OK)


def archive_patient_document(request, patient, document_id):
    try:
        with transaction.atomic(durable=True):
            if lock_vault_patient(patient.pk) is None:
                return Response({"error": "Active patient account required."}, status=403)
            document = MedicalDocument.objects.select_for_update().filter(pk=document_id, patient=patient).first()
            if document is None:
                return Response({"error": "Document not found or access denied."}, status=404)
            if not document.is_archived:
                document.is_archived = True
                document.save(update_fields=["is_archived", "updated_at"])
                log_audit_event(action=AuditLog.Action.DOCUMENT_ARCHIVE, actor=patient,
                                target_model="MedicalDocument", target_id=document.pk, request=request)
            operation, _ = VaultStorageOperation.objects.get_or_create(
                storage_path=document.storage_path, kind=VaultStorageOperation.Kind.DOCUMENT_DELETE,
                defaults={"document": document},
            )
    except DatabaseError:
        return Response({"error": "The document could not be archived. Please retry."}, status=503)

    if operation.completed_at is not None:
        return Response({"message": "Document archived and file removed.", "deletion_status": "completed"})
    try:
        completed = reconcile_storage_operation(operation.pk)
    except DatabaseError:
        logger.error("Vault document deletion remains pending.", extra={"operation_id": operation.pk})
        completed = False
    log_audit_event(
        action=AuditLog.Action.DOCUMENT_STORAGE_REMOVED if completed else AuditLog.Action.DOCUMENT_STORAGE_FAILED,
        actor=patient, target_model="MedicalDocument", target_id=document.pk, request=request,
        details={"outcome": "confirmed_absent" if completed else "pending"},
    )
    if completed:
        return Response({"message": "Document archived and file removed.", "deletion_status": "completed"})
    return Response({
        "message": "Document archived. Physical file removal is pending.",
        "deletion_status": "pending",
    }, status=202)


class AuditedVaultBody:
    def __init__(self, stream, record):
        self.stream = stream
        self.record = record
        self.iterator = self.transfer()

    def __iter__(self):
        return self.iterator

    def transfer(self):
        transferred = 0
        outcome = "interrupted"
        self.record(AuditLog.Action.DOCUMENT_TRANSFER_STARTED)
        try:
            for chunk in self.stream.chunks():
                transferred += len(chunk)
                yield chunk
            outcome = None
        except VaultStorageError as error:
            outcome = error.code
            raise
        finally:
            event = AuditLog.Action.DOCUMENT_TRANSFER_FAILED if outcome else AuditLog.Action.DOCUMENT_TRANSFER_COMPLETED
            self.record(event, bytes_streamed=transferred, outcome=outcome)

    def close(self):
        try:
            self.iterator.close()
        finally:
            self.stream.close()


def authorized_vault_download(request, actor, document, organization=None):
    def record(event, **details):
        log_audit_event(action=event, actor=actor, organization=organization,
                        target_model="MedicalDocument", target_id=document.pk, request=request,
                        details={"patient_id": document.patient_id, **details})

    record(AuditLog.Action.DOCUMENT_ACCESS_AUTHORIZED)
    try:
        stream = open_vault_object(document)
    except VaultStorageError as error:
        record(AuditLog.Action.DOCUMENT_TRANSFER_FAILED, outcome=error.code)
        return Response({"error": "This document is temporarily unavailable."}, status=503)

    filename = safe_document_name(document.file_name) or f"medical-document-{document.pk}.{document.storage_path.rpartition('.')[2]}"
    response = StreamingHttpResponse(AuditedVaultBody(stream, record), content_type=document.file_type)
    response["Content-Disposition"] = content_disposition_header(True, filename)
    response["Content-Length"] = str(document.file_size)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
@transaction.atomic
def patient_document_download(request, document_id):
    patient, error = get_authenticated_patient(request)
    log_audit_event(action=AuditLog.Action.DOCUMENT_ACCESS_REQUESTED, actor=patient,
                    target_model="MedicalDocument", target_id=document_id, request=request)
    document = None
    if error is None and lock_vault_patient(patient.pk) is not None:
        document = MedicalDocument.objects.filter(pk=document_id, patient=patient, is_archived=False).first()
    if document is None:
        log_audit_event(action=AuditLog.Action.DOCUMENT_ACCESS_DENIED, actor=patient,
                        target_model="MedicalDocument", target_id=document_id, request=request)
        return error if error is not None else Response({"error": "Document not found or access denied."}, status=404)
    return authorized_vault_download(request, patient, document)


@api_view(["GET"])
@permission_classes([AllowAny])
def patient_health_timeline_view(request):
    """
    Complete chronological timeline of patient health events.
    """
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    timeline = get_patient_timeline(patient)
    return Response({
        "patient_id": patient.id,
        "count": len(timeline),
        "timeline": timeline,
    }, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([AllowAny])
def patient_health_summary_view(request):
    """
    Authorized high-level patient health summary.
    """
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    summary = get_patient_health_summary(patient)
    return Response(summary, status=status.HTTP_200_OK)


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def patient_doctor_access(request):
    """List grants or atomically replace the patient's grant for one eligible doctor."""
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error

    grants = DoctorAccessPermission.objects.filter(patient=patient)
    if request.method == "GET":
        data = DoctorAccessPermissionSerializer(
            grants.select_related("doctor__user", "organization").order_by("-granted_at"), many=True
        ).data
        return Response({"count": len(data), "doctor_access_grants": data})

    payload = DoctorAccessGrantWriteSerializer(data=request.data)
    if not payload.is_valid():
        return invalid_clinical_payload(payload)
    data = payload.validated_data

    with transaction.atomic():
        if lock_vault_patient(patient.id) is None:
            return Response({"error": "Active patient account required."}, status=status.HTTP_403_FORBIDDEN)
        doctor = DoctorProfile.objects.filter(
            pk=data["doctor_id"], is_verified=True, user__is_active=True, user__role=User.Role.DOCTOR,
        ).select_related("user").first()
        if doctor is None:
            return Response({"error": "Active verified doctor not found."}, status=status.HTTP_404_NOT_FOUND)
        organization_id, error = vault_care_organization(doctor, patient, data.get("organization_id"))
        if error is not None:
            return error

        now = timezone.now()
        expires_at = data.get("expires_at")
        if expires_at is not None and expires_at <= now:
            return Response({"error": "Expiry must be in the future."}, status=status.HTTP_400_BAD_REQUEST)
        previous = grants.filter(doctor=doctor, status=DoctorAccessPermission.Status.ACTIVE)
        previous.filter(expires_at__lte=now).update(status=DoctorAccessPermission.Status.EXPIRED)
        previous.update(status=DoctorAccessPermission.Status.REVOKED, revoked_at=now, revoked_by=patient)
        grant = DoctorAccessPermission.objects.create(
            patient=patient,
            doctor=doctor,
            organization_id=organization_id,
            scope=data["scope"],
            expires_at=expires_at,
            notes=data["notes"],
        )
        log_audit_event(
            action=AuditLog.Action.DOCTOR_ACCESS_GRANT,
            actor=patient,
            organization=grant.organization,
            target_model="DoctorAccessPermission",
            target_id=str(grant.id),
            request=request,
            details={"doctor_id": doctor.id, "scope": grant.scope, "expires_at": str(grant.expires_at)},
        )
        notify(patient.pk, "VAULT_PERMISSION_CHANGED", grant.pk, "granted")
    return Response({
        "message": f"Health Vault access granted to Dr. {doctor.user.get_full_name()}.",
        "grant": DoctorAccessPermissionSerializer(grant).data,
    }, status=status.HTTP_201_CREATED)


@api_view(["DELETE"])
@permission_classes([AllowAny])
@transaction.atomic
def patient_doctor_access_revoke(request, permission_id):
    """Revoke future Mediqo authorization for this grant."""
    patient, error = get_authenticated_patient(request)
    if error is not None:
        return error
    if lock_vault_patient(patient.id) is None:
        return Response({"error": "Active patient account required."}, status=status.HTTP_403_FORBIDDEN)

    grant = active_vault_grants(
        DoctorAccessPermission.objects.select_for_update().filter(pk=permission_id, patient=patient)
    ).first()
    if grant is None:
        return Response({"error": "Active access grant not found."}, status=status.HTTP_404_NOT_FOUND)

    grant.status = DoctorAccessPermission.Status.REVOKED
    grant.revoked_at = timezone.now()
    grant.revoked_by = patient
    grant.save(update_fields=["status", "revoked_at", "revoked_by"])
    log_audit_event(
        action=AuditLog.Action.DOCTOR_ACCESS_REVOKE,
        actor=patient,
        organization=grant.organization,
        target_model="DoctorAccessPermission",
        target_id=str(grant.id),
        request=request,
        details={"doctor_id": grant.doctor_id, "scope": grant.scope},
    )
    notify(patient.pk, "VAULT_PERMISSION_CHANGED", grant.pk, "revoked")
    return Response({
        "message": "Health Vault access revoked for future requests. Previously issued links may remain valid until expiry.",
        "permission_id": grant.id,
        "status": grant.status,
    })


@api_view(["GET"])
@permission_classes([AllowAny])
def patient_access_history(request):
    """
    Transparent access history for the authenticated patient, showing when
    doctors or staff viewed or downloaded their clinical records.
    """
    patient, error_response = get_authenticated_patient(request)
    if error_response:
        return error_response

    # Query audit logs relating to this patient
    logs = (
        AuditLog.objects.filter(
            Q(details__patient_id=patient.id)
            | Q(target_model="Patient", target_id=str(patient.id))
            | Q(target_model="HealthVault", target_id=str(patient.id))
            | Q(target_model="MedicalDocument", actor=patient)
            | Q(target_model="DoctorAccessPermission", actor=patient)
        )
        .select_related("actor")
        .order_by("-created_at")[:50]
    )

    results = []
    for log in logs:
        results.append({
            "id": log.id,
            "action": log.get_action_display() if hasattr(log, "get_action_display") else log.action,
            "actor_name": log.actor.get_full_name() or log.actor.username if log.actor else "System",
            "actor_role": log.actor_role,
            "timestamp": log.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            "target": log.target_model,
        })

    return Response({
        "patient_id": patient.id,
        "count": len(results),
        "access_logs": results,
    }, status=status.HTTP_200_OK)


# -------------------------------------------------------------
# DOCTOR PATIENT VAULT ENDPOINTS
# -------------------------------------------------------------

def lock_vault_patient(patient_id):
    """Serialize doctor Vault decisions with grant replacement and revocation."""
    return User.objects.select_for_update().filter(
        pk=patient_id, role=User.Role.PATIENT, is_active=True
    ).first()


def vault_care_organization(doctor, patient, organization_id, *, legacy_granted_at=None):
    if organization_id is None and legacy_granted_at is not None:
        # A legacy grant must not move to an unrelated facility after offboarding.
        original_contexts = list(
            Appointment.objects.filter(
                doctor=doctor, patient=patient, status__in=CARE_APPOINTMENT_STATUSES,
                created_at__lte=legacy_granted_at,
            ).order_by("organization_id").values_list("organization_id", flat=True).distinct()[:2]
        )
        if len(original_contexts) != 1:
            return None, Response(
                {"error": "Access denied: this legacy grant has no single original care organization."},
                status=status.HTTP_403_FORBIDDEN,
            )
        organization_id = original_contexts[0]

    appointments = doctor_care_appointments(doctor).filter(patient=patient)
    if organization_id is not None:
        appointments = appointments.filter(organization_id=organization_id)
    organizations = list(
        appointments.order_by("organization_id").values_list("organization_id", flat=True).distinct()[:2]
    )
    if not organizations:
        return None, Response(
            {"error": "Access denied: no authorized care relationship in the organization."},
            status=status.HTTP_403_FORBIDDEN,
        )
    if len(organizations) > 1:
        return None, Response(
            {"error": "Select the organization for this access grant."}, status=status.HTTP_400_BAD_REQUEST
        )
    return organizations[0], None


def doctor_vault_context(request, patient_id, *, download_document_id=None):
    """Resolve exactly one current, tenant-backed grant while holding the patient lock."""
    doctor, error = get_authenticated_doctor(request)
    actor = doctor.user if doctor is not None else None
    if download_document_id is not None:
        log_audit_event(action=AuditLog.Action.DOCUMENT_ACCESS_REQUESTED, actor=actor,
                        target_model="MedicalDocument", target_id=download_document_id, request=request)
    if error is not None:
        if download_document_id is not None:
            log_audit_event(action=AuditLog.Action.DOCUMENT_ACCESS_DENIED,
                            target_model="MedicalDocument", target_id=download_document_id, request=request)
        return None, None, error
    organization_id, organization_error = clinician_organization(request)
    if organization_error is not None:
        return None, None, organization_error
    patient = lock_vault_patient(patient_id)
    if patient is None:
        if download_document_id is not None:
            log_audit_event(action=AuditLog.Action.DOCUMENT_ACCESS_DENIED, actor=actor,
                            target_model="MedicalDocument", target_id=download_document_id, request=request)
        return None, None, Response({"error": "Patient not found."}, status=status.HTTP_404_NOT_FOUND)

    grant = active_vault_grants(
        DoctorAccessPermission.objects.select_for_update().filter(doctor=doctor, patient=patient)
    ).first()
    if grant is not None:
        care_organization_id, care_error = vault_care_organization(
            doctor, patient, grant.organization_id, legacy_granted_at=grant.granted_at
        )
        if care_error is None and (organization_id is None or organization_id == care_organization_id):
            return patient, grant, None

    log_audit_event(
        action=AuditLog.Action.UNAUTHORIZED_ACCESS_ATTEMPT,
        actor=doctor.user,
        target_model="HealthVault",
        target_id=str(patient_id),
        request=request,
        details={"patient_id": patient_id, "reason": "No valid grant backed by an authorized encounter"},
    )
    if download_document_id is not None:
        log_audit_event(action=AuditLog.Action.DOCUMENT_ACCESS_DENIED, actor=actor,
                        target_model="MedicalDocument", target_id=download_document_id, request=request)
    return None, None, Response({
        "error": "Access denied: an active Vault grant and authorized care relationship are required.",
        "access_required": True,
    }, status=status.HTTP_403_FORBIDDEN)


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
@transaction.atomic
def doctor_patient_vault_overview(request, patient_id):
    patient, grant, error = doctor_vault_context(request, patient_id)
    if error is not None:
        return error

    full_vault = grant.scope == DoctorAccessPermission.Scope.FULL_VAULT
    permitted_documents = documents_for_grant(grant).select_related("patient", "related_doctor__user", "related_organization")
    documents = MedicalDocumentSerializer(
        permitted_documents, many=True, context={"restricted_vault": not full_vault}
    ).data
    summary = get_patient_health_summary(patient, documents=permitted_documents) if (
        full_vault and request.query_params.get("include") != "documents"
    ) else None
    log_audit_event(
        action=AuditLog.Action.DOCUMENT_VIEW,
        actor=grant.doctor.user,
        organization=grant.organization,
        target_model="HealthVault",
        target_id=str(patient_id),
        request=request,
        details={"patient_id": patient_id, "scope": grant.scope},
    )
    return Response({
        "patient": {"id": patient.id, "name": patient.get_full_name() or patient.username},
        "granted_scope": grant.scope,
        "organization_id": grant.organization_id,
        "permission_expires_at": grant.expires_at,
        "total_accessible_documents": len(documents),
        "documents": documents,
        "health_summary": summary,
    })


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
@transaction.atomic
def doctor_patient_documents(request, patient_id):
    _, grant, error = doctor_vault_context(request, patient_id)
    if error is not None:
        return error

    documents = MedicalDocumentSerializer(
        documents_for_grant(grant), many=True,
        context={"restricted_vault": grant.scope != DoctorAccessPermission.Scope.FULL_VAULT},
    ).data
    return Response({
        "patient_id": patient_id,
        "scope": grant.scope,
        "count": len(documents),
        "documents": documents,
    })


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
@transaction.atomic
def doctor_patient_document_download(request, patient_id, document_id):
    _, grant, error = doctor_vault_context(request, patient_id, download_document_id=document_id)
    if error is not None:
        return error

    document = documents_for_grant(grant).filter(pk=document_id).first()
    if document is None or (grant.expires_at is not None and grant.expires_at <= timezone.now()):
        log_audit_event(action=AuditLog.Action.DOCUMENT_ACCESS_DENIED, actor=grant.doctor.user,
                        target_model="MedicalDocument", target_id=document_id, request=request,
                        details={"patient_id": patient_id})
        return Response({"error": "Document not found or outside the granted scope."}, status=404)
    return authorized_vault_download(request, grant.doctor.user, document, grant.organization)


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
@transaction.atomic
def doctor_patient_timeline(request, patient_id):
    patient, grant, error = doctor_vault_context(request, patient_id)
    if error is not None:
        return error

    documents = documents_for_grant(grant)
    if grant.scope == DoctorAccessPermission.Scope.FULL_VAULT:
        timeline = get_patient_timeline(patient, documents=documents)
    else:
        timeline = get_document_timeline(documents)
    log_audit_event(
        action=AuditLog.Action.CLINICAL_RECORD_VIEW,
        actor=grant.doctor.user,
        organization=grant.organization,
        target_model="HealthTimeline",
        target_id=str(patient_id),
        request=request,
        details={"patient_id": patient_id, "scope": grant.scope},
    )
    return Response({"patient_id": patient_id, "count": len(timeline), "timeline": timeline})
