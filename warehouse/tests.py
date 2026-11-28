"""
warehouse/tests.py

Model tests for Milestone 3. No API calls.

full_clean() raises ValidationError for model and field rules.
save() does not call full_clean(). Database constraints are tested by saving
without full_clean() and expecting IntegrityError.

Each IntegrityError is raised inside transaction.atomic(). Django's TestCase
wraps the test in one transaction. An integrity error aborts that transaction
unless it is caught inside a savepoint. The inner atomic() is that savepoint.
"""

from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from warehouse.models import Location, OccupancySnapshot, Pallet, Shuttle


def assert_database_rejects(test_case, instance):
    """Save without full_clean() and require the database to reject the row."""
    with test_case.assertRaises(IntegrityError):
        with transaction.atomic():
            instance.save()


def make_location(column_letter, row_number, location_type=None):
    """Build, validate, and save a location whose code matches its coordinate."""
    code = f"{column_letter}{row_number}"
    if location_type is None:
        location_type = Location.TRANSFER if code == "A1" else Location.STORAGE
    location = Location(
        code=code,
        column_letter=column_letter,
        row_number=row_number,
        location_type=location_type,
    )
    location.full_clean()
    location.save()
    return location


def make_pallet(location, pallet_number="PAL-001", barcode="BC-001", quantity=10):
    """Build, validate, and save an active pallet in a storage location."""
    pallet = Pallet(
        pallet_number=pallet_number,
        barcode=barcode,
        product_name="Sample product",
        quantity=quantity,
        location=location,
        loaded_at=timezone.now(),
    )
    pallet.full_clean()
    pallet.save()
    return pallet


class LocationModelTests(TestCase):
    def test_valid_location_creation(self):
        location = make_location("B", 2)

        self.assertEqual(location.code, "B2")
        self.assertEqual(location.column_letter, "B")
        self.assertEqual(location.row_number, 2)
        self.assertEqual(location.location_type, Location.STORAGE)
        self.assertFalse(location.active_pallets().exists())

    def test_duplicate_location_code_rejected(self):
        make_location("B", 2)
        duplicate = Location(
            code="B2",
            column_letter="B",
            row_number=2,
            location_type=Location.STORAGE,
        )

        with self.assertRaises(ValidationError):
            duplicate.full_clean()
        assert_database_rejects(self, duplicate)

    def test_location_code_must_match_column_and_row(self):
        mismatched = Location(
            code="Z9",
            column_letter="C",
            row_number=3,
            location_type=Location.STORAGE,
        )

        with self.assertRaises(ValidationError) as caught:
            mismatched.full_clean()
        self.assertIn("code", caught.exception.message_dict)
        assert_database_rejects(self, mismatched)

    def test_row_and_column_must_stay_on_the_grid(self):
        bad_row = Location(
            code="B6",
            column_letter="B",
            row_number=6,
            location_type=Location.STORAGE,
        )
        bad_column = Location(
            code="Z2",
            column_letter="Z",
            row_number=2,
            location_type=Location.STORAGE,
        )

        with self.assertRaises(ValidationError):
            bad_row.full_clean()
        with self.assertRaises(ValidationError):
            bad_column.full_clean()
        assert_database_rejects(self, bad_row)
        assert_database_rejects(self, bad_column)

    def test_a1_must_be_the_transfer_point(self):
        transfer_point = make_location("A", 1)
        self.assertEqual(transfer_point.code, "A1")
        self.assertEqual(transfer_point.location_type, Location.TRANSFER)

        marked_as_storage = Location(
            code="A1",
            column_letter="A",
            row_number=1,
            location_type=Location.STORAGE,
        )
        with self.assertRaises(ValidationError) as caught:
            marked_as_storage.full_clean()
        self.assertIn("location_type", caught.exception.message_dict)
        assert_database_rejects(self, marked_as_storage)

    def test_non_a1_location_must_be_storage(self):
        marked_as_transfer = Location(
            code="C4",
            column_letter="C",
            row_number=4,
            location_type=Location.TRANSFER,
        )

        with self.assertRaises(ValidationError) as caught:
            marked_as_transfer.full_clean()
        self.assertIn("location_type", caught.exception.message_dict)
        assert_database_rejects(self, marked_as_transfer)


