"""
accounts/views.py

Authentication and User Management API views.

All views use DRF's APIView class-based approach and return plain JSON using
request.data / Response — no serializers.py or ModelSerializer used.

Endpoints:
  POST   /api/auth/login/            Log in, receive JWT tokens
  POST   /api/auth/refresh/          Get a new access token from a refresh token
  POST   /api/auth/logout/           Blacklist a refresh token (logout)
  GET    /api/auth/me/               Get the currently logged-in user's info

  GET    /api/users/                 List all users   [Admin only]
  POST   /api/users/                 Create a user    [Admin only]
  GET    /api/users/{id}/            Get a user       [Admin only]
  PATCH  /api/users/{id}/            Update a user    [Admin only]
  DELETE /api/users/{id}/            Soft-deactivate  [Admin only]
  POST   /api/users/{id}/set-password/ Change a password [Admin only]
"""

from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from accounts.permissions import IsAdmin


# ---------------------------------------------------------------------------
# Helper — build a consistent error response
# ---------------------------------------------------------------------------

def error_response(message, code=None, http_status=status.HTTP_400_BAD_REQUEST):
    """
    Return a Response with a standard error shape:
      {"error": "Human-readable message", "code": "machine_code"}

    'code' is optional — it helps frontend code distinguish error types
    without parsing the message string.
    """
    body = {"error": message}
    if code:
        body["code"] = code
    return Response(body, status=http_status)


# ---------------------------------------------------------------------------
# Helper — format a user dict for responses (never includes password)
# ---------------------------------------------------------------------------

def user_data(user, full=False):
    """
    Return a dict of safe user fields.

    full=False  → minimal set (login response, list)
    full=True   → adds email, first_name, last_name (profile / detail views)
    """
    data = {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "is_active": user.is_active,
    }
    if full:
        data["email"] = user.email
        data["first_name"] = user.first_name
        data["last_name"] = user.last_name
    return data


# ===========================================================================
# Authentication views
# ===========================================================================

class LoginView(APIView):
    """
    POST /api/auth/login/

    Accepts username + password, validates credentials, and returns a pair of
    JWT tokens together with basic user information.

    Why AllowAny?
      This endpoint must be reachable before the client has a token. DRF's
      global default is IsAuthenticated, so we explicitly override it here.
    """

    authentication_classes = []   # No auth check — we do it manually below
    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get("username", "")
        password = request.data.get("password", "")

        if not isinstance(username, str) or not isinstance(password, str):
            return error_response(
                "Both 'username' and 'password' must be strings.",
                code="invalid_fields",
            )

        username = username.strip()
        # --- Basic field presence check ---
        if not username or not password:
            return error_response(
                "Both 'username' and 'password' are required.",
                code="missing_fields",
            )

        # --- Django authentication ---
        # authenticate() checks the password hash and returns the User object
        # on success, or None when credentials are wrong.
        user = authenticate(request, username=username, password=password)

        if user is None:
            # We deliberately don't distinguish "wrong username" from
            # "wrong password" to avoid user enumeration.
            return error_response(
                "Invalid credentials.",
                code="invalid_credentials",
                http_status=status.HTTP_401_UNAUTHORIZED,
            )

        # --- Inactive account check ---
        # authenticate() already rejects inactive users by default in Django,
        # but we check explicitly to give a clear error message.
        if not user.is_active:
            return error_response(
                "This account has been deactivated.",
                code="account_inactive",
                http_status=status.HTTP_403_FORBIDDEN,
            )

        # --- Issue JWT tokens ---
        # RefreshToken.for_user() creates a refresh token (and embeds the
        # access token within it). The access token is retrieved via .access_token.
        refresh = RefreshToken.for_user(user)

        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "user": {
                    "id": user.id,
                    "username": user.username,
                    "role": user.role,
                },
            },
            status=status.HTTP_200_OK,
        )


