"""
accounts/permissions.py

Role-based permission classes for use as view-level permission_classes.

These are thin wrappers around DRF's BasePermission. Each class implements
has_permission(), which DRF calls automatically before the view method runs.

Usage in any view:

    from accounts.permissions import IsAdmin, IsAuditorOrAdmin, IsTechnicianOrAdmin

    class MyView(APIView):
        permission_classes = [IsAdmin]

        def get(self, request):
            ...

If has_permission() returns False, DRF returns HTTP 403 Forbidden with the
class's 'message' as the error detail. The view method is never called.
"""

from rest_framework.permissions import BasePermission


class IsAdmin(BasePermission):
    """
    Grants access only to users with the 'admin' role.

    Used for all user management endpoints:
      GET/POST   /api/users/
      GET/PATCH  /api/users/{id}/
      DELETE     /api/users/{id}/
      POST       /api/users/{id}/set-password/
    """

    message = "Access restricted to administrators."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == "admin"
        )


class IsAuditorOrAdmin(BasePermission):
    """
    Grants access to users with the 'auditor' or 'admin' role.

    Used for the occupancy dashboard:
      GET /api/dashboard/stats/
    """

    message = "Access restricted to auditors and administrators."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role in ("admin", "auditor")
        )


class IsTechnicianOrAdmin(BasePermission):
    """
    Grants access to users with the 'technician' or 'admin' role.

    Used for pallet load and unload operations:
      POST /api/pallets/load/
      POST /api/pallets/unload/
    """

    message = "Access restricted to technicians and administrators."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role in ("admin", "technician")
        )
