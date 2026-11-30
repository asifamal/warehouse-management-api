"""
accounts/tests.py

Milestone 2 test suite — Authentication and User Management.

Tests are written using Django's TestCase (for database isolation) and DRF's
APIClient (for HTTP simulation). No third-party test frameworks are used.

Coverage:
  1.  Successful admin login
  2.  Invalid login credentials
  3.  Inactive user login rejection
  4.  JWT access token authentication (/api/auth/me/)
  5.  Refresh token functionality
  6.  Logout and token blacklisting
  7.  Admin can create users
  8.  Admin can update roles
  9.  Admin can deactivate users
  10. Admin cannot deactivate their own account
  11. Auditor cannot access user management
  12. Technician cannot access user management
  13. Unauthenticated users cannot access protected endpoints
  14. Passwords are properly hashed

Run with:
  python manage.py test accounts --verbosity=2
"""

import os
import subprocess
import sys
from datetime import timedelta
from unittest.mock import patch

from django.db import OperationalError
from django.test import SimpleTestCase, TestCase
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User


# ---------------------------------------------------------------------------
# Shared test helpers
# ---------------------------------------------------------------------------

def make_user(username, password, role, is_active=True):
    """Create and return a User, hashing the password properly."""
    user = User(username=username, email=f"{username}@example.com", role=role)
    user.set_password(password)
    user.is_active = is_active
    user.save()
    return user


def get_tokens(user):
    """Return (access_token_str, refresh_token_str) for a user."""
    refresh = RefreshToken.for_user(user)
    return str(refresh.access_token), str(refresh)


# ===========================================================================
# Test classes
# ===========================================================================

