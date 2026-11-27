"""
accounts/admin.py

Registers the custom User model with Django's built-in admin interface.

Extends the default UserAdmin to include the 'role' field in both the
user list view and the create/edit forms.
"""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """
    Admin configuration for the Warehouse User model.

    Inherits all standard UserAdmin behaviour (password hashing, group
    management, etc.) and adds the 'role' field.
    """

    # Columns shown in the admin user list
    list_display = ("username", "email", "role", "is_active", "date_joined")
    list_filter = ("role", "is_active", "is_staff")

    # 'role' added to the bottom of the standard user edit form
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Warehouse Role", {"fields": ("role",)}),
    )

    # 'role' added to the create-user form (the + button in admin)
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("Warehouse Role", {"fields": ("role",)}),
    )
