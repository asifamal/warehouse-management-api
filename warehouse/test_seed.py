import os

from django.core.management import call_command
from django.test import TestCase

from accounts.models import User
from warehouse.models import Location, OccupancySnapshot, Pallet, Shuttle


class SeedDemoTests(TestCase):
    def setUp(self):
        os.environ["EVAL_ADMIN_USERNAME"] = "demo_admin_test"
        os.environ["EVAL_ADMIN_PASSWORD"] = "AdminSeedPass123!"
        os.environ["EVAL_AUDITOR_USERNAME"] = "demo_auditor_test"
        os.environ["EVAL_AUDITOR_PASSWORD"] = "AuditorSeedPass123!"
        os.environ["EVAL_TECHNICIAN_USERNAME"] = "demo_technician_test"
        os.environ["EVAL_TECHNICIAN_PASSWORD"] = "TechnicianSeedPass123!"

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

        self.assertEqual(
            User.objects.get(username="demo_admin_test").role,
            User.ADMIN,
        )
        self.assertEqual(
            User.objects.get(username="demo_auditor_test").role,
            User.AUDITOR,
        )
        self.assertEqual(
            User.objects.get(username="demo_technician_test").role,
            User.TECHNICIAN,
        )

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
