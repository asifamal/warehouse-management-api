import os
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from accounts.models import User
from warehouse.models import Location, OccupancySnapshot, Pallet, Shuttle


class SeedDemoTests(TestCase):
    def setUp(self):
        self.environment = patch.dict(
            os.environ,
            {
                "EVAL_ADMIN_USERNAME": "demo_admin_test",
                "EVAL_ADMIN_PASSWORD": "AdminSeedPass123!",
                "EVAL_AUDITOR_USERNAME": "demo_auditor_test",
                "EVAL_AUDITOR_PASSWORD": "AuditorSeedPass123!",
                "EVAL_TECHNICIAN_USERNAME": "demo_technician_test",
                "EVAL_TECHNICIAN_PASSWORD": "TechnicianSeedPass123!",
            },
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_initial_seed_creates_expected_demo_data(self):
        call_command("seed_demo")

        self.assertEqual(Location.objects.count(), 25)
        transfer = Location.objects.get(code="A1")
        self.assertEqual(transfer.location_type, Location.TRANSFER)
        self.assertEqual(
            Location.objects.filter(location_type=Location.STORAGE).count(),
            24,
        )
        self.assertEqual(Shuttle.objects.count(), 1)
        self.assertEqual(OccupancySnapshot.objects.count(), 7)
        self.assertEqual(Pallet.objects.count(), 6)

        demo_accounts = (
            ("demo_admin_test", User.ADMIN, "AdminSeedPass123!"),
            ("demo_auditor_test", User.AUDITOR, "AuditorSeedPass123!"),
            ("demo_technician_test", User.TECHNICIAN, "TechnicianSeedPass123!"),
        )
        for username, role, password in demo_accounts:
            user = User.objects.get(username=username)
            self.assertEqual(user.role, role)
            self.assertTrue(user.check_password(password))
            self.assertNotEqual(user.password, password)

    def test_repeated_seed_is_idempotent_and_preserves_passwords(self):
        call_command("seed_demo")
        admin = User.objects.get(username="demo_admin_test")
        original_hash = admin.password
        pallet_count = Pallet.objects.count()

        call_command("seed_demo")

        admin.refresh_from_db()
        self.assertEqual(admin.password, original_hash)
        self.assertTrue(admin.check_password("AdminSeedPass123!"))
        self.assertEqual(Location.objects.count(), 25)
        self.assertEqual(Pallet.objects.count(), pallet_count)
        self.assertEqual(Shuttle.objects.count(), 1)
        self.assertEqual(OccupancySnapshot.objects.count(), 7)

    def test_seed_syncs_explicit_changed_password_without_hash_churn(self):
        call_command("seed_demo")
        admin = User.objects.get(username="demo_admin_test")
        old_hash = admin.password

        os.environ["EVAL_ADMIN_PASSWORD"] = "UpdatedAdminPass654!"
        call_command("seed_demo")

        admin.refresh_from_db()
        self.assertNotEqual(admin.password, old_hash)
        self.assertTrue(admin.check_password("UpdatedAdminPass654!"))
        updated_hash = admin.password

        call_command("seed_demo")
        admin.refresh_from_db()
        self.assertEqual(admin.password, updated_hash)

    def test_seed_does_not_change_existing_password_when_not_supplied(self):
        call_command("seed_demo")
        admin = User.objects.get(username="demo_admin_test")
        existing_hash = admin.password
        os.environ["EVAL_ADMIN_PASSWORD"] = ""

        call_command("seed_demo")

        admin.refresh_from_db()
        self.assertEqual(admin.password, existing_hash)
        self.assertTrue(admin.check_password("AdminSeedPass123!"))

    def test_seed_rejects_reused_configured_passwords_before_writing(self):
        os.environ["EVAL_AUDITOR_PASSWORD"] = "AdminSeedPass123!"

        with self.assertRaisesMessage(CommandError, "distinct password"):
            call_command("seed_demo")

        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(Location.objects.count(), 0)

    def test_production_seed_requires_all_demo_passwords(self):
        call_command("seed_demo")
        admin = User.objects.get(username="demo_admin_test")
        existing_hash = admin.password
        os.environ["EVAL_ADMIN_PASSWORD"] = ""

        with patch("warehouse.management.commands.seed_demo.settings.IS_PRODUCTION", True):
            with self.assertRaisesMessage(
                CommandError,
                "All three EVAL_*_PASSWORD variables",
            ):
                call_command("seed_demo")

        admin.refresh_from_db()
        self.assertEqual(admin.password, existing_hash)
