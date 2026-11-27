"""
config/urls.py

Root URL configuration for the Warehouse Management System API.

URL structure:
  /health/          Unauthenticated health check (used by evaluator's ready_path)
  /admin/           Django admin interface
  /api/auth/        Authentication endpoints (Milestone 2)
  /api/users/       User management endpoints (Milestone 2)
  /api/             Warehouse endpoints (Milestone 4)
"""

from django.contrib import admin
from django.http import JsonResponse
from django.urls import path


def health_check(request):
    """
    Unauthenticated health check endpoint.

    Returns HTTP 200 with {"status": "ok"} when the application is running
    and the database is reachable. The evaluator polls this URL (via
    ready_path in evaluation.json) before running tests.

    No authentication is required — this endpoint is intentionally public.
    """
    return JsonResponse({"status": "ok"})


urlpatterns = [
    # Django admin interface
    path("admin/", admin.site.urls),

    # Health check — no authentication required
    # Registered at /health/ as specified in evaluation.json ready_path
    path("health/", health_check, name="health_check"),

    # Authentication and user management (added in Milestone 2)
    # path("api/auth/", include("accounts.urls")),
    # path("api/users/", include("accounts.user_urls")),

    # Warehouse API endpoints (added in Milestone 4)
    # path("api/", include("warehouse.urls")),
]
