from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class StockMovementQuerySet(models.QuerySet):
    """
    QuerySet that prevents bulk modifications and deletions of StockMovement.
    Rule 7 & Stock Ledger Append-Only requirement.
    """
    def update(self, **kwargs):
        raise PermissionError("StockMovement entries are append-only and cannot be updated.")

    def delete(self):
        raise PermissionError("StockMovement entries are append-only and cannot be deleted.")


class StockMovement(models.Model):
    """
    Append-only stock ledger entries.
    Rule 1: Use Decimal for ALL money and quantities. Never float.
    Rule 2: Store stock quantities in base units (g, ml, piece).
    Rule 3: Never store or overwrite a stock balance. Balance is always the SUM of the StockMovement ledger.
    Rule 4: Stock is real-time: the moment a movement is posted, every screen and check reflects it.
    Rule 7: Posted invoices, purchases and production runs are never deleted. Corrections use reversing movements.
    Rule 8: Every stock movement stores its source document (type and id).
    """

    MOVEMENT_TYPES = (
        ('OPENING', 'Opening Stock'),
        ('PURCHASE', 'Purchase Receipt'),
        ('PRODUCTION_ISSUE', 'Production Issue'),
        ('PRODUCTION_OUTPUT', 'Production Output'),
        ('WASTAGE', 'Wastage'),
        ('DISPATCH', 'Dispatch'),
        ('RETURN', 'Return'),
        ('ADJUSTMENT', 'Adjustment'),
    )

    item = models.ForeignKey(
        'masters.Item',
        on_delete=models.PROTECT,
        related_name='stock_movements',
        help_text="Item in stock ledger"
    )
    quantity = models.DecimalField(
        max_digits=15,
        decimal_places=4,
        help_text="Signed quantity in base unit (g, ml, piece). Positive for receipt, negative for issue."
    )
    movement_type = models.CharField(
        max_length=30,
        choices=MOVEMENT_TYPES,
        help_text="Type of stock movement"
    )
    rate = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="Valuation rate per base unit in INR"
    )
    source_type = models.CharField(
        max_length=50,
        help_text="Source document type e.g. OPENING, PURCHASE_ORDER, PRODUCTION_RUN, INVOICE, ADJUSTMENT"
    )
    source_id = models.CharField(
        max_length=50,
        help_text="Source document reference identifier"
    )
    batch_no = models.CharField(
        max_length=50,
        null=True,
        blank=True,
        help_text="Batch / Lot number"
    )
    expiry_date = models.DateField(
        null=True,
        blank=True,
        help_text="Batch expiry date if applicable"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='stock_movements',
        help_text="User who posted this movement"
    )
    created_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        help_text="Timestamp when movement was posted"
    )
    remarks = models.TextField(
        blank=True,
        default="",
        help_text="Optional remarks / reasons"
    )

    objects = StockMovementQuerySet.as_manager()

    class Meta:
        ordering = ['created_at', 'id']
        verbose_name = "Stock Movement"
        verbose_name_plural = "Stock Movements"
        indexes = [
            models.Index(fields=['item', 'created_at']),
            models.Index(fields=['item', 'batch_no']),
        ]

    def __str__(self):
        sign = "+" if self.quantity >= 0 else ""
        unit_code = self.item.base_unit.code if self.item and self.item.base_unit else "units"
        return f"[{self.created_at:%Y-%m-%d %H:%M}] {self.item.code}: {sign}{self.quantity} {unit_code} ({self.movement_type})"

    def save(self, *args, **kwargs):
        if self.pk and StockMovement.objects.filter(pk=self.pk).exists():
            raise PermissionError("StockMovement entries are append-only and cannot be updated.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("StockMovement entries are append-only and cannot be deleted.")
