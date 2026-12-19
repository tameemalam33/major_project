from django.db import models
from django.db.models import F, Q
from django.utils import timezone


STAFF_ROLES = ("DOCTOR", "NURSE", "RECEPTIONIST")
STAFF_ROLE_CHOICES = [("DOCTOR", "Doctor"), ("NURSE", "Nurse"), ("RECEPTIONIST", "Receptionist")]
ANNOUNCEMENT_ROLE_CHOICES = [*STAFF_ROLE_CHOICES, ("ORGANIZATION_ADMIN", "Organization administrator")]


class StaffInvitation(models.Model):
    class State(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ACCEPTED = "ACCEPTED", "Accepted"
        CANCELLED = "CANCELLED", "Cancelled"
        EXPIRED = "EXPIRED", "Expired"

    organization = models.ForeignKey("core.Organization", on_delete=models.CASCADE, related_name="staff_invitations")
    created_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="created_staff_invitations")
    accepted_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, related_name="accepted_staff_invitations", null=True, blank=True,
    )
    email = models.EmailField()
    role = models.CharField(max_length=30, choices=STAFF_ROLE_CHOICES)
    token_digest = models.CharField(max_length=64, unique=True, editable=False)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "email"], condition=Q(state="PENDING"), name="unique_pending_staff_invite",
            ),
            models.CheckConstraint(
                condition=Q(role__in=STAFF_ROLES), name="staff_invite_role_allowed",
            ),
            models.CheckConstraint(
                condition=(
                    Q(state="ACCEPTED", accepted_at__isnull=False, accepted_by__isnull=False)
                    | (~Q(state="ACCEPTED") & Q(accepted_at__isnull=True, accepted_by__isnull=True))
                ),
                name="staff_invite_accepted_identity",
            ),
        ]


class StaffDepartment(models.Model):
    """Department assignments for staff whose assignments are not already tracked by DoctorDepartment."""

    membership = models.ForeignKey(
        "core.OrganizationMembership", on_delete=models.CASCADE, related_name="staff_department_assignments",
    )
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="staff_assignments")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["membership", "department"], name="unique_staff_department_assignment"),
        ]


class OrganizationAnnouncement(models.Model):
    organization = models.ForeignKey("core.Organization", on_delete=models.CASCADE, related_name="announcements")
    author = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="organization_announcements")
    title = models.CharField(max_length=160)
    body = models.TextField()
    target_role = models.CharField(max_length=30, choices=ANNOUNCEMENT_ROLE_CHOICES, blank=True)
    department = models.ForeignKey(
        "core.Department", on_delete=models.PROTECT, related_name="organization_announcements", null=True, blank=True,
    )
    publish_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-publish_at", "-pk"]
        indexes = [models.Index(fields=["organization", "-publish_at"], name="announcement_org_publish_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(expires_at__isnull=True) | Q(expires_at__gt=F("publish_at")),
                name="announcement_expiry_after_publish",
            ),
        ]


class OrganizationAnnouncementRead(models.Model):
    announcement = models.ForeignKey(OrganizationAnnouncement, on_delete=models.CASCADE, related_name="reads")
    recipient = models.ForeignKey("core.User", on_delete=models.CASCADE, related_name="organization_announcement_reads")
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["announcement", "recipient"], name="unique_announcement_read_receipt"),
        ]
