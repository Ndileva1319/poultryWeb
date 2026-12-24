import hmac

from django.conf import settings
from rest_framework.permissions import BasePermission


def _matches(provided, expected):
    return bool(expected) and hmac.compare_digest(str(provided or ""), str(expected))


class IsInternalService(BasePermission):
    """Service-to-service calls must present X-Internal-Token (when configured)."""

    message = "Internal endpoint."

    def has_permission(self, request, view):
        expected = settings.INTERNAL_API_TOKEN
        if not expected:
            return True  # local development without secrets
        return _matches(request.headers.get("X-Internal-Token"), expected)


class IsAdminToken(BasePermission):
    message = "Admin token required."

    def has_permission(self, request, view):
        auth = request.headers.get("Authorization", "")
        token = auth[7:] if auth.lower().startswith("bearer ") else ""
        return _matches(token, settings.ADMIN_API_TOKEN)
