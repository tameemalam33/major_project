from django.urls import path

from . import connected_views as views


urlpatterns = [
    path("encounters/<int:appointment_id>/workspace/", views.encounter_workspace, name="encounter-workspace"),
    path("encounters/<int:appointment_id>/draft/", views.consultation_draft, name="consultation-draft"),
    path("encounters/<int:appointment_id>/complete/", views.complete_consultation, name="complete-consultation"),
    path("encounters/<int:appointment_id>/tasks/", views.encounter_care_tasks, name="encounter-care-tasks"),
    path("encounters/<int:appointment_id>/tasks/<int:task_id>/", views.encounter_task_detail, name="encounter-care-task"),
    path("encounters/<int:appointment_id>/follow-ups/", views.encounter_follow_ups, name="encounter-follow-ups"),
    path("encounters/<int:appointment_id>/medication-orders/", views.medication_orders, name="encounter-medication-orders"),
    path(
        "encounters/<int:appointment_id>/medication-orders/<int:order_id>/administrations/",
        views.medication_administration, name="encounter-medication-administration",
    ),
    path("encounters/<int:appointment_id>/messages/", views.clinical_messages, name="encounter-messages"),
    path("encounters/<int:appointment_id>/messages/read/", views.mark_clinical_messages_read, name="encounter-read-messages"),
    path("doctor/prescription-templates/", views.prescription_templates, name="prescription-templates"),
    path("doctor/prescription-templates/<int:template_id>/", views.prescription_template_detail, name="prescription-template"),
    path("patient/follow-ups/", views.patient_follow_ups, name="patient-follow-ups"),
]
