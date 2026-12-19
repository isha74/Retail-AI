"""Role-based multi-tenant DRF permission classes."""

from rest_framework.permissions import BasePermission
from retail_app.models import UserProfile


def get_profile(user):
    """Return UserProfile for authenticated user, or None if missing."""
    if not user or not user.is_authenticated:
        return None
    return getattr(user, "profile", None)


class IsTenantMember(BasePermission):
    """Allow authenticated users assigned to a Tenant (Owner, Staff, or Superuser with profile)."""

    message = "You must belong to a Tenant profile to access this resource."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        return get_profile(user) is not None


class IsTenantOwner(BasePermission):
    """Allow only Tenant Admin (Owner) or Superuser to chat and view tenant-wide analytics."""

    message = "Only the Tenant Admin (Owner) can access analytics and the AI chatbot."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        profile = get_profile(user)
        return profile is not None and profile.role == UserProfile.ROLE_OWNER


class IsSuperAdmin(BasePermission):
    """Allow only Django Superusers to register franchises, shops, and admin/staff users."""

    message = "Only the Superadmin can register franchises, shops, or admin accounts."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_superuser)
