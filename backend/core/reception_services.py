from .models import Organization, OrganizationMembership, User


def receptionist_memberships(user):
    return OrganizationMembership.objects.filter(
        user_id=user.pk, user__role=User.Role.RECEPTIONIST, user__is_active=True,
        role=User.Role.RECEPTIONIST, is_active=True,
        organization__verification_status=Organization.VerificationStatus.APPROVED,
    )
