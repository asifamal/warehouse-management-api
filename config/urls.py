"""
config/urls.py

Root URL configuration for the Warehouse Management System API.

URL structure:
  /health/          Unauthenticated health check (used by evaluator's ready_path)
  /admin/           Django admin interface
  /api/auth/        Authentication endpoints (login, refresh, logout, me)
  /api/users/       User management endpoints (list, create, update, deactivate)
  /api/warehouse/   Warehouse map, pallets, shuttle, dashboard and history
"""

from django.contrib import admin
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.http import JsonResponse
from django.urls import include, path

from accounts.urls import auth_patterns, user_patterns


def health_check(request):
    """
    Unauthenticated readiness check endpoint.

    Returns HTTP 200 with {"status": "ok"} when the application is running
    and the database is reachable with no unapplied migrations. The evaluator
    polls this URL (via ready_path in evaluation.json) before running tests.

    No authentication is required — this endpoint is intentionally public.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()

        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            return JsonResponse({"status": "not_ready"}, status=503)
    except DatabaseError:
        return JsonResponse({"status": "not_ready"}, status=503)

    return JsonResponse({"status": "ok"})


urlpatterns = [
    # Django admin interface
    path("admin/", admin.site.urls),

    # Health check — no authentication required
    # Registered at /health/ as specified in evaluation.json ready_path
    path("health/", health_check, name="health_check"),

    # Authentication endpoints (Milestone 2)
    path("api/auth/", include(auth_patterns)),

    # User management endpoints (Milestone 2)
    path("api/users/", include(user_patterns)),

    # Warehouse API endpoints
    path("api/warehouse/", include("warehouse.urls")),
]
