"""
warehouse/models.py

Database models for the warehouse floor, pallets, occupancy history, and shuttle.

The floor is a fixed 5×5 grid. Columns are A–E and rows are 1–5. A1 is the
only transfer point. The other 24 cells are storage. A storage cell holds at
most one pallet that is currently in the warehouse.

Occupancy is not stored on Location. A cell is occupied when an active pallet
points at it. An active pallet has a location and no unloaded_at. Unloading
clears the location, sets unloaded_at, and keeps the pallet row so the pallet
number and barcode cannot be reused.

Why both model validation and database constraints?
    Model.full_clean() checks Python rules and raises ValidationError.
    Model.save() does not call full_clean(). A view that forgets full_clean(),
    or a QuerySet.update(), can skip those checks.
    Check constraints and unique indexes still run inside SQLite and PostgreSQL
    on INSERT and UPDATE. Rules that compare two columns of the same row belong
    there.

    One rule cannot be a CHECK constraint: "a pallet must not sit on A1".
    A CHECK constraint cannot read the Location row (this is true on both
    SQLite and PostgreSQL). That rule lives in Pallet.clean(). The load API
    must call full_clean() before save().
"""

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Cast, Concat


class Location(models.Model):
    """
    One cell of the 5×5 floor.

    code is stored, not only calculated in Python, because the API and UI
    look locations up by codes such as "B2". clean() and a database constraint
    both refuse a code that disagrees with column_letter and row_number.
    """

    TRANSFER = "transfer"
    STORAGE = "storage"

    LOCATION_TYPE_CHOICES = [
        (TRANSFER, "Transfer point"),
        (STORAGE, "Storage"),
    ]

    COLUMN_LETTERS = ("A", "B", "C", "D", "E")
    ROW_NUMBERS = (1, 2, 3, 4, 5)

    COLUMN_CHOICES = [(letter, letter) for letter in COLUMN_LETTERS]
    ROW_CHOICES = [(number, str(number)) for number in ROW_NUMBERS]

    code = models.CharField(
        max_length=2,
        unique=True,
        help_text="Grid code such as A1 or B2. Must match the column and row.",
    )
    row_number = models.PositiveSmallIntegerField(
        choices=ROW_CHOICES,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text="Grid row, from 1 to 5.",
    )
    column_letter = models.CharField(
        max_length=1,
        choices=COLUMN_CHOICES,
        help_text="Grid column, from A to E.",
    )
    location_type = models.CharField(
        max_length=8,
        choices=LOCATION_TYPE_CHOICES,
        help_text="A1 is the transfer point. Every other cell is storage.",
    )

    class Meta:
        db_table = "warehouse_location"
        ordering = ["column_letter", "row_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["column_letter", "row_number"],
                name="unique_location_column_and_row",
            ),
            models.CheckConstraint(
                condition=models.Q(row_number__gte=1, row_number__lte=5),
                name="location_row_between_1_and_5",
            ),
            # Literals are repeated here on purpose. Meta is a nested class, so
            # it cannot see COLUMN_LETTERS defined on Location above.
            models.CheckConstraint(
                condition=models.Q(column_letter__in=("A", "B", "C", "D", "E")),
                name="location_column_between_a_and_e",
            ),
            # code is always column letter + row number, so "B2" cannot be
            # stored against column C. Both databases evaluate this on write.
            models.CheckConstraint(
                condition=models.Q(
                    code=Concat(
                        "column_letter",
                        Cast("row_number", output_field=models.CharField()),
                    )
                ),
                name="location_code_matches_column_and_row",
            ),
            # A1 is transfer. Every other coordinate is storage.
            # NOT (column A AND row 1) means "any cell that is not A1".
            models.CheckConstraint(
                condition=(
                    models.Q(
                        column_letter="A",
                        row_number=1,
                        location_type="transfer",
                    )
                    | (
                        ~models.Q(column_letter="A", row_number=1)
                        & models.Q(location_type="storage")
                    )
                ),
                name="location_type_matches_a1_rule",
            ),
        ]

    def __str__(self):
        return self.code

    def clean(self):
        """
        Reject a code or location type that disagrees with the coordinate.

        Field choices already reject column "Z" and row 9 before this method
        runs. This method covers combinations those choices cannot see.
        """
        super().clean()
        errors = {}

        if self.column_letter and self.row_number:
            expected_code = f"{self.column_letter}{self.row_number}"
            if self.code != expected_code:
                errors["code"] = (
                    f"Code must be {expected_code} for column {self.column_letter}, "
                    f"row {self.row_number}."
                )

        is_transfer_point = self.column_letter == "A" and self.row_number == 1
        if is_transfer_point and self.location_type != self.TRANSFER:
            errors["location_type"] = "A1 is the transfer point."
        if not is_transfer_point and self.location_type != self.STORAGE:
            errors["location_type"] = (
                "Only A1 is a transfer point. Every other location is storage."
            )

        if errors:
            raise ValidationError(errors)

    def active_pallets(self):
        """
        Pallets currently stored in this cell.

        Occupancy is this queryset, not a Boolean column. Unloaded pallets
        have a null location, so they disappear from the queryset without a
        second write to Location.
        """
        return self.pallets.filter(unloaded_at__isnull=True)


