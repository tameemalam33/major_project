from datetime import timedelta
from secrets import token_urlsafe

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from . import views
from .clinical_services import log_audit_event
from .models import AuditLog, Department, OrganizationMembership, User
from .organization_operations_models import OrganizationAnnouncement, OrganizationAnnouncementRead, StaffInvitation
from .organization_operations_serializers import AnnouncementWrite, InviteAccept, InviteCreate, MembershipChange, MembershipFilter
from .organization_operations_services import (
    active_membership, announcement_data, lock_approved_organization, membership_data, membership_list, organization_staff,
    provision_staff_account, set_staff_membership_active, token_digest, update_staff_departments, verified_provider_identity,
    visible_announcements,
)
from .scheduling import lock_schedule_accounts


INVITE_DURATION = timedelta(days=7)
INVITE_UNAVAILABLE = {"error": "This invitation is unavailable. Ask the organization for a new invitation."}


def _audit(action, request, actor, organization, target, identifier):
    log_audit_event(
        action, actor=actor, organization=organization, target_model=target, target_id=identifier, request=request,
    )


def _invitation_data(invite, now):
    state = invite.state
    if state == StaffInvitation.State.PENDING and invite.expires_at <= now:
        state = StaffInvitation.State.EXPIRED
    return {
        "id": invite.pk, "email": invite.email, "role": invite.role, "state": state,
        "expires_at": invite.expires_at, "created_at": invite.created_at,
    }


def _locked_admin_organization(actor, organization_id):
    organization = lock_approved_organization(organization_id)
    if organization is not None and active_membership(organization_id, actor).exists():
        return organization
    return None


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def staff_invitations(request, organization_id):
    actor, _, error = views.get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    now = timezone.now()
    invitations = StaffInvitation.objects.filter(organization_id=organization_id)
    if request.method == "GET":
        return Response({"invitations": [_invitation_data(invite, now) for invite in invitations]})

    payload = InviteCreate(data=request.data)
    if not payload.is_valid():
        return views.invalid_clinical_payload(payload)
    email = payload.validated_data["email"].lower()
    role = payload.validated_data["role"]
    with transaction.atomic():
        lock_schedule_accounts(actor.pk)
        organization = _locked_admin_organization(actor, organization_id)
        if organization is None:
            return Response({"error": "Organization access denied."}, status=403)
        now = timezone.now()
        pending = invitations.filter(email=email, state=StaffInvitation.State.PENDING)
        pending.filter(expires_at__lte=now).update(state=StaffInvitation.State.EXPIRED)
        if pending.exists():
            return Response({"error": "An active invitation already exists for this address."}, status=409)
        if organization_staff(organization_id).filter(user__email__iexact=email, is_active=True).exists():
            return Response({"error": "This address already has an active staff membership here."}, status=409)
        token = token_urlsafe(32)
        invitation = StaffInvitation.objects.create(
            organization=organization, created_by=actor, role=role, email=email,
            token_digest=token_digest(token), expires_at=now + INVITE_DURATION,
        )
        _audit(AuditLog.Action.STAFF_INVITATION_CREATE, request, actor, organization, "StaffInvitation", invitation.pk)
    return Response({"invitation": _invitation_data(invitation, now), "token": token}, status=201)


@never_cache
@api_view(["DELETE"])
@permission_classes([AllowAny])
def cancel_staff_invitation(request, organization_id, invitation_id):
    actor, _, error = views.get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    with transaction.atomic():
        lock_schedule_accounts(actor.pk)
        organization = _locked_admin_organization(actor, organization_id)
        if organization is None:
            return Response({"error": "Organization access denied."}, status=403)
        invite = StaffInvitation.objects.filter(pk=invitation_id, organization=organization).first()
        if invite is None:
            return Response(INVITE_UNAVAILABLE, status=404)
        now = timezone.now()
        if _invitation_data(invite, now)["state"] != StaffInvitation.State.PENDING:
            return Response(INVITE_UNAVAILABLE, status=409)
        invite.state = StaffInvitation.State.CANCELLED
        invite.save(update_fields=["state"])
        _audit(AuditLog.Action.STAFF_INVITATION_CANCEL, request, actor, organization, "StaffInvitation", invite.pk)
    return Response({"invitation": _invitation_data(invite, now)})


