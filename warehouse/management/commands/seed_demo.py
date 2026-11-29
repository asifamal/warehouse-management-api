import os
import secrets
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import User
from warehouse.models import Location, OccupancySnapshot, Pallet, Shuttle


class Command(BaseCommand):
    help = "Create reproducible demo users, warehouse locations, pallets and history."

    def handle(self, *args, **options):
        self.stdout.write("Seeding warehouse demo data...")

        for row in range(1, 6):
            for column in "ABCDE":
                code = f"{column}{row}"
                location_type = (
                    Location.TRANSFER
                    if code == "A1"
                    else Location.STORAGE
                )
                location, created = Location.objects.get_or_create(
                    code=code,
                    defaults={
                        "column_letter": column,
                        "row_number": row,
                        "location_type": location_type,
                    },
                )
                if created:
                    location.full_clean()
                    location.save()

        sample_pallets = [
            ("PAL-1001", "BC-1001", "Industrial Bearings", 24, "B2"),
            ("PAL-1002", "BC-1002", "Hydraulic Fluid", 18, "C3"),
            ("PAL-1003", "BC-1003", "Safety Gloves", 40, "D4"),
            ("PAL-1004", "BC-1004", "Packaging Film", 32, "E1"),
            ("PAL-1005", "BC-1005", "Replacement Filters", 12, "A5"),
            ("PAL-1006", "BC-1006", "Warehouse Fasteners", 60, "B5"),
        ]

        for pallet_number, barcode, product_name, quantity, location_code in sample_pallets:
            pallet = Pallet.objects.filter(pallet_number=pallet_number).first()
            if pallet is not None:
                continue

            location = Location.objects.get(code=location_code)
            occupied = Pallet.objects.filter(
                location=location,
                unloaded_at__isnull=True,
            ).exists()
            if occupied:
                continue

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

        shuttle, created = Shuttle.objects.get_or_create(
            identifier="SH-001",
            defaults={
                "status": Shuttle.IDLE,
                "battery_percentage": 82,
            },
        )
        if created:
            shuttle.full_clean()
            shuttle.save()

        today = timezone.localdate()
        occupied = Pallet.objects.filter(
            unloaded_at__isnull=True,
            location__location_type=Location.STORAGE,
        ).count()
        OccupancySnapshot.objects.update_or_create(
            snapshot_date=today,
            defaults={
                "occupied_count": occupied,
                "free_count": 24 - occupied,
            },
        )

        historical_counts = [8, 9, 10, 11, 10, 12]
        for offset, count in enumerate(historical_counts, start=1):
            snapshot_date = today - timedelta(days=offset)
            OccupancySnapshot.objects.get_or_create(
                snapshot_date=snapshot_date,
                defaults={
                    "occupied_count": count,
                    "free_count": 24 - count,
                },
            )

        demo_users = [
            ("EVAL_ADMIN_USERNAME", "EVAL_ADMIN_PASSWORD", "demo_admin", User.ADMIN),
            ("EVAL_AUDITOR_USERNAME", "EVAL_AUDITOR_PASSWORD", "demo_auditor", User.AUDITOR),
            (
                "EVAL_TECHNICIAN_USERNAME",
                "EVAL_TECHNICIAN_PASSWORD",
                "demo_technician",
                User.TECHNICIAN,
            ),
        ]

        for username_env, password_env, fallback_username, role in demo_users:
            username = os.getenv(username_env, "").strip() or fallback_username
            password = os.getenv(password_env, "")
            user = User.objects.filter(username=username).first()
            if user is None:
                if not password:
                    password = secrets.token_urlsafe(24)
                user = User(
                    username=username,
                    email=f"{username}@example.com",
                    role=role,
                )
                user.set_password(password)
                user.full_clean()
                user.save()
            else:
                if user.role != role:
                    user.role = role
                    user.full_clean()
                    user.save(update_fields=["role"])

        self.stdout.write(
            self.style.SUCCESS(
                "Seed complete: 25 locations, one shuttle, seven history snapshots "
                "and three demo users."
            )
        )