class RefreshView(APIView):
    """
    POST /api/auth/refresh/

    Accepts a refresh token and returns a new access token (and a new refresh
    token when ROTATE_REFRESH_TOKENS=True in settings).

    Delegate token validation and rotation to SimpleJWT so inactive users,
    expired tokens, and replayed refresh tokens are handled consistently.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        refresh_token = request.data.get("refresh", "")

        if not refresh_token:
            return error_response(
                "'refresh' token is required.",
                code="missing_token",
            )

        try:
            refresh = RefreshToken(refresh_token)
            user_id = refresh.get(api_settings.USER_ID_CLAIM)
            if not User.objects.filter(pk=user_id, is_active=True).exists():
                return error_response(
                    "Invalid or expired refresh token.",
                    code="invalid_token",
                    http_status=status.HTTP_401_UNAUTHORIZED,
                )

            serializer = TokenRefreshSerializer(data={"refresh": refresh_token})
            serializer.is_valid(raise_exception=True)
        except (APIException, TokenError):
            return error_response(
                "Invalid or expired refresh token.",
                code="invalid_token",
                http_status=status.HTTP_401_UNAUTHORIZED,
            )

        return Response(serializer.validated_data, status=status.HTTP_200_OK)


class LogoutView(APIView):
    """
    POST /api/auth/logout/

    Blacklists the supplied refresh token so it can never be used again.
    The client should also discard both tokens locally.

    Requires authentication (the client must send a valid access token in the
    Authorization header) so random anonymous calls cannot spray the blacklist.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        refresh_token = request.data.get("refresh", "")

        if not refresh_token:
            return error_response(
                "'refresh' token is required.",
                code="missing_token",
            )

        try:
            token = RefreshToken(refresh_token)
            # blacklist() inserts a record into the
            # rest_framework_simplejwt_blacklistedtoken table.
            # Future calls to validate this token will find it there and reject it.
            token.blacklist()
        except TokenError:
            # Already blacklisted, expired, or malformed — treat as a no-op.
            # Idempotent logout is better UX: the client wanted to log out and
            # the token is effectively unusable either way.
            pass

        return Response({"detail": "Successfully logged out."}, status=status.HTTP_200_OK)