class PalletModelTests(TestCase):
    def setUp(self):
        self.storage = make_location("B", 2)
        self.transfer_point = make_location("A", 1)

    def test_pallet_creation(self):
        pallet = make_pallet(self.storage)

        self.assertEqual(pallet.pallet_number, "PAL-001")
        self.assertEqual(pallet.barcode, "BC-001")
        self.assertEqual(pallet.product_name, "Sample product")
        self.assertEqual(pallet.quantity, 10)
        self.assertEqual(pallet.location, self.storage)
        self.assertIsNone(pallet.unloaded_at)
        self.assertTrue(pallet.is_active)
        self.assertEqual(self.storage.active_pallets().count(), 1)

    def test_duplicate_pallet_number_rejected(self):
        original = make_pallet(self.storage, pallet_number="PAL-001", barcode="BC-001")
        original.location = None
        original.unloaded_at = timezone.now()
        original.full_clean()
        original.save()

        reuse = Pallet(
            pallet_number="PAL-001",
            barcode="BC-999",
            product_name="Another product",
            quantity=1,
            location=self.storage,
            loaded_at=timezone.now(),
        )

        with self.assertRaises(ValidationError):
            reuse.full_clean()
        assert_database_rejects(self, reuse)
        self.assertEqual(Pallet.objects.filter(pallet_number="PAL-001").count(), 1)

    def test_duplicate_barcode_rejected(self):
        make_pallet(self.storage, pallet_number="PAL-001", barcode="BC-001")
        other_storage = make_location("C", 3)
        reuse = Pallet(
            pallet_number="PAL-002",
            barcode="BC-001",
            product_name="Another product",
            quantity=1,
            location=other_storage,
            loaded_at=timezone.now(),
        )

        with self.assertRaises(ValidationError):
            reuse.full_clean()
        assert_database_rejects(self, reuse)

    def test_quantity_must_be_positive(self):
        invalid = Pallet(
            pallet_number="PAL-010",
            barcode="BC-010",
            product_name="Sample product",
            quantity=0,
            location=self.storage,
            loaded_at=timezone.now(),
        )

        with self.assertRaises(ValidationError) as caught:
            invalid.full_clean()
        self.assertIn("quantity", caught.exception.message_dict)

        valid = make_pallet(self.storage, quantity=1)
        self.assertEqual(valid.quantity, 1)
        assert_database_rejects(self, invalid)

    def test_one_active_pallet_per_storage_location(self):
        make_pallet(self.storage, pallet_number="PAL-001", barcode="BC-001")
        second = Pallet(
            pallet_number="PAL-002",
            barcode="BC-002",
            product_name="Second product",
            quantity=4,
            location=self.storage,
            loaded_at=timezone.now(),
        )

        with self.assertRaises(ValidationError):
            second.full_clean()
        assert_database_rejects(self, second)
        self.assertEqual(self.storage.active_pallets().count(), 1)

        first = Pallet.objects.get(pallet_number="PAL-001")
        first.location = None
        first.unloaded_at = timezone.now()
        first.full_clean()
        first.save()

        second.full_clean()
        second.save()
        self.assertEqual(list(self.storage.active_pallets()), [second])

    def test_unloading_preserves_pallet_history(self):
        pallet = make_pallet(self.storage)
        loaded_at = pallet.loaded_at
        pallet.location = None
        pallet.unloaded_at = timezone.now()
        pallet.full_clean()
        pallet.save()

        preserved = Pallet.objects.get(pk=pallet.pk)
        self.assertEqual(preserved.pallet_number, "PAL-001")
        self.assertEqual(preserved.barcode, "BC-001")
        self.assertEqual(preserved.product_name, "Sample product")
        self.assertEqual(preserved.quantity, 10)
        self.assertEqual(preserved.loaded_at, loaded_at)
        self.assertEqual(Pallet.objects.count(), 1)

    def test_unloaded_pallet_clears_location_and_sets_unloaded_at(self):
        pallet = make_pallet(self.storage)
        unloaded_at = timezone.now()
        pallet.location = None
        pallet.unloaded_at = unloaded_at
        pallet.full_clean()
        pallet.save()
        pallet.refresh_from_db()

        self.assertIsNone(pallet.location)
        self.assertEqual(pallet.unloaded_at, unloaded_at)
        self.assertFalse(pallet.is_active)
        self.assertFalse(self.storage.active_pallets().exists())

        still_located = Pallet(
            pallet_number="PAL-020",
            barcode="BC-020",
            product_name="Sample product",
            quantity=2,
            location=self.storage,
            loaded_at=timezone.now(),
            unloaded_at=timezone.now(),
        )
        with self.assertRaises(ValidationError):
            still_located.full_clean()
        assert_database_rejects(self, still_located)

        neither_state = Pallet(
            pallet_number="PAL-021",
            barcode="BC-021",
            product_name="Sample product",
            quantity=2,
            location=None,
            loaded_at=timezone.now(),
            unloaded_at=None,
        )
        with self.assertRaises(ValidationError):
            neither_state.full_clean()
        assert_database_rejects(self, neither_state)

    def test_pallet_cannot_be_assigned_to_a1(self):
        pallet = Pallet(
            pallet_number="PAL-030",
            barcode="BC-030",
            product_name="Sample product",
            quantity=3,
            location=self.transfer_point,
            loaded_at=timezone.now(),
        )

        with self.assertRaises(ValidationError) as caught:
            pallet.full_clean()
        self.assertIn("location", caught.exception.message_dict)
        self.assertFalse(Pallet.objects.filter(pallet_number="PAL-030").exists())


