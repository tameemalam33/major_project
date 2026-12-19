from django.urls import path

from . import roster_views as views


urlpatterns = [
    path("organizations/<int:organization_id>/staff-roster/", views.staff_roster, name="staff-roster"),
    path("organizations/<int:organization_id>/staff-roster/<int:shift_id>/", views.staff_shift_detail, name="staff-shift"),
    path("organizations/<int:organization_id>/staff-leave/", views.staff_leave, name="staff-leave"),
    path("organizations/<int:organization_id>/staff-leave/<int:leave_id>/", views.staff_leave_detail, name="staff-leave-detail"),
]