class AuthLoginTests(TestCase):
    """Tests 1–3: Login endpoint."""

    def setUp(self):
        self.client = APIClient()
        self.admin = make_user("admin_user", "StrongPass1!", "admin")
        self.inactive = make_user("inactive_user", "StrongPass1!", "technician", is_active=False)
        self.url = "/api/auth/login/"

    def test_all_supported_roles_can_log_in(self):
        auditor = make_user("auditor_login", "StrongPass1!", "auditor")
        technician = make_user("technician_login", "StrongPass1!", "technician")
        for user in (self.admin, auditor, technician):
            response = self.client.post(
                self.url,
                {"username": user.username, "password": "StrongPass1!"},
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(response.json()["user"]["role"], user.role)

    # --- Test 1: Successful admin login ---
    def test_successful_admin_login(self):
        """
        A valid username + password returns HTTP 200 with 'access', 'refresh'
        tokens and 'user' info that includes the role.
        """
        response = self.client.post(
            self.url,
            {"username": "admin_user", "password": "StrongPass1!"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertIn("access", data)
        self.assertIn("refresh", data)
        self.assertIn("user", data)
        self.assertEqual(data["user"]["username"], "admin_user")
        self.assertEqual(data["user"]["role"], "admin")
        self.assertNotIn("password", data)
        self.assertNotIn("password", data.get("user", {}))

    # --- Test 2: Invalid credentials ---
    def test_invalid_credentials_rejected(self):
        """
        Wrong password returns HTTP 401 with a generic 'invalid_credentials'
        error code. Username is not disclosed.
        """
        response = self.client.post(
            self.url,
            {"username": "admin_user", "password": "WrongPassword!"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        data = response.json()
        self.assertIn("error", data)
        self.assertEqual(data.get("code"), "invalid_credentials")

    def test_nonexistent_username_rejected(self):
        """Non-existent username returns the same 401 — no user enumeration."""
        response = self.client.post(
            self.url,
            {"username": "ghost", "password": "whatever"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_missing_fields_rejected(self):
        """Missing password returns HTTP 400."""
        response = self.client.post(self.url, {"username": "admin_user"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json().get("code"), "missing_fields")

    # --- Test 3: Inactive account rejection ---
    def test_inactive_user_cannot_login(self):
        """
        An inactive user receives HTTP 403 (or 401, depending on Django's
        ModelBackend). We accept both since the account is effectively blocked.
        """
        response = self.client.post(
            self.url,
            {"username": "inactive_user", "password": "StrongPass1!"},
            format="json",
        )
        # Django's ModelBackend returns None for inactive users, so we get 401.
        # Our explicit is_active check returns 403.
        # Either is a rejection — test accepts both.
        self.assertIn(
            response.status_code,
            [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN],
        )
        self.assertNotIn("access", response.json())


class AuthMeTests(TestCase):
    """Test 4: /api/auth/me/ — JWT access token authentication."""

    def setUp(self):
        self.client = APIClient()
        self.user = make_user("technician_user", "StrongPass1!", "technician")
        self.access, self.refresh = get_tokens(self.user)
        self.url = "/api/auth/me/"

    def test_me_returns_profile_with_valid_token(self):
        """
        Test 4: A valid Bearer token returns the user's profile including
        id, username, email, role, first_name and last_name.
        """
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.access}")
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["id"], self.user.id)
        self.assertEqual(data["username"], "technician_user")
        self.assertEqual(data["role"], "technician")
        self.assertIn("email", data)
        self.assertIn("first_name", data)
        self.assertIn("last_name", data)
        self.assertNotIn("password", data)

    def test_me_requires_authentication(self):
        """Test 13 (partial): /api/auth/me/ without a token returns HTTP 401."""
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class AuthRefreshTests(TestCase):
    """Test 5: Refresh token functionality."""

    def setUp(self):
        self.client = APIClient()
        self.user = make_user("refresh_user", "StrongPass1!", "auditor")
        _, self.refresh = get_tokens(self.user)
        self.url = "/api/auth/refresh/"

    def test_refresh_returns_new_access_token(self):
        """
        Test 5: Posting a valid refresh token returns a new access token
        (and optionally a new refresh token when rotation is enabled).
        """
        response = self.client.post(self.url, {"refresh": self.refresh}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertIn("access", data)
        self.assertIn("refresh", data)
        # The new access token is different from any we've seen
        self.assertIsInstance(data["access"], str)
        self.assertTrue(len(data["access"]) > 10)

    def test_refresh_rotates_and_blacklists_the_previous_token(self):
        response = self.client.post(self.url, {"refresh": self.refresh}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        new_refresh = response.json()["refresh"]
        self.assertNotEqual(new_refresh, self.refresh)

        replay = self.client.post(self.url, {"refresh": self.refresh}, format="json")
        self.assertEqual(replay.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_inactive_user_cannot_refresh_tokens(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])

        response = self.client.post(self.url, {"refresh": self.refresh}, format="json")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertNotIn("access", response.json())

    def test_expired_refresh_token_is_rejected(self):
        expired = RefreshToken.for_user(self.user)
        expired.set_exp(lifetime=timedelta(seconds=-1))

        response = self.client.post(self.url, {"refresh": str(expired)}, format="json")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_refresh_with_invalid_token_rejected(self):
        """An invalid/tampered refresh token returns HTTP 401."""
        response = self.client.post(self.url, {"refresh": "not.a.real.token"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_refresh_missing_token_rejected(self):
        """Missing 'refresh' field returns HTTP 400."""
        response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class AuthLogoutTests(TestCase):
    """Test 6: Logout and token blacklisting."""

    def setUp(self):
        self.client = APIClient()
        self.user = make_user("logout_user", "StrongPass1!", "admin")
        self.access, self.refresh = get_tokens(self.user)
        self.url = "/api/auth/logout/"

    def test_logout_blacklists_refresh_token(self):
        """
        Test 6: After logout, the refresh token cannot be used again.
        The logout call should return HTTP 200.
        After logout, using the same refresh token should return an error.
        """
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.access}")

        # 1. Logout
        response = self.client.post(self.url, {"refresh": self.refresh}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("detail", response.json())

        # 2. Try to use the now-blacklisted refresh token
        response = self.client.post("/api/auth/refresh/", {"refresh": self.refresh}, format="json")
        self.assertNotEqual(response.status_code, status.HTTP_200_OK)

    def test_logout_requires_authentication(self):
        """Test 13 (partial): Logout without a Bearer token returns HTTP 401."""
        self.client.credentials()  # clear any auth
        response = self.client.post(self.url, {"refresh": self.refresh}, format="json")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_logout_already_blacklisted_token_is_graceful(self):
        """Logging out twice with the same token returns 200 both times (idempotent)."""
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.access}")
        self.client.post(self.url, {"refresh": self.refresh}, format="json")
        # Second call — token is already blacklisted; should not raise 500
        response = self.client.post(self.url, {"refresh": self.refresh}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)


class UserCreateTests(TestCase):
    """Test 7: Admin can create users."""

    def setUp(self):
        self.client = APIClient()
        self.admin = make_user("admin_creator", "StrongPass1!", "admin")
        access, _ = get_tokens(self.admin)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.url = "/api/users/"

    def test_admin_can_create_user(self):
        """
        Test 7: An admin POSTing valid data creates a new user.
        The response includes the user's id, username, role but NOT the password.
        """
        response = self.client.post(
            self.url,
            {
                "username": "new_tech",
                "email": "new_tech@example.com",
                "password": "SecurePass99!",
                "role": "technician",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        data = response.json()
        self.assertEqual(data["username"], "new_tech")
        self.assertEqual(data["role"], "technician")
        self.assertNotIn("password", data)

        # User exists in DB
        self.assertTrue(User.objects.filter(username="new_tech").exists())

    def test_created_user_can_log_in_with_submitted_password(self):
        response = self.client.post(
            self.url,
            {
                "username": "login_after_create",
                "email": "login_after_create@example.com",
                "password": "NewUserPassword98!",
                "role": "technician",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        user = User.objects.get(username="login_after_create")
        self.assertTrue(user.check_password("NewUserPassword98!"))
        self.assertNotEqual(user.password, "NewUserPassword98!")

        login = self.client.post(
            "/api/auth/login/",
            {"username": "login_after_create", "password": "NewUserPassword98!"},
            format="json",
        )
        self.assertEqual(login.status_code, status.HTTP_200_OK)
        self.assertEqual(login.json()["user"]["role"], "technician")

    def test_create_user_rejects_non_string_credentials(self):
        response = self.client.post(
            self.url,
            {
                "username": "invalid_payload",
                "email": "invalid@example.com",
                "password": 12345678,
                "role": "technician",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json()["code"], "invalid_fields")

    def test_create_user_missing_fields_rejected(self):
        """Missing required fields returns HTTP 400."""
        response = self.client.post(
            self.url, {"username": "incomplete"}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json().get("code"), "missing_fields")

    def test_create_user_invalid_role_rejected(self):
        """An invalid role string returns HTTP 400."""
        response = self.client.post(
            self.url,
            {
                "username": "badrole",
                "email": "badrole@example.com",
                "password": "SecurePass99!",
                "role": "superuser",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json().get("code"), "invalid_role")

    def test_create_duplicate_username_rejected(self):
        """Duplicate username returns HTTP 400."""
        self.client.post(
            self.url,
            {"username": "dup_user", "email": "d@e.com", "password": "SecurePass99!", "role": "auditor"},
            format="json",
        )
        response = self.client.post(
            self.url,
            {"username": "dup_user", "email": "d2@e.com", "password": "SecurePass99!", "role": "auditor"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json().get("code"), "username_taken")


class UserUpdateTests(TestCase):
    """Test 8: Admin can update roles."""

    def setUp(self):
        self.client = APIClient()
        self.admin = make_user("admin_updater", "StrongPass1!", "admin")
        self.target = make_user("target_user", "StrongPass1!", "technician")
        access, _ = get_tokens(self.admin)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.url = f"/api/users/{self.target.pk}/"

    def test_admin_can_update_role(self):
        """
        Test 8: PATCH with a new role updates the user's role.
        Response contains the updated role.
        """
        response = self.client.patch(self.url, {"role": "auditor"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["role"], "auditor")

        # Verify in DB
        self.target.refresh_from_db()
        self.assertEqual(self.target.role, "auditor")

    def test_patch_invalid_role_rejected(self):
        """PATCH with invalid role returns HTTP 400."""
        response = self.client.patch(self.url, {"role": "overlord"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json().get("code"), "invalid_role")

    def test_patch_nonexistent_user_returns_404(self):
        """PATCH on a non-existent user returns HTTP 404."""
        response = self.client.patch("/api/users/99999/", {"role": "auditor"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_admin_cannot_demote_own_account(self):
        response = self.client.patch(
            f"/api/users/{self.admin.pk}/",
            {"role": "technician"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.json().get("code"), "self_demotion")
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.role, User.ADMIN)

    def test_admin_cannot_deactivate_own_account_through_patch(self):
        response = self.client.patch(
            f"/api/users/{self.admin.pk}/",
            {"is_active": False},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.json().get("code"), "self_deactivation")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)


class UserDeactivateTests(TestCase):
    """Tests 9–10: Admin can deactivate users / cannot deactivate own account."""

    def setUp(self):
        self.client = APIClient()
        self.admin = make_user("admin_deactivator", "StrongPass1!", "admin")
        self.target = make_user("to_deactivate", "StrongPass1!", "technician")
        access, _ = get_tokens(self.admin)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    def test_admin_can_deactivate_another_user(self):
        """
        Test 9: DELETE /api/users/{id}/ sets is_active=False on the target user.
        The user is NOT permanently removed from the database.
        """
        url = f"/api/users/{self.target.pk}/"
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        # User still exists in DB
        self.target.refresh_from_db()
        self.assertFalse(self.target.is_active)

        # Row still exists
        self.assertTrue(User.objects.filter(pk=self.target.pk).exists())

    def test_admin_cannot_deactivate_own_account(self):
        """
        Test 10: Attempting to DELETE your own account returns HTTP 403
        with a 'self_deactivation' error code.
        """
        url = f"/api/users/{self.admin.pk}/"
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.json().get("code"), "self_deactivation")

        # Admin's own account is unchanged
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)


class RolePermissionTests(TestCase):
    """Tests 11–13: Role-based access control on user management endpoints."""

    def setUp(self):
        self.client = APIClient()
        self.auditor = make_user("auditor_rbac", "StrongPass1!", "auditor")
        self.technician = make_user("technician_rbac", "StrongPass1!", "technician")
        self.url = "/api/users/"

    def _auth_as(self, user):
        access, _ = get_tokens(user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    def test_auditor_cannot_list_users(self):
        """Test 11: Auditor GET /api/users/ returns HTTP 403."""
        self._auth_as(self.auditor)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_auditor_cannot_create_user(self):
        """Test 11: Auditor POST /api/users/ returns HTTP 403."""
        self._auth_as(self.auditor)
        response = self.client.post(
            self.url,
            {"username": "x", "email": "x@x.com", "password": "SecurePass99!", "role": "technician"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_technician_cannot_list_users(self):
        """Test 12: Technician GET /api/users/ returns HTTP 403."""
        self._auth_as(self.technician)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_technician_cannot_create_user(self):
        """Test 12: Technician POST /api/users/ returns HTTP 403."""
        self._auth_as(self.technician)
        response = self.client.post(
            self.url,
            {"username": "x", "email": "x@x.com", "password": "SecurePass99!", "role": "technician"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_unauthenticated_cannot_access_users(self):
        """Test 13: No token → HTTP 401 on /api/users/."""
        self.client.credentials()  # clear credentials
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_unauthenticated_cannot_access_me(self):
        """Test 13: No token → HTTP 401 on /api/auth/me/."""
        self.client.credentials()
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class PasswordHashingTests(TestCase):
    """Test 14: Passwords are properly hashed."""

    def test_password_is_hashed_in_database(self):
        """
        Test 14: After creating a user via the API, the stored password field
        is a hash string (starts with 'pbkdf2_sha256$'), NOT the plain-text value.
        This confirms set_password() is being used rather than direct assignment.
        """
        admin = make_user("hash_admin", "StrongPass1!", "admin")
        access, _ = get_tokens(admin)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

        client.post(
            "/api/users/",
            {"username": "hashed_user", "email": "h@example.com",
             "password": "MySecret99!", "role": "technician"},
            format="json",
        )

        user = User.objects.get(username="hashed_user")
        # Django's PBKDF2 hashes start with 'pbkdf2_sha256$'
        self.assertTrue(
            user.password.startswith("pbkdf2_sha256$"),
            f"Expected hashed password, got: {user.password[:40]}",
        )
        # The raw password is NOT stored
        self.assertNotEqual(user.password, "MySecret99!")

    def test_make_user_helper_hashes_password(self):
        """
        Verifies the test helper itself uses set_password().
        If it used plain assignment, every other test would be invalid.
        """
        user = make_user("direct_check", "PlainTextPass1!", "auditor")
        self.assertNotEqual(user.password, "PlainTextPass1!")
        self.assertTrue(user.password.startswith("pbkdf2_sha256$"))

    def test_set_password_endpoint_hashes_password(self):
        """The /set-password/ endpoint also hashes the new password."""
        admin = make_user("setpw_admin", "StrongPass1!", "admin")
        target = make_user("setpw_target", "StrongPass1!", "technician")
        access, _ = get_tokens(admin)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

        response = client.post(
            f"/api/users/{target.pk}/set-password/",
            {"password": "NewSecurePass99!"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        target.refresh_from_db()
        self.assertNotEqual(target.password, "NewSecurePass99!")
        self.assertTrue(target.password.startswith("pbkdf2_sha256$"))


class SetPasswordViewTests(TestCase):
    """Additional tests for the set-password endpoint."""

    def setUp(self):
        self.client = APIClient()
        self.admin = make_user("setpw_admin2", "StrongPass1!", "admin")
        self.target = make_user("setpw_target2", "StrongPass1!", "technician")
        access, _ = get_tokens(self.admin)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.url = f"/api/users/{self.target.pk}/set-password/"

    def test_admin_can_set_password(self):
        """Admin successfully sets another user's password."""
        response = self.client.post(self.url, {"password": "BrandNewPass99!"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        # The new password actually works for login
        self.target.refresh_from_db()
        self.assertTrue(self.target.check_password("BrandNewPass99!"))
        login = self.client.post(
            "/api/auth/login/",
            {"username": self.target.username, "password": "BrandNewPass99!"},
            format="json",
        )
        self.assertEqual(login.status_code, status.HTTP_200_OK)

    def test_set_password_rejects_non_string_password(self):
        response = self.client.post(self.url, {"password": 12345678}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json()["code"], "invalid_fields")

    def test_weak_password_rejected(self):
        """Django's password validators reject weak passwords like '12345'."""
        response = self.client.post(self.url, {"password": "12345"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json().get("code"), "weak_password")

    def test_missing_password_rejected(self):
        """Empty/missing password field returns 400."""
        response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_set_password_on_nonexistent_user(self):
        """set-password on a non-existent user returns 404."""
        response = self.client.post("/api/users/99999/set-password/", {"password": "Whatever99!"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class ProductionSettingsTests(SimpleTestCase):
    def _run_settings(self, values, code):
        environment = os.environ.copy()
        for name in ("DJANGO_ENV", "DEBUG", "SECRET_KEY"):
            environment.pop(name, None)
        environment.update(
            {
                "PYTHON_DOTENV_DISABLED": "1",
                "DJANGO_SETTINGS_MODULE": "config.settings",
                "DJANGO_ENV": "development",
                "DEBUG": "",
                "SECRET_KEY": "",
                **values,
            }
        )
        return subprocess.run(
            [sys.executable, "-c", code],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_development_generates_a_secret_when_none_is_configured(self):
        result = self._run_settings(
            {
                "DJANGO_ENV": "development",
                "DEBUG": "true",
                "SECRET_KEY": "",
            },
            "from django.conf import settings; print(len(settings.SECRET_KEY))",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "50")

    def test_production_requires_a_secret(self):
        result = self._run_settings(
            {"DJANGO_ENV": "production", "SECRET_KEY": ""},
            "from django.conf import settings; print(settings.DEBUG)",
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Production requires a non-empty SECRET_KEY", result.stderr)

    def test_production_defaults_debug_to_false_and_rejects_debug_true(self):
        valid = self._run_settings(
            {"DJANGO_ENV": "production", "SECRET_KEY": "x" * 50},
            "from django.conf import settings; print(settings.DEBUG)",
        )
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertEqual(valid.stdout.strip(), "False")

        invalid = self._run_settings(
            {
                "DJANGO_ENV": "production",
                "DEBUG": "true",
                "SECRET_KEY": "x" * 50,
            },
            "from django.conf import settings; print(settings.DEBUG)",
        )
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("DEBUG must be disabled", invalid.stderr)


class ReadinessCheckTests(TestCase):
    def test_health_returns_ready_when_database_and_migrations_are_available(self):
        response = self.client.get("/health/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_health_returns_generic_not_ready_when_database_is_unavailable(self):
        with patch(
            "config.urls.connection.cursor",
            side_effect=OperationalError("private database detail"),
        ):
            response = self.client.get("/health/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "not_ready"})
        self.assertNotIn("private database detail", response.content.decode())

    def test_health_returns_not_ready_when_migrations_are_pending(self):
        with patch("config.urls.MigrationExecutor") as migration_executor:
            migration_executor.return_value.migration_plan.return_value = [object()]
            response = self.client.get("/health/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "not_ready"})