class OccupancySnapshotModelTests(TestCase):
    def test_valid_snapshot_counts(self):
        snapshot = OccupancySnapshot(
            snapshot_date=date(2026, 11, 28),
            occupied_count=10,
            free_count=14,
        )
        snapshot.full_clean()
        snapshot.save()

        self.assertEqual(snapshot.occupied_count + snapshot.free_count, 24)

        empty_warehouse = OccupancySnapshot(
            snapshot_date=date(2026, 11, 27),
            occupied_count=0,
            free_count=24,
        )
        empty_warehouse.full_clean()
        empty_warehouse.save()

        full_warehouse = OccupancySnapshot(
            snapshot_date=date(2026, 11, 26),
            occupied_count=24,
            free_count=0,
        )
        full_warehouse.full_clean()
        full_warehouse.save()

    def test_snapshot_date_is_unique(self):
        OccupancySnapshot.objects.create(
            snapshot_date=date(2026, 11, 28),
            occupied_count=1,
            free_count=23,
        )
        duplicate = OccupancySnapshot(
            snapshot_date=date(2026, 11, 28),
            occupied_count=2,
            free_count=22,
        )

        with self.assertRaises(ValidationError):
            duplicate.full_clean()
        assert_database_rejects(self, duplicate)

    def test_snapshot_counts_must_sum_to_storage_capacity(self):
        does_not_sum = OccupancySnapshot(
            snapshot_date=date(2026, 11, 28),
            occupied_count=10,
            free_count=10,
        )
        with self.assertRaises(ValidationError) as caught:
            does_not_sum.full_clean()
        self.assertIn("occupied_count", caught.exception.message_dict)
        self.assertIn("free_count", caught.exception.message_dict)
        assert_database_rejects(self, does_not_sum)

    def test_snapshot_counts_must_stay_between_0_and_24(self):
        too_many_occupied = OccupancySnapshot(
            snapshot_date=date(2026, 11, 28),
            occupied_count=25,
            free_count=0,
        )
        with self.assertRaises(ValidationError) as caught:
            too_many_occupied.full_clean()
        self.assertIn("occupied_count", caught.exception.message_dict)
        assert_database_rejects(self, too_many_occupied)

        negative_free = OccupancySnapshot(
            snapshot_date=date(2026, 11, 27),
            occupied_count=24,
            free_count=-1,
        )
        assert_database_rejects(self, negative_free)


class ShuttleModelTests(TestCase):
    def test_valid_shuttle_and_battery_boundaries(self):
        shuttle = Shuttle(identifier="SH-001", status=Shuttle.IDLE, battery_percentage=100)
        shuttle.full_clean()
        shuttle.save()

        self.assertEqual(shuttle.identifier, "SH-001")
        self.assertEqual(shuttle.status, Shuttle.IDLE)
        self.assertEqual(shuttle.battery_percentage, 100)

        for percentage in (0, 100):
            shuttle.battery_percentage = percentage
            shuttle.full_clean()
            shuttle.save()
            shuttle.refresh_from_db()
            self.assertEqual(shuttle.battery_percentage, percentage)

    def test_shuttle_battery_must_be_between_0_and_100(self):
        too_high = Shuttle(identifier="SH-002", status=Shuttle.MOVING, battery_percentage=101)
        with self.assertRaises(ValidationError) as caught:
            too_high.full_clean()
        self.assertIn("battery_percentage", caught.exception.message_dict)
        assert_database_rejects(self, too_high)

        negative = Shuttle(identifier="SH-003", status=Shuttle.OFFLINE, battery_percentage=-1)
        assert_database_rejects(self, negative)

    def test_shuttle_status_must_be_a_known_choice(self):
        shuttle = Shuttle(identifier="SH-004", status="flying", battery_percentage=50)
        with self.assertRaises(ValidationError) as caught:
            shuttle.full_clean()
        self.assertIn("status", caught.exception.message_dict)
        assert_database_rejects(self, shuttle)

    def test_shuttle_identifier_is_unique(self):
        Shuttle.objects.create(identifier="SH-001", status=Shuttle.MAINTENANCE, battery_percentage=40)
        duplicate = Shuttle(identifier="SH-001", status=Shuttle.IDLE, battery_percentage=40)

        with self.assertRaises(ValidationError):
            duplicate.full_clean()
        assert_database_rejects(self, duplicate)