class Pallet(models.Model):
    """
    A pallet that was loaded into the warehouse.

    Two states are valid:

        Active:   location is a storage cell and unloaded_at is NULL.
        Unloaded: location is NULL and unloaded_at is set.

    The row is kept after unloading. pallet_number and barcode stay unique,
    so those identifiers are never issued again.
    """

    pallet_number = models.CharField(
        max_length=100,
        unique=True,
        help_text="Identifier entered at load time. Never reused, even after unload.",
    )
    barcode = models.CharField(
        max_length=200,
        unique=True,
        help_text="Barcode entered at load time. Never reused, even after unload.",
    )
    product_name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
        help_text="Units on the pallet. Must be at least 1.",
    )
    location = models.ForeignKey(
        Location,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="pallets",
        help_text="Storage cell while the pallet is active. NULL after unloading.",
    )
    loaded_at = models.DateTimeField(
        help_text="When the pallet was loaded into a storage location.",
    )
    unloaded_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the pallet left warehouse stock. NULL while it is active.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "warehouse_pallet"
        ordering = ["-loaded_at"]
        constraints = [
            # Only active rows compete for a cell. Unloaded rows have
            # unloaded_at set, so they are outside this index and the cell
            # can accept another pallet. SQL unique indexes also treat NULL
            # as distinct, which is why the state CHECK below is separate:
            # it refuses an "active" pallet whose location is NULL.
            models.UniqueConstraint(
                fields=["location"],
                condition=models.Q(unloaded_at__isnull=True),
                name="unique_active_pallet_per_location",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1),
                name="pallet_quantity_at_least_one",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(location__isnull=False, unloaded_at__isnull=True)
                    | models.Q(location__isnull=True, unloaded_at__isnull=False)
                ),
                name="pallet_loaded_or_unloaded_state",
            ),
        ]

    def __str__(self):
        return self.pallet_number

    @property
    def is_active(self):
        """True when this pallet is currently occupying a storage cell."""
        return self.location_id is not None and self.unloaded_at is None

    def clean(self):
        """
        Enforce the two pallet states, and refuse the transfer point.

        The state pairing is also a CHECK constraint, so the database rejects
        it even when save() skips this method. The A1 rule is only here,
        because it depends on the related Location row.
        """
        super().clean()
        errors = {}

        has_location = self.location_id is not None
        has_unloaded_at = self.unloaded_at is not None

        if has_location and has_unloaded_at:
            errors["location"] = (
                "An unloaded pallet must not keep a storage location."
            )
        elif not has_location and not has_unloaded_at:
            errors["location"] = (
                "An active pallet must be assigned to a storage location."
            )
        elif has_location and self.location.location_type != Location.STORAGE:
            errors["location"] = (
                "A pallet cannot occupy A1. Pallets are stored only in storage locations."
            )

        if errors:
            raise ValidationError(errors)


class OccupancySnapshot(models.Model):
    """
    The latest recorded storage occupancy for one calendar day.

    Storage capacity is 24. A1 is excluded. occupied_count + free_count is
    always 24, so the two numbers cannot drift apart.

    The model does not know which row is "today". Later load and unload
    operations update the row for the current date and leave older dates
    unchanged. updated_at shows when that day's figures were last written.
    """

    STORAGE_CAPACITY = 24

    snapshot_date = models.DateField(
        unique=True,
        help_text="Calendar date this snapshot represents. One row per date.",
    )
    occupied_count = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(STORAGE_CAPACITY)],
    )
    free_count = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(STORAGE_CAPACITY)],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "warehouse_occupancy_snapshot"
        ordering = ["-snapshot_date"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    occupied_count__gte=0,
                    occupied_count__lte=24,
                ),
                name="snapshot_occupied_count_range",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    free_count__gte=0,
                    free_count__lte=24,
                ),
                name="snapshot_free_count_range",
            ),
            # 24 is OccupancySnapshot.STORAGE_CAPACITY. Meta cannot read that
            # class attribute, so the same number is written here.
            models.CheckConstraint(
                condition=models.Q(occupied_count=models.Value(24) - models.F("free_count")),
                name="snapshot_counts_sum_to_24",
            ),
        ]

    def __str__(self):
        return (
            f"{self.snapshot_date}: "
            f"{self.occupied_count} occupied, {self.free_count} free"
        )

    def clean(self):
        super().clean()
        if self.occupied_count is None or self.free_count is None:
            return
        if self.occupied_count + self.free_count != self.STORAGE_CAPACITY:
            message = (
                f"occupied_count + free_count must equal {self.STORAGE_CAPACITY}, "
                "the number of storage locations. A1 is not included."
            )
            raise ValidationError(
                {"occupied_count": message, "free_count": message}
            )


class Shuttle(models.Model):
    """
    The single shuttle, stored so the status page reads database values.

    This model does not move the shuttle or change the battery. Those fields
    are data. The business uses one shuttle; identifier is unique so a second
    row cannot reuse the same name. "Exactly one row" is left to the later
    seed command rather than forced here.
    """

    IDLE = "idle"
    MOVING = "moving"
    MAINTENANCE = "maintenance"
    OFFLINE = "offline"

    STATUS_CHOICES = [
        (IDLE, "Idle"),
        (MOVING, "Moving"),
        (MAINTENANCE, "Maintenance"),
        (OFFLINE, "Offline"),
    ]

    identifier = models.CharField(max_length=50, unique=True)
    status = models.CharField(
        max_length=12,
        choices=STATUS_CHOICES,
        default=IDLE,
    )
    battery_percentage = models.PositiveSmallIntegerField(
        default=100,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Battery level from 0 to 100.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "warehouse_shuttle"
        ordering = ["identifier"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(battery_percentage__gte=0, battery_percentage__lte=100),
                name="shuttle_battery_percentage_range",
            ),
            # choices are enforced by full_clean() only. This CHECK is what
            # rejects an unknown status when save() skips validation.
            models.CheckConstraint(
                condition=models.Q(
                    status__in=("idle", "moving", "maintenance", "offline")
                ),
                name="shuttle_status_known",
            ),
        ]

    def __str__(self):
        return f"{self.identifier} ({self.get_status_display()})"
