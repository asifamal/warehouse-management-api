from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase
from unittest.mock import patch
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from warehouse.models import Location, OccupancySnapshot, Pallet, Shuttle


def make_user(username, role):
    user = User(username=username, email=f"{username}@example.com", role=role)
    user.set_password("StrongPass123!")
    user.save()
    return user


def authenticate(client, user):
    access = str(RefreshToken.for_user(user).access_token)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")


class WarehouseApiTestBase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = make_user("admin_api", User.ADMIN)
        self.auditor = make_user("auditor_api", User.AUDITOR)
        self.technician = make_user("technician_api", User.TECHNICIAN)

        for row in range(1, 6):
            for column in "ABCDE":
                code = f"{column}{row}"
                Location.objects.create(
                    code=code,
                    row_number=row,
                    column_letter=column,
                    location_type=(
                        Location.TRANSFER
                        if code == "A1"
                        else Location.STORAGE
                    ),
                )
        Shuttle.objects.create(
            identifier="SH-TEST",
            status=Shuttle.IDLE,
            battery_percentage=75,
        )

    def make_pallet(self, code="B2", number="PAL-TEST", barcode="BC-TEST"):
        location = Location.objects.get(code=code)
        pallet = Pallet(
            pallet_number=number,
            barcode=barcode,
            product_name="Test Product",
            quantity=10,
            location=location,
            loaded_at=timezone.now(),
        )
        pallet.full_clean()
        pallet.save()
        return pallet


