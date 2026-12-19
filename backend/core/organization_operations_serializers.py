from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers

from .organization_operations_models import ANNOUNCEMENT_ROLE_CHOICES, STAFF_ROLE_CHOICES
from .serializers import PositiveIdentifierField


class InviteCreate(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    role = serializers.ChoiceField(choices=STAFF_ROLE_CHOICES)


class InviteAccept(serializers.Serializer):
    token = serializers.RegexField(r"^[A-Za-z0-9_-]{43}\Z", max_length=43)
    full_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    qualification = serializers.CharField(max_length=200, required=False, allow_blank=True)
    license_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    specialization = serializers.CharField(max_length=120, required=False, allow_blank=True)


class MembershipFilter(serializers.Serializer):
    department_id = PositiveIdentifierField(required=False)
    role = serializers.ChoiceField(choices=STAFF_ROLE_CHOICES, required=False)


class MembershipChange(serializers.Serializer):
    is_active = serializers.BooleanField(required=False)
    department_ids = serializers.ListField(child=PositiveIdentifierField(), max_length=100, required=False)


class AwareDateTimeField(serializers.DateTimeField):
    def to_internal_value(self, value):
        try:
            parsed = parse_datetime(value) if isinstance(value, str) else None
        except (OverflowError, ValueError):
            parsed = None
        if parsed is None or timezone.is_naive(parsed):
            self.fail("invalid", format="ISO 8601 with a UTC offset")
        return super().to_internal_value(value)


class AnnouncementWrite(serializers.Serializer):
    title = serializers.CharField(max_length=160)
    body = serializers.CharField(max_length=5000)
    target_role = serializers.ChoiceField(choices=ANNOUNCEMENT_ROLE_CHOICES, allow_blank=True, required=False)
    department_id = PositiveIdentifierField(required=False, allow_null=True)
    publish_at = AwareDateTimeField(required=False)
    expires_at = AwareDateTimeField(required=False, allow_null=True)


class AnalyticsRange(serializers.Serializer):
    start = serializers.DateField(required=False)
    end = serializers.DateField(required=False)
