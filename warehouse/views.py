import logging
import re

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAuditorOrAdmin, IsTechnicianOrAdmin
from warehouse.models import Location, OccupancySnapshot, Pallet, Shuttle


logger = logging.getLogger(__name__)


def error_response(message, code, http_status=status.HTTP_400_BAD_REQUEST):
    return Response({"error": message, "code": code}, status=http_status)


def active_pallet_data(pallet):
    if pallet is None:
        return None
    return {
        "id": pallet.id,
        "pallet_number": pallet.pallet_number,
        "barcode": pallet.barcode,
        "product_name": pallet.product_name,
        "quantity": pallet.quantity,
        "loaded_at": pallet.loaded_at,
    }


def storage_counts():
    occupied = Pallet.objects.filter(
        unloaded_at__isnull=True,
        location__location_type=Location.STORAGE,
    ).count()
    return occupied, OccupancySnapshot.STORAGE_CAPACITY - occupied


def update_today_snapshot(occupied_count):
    OccupancySnapshot.objects.update_or_create(
        snapshot_date=timezone.localdate(),
        defaults={
            "occupied_count": occupied_count,
            "free_count": OccupancySnapshot.STORAGE_CAPACITY - occupied_count,
        },
    )


class WarehouseMapView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        active_prefetch = Prefetch(
            "pallets",
            queryset=Pallet.objects.filter(unloaded_at__isnull=True),
            to_attr="active_pallet_rows",
        )
        locations = Location.objects.prefetch_related(active_prefetch).order_by(
            "row_number", "column_letter"
        )

        location_data = []
        occupied = 0
        for location in locations:
            pallet = (
                location.active_pallet_rows[0]
                if location.location_type == Location.STORAGE
                and location.active_pallet_rows
                else None
            )
            is_occupied = pallet is not None
            if is_occupied:
                occupied += 1

            item = {
                "code": location.code,
                "row": location.row_number,
                "column": location.column_letter,
                "location_type": location.location_type,
            }
            if location.location_type == Location.TRANSFER:
                item["occupied"] = False
                item["status"] = "transfer_point"
                item["pallet"] = None
            elif is_occupied:
                item["occupied"] = True
                item["status"] = "occupied"
                item["pallet"] = active_pallet_data(pallet)
            else:
                item["occupied"] = False
                item["status"] = "free"
                item["pallet"] = None
            location_data.append(item)

        return Response(
            {
                "locations": location_data,
                "capacity": OccupancySnapshot.STORAGE_CAPACITY,
                "occupied": occupied,
                "free": OccupancySnapshot.STORAGE_CAPACITY - occupied,
            }
        )


class ShuttleStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            return error_response(
                "Shuttle information is not available.",
                "shuttle_not_found",
                status.HTTP_404_NOT_FOUND,
            )
        return Response(
            {
                "identifier": shuttle.identifier,
                "status": shuttle.status,
                "battery_percentage": shuttle.battery_percentage,
            }
        )


class DashboardView(APIView):
    permission_classes = [IsAuditorOrAdmin]

    def get(self, request):
        occupied, free = storage_counts()
        return Response(
            {
                "occupied": occupied,
                "free": free,
                "capacity": OccupancySnapshot.STORAGE_CAPACITY,
            }
        )


class DashboardHistoryView(APIView):
    permission_classes = [IsAuditorOrAdmin]

    def get(self, request):
        snapshots = list(
            OccupancySnapshot.objects.order_by("-snapshot_date")[:7]
        )
        snapshots.reverse()
        return Response(
            {
                "history": [
                    {
                        "date": snapshot.snapshot_date,
                        "occupied": snapshot.occupied_count,
                        "free": snapshot.free_count,
                    }
                    for snapshot in snapshots
                ]
            }
        )