class WarehouseReadApiTests(WarehouseApiTestBase):
    def test_all_roles_can_read_map(self):
        self.make_pallet()
        for user in (self.admin, self.auditor, self.technician):
            authenticate(self.client, user)
            response = self.client.get("/api/warehouse/map/")
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            data = response.json()
            self.assertEqual(len(data["locations"]), 25)
            self.assertEqual(data["occupied"], 1)
            self.assertEqual(data["free"], 23)
            a1 = next(item for item in data["locations"] if item["code"] == "A1")
            self.assertEqual(a1["location_type"], Location.TRANSFER)
            occupied = next(item for item in data["locations"] if item["code"] == "B2")
            self.assertEqual(occupied["pallet"]["pallet_number"], "PAL-TEST")

    def test_unauthenticated_read_requests_are_rejected(self):
        for url in (
            "/api/warehouse/map/",
            "/api/warehouse/shuttle/",
            "/api/warehouse/dashboard/",
            "/api/warehouse/dashboard/history/",
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_shuttle_endpoint(self):
        authenticate(self.client, self.auditor)
        response = self.client.get("/api/warehouse/shuttle/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["identifier"], "SH-TEST")

    def test_missing_shuttle_returns_404(self):
        Shuttle.objects.all().delete()
        authenticate(self.client, self.admin)
        response = self.client.get("/api/warehouse/shuttle/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.json()["code"], "shuttle_not_found")

    def test_dashboard_totals_and_history(self):
        self.make_pallet("B2")
        today = timezone.localdate()
        OccupancySnapshot.objects.create(
            snapshot_date=today,
            occupied_count=1,
            free_count=23,
        )
        for offset in range(1, 7):
            date = today.replace() if False else today
            OccupancySnapshot.objects.create(
                snapshot_date=today.fromordinal(today.toordinal() - offset),
                occupied_count=offset,
                free_count=24 - offset,
            )

        authenticate(self.client, self.auditor)
        dashboard = self.client.get("/api/warehouse/dashboard/")
        self.assertEqual(dashboard.status_code, status.HTTP_200_OK)
        self.assertEqual(dashboard.json()["occupied"], 1)
        self.assertEqual(dashboard.json()["free"], 23)

        history = self.client.get("/api/warehouse/dashboard/history/")
        self.assertEqual(history.status_code, status.HTTP_200_OK)
        self.assertEqual(len(history.json()["history"]), 7)

    def test_dashboard_and_history_are_available_to_admin_and_auditor_only(self):
        endpoints = (
            "/api/warehouse/dashboard/",
            "/api/warehouse/dashboard/history/",
        )
        for user in (self.admin, self.auditor):
            authenticate(self.client, user)
            for endpoint in endpoints:
                with self.subTest(role=user.role, endpoint=endpoint):
                    response = self.client.get(endpoint)
                    self.assertEqual(response.status_code, status.HTTP_200_OK)

        authenticate(self.client, self.technician)
        for endpoint in endpoints:
            with self.subTest(role=self.technician.role, endpoint=endpoint):
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class WarehouseLoadUnloadApiTests(WarehouseApiTestBase):
    def test_admin_and_technician_can_load(self):
        for user, number in (
            (self.admin, "PAL-ADMIN"),
            (self.technician, "PAL-TECH"),
        ):
            authenticate(self.client, user)
            code = "B2" if number == "PAL-ADMIN" else "C3"
            response = self.client.post(
                "/api/warehouse/pallets/load/",
                {
                    "pallet_number": number,
                    "barcode": "BC-" + number,
                    "product_name": "Medical Supplies",
                    "quantity": 5,
                    "destination_location": code,
                },
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        self.assertEqual(Pallet.objects.filter(unloaded_at__isnull=True).count(), 2)
        snapshot = OccupancySnapshot.objects.get(snapshot_date=timezone.localdate())
        self.assertEqual(snapshot.occupied_count, 2)

    def test_auditor_cannot_load(self):
        authenticate(self.client, self.auditor)
        response = self.client.post(
            "/api/warehouse/pallets/load/",
            {
                "pallet_number": "PAL-DENIED",
                "barcode": "BC-DENIED",
                "product_name": "Test",
                "quantity": 1,
                "destination_location": "B2",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_unauthenticated_cannot_load_or_unload(self):
        load = self.client.post(
            "/api/warehouse/pallets/load/",
            {},
            format="json",
        )
        unload = self.client.post(
            "/api/warehouse/pallets/unload/",
            {},
            format="json",
        )
        self.assertEqual(load.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(unload.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_missing_fields_rejected(self):
        authenticate(self.client, self.technician)
        response = self.client.post(
            "/api/warehouse/pallets/load/",
            {"pallet_number": "PAL-1"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json()["code"], "missing_fields")

    def test_invalid_quantity_rejected(self):
        authenticate(self.client, self.technician)
        for quantity in (
            0,
            -1,
            1.5,
            1.0,
            "not-a-number",
            "1.5",
            "-1",
            "",
            True,
            [],
        ):
            response = self.client.post(
                "/api/warehouse/pallets/load/",
                {
                    "pallet_number": f"PAL-Q-{quantity}",
                    "barcode": f"BC-Q-{quantity}",
                    "product_name": "Test",
                    "quantity": quantity,
                    "destination_location": "B2",
                },
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(response.json()["code"], "invalid_quantity")

    def test_load_rejects_missing_null_blank_and_non_string_identifiers(self):
        authenticate(self.client, self.technician)
        valid_payload = {
            "pallet_number": "PAL-VALIDATION",
            "barcode": "BC-VALIDATION",
            "product_name": "Validation Test",
            "quantity": 1,
            "destination_location": "B2",
        }

        for field in ("pallet_number", "barcode", "product_name", "destination_location"):
            missing_payload = valid_payload.copy()
            missing_payload.pop(field)
            response = self.client.post(
                "/api/warehouse/pallets/load/",
                missing_payload,
                format="json",
            )
            with self.subTest(field=field, value="missing"):
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.json()["code"], "missing_fields")

            for value in (None, 42, [], True):
                payload = valid_payload.copy()
                payload[field] = value
                response = self.client.post(
                    "/api/warehouse/pallets/load/",
                    payload,
                    format="json",
                )
                with self.subTest(field=field, value=value):
                    self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                    self.assertEqual(response.json()["code"], "invalid_fields")

            for value in ("", " \t "):
                payload = valid_payload.copy()
                payload[field] = value
                response = self.client.post(
                    "/api/warehouse/pallets/load/",
                    payload,
                    format="json",
                )
                with self.subTest(field=field, value=repr(value)):
                    self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                    self.assertEqual(response.json()["code"], "missing_fields")

    def test_load_accepts_digit_string_quantity_without_truncating(self):
        authenticate(self.client, self.technician)
        response = self.client.post(
            "/api/warehouse/pallets/load/",
            {
                "pallet_number": "PAL-STRING-QTY",
                "barcode": "BC-STRING-QTY",
                "product_name": "String Quantity Test",
                "quantity": "12",
                "destination_location": "B2",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.json()["pallet"]["quantity"], 12)

    def test_load_rejects_missing_or_null_quantity(self):
        authenticate(self.client, self.technician)
        payload = {
            "pallet_number": "PAL-MISSING-QTY",
            "barcode": "BC-MISSING-QTY",
            "product_name": "Missing Quantity Test",
            "quantity": 1,
            "destination_location": "B2",
        }

        missing_payload = payload.copy()
        missing_payload.pop("quantity")
        for request_data in (missing_payload, {**payload, "quantity": None}):
            response = self.client.post(
                "/api/warehouse/pallets/load/",
                request_data,
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(response.json()["code"], "missing_fields")

    def test_duplicate_pallet_number_and_barcode_rejected(self):
        pallet = self.make_pallet()
        authenticate(self.client, self.technician)

        duplicate_number = self.client.post(
            "/api/warehouse/pallets/load/",
            {
                "pallet_number": pallet.pallet_number,
                "barcode": "BC-NEW",
                "product_name": "Test",
                "quantity": 1,
                "destination_location": "C3",
            },
            format="json",
        )
        self.assertEqual(duplicate_number.json()["code"], "duplicate_pallet_number")

        duplicate_barcode = self.client.post(
            "/api/warehouse/pallets/load/",
            {
                "pallet_number": "PAL-NEW",
                "barcode": pallet.barcode,
                "product_name": "Test",
                "quantity": 1,
                "destination_location": "C3",
            },
            format="json",
        )
        self.assertEqual(duplicate_barcode.json()["code"], "duplicate_barcode")

    def test_a1_and_unknown_locations_rejected(self):
        authenticate(self.client, self.admin)
        a1 = self.client.post(
            "/api/warehouse/pallets/load/",
            {
                "pallet_number": "PAL-A1",
                "barcode": "BC-A1",
                "product_name": "Test",
                "quantity": 1,
                "destination_location": "A1",
            },
            format="json",
        )
        unknown = self.client.post(
            "/api/warehouse/pallets/load/",
            {
                "pallet_number": "PAL-Z9",
                "barcode": "BC-Z9",
                "product_name": "Test",
                "quantity": 1,
                "destination_location": "Z9",
            },
            format="json",
        )
        self.assertEqual(a1.json()["code"], "invalid_destination")
        self.assertEqual(unknown.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(unknown.json()["code"], "location_not_found")

    def test_occupied_location_rejected(self):
        self.make_pallet()
        authenticate(self.client, self.technician)
        response = self.client.post(
            "/api/warehouse/pallets/load/",
            {
                "pallet_number": "PAL-OCCUPIED",
                "barcode": "BC-OCCUPIED",
                "product_name": "Test",
                "quantity": 1,
                "destination_location": "B2",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.json()["code"], "location_occupied")

    def test_successful_unload_by_number_preserves_pallet_and_frees_location(self):
        pallet = self.make_pallet()
        OccupancySnapshot.objects.create(
            snapshot_date=timezone.localdate(),
            occupied_count=1,
            free_count=23,
        )
        authenticate(self.client, self.admin)
        response = self.client.post(
            "/api/warehouse/pallets/unload/",
            {"pallet_number": pallet.pallet_number},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        pallet.refresh_from_db()
        self.assertIsNone(pallet.location_id)
        self.assertIsNotNone(pallet.unloaded_at)
        self.assertFalse(
            Pallet.objects.filter(
                location__code="B2",
                unloaded_at__isnull=True,
            ).exists()
        )
        self.assertTrue(Pallet.objects.filter(pk=pallet.pk).exists())
        snapshot = OccupancySnapshot.objects.get(snapshot_date=timezone.localdate())
        self.assertEqual(snapshot.occupied_count, 0)
        self.assertEqual(snapshot.free_count, 24)

        map_response = self.client.get("/api/warehouse/map/")
        self.assertEqual(map_response.status_code, status.HTTP_200_OK)
        map_data = map_response.json()
        self.assertEqual(map_data["occupied"], 0)
        self.assertEqual(map_data["free"], 24)
        freed_location = next(
            location for location in map_data["locations"] if location["code"] == "B2"
        )
        self.assertFalse(freed_location["occupied"])
        self.assertIsNone(freed_location["pallet"])

    @patch("warehouse.views.update_today_snapshot")
    def test_unload_snapshot_failure_rolls_back_pallet_state(self, snapshot_update):
        pallet = self.make_pallet()
        OccupancySnapshot.objects.create(
            snapshot_date=timezone.localdate(),
            occupied_count=1,
            free_count=23,
        )
        snapshot_update.side_effect = IntegrityError("simulated snapshot failure")
        authenticate(self.client, self.admin)

        response = self.client.post(
            "/api/warehouse/pallets/unload/",
            {"pallet_number": pallet.pallet_number},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        pallet.refresh_from_db()
        self.assertEqual(pallet.location.code, "B2")
        self.assertIsNone(pallet.unloaded_at)
        snapshot = OccupancySnapshot.objects.get(snapshot_date=timezone.localdate())
        self.assertEqual(snapshot.occupied_count, 1)
        self.assertEqual(snapshot.free_count, 23)

    @patch("warehouse.views.update_today_snapshot")
    def test_unexpected_unload_error_is_logged_and_response_is_sanitized(
        self,
        snapshot_update,
    ):
        pallet = self.make_pallet()
        snapshot_update.side_effect = RuntimeError("sensitive internal detail")
        authenticate(self.client, self.admin)

        with self.assertLogs("warehouse.views", level="ERROR") as captured:
            response = self.client.post(
                "/api/warehouse/pallets/unload/",
                {"pallet_number": pallet.pallet_number},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertEqual(response.json()["code"], "internal_error")
        self.assertNotIn("sensitive internal detail", response.content.decode())
        self.assertTrue(any("Traceback" in message for message in captured.output))
        pallet.refresh_from_db()
        self.assertEqual(pallet.location.code, "B2")
        self.assertIsNone(pallet.unloaded_at)
        self.assertFalse(
            OccupancySnapshot.objects.filter(snapshot_date=timezone.localdate()).exists()
        )

    def test_unload_by_barcode_allowed_for_technician(self):
        pallet = self.make_pallet()
        authenticate(self.client, self.technician)
        response = self.client.post(
            "/api/warehouse/pallets/unload/",
            {"barcode": pallet.barcode},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_auditor_cannot_unload(self):
        pallet = self.make_pallet()
        authenticate(self.client, self.auditor)
        response = self.client.post(
            "/api/warehouse/pallets/unload/",
            {"pallet_number": pallet.pallet_number},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_nonexistent_and_already_unloaded_pallet_rejected(self):
        authenticate(self.client, self.technician)
        missing = self.client.post(
            "/api/warehouse/pallets/unload/",
            {"pallet_number": "PAL-MISSING"},
            format="json",
        )
        self.assertEqual(missing.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(missing.json()["code"], "pallet_not_found")

        pallet = self.make_pallet()
        pallet.location = None
        pallet.unloaded_at = timezone.now()
        pallet.full_clean()
        pallet.save()
        already = self.client.post(
            "/api/warehouse/pallets/unload/",
            {"pallet_number": pallet.pallet_number},
            format="json",
        )
        self.assertEqual(already.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(already.json()["code"], "pallet_already_unloaded")

    @patch("warehouse.views.update_today_snapshot")
    def test_failed_snapshot_update_rolls_back_loaded_pallet(self, snapshot_update):
        snapshot_update.side_effect = IntegrityError("simulated snapshot failure")
        authenticate(self.client, self.technician)

        response = self.client.post(
            "/api/warehouse/pallets/load/",
            {
                "pallet_number": "PAL-ROLLBACK",
                "barcode": "BC-ROLLBACK",
                "product_name": "Rollback Test",
                "quantity": 3,
                "destination_location": "E2",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertFalse(Pallet.objects.filter(pallet_number="PAL-ROLLBACK").exists())
        self.assertFalse(
            Pallet.objects.filter(location__code="E2", unloaded_at__isnull=True).exists()
        )
