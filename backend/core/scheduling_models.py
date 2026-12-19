from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


def validate_scheduling_timezone(name):
    try:
        ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise ValidationError("Enter an IANA time zone, such as Asia/Kolkata.") from error


class DoctorAvailabilityException(models.Model):
    class Kind(models.TextChoices):
        AVAILABLE = "AVAILABLE", "Special hours"
        UNAVAILABLE = "UNAVAILABLE", "Unavailable"

    doctor = models.ForeignKey("core.DoctorProfile", on_delete=models.CASCADE, related_name="availability_exceptions")
    organization = models.ForeignKey("core.Organization", on_delete=models.CASCADE, related_name="availability_exceptions")
    date = models.DateField()
    end_date = models.DateField(help_text="Inclusive last date. Timed exceptions apply to one date.")
    kind = models.CharField(max_length=11, choices=Kind.choices)
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    slot_duration_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["date", "start_time", "id"]
        indexes = [models.Index(fields=["doctor", "organization", "date", "end_date"], name="doctor_avail_exception_date")]
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gte=F("date")), name="avail_exception_valid_dates"),
            models.CheckConstraint(condition=(
                Q(kind="UNAVAILABLE", start_time__isnull=True, end_time__isnull=True, slot_duration_minutes__isnull=True)
                | (
                    Q(date=F("end_date"), start_time__isnull=False, end_time__gt=F("start_time"), end_time__isnull=False)
                    & (Q(kind="UNAVAILABLE", slot_duration_minutes__isnull=True)
                       | Q(kind="AVAILABLE", slot_duration_minutes__gte=5, slot_duration_minutes__lte=240,
                           slot_duration_minutes__isnull=False))
                )
            ), name="avail_exception_valid_hours"),
        ]
