from hashlib import sha256
from uuid import UUID

from django.db import connection
from django.db.models import Prefetch, Q
from django.utils import timezone

from .models import DoctorDepartment, DoctorProfile, NurseProfile, Organization, OrganizationMembership, User
from .organization_operations_models import OrganizationAnnouncement, STAFF_ROLES, StaffDepartment
from .roster_models import StaffLeave, StaffShift


def token_digest(token):
    return sha256(token.encode("ascii")).hexdigest()


def organization_staff(organization_id):
    return OrganizationMembership.objects.filter(
        organization_id=organization_id, role__in=STAFF_ROLES,
    )


def active_membership(organization_id, user):
    return OrganizationMembership.objects.filter(
        organization_id=organization_id, organization__verification_status=Organization.VerificationStatus.APPROVED,
        user=user, user__is_active=True, user__role=user.role, role=user.role, is_active=True,
    )


def lock_approved_organization(organization_id):
    return Organization.objects.select_for_update(no_key=connection.vendor == "postgresql").filter(
        pk=organization_id, verification_status=Organization.VerificationStatus.APPROVED,
    ).first()


def membership_list(query, organization_id):
    return query.select_related("user__doctor_profile", "user__nurse_profile").prefetch_related(
        Prefetch("staff_department_assignments", queryset=StaffDepartment.objects.filter(
            department__organization_id=organization_id,
        ), to_attr="department_assignments"),
        Prefetch("user__doctor_profile__department_assignments", queryset=DoctorDepartment.objects.filter(
            organization_id=organization_id, department__organization_id=organization_id,
        ), to_attr="organization_assignments"),
    )


def membership_data(membership):
    user = membership.user
    if membership.role == User.Role.DOCTOR:
        profile = getattr(user, "doctor_profile", None)
        assignments = getattr(profile, "organization_assignments", [])
    elif membership.role == User.Role.NURSE:
        profile = getattr(user, "nurse_profile", None)
        assignments = membership.department_assignments
    else:
        profile = None
        assignments = membership.department_assignments
    return {
        "id": membership.pk,
        "user_id": user.pk,
        "name": user.get_full_name() or user.username,
        "email": user.email,
        "role": membership.role,
        "is_active": membership.is_active and user.is_active,
        "membership_active": membership.is_active,
        "is_verified": profile.is_verified if profile else membership.role == User.Role.RECEPTIONIST,
        "department_ids": sorted({row.department_id for row in assignments}),
    }


def update_staff_departments(membership, identifiers):
    if membership.role == User.Role.DOCTOR:
        profile = getattr(membership.user, "doctor_profile", None)
        if profile is None:
            return False
        rows = DoctorDepartment.objects.filter(
            doctor=profile, organization_id=membership.organization_id,
            department__organization_id=membership.organization_id,
        )
        rows.filter(department__is_active=True).exclude(department_id__in=identifiers).delete()
        DoctorDepartment.objects.bulk_create([
            DoctorDepartment(doctor=profile, organization_id=membership.organization_id, department_id=identifier)
            for identifier in identifiers
        ], ignore_conflicts=True)
    else:
        rows = StaffDepartment.objects.filter(
            membership=membership, department__organization_id=membership.organization_id,
        )
        rows.filter(department__is_active=True).exclude(department_id__in=identifiers).delete()
        StaffDepartment.objects.bulk_create([
            StaffDepartment(membership=membership, department_id=identifier)
            for identifier in identifiers
        ], ignore_conflicts=True)
    return True


def set_staff_membership_active(membership, active):
    """Deactivate under the staff account lock so future roster entries cannot reappear."""
    if membership.is_active == active:
        return
    membership.is_active = active
    membership.save(update_fields=["is_active"])
    if not active:
        now = timezone.now()
        period = {"organization_id": membership.organization_id, "staff_id": membership.user_id, "ends_at__gt": now}
        StaffShift.objects.filter(**period, cancelled_at__isnull=True).update(cancelled_at=now, updated_at=now)
        StaffLeave.objects.filter(
            **period, status__in=(StaffLeave.Status.PENDING, StaffLeave.Status.APPROVED),
        ).update(status=StaffLeave.Status.CANCELLED)


def verified_provider_identity(provider_user):
    """The invitation capability is bound to a provider-confirmed email address."""
    if provider_user is None or not getattr(provider_user, "email_confirmed_at", None):
        return None
    try:
        uid = UUID(str(provider_user.id))
    except (ValueError, AttributeError):
        return None
    email = (getattr(provider_user, "email", "") or "").strip().lower()
    return (uid, email) if email else None


def provision_staff_account(uid, invitation, data):
    user = User(
        username=f"staff-{uid.hex}",
        email=invitation.email,
        supabase_uid=uid,
        first_name=data["full_name"],
        role=invitation.role,
    )
    user.set_unusable_password()
    user.save()
    profile = {"user": user, "qualification": data.get("qualification"), "license_number": data.get("license_number")}
    if user.role == User.Role.DOCTOR:
        DoctorProfile.objects.create(specialization=data["specialization"], **profile)
    elif user.role == User.Role.NURSE:
        NurseProfile.objects.create(**profile)
    return user


def visible_announcements(organization_id, actor, membership, now):
    query = OrganizationAnnouncement.objects.filter(
        organization_id=organization_id,
    ).filter(Q(department__isnull=True) | Q(department__organization_id=organization_id))
    if membership.role != User.Role.ORGANIZATION_ADMIN:
        if actor.role == User.Role.DOCTOR:
            departments = DoctorDepartment.objects.filter(
                organization_id=organization_id, doctor__user=actor, department__organization_id=organization_id,
            ).values("department_id")
        else:
            departments = StaffDepartment.objects.filter(
                membership=membership, department__organization_id=organization_id,
            ).values("department_id")
        query = query.filter(
            publish_at__lte=now, archived_at__isnull=True, target_role__in=("", membership.role),
        ).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now)).filter(
            Q(department__isnull=True) | Q(department__is_active=True, department_id__in=departments),
        )
    return query


def announcement_data(announcement, read_at, now):
    if announcement.archived_at is not None:
        state = "ARCHIVED"
    elif announcement.expires_at is not None and announcement.expires_at <= now:
        state = "EXPIRED"
    elif announcement.publish_at > now:
        state = "SCHEDULED"
    else:
        state = "PUBLISHED"
    return {
        "id": announcement.pk, "title": announcement.title, "body": announcement.body,
        "department_id": announcement.department_id, "target_role": announcement.target_role,
        "publish_at": announcement.publish_at, "expires_at": announcement.expires_at,
        "status": state, "read_at": read_at,
    }