def _accept_account(invite, uid, email, data, accounts):
    if len(accounts) > 1:
        return None, Response({"error": "This sign-in cannot be linked to the invitation."}, status=409)
    if accounts:
        account = accounts[0]
        if (
            not account.is_active or account.role != invite.role or account.email.lower() != email
            or (account.supabase_uid is not None and account.supabase_uid != uid)
        ):
            return None, Response({"error": "This sign-in cannot be linked to the invitation."}, status=409)
        if account.supabase_uid is None:
            account.supabase_uid = uid
            account.save(update_fields=["supabase_uid"])
        return account, None

    required = ["full_name"]
    if invite.role in (User.Role.DOCTOR, User.Role.NURSE):
        required += ["license_number", "qualification"]
    if invite.role == User.Role.DOCTOR:
        required.append("specialization")
    missing = {field: ["This field is required for new staff."] for field in required if not data.get(field)}
    if missing:
        return None, Response({"error": "Provide the information required for onboarding.", "fields": missing}, status=400)
    return provision_staff_account(uid, invite, data), None


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
def accept_staff_invitation(request):
    payload = InviteAccept(data=request.data)
    if not payload.is_valid():
        return views.invalid_clinical_payload(payload)
    auth = request.headers.get("Authorization", "")
    scheme, _, access_token = auth.partition(" ")
    if scheme != "Bearer" or not access_token.strip():
        return Response({"error": "Sign in with the email address on the invitation."}, status=401)
    try:
        auth_user = views.get_supabase_user(access_token.strip())
    except views.AuthenticationUnavailable:
        return views.authentication_unavailable()
    except Exception:
        return Response({"error": "Invalid or expired login session."}, status=401)
    identity = verified_provider_identity(auth_user)
    if identity is None:
        return Response({"error": "Sign in with a confirmed email address."}, status=403)
    uid, email = identity
    data = payload.validated_data
    invite_query = StaffInvitation.objects.filter(token_digest=token_digest(data["token"]), email=email)
    organization_id = invite_query.values_list("organization_id", flat=True).first()
    if organization_id is None:
        return Response(INVITE_UNAVAILABLE, status=404)
    accounts_query = User.objects.filter(Q(supabase_uid=uid) | Q(email__iexact=email))
    try:
        with transaction.atomic():
            accounts_locked = lock_schedule_accounts(*accounts_query.values_list("pk", flat=True))
            organization = lock_approved_organization(organization_id)
            now = timezone.now()
            invite = invite_query.filter(
                organization=organization, state=StaffInvitation.State.PENDING, expires_at__gt=now,
            ).first() if organization is not None else None
            if invite is None:
                return Response(INVITE_UNAVAILABLE, status=409)
            accounts = list(accounts_query.order_by("pk")[:2])
            if any(account.pk not in accounts_locked for account in accounts):
                return Response({"error": "The sign-in changed during onboarding. Try accepting again."}, status=409)
            account, error = _accept_account(invite, uid, email, data, accounts)
            if error is not None:
                transaction.set_rollback(True)
                return error
            membership, _ = OrganizationMembership.objects.get_or_create(
                user=account, organization=organization, defaults={"role": invite.role},
            )
            if membership.role != invite.role:
                transaction.set_rollback(True)
                return Response({"error": "This sign-in cannot be linked to the invitation."}, status=409)
            set_staff_membership_active(membership, True)
            invite.state = StaffInvitation.State.ACCEPTED
            invite.accepted_by = account
            invite.accepted_at = now
            invite.save(update_fields=["state", "accepted_by", "accepted_at"])
            _audit(AuditLog.Action.STAFF_INVITATION_ACCEPT, request, account, organization, "StaffInvitation", invite.pk)
    except IntegrityError:
        return Response({"error": "The invitation could not be accepted. Check your details and try again."}, status=409)
    return Response({"role": account.role, "organization_id": organization_id})


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
def staff_memberships(request, organization_id):
    _, _, error = views.get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    filters = MembershipFilter(data=request.query_params)
    if not filters.is_valid():
        return views.invalid_clinical_payload(filters)
    rows = organization_staff(organization_id)
    role = filters.validated_data.get("role")
    department = filters.validated_data.get("department_id")
    if role:
        rows = rows.filter(role=role)
    if department:
        rows = rows.filter(
            Q(role=User.Role.DOCTOR, user__doctor_profile__department_assignments__department_id=department,
              user__doctor_profile__department_assignments__organization_id=organization_id,
              user__doctor_profile__department_assignments__department__organization_id=organization_id)
            | Q(staff_department_assignments__department_id=department,
                staff_department_assignments__department__organization_id=organization_id),
        ).distinct()
    members = membership_list(rows, organization_id).order_by("user__first_name", "user__last_name", "pk")
    return Response({"memberships": [membership_data(member) for member in members]})


