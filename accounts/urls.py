"""
accounts/urls.py

URL patterns for authentication and user management endpoints.

These are included in config/urls.py with two prefixes:
  - api/auth/   → auth_patterns (login, refresh, logout, me)
  - api/users/  → user_patterns (CRUD + set-password)

Keeping them in separate lists lets config/urls.py include them
under the right path prefixes while keeping this file as the
single source of truth for route definitions.
"""

from django.urls import path

from accounts.views import (
    LoginView,
    LogoutView,
    MeView,
    RefreshView,
    SetPasswordView,
    UserDetailView,
    UserListCreateView,
)

# Auth endpoints — included at /api/auth/
auth_patterns = [
    path("login/", LoginView.as_view(), name="auth_login"),
    path("refresh/", RefreshView.as_view(), name="auth_refresh"),
    path("logout/", LogoutView.as_view(), name="auth_logout"),
    path("me/", MeView.as_view(), name="auth_me"),
]

# User management endpoints — included at /api/users/
user_patterns = [
    path("", UserListCreateView.as_view(), name="user_list_create"),
    path("<int:pk>/", UserDetailView.as_view(), name="user_detail"),
    path("<int:pk>/set-password/", SetPasswordView.as_view(), name="user_set_password"),
]