class LoadPalletView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request):
        string_fields = ("pallet_number", "barcode", "product_name")
        destination_fields = ("destination_location", "destination", "location_code")
        destination_field = next(
            (field for field in destination_fields if field in request.data),
            None,
        )
        quantity_value = request.data.get("quantity")

        missing = [
            field for field in string_fields
            if field not in request.data
        ]
        if destination_field is None:
            missing.append("destination_location")
        if "quantity" not in request.data or quantity_value is None:
            missing.append("quantity")
        if missing:
            return error_response(
                "Missing required fields: " + ", ".join(missing),
                "missing_fields",
            )

        raw_fields = {
            field: request.data[field]
            for field in string_fields
        }
        raw_fields["destination_location"] = request.data[destination_field]
        if any(not isinstance(value, str) for value in raw_fields.values()):
            return error_response(
                "Pallet identifiers, product name, and destination must be strings.",
                "invalid_fields",
            )

        normalized_fields = {
            field: value.strip()
            for field, value in raw_fields.items()
        }
        blank_fields = [field for field, value in normalized_fields.items() if not value]
        if blank_fields:
            return error_response(
                "Missing required fields: " + ", ".join(blank_fields),
                "missing_fields",
            )

        pallet_number = normalized_fields["pallet_number"]
        barcode = normalized_fields["barcode"]
        product_name = normalized_fields["product_name"]
        destination_code = normalized_fields["destination_location"].upper()

        if isinstance(quantity_value, bool):
            quantity = None
        elif isinstance(quantity_value, int):
            quantity = quantity_value
        elif isinstance(quantity_value, str) and re.fullmatch(
            r"[0-9]+",
            quantity_value.strip(),
        ):
            try:
                quantity = int(quantity_value.strip())
            except ValueError:
                quantity = None
        else:
            quantity = None

        if quantity is None or quantity < 1:
            return error_response(
                "Quantity must be a positive integer.",
                "invalid_quantity",
            )

        if Pallet.objects.filter(pallet_number=pallet_number).exists():
            return error_response(
                "Pallet number is already in use.",
                "duplicate_pallet_number",
            )
        if Pallet.objects.filter(barcode=barcode).exists():
            return error_response(
                "Barcode is already in use.",
                "duplicate_barcode",
            )

        try:
            with transaction.atomic():
                location = (
                    Location.objects.select_for_update()
                    .filter(code=destination_code)
                    .first()
                )
                if location is None:
                    return error_response(
                        "Destination location does not exist.",
                        "location_not_found",
                        status.HTTP_404_NOT_FOUND,
                    )
                if location.location_type != Location.STORAGE:
                    return error_response(
                        "A1 is a transfer point and cannot store pallets.",
                        "invalid_destination",
                        status.HTTP_400_BAD_REQUEST,
                    )
                if Pallet.objects.select_for_update().filter(
                    location=location,
                    unloaded_at__isnull=True,
                ).exists():
                    return error_response(
                        "Destination location is already occupied.",
                        "location_occupied",
                        status.HTTP_409_CONFLICT,
                    )

                pallet = Pallet(
                    pallet_number=pallet_number,
                    barcode=barcode,
                    product_name=product_name,
                    quantity=quantity,
                    location=location,
                    loaded_at=timezone.now(),
                )
                pallet.full_clean()
                pallet.save()

                occupied, _ = storage_counts()
                update_today_snapshot(occupied)

        except ValidationError as exc:
            message = "Pallet data is invalid."
            if hasattr(exc, "message_dict"):
                first_messages = next(iter(exc.message_dict.values()), [])
                if first_messages:
                    message = str(first_messages[0])
            elif exc.messages:
                message = str(exc.messages[0])
            return error_response(message, "invalid_pallet")
        except IntegrityError:
            return error_response(
                "The pallet could not be saved because the data conflicts with an existing record.",
                "integrity_error",
                status.HTTP_409_CONFLICT,
            )

        return Response(
            {
                "detail": "Pallet loaded successfully.",
                "pallet": active_pallet_data(pallet),
                "location": location.code,
            },
            status=status.HTTP_201_CREATED,
        )


class UnloadPalletView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request):
        identifier = (
            request.data.get("pallet_identifier")
            or request.data.get("pallet_number")
            or request.data.get("barcode")
            or request.data.get("pallet_id")
            or request.data.get("id")
        )
        if identifier is None or str(identifier).strip() == "":
            return error_response(
                "A pallet identifier is required.",
                "missing_fields",
            )

        identifier = str(identifier).strip()
        pallet = None
        try:
            pallet_id = int(identifier)
            pallet = Pallet.objects.select_related("location").filter(
                id=pallet_id
            ).first()
        except (TypeError, ValueError):
            pass

        if pallet is None:
            pallet = Pallet.objects.select_related("location").filter(
                pallet_number=identifier
            ).first()
        if pallet is None:
            pallet = Pallet.objects.select_related("location").filter(
                barcode=identifier
            ).first()

        if pallet is None:
            return error_response(
                "Pallet not found.",
                "pallet_not_found",
                status.HTTP_404_NOT_FOUND,
            )
        if pallet.unloaded_at is not None or pallet.location_id is None:
            return error_response(
                "Pallet is already unloaded.",
                "pallet_already_unloaded",
                status.HTTP_409_CONFLICT,
            )

        try:
            with transaction.atomic():
                pallet = (
                    Pallet.objects.select_for_update()
                    .get(pk=pallet.pk)
                )
                if pallet.unloaded_at is not None or pallet.location_id is None:
                    return error_response(
                        "Pallet is already unloaded.",
                        "pallet_already_unloaded",
                        status.HTTP_409_CONFLICT,
                    )

                location_code = pallet.location.code
                pallet.location = None
                pallet.unloaded_at = timezone.now()
                pallet.full_clean()
                pallet.save()

                occupied, _ = storage_counts()
                update_today_snapshot(occupied)

        except Pallet.DoesNotExist:
            return error_response(
                "Pallet not found.",
                "pallet_not_found",
                status.HTTP_404_NOT_FOUND,
            )
        except ValidationError:
            return error_response(
                "Pallet state could not be updated.",
                "invalid_pallet",
            )
        except IntegrityError:
            return error_response(
                "Pallet unloading conflicted with database state.",
                "integrity_error",
                status.HTTP_409_CONFLICT,
            )
        except Exception:
            logger.exception("Unexpected error while unloading a pallet.")
            return error_response(
                "An unexpected error occurred while unloading the pallet.",
                "internal_error",
                status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(
            {
                "detail": "Pallet unloaded successfully.",
                "pallet_number": pallet.pallet_number,
                "location": location_code,
            }
        )
