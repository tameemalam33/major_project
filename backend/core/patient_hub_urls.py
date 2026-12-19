from django.urls import path

from . import patient_feedback_views as feedback
from . import patient_hub_views as views


urlpatterns = [
    path("patient/medication-plans/", views.medication_plans, name="patient-medication-plans"),
    path("patient/medication-plans/<int:plan_id>/", views.medication_plan, name="patient-medication-plan"),
    path("patient/medication-adherence/", views.medication_adherence, name="patient-medication-adherence"),
    path("patient/medication-adherence/<int:occurrence_id>/", views.medication_adherence_record, name="patient-medication-adherence-record"),
    path("patient/follow-ups/<int:follow_up_id>/", views.patient_follow_up_detail, name="patient-follow-up-detail"),
    path("patient/health-trends/", views.health_trends, name="patient-health-trends"),
    path("patient/emergency-profile/", views.emergency_profile, name="patient-emergency-profile"),
    path("notifications/preferences/", views.notification_preferences, name="patient-notification-preferences"),
    path("patient/feedback/", feedback.patient_feedback, name="patient-feedback"),
    path("patient/complaints/", feedback.patient_complaints, name="patient-complaints"),
    path("organization/<int:organization_id>/feedback/", feedback.organization_feedback, name="organization-feedback"),
    path("organization/<int:organization_id>/complaints/", feedback.organization_complaints, name="organization-complaints"),
    path(
        "organization/<int:organization_id>/complaints/<int:complaint_id>/",
        feedback.organization_complaint_detail, name="organization-complaint-detail",
    ),
]
