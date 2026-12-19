from django.db.models import Q
from django.utils import timezone

from .models import HealthcareStory, Organization


def visible_healthcare_stories(stories):
    return stories.filter(
        status=HealthcareStory.Status.PUBLISHED,
        is_active=True,
        moderated_by__isnull=False,
        published_at__lte=timezone.now(),
        organization__verification_status=Organization.VerificationStatus.APPROVED,
    ).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
    ).filter(
        ~Q(category=HealthcareStory.Category.PATIENT_SUCCESS_STORY) | Q(patient_consent_confirmed=True)
    )


def publication_error(story):
    if story.organization.verification_status != Organization.VerificationStatus.APPROVED:
        return "Only approved organizations may publish stories."
    if story.expires_at is not None and story.expires_at <= timezone.now():
        return "This story has expired."
    if story.category == HealthcareStory.Category.PATIENT_SUCCESS_STORY and not story.patient_consent_confirmed:
        return "Explicit patient consent must be confirmed for patient success stories."
    return None