@never_cache
@api_view(["PATCH"])
@permission_classes([AllowAny])
def update_staff_membership(request, organization_id, membership_id):
    actor, _, error = views.get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    payload = MembershipChange(data=request.data)
    if not payload.is_valid():
        return views.invalid_clinical_payload(payload)
    data = payload.validated_data
    if not data or set(request.data) - set(data):
        return Response({"error": "Submit membership status or department assignments."}, status=400)
    scope = organization_staff(organization_id).filter(pk=membership_id)
    staff_id = scope.values_list("user_id", flat=True).first()
    if staff_id is None:
        return Response({"error": "Staff membership unavailable."}, status=404)
    with transaction.atomic():
        lock_schedule_accounts(actor.pk, staff_id)
        organization = _locked_admin_organization(actor, organization_id)
        if organization is None:
            return Response({"error": "Organization access denied."}, status=403)
        member = scope.select_related("user").filter(user__role=F("role")).first()
        if member is None:
            return Response({"error": "Staff membership unavailable."}, status=404)
        if data.get("is_active") and not member.user.is_active:
            return Response({"error": "This staff account is inactive."}, status=409)
        if "department_ids" in data:
            ids = set(data["department_ids"])
            valid_ids = set(Department.objects.select_for_update().filter(
                pk__in=ids, organization=organization, is_active=True,
            ).order_by("pk").values_list("pk", flat=True))
            if valid_ids != ids:
                return Response({"error": "Only active departments in this organization can be assigned."}, status=400)
            if not update_staff_departments(member, ids):
                return Response({"error": "Finish the staff member's professional profile first."}, status=409)
        if "is_active" in data:
            set_staff_membership_active(member, data["is_active"])
        _audit(AuditLog.Action.STAFF_MEMBERSHIP_CHANGE, request, actor, organization, "OrganizationMembership", member.pk)
        updated = membership_list(scope, organization_id).get()
    return Response({"membership": membership_data(updated)})


def _announcement_audience(request, organization_id):
    actor, error = views.get_active_local_user(request)
    if error is not None:
        return None, None, error
    allowed = (User.Role.ORGANIZATION_ADMIN, User.Role.DOCTOR, User.Role.NURSE, User.Role.RECEPTIONIST)
    if actor.role in allowed:
        membership = active_membership(organization_id, actor).first()
        if membership:
            return actor, membership, None
    return None, None, Response({"error": "Organization access denied."}, status=403)


def _announcement_values(body, organization, existing, now):
    serializer = AnnouncementWrite(data=body, partial=existing is not None)
    if not serializer.is_valid():
        return None, views.invalid_clinical_payload(serializer)
    data = serializer.validated_data
    if "department_id" in data and data["department_id"] is not None:
        department = Department.objects.select_for_update().filter(
            pk=data["department_id"], organization=organization, is_active=True,
        ).first()
        if department is None:
            return None, Response({"error": "Choose an active department in this organization."}, status=400)
    publish = data.get("publish_at", existing.publish_at if existing else now)
    expires = data.get("expires_at", existing.expires_at if existing else None)
    if expires is not None and expires <= publish:
        return None, Response({"error": "The expiry must be after publication."}, status=400)
    return data, None


