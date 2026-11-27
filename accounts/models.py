"""
accounts/models.py

Custom User model for the Warehouse Management System.

Extends Django's AbstractUser to add a 'role' field that determines what
warehouse operations each user is permitted to perform.

Roles:
  admin       — full access: user management, pallet operations, dashboard
  auditor     — read-only: warehouse map, dashboard, shuttle status
  technician  — operational: load and unload pallets

Why extend AbstractUser?
  AbstractUser gives us a fully working user model (password hashing, login,
  permissions, admin integration) for free. We only need to add the 'role'
  field. The alternative — AbstractBaseUser — requires reimplementing all of
  that from scratch, which adds unnecessary complexity for this project.
"""

from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """
    Warehouse Management System user.

    Identical to Django's built-in User except for the addition of the
    'role' field. All other fields (username, email, password, is_active,
    date_joined, etc.) are inherited from AbstractUser unchanged.
    """

    # Role constants.
    # Always use these constants in code rather than raw strings like "admin",
    # so a typo in a string is caught by Python rather than causing a silent bug.
    ADMIN = "admin"
    AUDITOR = "auditor"
    TECHNICIAN = "technician"

    ROLE_CHOICES = [
        (ADMIN, "Admin"),
        (AUDITOR, "Auditor"),
        (TECHNICIAN, "Technician"),
    ]

    role = models.CharField(
        max_length=10,
        choices=ROLE_CHOICES,
        # No default — role must be explicitly provided when creating a user.
        # This makes it impossible to accidentally create a user without a role.
    )

    # Fields that the `python manage.py createsuperuser` command will prompt for.
    # 'username' and 'password' are always prompted; these are the extras.
    REQUIRED_FIELDS = ["email", "role"]

    class Meta:
        # Explicit table name. Matches Django's default for this app+model,
        # but stated here for clarity.
        db_table = "accounts_user"

    def __str__(self):
        # e.g. "alice (Admin)" — readable in admin lists and logs
        return f"{self.username} ({self.get_role_display()})"
