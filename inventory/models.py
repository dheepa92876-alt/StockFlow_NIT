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


class PurchaseQuerySet(models.QuerySet):
    """
    QuerySet that prevents bulk deletion of Purchases.
    Rule 7: Posted purchases are never deleted.
    """
    def delete(self):
        raise PermissionError("Purchases are never deleted. Corrections must use reversing movements.")


class Purchase(models.Model):
    """
    Purchase invoice from supplier for raw materials or packaging items.
    Rule 1: Use Decimal for ALL money and quantities. Never float. Money is rounded to paise with ROUND_HALF_UP.
    Rule 7: Posted invoices, purchases and production runs are never deleted.
    """
    STATUS_CHOICES = (
        ('DRAFT', 'Draft'),
        ('POSTED', 'Posted'),
    )

    supplier = models.ForeignKey(
        'masters.Supplier',
        on_delete=models.PROTECT,
        related_name='purchases',
        help_text="Vendor / Supplier"
    )
    supplier_invoice_no = models.CharField(
        max_length=100,
        help_text="Supplier's Invoice / Bill number"
    )
    date = models.DateField(
        default=timezone.now,
        help_text="Invoice date"
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='DRAFT',
        db_index=True
    )
    taxable_amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Sum of line taxable values"
    )
    cgst_amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Central GST amount (Intra-state)"
    )
    sgst_amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="State GST amount (Intra-state)"
    )
    igst_amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Integrated GST amount (Inter-state)"
    )
    total_tax = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Total GST amount (CGST+SGST or IGST)"
    )
    total_amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Grand total invoice amount (Taxable + Tax)"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='created_purchases'
    )
    created_at = models.DateTimeField(default=timezone.now)
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='posted_purchases'
    )
    notes = models.TextField(blank=True, default="")

    objects = PurchaseQuerySet.as_manager()

    class Meta:
        ordering = ['-date', '-id']
        verbose_name = "Purchase"
        verbose_name_plural = "Purchases"

    def __str__(self):
        return f"Purchase #{self.pk} - {self.supplier.name} ({self.supplier_invoice_no}) - ₹{self.total_amount} [{self.status}]"

    def delete(self, *args, **kwargs):
        raise PermissionError("Purchases are never deleted. Corrections must use reversing movements.")


class PurchaseLine(models.Model):
    """
    Individual line item in a Purchase.
    """
    purchase = models.ForeignKey(
        Purchase,
        on_delete=models.CASCADE,
        related_name='lines'
    )
    item = models.ForeignKey(
        'masters.Item',
        on_delete=models.PROTECT,
        related_name='purchase_lines',
        help_text="Item purchased (RAW or PACKAGING)"
    )
    quantity = models.DecimalField(
        max_digits=15,
        decimal_places=4,
        help_text="Purchased quantity in invoice unit"
    )
    unit = models.ForeignKey(
        'masters.Unit',
        on_delete=models.PROTECT,
        related_name='purchase_lines',
        help_text="Unit of measurement used on invoice (e.g. kg, carton)"
    )
    rate = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        help_text="Rate per purchase unit in INR"
    )
    gst_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="GST percentage rate e.g. 5.00, 12.00, 18.00"
    )
    taxable_value = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00')
    )
    cgst_amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00')
    )
    sgst_amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00')
    )
    igst_amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00')
    )
    tax_amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00')
    )
    line_total = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00')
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

    class Meta:
        ordering = ['id']
        verbose_name = "Purchase Line"
        verbose_name_plural = "Purchase Lines"

    def __str__(self):
        return f"{self.item.code}: {self.quantity} {self.unit.code} @ ₹{self.rate} = ₹{self.line_total}"
