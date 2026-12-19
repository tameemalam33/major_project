from django.contrib import admin
from django.contrib import messages

# Register your models here.
from .models import AuditLog, DoctorAvailability, Appointment, User
from .scheduling import SchedulingError, cancel_appointment_as_platform_admin


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    fields = ("created_at", "action", "actor", "actor_role", "organization", "target_model", "target_id")
    readonly_fields = fields
    list_display = ("created_at", "action", "actor_role", "target_model", "target_id")
    list_filter = ("action", "actor_role")

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.role == User.Role.SUPER_ADMIN and super().has_view_permission(request, obj)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

@admin.register(DoctorAvailability)
class DoctorAvailabilityAdmin(admin.ModelAdmin):
    list_display = (
        "doctor",
        "organization",
        "weekday",
        "start_time",
        "end_time",
        "slot_duration_minutes",
        "is_active",
    )
    list_filter = ("weekday", "organization", "is_active")
    search_fields = ("doctor__user__username", "organization__name")


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = (
        "patient_name",
        "doctor",
        "organization",
        "appointment_date",
        "start_time",
        "visit_type",
        "status",
    )
    list_filter = ("status", "visit_type", "appointment_date")
    search_fields = (
        "patient_name",
        "patient_phone",
        "doctor__user__username",
    )
    actions = ("cancel_reservations",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_cancel_reservation_permission(self, request):
        return request.user.is_active and request.user.is_staff and request.user.is_superuser

    @admin.action(description="Cancel selected upcoming appointment reservations", permissions=["cancel_reservation"])
    def cancel_reservations(self, request, queryset):
        if not self.has_cancel_reservation_permission(request):
            return
        selected = list(queryset.order_by("pk").values_list("pk", flat=True)[:51])
        if len(selected) > 50:
            self.message_user(request, "Select up to 50 reservations at a time.", messages.WARNING)
            return
        cancelled = 0
        for appointment_id in selected:
            try:
                cancel_appointment_as_platform_admin(appointment_id, request.user, request=request)
            except SchedulingError:
                continue
            cancelled += 1
        if cancelled:
            self.message_user(request, f"Cancelled {cancelled} appointment reservations.", messages.SUCCESS)
        if cancelled < len(selected):
            self.message_user(
                request, f"{len(selected) - cancelled} reservations were ineligible for cancellation.", messages.WARNING,
            )

from .models import (
    User,
    Organization,
    OrganizationMembership,
    Department,
    DoctorProfile,
    NurseProfile,
)


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("username", "email", "role", "phone_number", "is_active")
    list_filter = ("role", "is_active")
    search_fields = ("username", "email", "phone_number")


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "organization_type",
        "city",
        "verification_status",
        "created_at",
    )
    list_filter = ("organization_type", "verification_status", "city")
    search_fields = ("name", "registration_number", "city")


@admin.register(OrganizationMembership)
class OrganizationMembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "organization", "role", "is_active")
    list_filter = ("role", "is_active")
    search_fields = ("user__username", "organization__name")


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "organization__name")


@admin.register(DoctorProfile)
class DoctorProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "specialization",
        "qualification",
        "experience_years",
        "consultation_fee",
        "is_verified",
    )
    list_filter = ("specialization", "is_verified")
    search_fields = ("user__username", "specialization", "license_number")


@admin.register(NurseProfile)
class NurseProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "qualification", "experience_years", "is_verified")
    list_filter = ("is_verified",)
    search_fields = ("user__username", "license_number")