@never_cache
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def announcements(request, organization_id):
    actor, membership, error = _announcement_audience(request, organization_id)
    if error is not None:
        return error
    if request.method == "GET":
        now = timezone.now()
        visible = list(visible_announcements(organization_id, actor, membership, now))
        receipts = dict(OrganizationAnnouncementRead.objects.filter(
            announcement_id__in=[row.pk for row in visible], recipient=actor,
        ).values_list("announcement_id", "read_at"))
        return Response({"announcements": [announcement_data(row, receipts.get(row.pk), now) for row in visible]})
    if membership.role != User.Role.ORGANIZATION_ADMIN:
        return Response({"error": "Organization admin access required."}, status=403)
    with transaction.atomic():
        lock_schedule_accounts(actor.pk)
        organization = _locked_admin_organization(actor, organization_id)
        if organization is None:
            return Response({"error": "Organization access denied."}, status=403)
        now = timezone.now()
        data, error = _announcement_values(request.data, organization, None, now)
        if error is not None:
            return error
        data.setdefault("publish_at", now)
        announcement = OrganizationAnnouncement.objects.create(organization=organization, author=actor, **data)
        _audit(
            AuditLog.Action.ORGANIZATION_ANNOUNCEMENT_CHANGE, request, actor, organization,
            "OrganizationAnnouncement", announcement.pk,
        )
    return Response({"announcement": announcement_data(announcement, None, now)}, status=201)


@never_cache
@api_view(["PATCH", "DELETE"])
@permission_classes([AllowAny])
def update_announcement(request, organization_id, announcement_id):
    actor, _, error = views.get_authenticated_organization_admin(request, organization_id)
    if error is not None:
        return error
    with transaction.atomic():
        lock_schedule_accounts(actor.pk)
        organization = _locked_admin_organization(actor, organization_id)
        if organization is None:
            return Response({"error": "Organization access denied."}, status=403)
        announcement = OrganizationAnnouncement.objects.filter(pk=announcement_id, organization=organization).first()
        if announcement is None:
            return Response({"error": "Announcement unavailable."}, status=404)
        now = timezone.now()
        if announcement.archived_at is not None:
            return Response({"error": "The announcement has already been archived."}, status=409)
        if request.method == "DELETE":
            announcement.archived_at = now
            announcement.save(update_fields=["archived_at", "updated_at"])
        else:
            data, error = _announcement_values(request.data, organization, announcement, now)
            if error is not None:
                return error
            if not data:
                return Response({"error": "Submit at least one announcement change."}, status=400)
            for field, value in data.items():
                setattr(announcement, field, value)
            announcement.save(update_fields=[*data, "updated_at"])
        _audit(
            AuditLog.Action.ORGANIZATION_ANNOUNCEMENT_CHANGE, request, actor, organization,
            "OrganizationAnnouncement", announcement.pk,
        )
    return Response({"announcement": announcement_data(announcement, None, now)})


@never_cache
@api_view(["PATCH"])
@permission_classes([AllowAny])
def mark_announcement_read(request, organization_id, announcement_id):
    actor, _, error = _announcement_audience(request, organization_id)
    if error is not None:
        return error
    with transaction.atomic():
        lock_schedule_accounts(actor.pk)
        organization = lock_approved_organization(organization_id)
        membership = active_membership(organization_id, actor).first() if organization else None
        if membership is None:
            return Response({"error": "Organization access denied."}, status=403)
        now = timezone.now()
        announcement = visible_announcements(organization_id, actor, membership, now).filter(
            pk=announcement_id, publish_at__lte=now, archived_at__isnull=True,
        ).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now)).first()
        if announcement is None:
            return Response({"error": "Announcement unavailable."}, status=404)
        receipt, _ = OrganizationAnnouncementRead.objects.get_or_create(announcement=announcement, recipient=actor)
    return Response({"read_at": receipt.read_at})
