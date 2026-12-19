from django.db import models
from django.db.models import F, Q

from .scheduling_models import validate_scheduling_timezone


class StaffShift(models.Model):
    class Kind(models.TextChoices):
        MORNING = "MORNING", "Morning"
        EVENING = "EVENING", "Evening"
        CUSTOM = "CUSTOM", "Custom"
        OFF_DUTY = "OFF_DUTY", "Off duty"

    organization = models.ForeignKey("core.Organization", on_delete=models.PROTECT, related_name="staff_shifts")
    staff = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="staff_shifts")
    assigned_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="assigned_staff_shifts")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    timezone = models.CharField(max_length=64, validators=[validate_scheduling_timezone])
    handover = models.CharField(max_length=1000, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["starts_at", "pk"]
        indexes = [
            models.Index(fields=["organization", "starts_at"], condition=Q(cancelled_at__isnull=True),
                         name="shift_active_org_start_idx"),
            models.Index(fields=["staff", "starts_at"], condition=Q(cancelled_at__isnull=True),
                         name="shift_active_staff_start_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(ends_at__gt=F("starts_at")), name="staff_shift_end_after_start"),
        ]


class StaffLeave(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        CANCELLED = "CANCELLED", "Cancelled"

    organization = models.ForeignKey("core.Organization", on_delete=models.PROTECT, related_name="staff_leave_requests")
    staff = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="staff_leave_requests")
    decided_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="decided_staff_leave",
                                   null=True, blank=True)
    date = models.DateField()
    end_date = models.DateField()
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    timezone = models.CharField(max_length=64, validators=[validate_scheduling_timezone])
    reason = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=9, default=Status.PENDING, choices=Status.choices)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["starts_at", "pk"]
        indexes = [
            models.Index(fields=["organization", "starts_at"], name="staff_leave_org_start_idx"),
            models.Index(fields=["staff", "status", "starts_at"], name="staff_leave_staff_status_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gte=F("date"), ends_at__gt=F("starts_at")),
                                   name="staff_leave_valid_interval"),
        ]
