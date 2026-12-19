from django.urls import path

from . import organization_operations_views as views
from .organization_analytics import operational_analytics


urlpatterns = [
    path("staff-invitations/accept/", views.accept_staff_invitation, name="staff-invitation-accept"),
    path("organization/<int:organization_id>/staff-invitations/", views.staff_invitations, name="staff-invitations"),
    path("organization/<int:organization_id>/staff-invitations/<int:invitation_id>/",
         views.cancel_staff_invitation, name="staff-invitation-cancel"),
    path("organization/<int:organization_id>/staff-memberships/", views.staff_memberships, name="staff-memberships"),
    path("organization/<int:organization_id>/staff-memberships/<int:membership_id>/",
         views.update_staff_membership, name="staff-membership-update"),
    path("organization/<int:organization_id>/announcements/", views.announcements, name="organization-announcements"),
    path("organization/<int:organization_id>/announcements/<int:announcement_id>/",
         views.update_announcement, name="organization-announcement-update"),
    path("organization/<int:organization_id>/announcements/<int:announcement_id>/read/",
         views.mark_announcement_read, name="organization-announcement-read"),
    path("organization/<int:organization_id>/operational-analytics/", operational_analytics, name="operational-analytics"),
]