class MeView(APIView):
    """
    GET /api/auth/me/

    Returns the profile of the currently authenticated user.
    The access token in the Authorization header identifies the user —
    no additional input needed.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(user_data(request.user, full=True), status=status.HTTP_200_OK)


# ===========================================================================
# User management views — Admin only
# ===========================================================================

VALID_ROLES = {User.ADMIN, User.AUDITOR, User.TECHNICIAN}


class UserListCreateView(APIView):
    """
    GET  /api/users/   List all users
    POST /api/users/   Create a new user
    """

    permission_classes = [IsAdmin]

    # --- List ---
    def get(self, request):
        users = User.objects.all().order_by("id")
        return Response(
            [user_data(u, full=True) for u in users],
            status=status.HTTP_200_OK,
        )

    # --- Create ---
    def post(self, request):
        username = request.data.get("username", "")
        email = request.data.get("email", "")
        password = request.data.get("password", "")
        role = request.data.get("role", "")

        if not all(
            isinstance(value, str)
            for value in (username, email, password, role)
        ):
            return error_response(
                "Username, email, password, and role must be strings.",
                code="invalid_fields",
            )

        username = username.strip()
        email = email.strip()
        role = role.strip()

        # --- Required field validation ---
        missing = [f for f, v in [("username", username), ("email", email),
                                   ("password", password), ("role", role)] if not v]
        if missing:
            return error_response(
                f"Required fields missing: {', '.join(missing)}.",
                code="missing_fields",
            )

        # --- Role validation ---
        if role not in VALID_ROLES:
            return error_response(
                f"Invalid role '{role}'. Must be one of: {', '.join(sorted(VALID_ROLES))}.",
                code="invalid_role",
            )

        try:
            validate_email(email)
        except DjangoValidationError:
            return error_response(
                "A valid email address is required.",
                code="invalid_email",
            )

        # --- Duplicate username check ---
        if User.objects.filter(username=username).exists():
            return error_response(
                f"Username '{username}' is already taken.",
                code="username_taken",
            )

        # --- Password strength validation ---
        # validate_password() runs all AUTH_PASSWORD_VALIDATORS from settings.py:
        #   - minimum length
        #   - too common (password in a blocklist)
        #   - all numeric
        #   - too similar to username/email
        user = User(username=username, email=email, role=role)
        try:
            validate_password(password, user=user)
        except DjangoValidationError as exc:
            return error_response(
                " ".join(exc.messages),
                code="weak_password",
            )

        # --- Create the user ---
        # set_password() hashes the plain-text password using PBKDF2+SHA256.
        # We NEVER store the plain-text password.
        user.set_password(password)
        try:
            user.full_clean()
        except DjangoValidationError as exc:
            return error_response(
                " ".join(exc.messages),
                code="invalid_user",
            )
        user.save()

        return Response(user_data(user, full=True), status=status.HTTP_201_CREATED)


class UserDetailView(APIView):
    """
    GET    /api/users/{id}/   Retrieve a single user
    PATCH  /api/users/{id}/   Update role and/or is_active
    DELETE /api/users/{id}/   Soft-deactivate (sets is_active=False)
    """

    permission_classes = [IsAdmin]

    def _get_user_or_404(self, pk):
        """
        Return (User, None) on success or (None, Response) when not found.
        This keeps the get/patch/delete methods clean — they check the second
        return value and return early if it is not None.
        """
        try:
            return User.objects.get(pk=pk), None
        except User.DoesNotExist:
            return None, error_response(
                f"User with id={pk} not found.",
                code="not_found",
                http_status=status.HTTP_404_NOT_FOUND,
            )

    # --- Retrieve ---
    def get(self, request, pk):
        user, err = self._get_user_or_404(pk)
        if err:
            return err
        return Response(user_data(user, full=True), status=status.HTTP_200_OK)

    # --- Partial update ---
    def patch(self, request, pk):
        user, err = self._get_user_or_404(pk)
        if err:
            return err

        # Only 'role' and 'is_active' can be changed through this endpoint.
        # This deliberately blocks arbitrary updates to username, email,
        # password, is_staff, is_superuser, etc.
        changed = False

        new_role = request.data.get("role")
        if new_role is not None:
            new_role = str(new_role).strip()
            if new_role not in VALID_ROLES:
                return error_response(
                    f"Invalid role '{new_role}'. Must be one of: {', '.join(sorted(VALID_ROLES))}.",
                    code="invalid_role",
                )
            if user.pk == request.user.pk and new_role != User.ADMIN:
                return error_response(
                    "You cannot demote your own account.",
                    code="self_demotion",
                    http_status=status.HTTP_403_FORBIDDEN,
                )
            user.role = new_role
            changed = True

        new_is_active = request.data.get("is_active")
        if new_is_active is not None:
            if not isinstance(new_is_active, bool):
                return error_response(
                    "'is_active' must be a boolean (true or false).",
                    code="invalid_field",
                )
            if user.pk == request.user.pk and not new_is_active:
                return error_response(
                    "You cannot deactivate your own account.",
                    code="self_deactivation",
                    http_status=status.HTTP_403_FORBIDDEN,
                )
            user.is_active = new_is_active
            changed = True

        if not changed:
            return error_response(
                "No updatable fields supplied. Use 'role' or 'is_active'.",
                code="no_fields",
            )

        user.save()
        return Response(user_data(user, full=True), status=status.HTTP_200_OK)

    # --- Soft delete ---
    def delete(self, request, pk):
        user, err = self._get_user_or_404(pk)
        if err:
            return err

        # Prevent an admin from locking themselves out.
        if user.pk == request.user.pk:
            return error_response(
                "You cannot deactivate your own account.",
                code="self_deactivation",
                http_status=status.HTTP_403_FORBIDDEN,
            )

        # Soft delete: mark inactive rather than permanently removing the row.
        # This preserves audit trails and foreign key references.
        user.is_active = False
        user.save()

        return Response(
            {"detail": f"User '{user.username}' has been deactivated."},
            status=status.HTTP_200_OK,
        )


class SetPasswordView(APIView):
    """
    POST /api/users/{id}/set-password/

    Allows an Admin to set any other user's password.
    Uses Django's set_password() which hashes the new value before saving.
    """

    permission_classes = [IsAdmin]

    def post(self, request, pk):
        try:
            user = User.objects.get(pk=pk)
        except User.DoesNotExist:
            return error_response(
                f"User with id={pk} not found.",
                code="not_found",
                http_status=status.HTTP_404_NOT_FOUND,
            )

        new_password = request.data.get("password", "")

        if not isinstance(new_password, str):
            return error_response(
                "'password' must be a string.",
                code="invalid_fields",
            )

        if not new_password:
            return error_response(
                "'password' is required.",
                code="missing_fields",
            )

        # Validate strength using Django's built-in validators.
        try:
            validate_password(new_password, user=user)
        except DjangoValidationError as exc:
            return error_response(
                " ".join(exc.messages),
                code="weak_password",
            )

        # Hash and persist.
        user.set_password(new_password)
        user.save()

        return Response(
            {"detail": f"Password for '{user.username}' updated successfully."},
            status=status.HTTP_200_OK,
        )
