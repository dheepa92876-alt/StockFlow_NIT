from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class OrderQuerySet(models.QuerySet):
    """
    QuerySet for Order supporting role-based filtering.
    """
    def for_user(self, user):
        from core.permissions import filter_salesman_queryset
        return filter_salesman_queryset(user, self, user_field='salesman')


class Order(models.Model):
    """
    Sales Order submitted by Salesmen and reviewed/approved by Admin.
    Rule 1: Use Decimal for ALL money and quantities. Never float.
    Rule 5: Stock checks that lead to approval, dispatch or issue must lock rows
            (select_for_update inside transaction.atomic) so two users cannot use the same stock.
    """
    STATUS_CHOICES = (
        ('SUBMITTED', 'Submitted'),
        ('APPROVED', 'Approved'),
        ('PARTIALLY_APPROVED', 'Partially Approved'),
        ('ON_HOLD', 'On Hold'),
        ('REJECTED', 'Rejected'),
        ('INVOICED', 'Invoiced'),
        ('DISPATCHED', 'Dispatched'),
    )

    order_no = models.CharField(
        max_length=50,
        unique=True,
        help_text="Unique sales order number e.g. SO-2026-0001"
    )
    customer = models.ForeignKey(
        'masters.Customer',
        on_delete=models.PROTECT,
        related_name='orders',
        help_text="Customer placing the order"
    )
    salesman = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='sales_orders',
        help_text="Sales representative responsible for this order"
    )
    status = models.CharField(
        max_length=25,
        choices=STATUS_CHOICES,
        default='SUBMITTED',
        db_index=True
    )
    created_at = models.DateTimeField(
        default=timezone.now,
        db_index=True
    )
    approved_at = models.DateTimeField(
        null=True,
        blank=True
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='approved_sales_orders',
        help_text="Admin who approved/rejected the order"
    )
    remarks = models.TextField(
        blank=True,
        default=""
    )
    client_uuid = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        help_text="Client-side UUID for offline idempotency"
    )

    objects = OrderQuerySet.as_manager()

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name = "Sales Order"
        verbose_name_plural = "Sales Orders"

    def __str__(self):
        return f"{self.order_no} - {self.customer.name} ({self.get_status_display()})"

    @property
    def total_ordered_qty(self) -> Decimal:
        return sum((line.ordered_qty for line in self.lines.all()), Decimal('0.00'))

    @property
    def total_approved_qty(self) -> Decimal:
        return sum((line.approved_qty for line in self.lines.all()), Decimal('0.00'))

    @property
    def total_approved_amount(self) -> Decimal:
        return sum((line.approved_qty * line.price for line in self.lines.all()), Decimal('0.00'))


class OrderLine(models.Model):
    """
    Individual line item in a Sales Order.
    """
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name='lines'
    )
    item = models.ForeignKey(
        'masters.Item',
        on_delete=models.PROTECT,
        related_name='order_lines',
        limit_choices_to={'type': 'FINISHED'},
        help_text="Finished product ordered"
    )
    ordered_qty = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        help_text="Quantity ordered in selling unit (packets)"
    )
    approved_qty = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Quantity approved by admin (packets)"
    )
    price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        help_text="Selling price per selling unit in INR"
    )
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='edited_order_lines'
    )
    edited_at = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:
        ordering = ['id']
        verbose_name = "Sales Order Line"
        verbose_name_plural = "Sales Order Lines"

    def __str__(self):
        return f"{self.item.code}: Ordered {self.ordered_qty}, Approved {self.approved_qty} @ ₹{self.price}"


class InvoiceSequence(models.Model):
    """
    Tracks sequential invoice numbers per financial year (April to March).
    Locked with select_for_update inside transaction.atomic to ensure zero gaps or duplicates.
    """
    financial_year = models.CharField(
        max_length=10,
        unique=True,
        help_text="e.g. 26-27"
    )
    last_number = models.PositiveIntegerField(
        default=0,
        help_text="Latest issued sequence number in this financial year"
    )

    class Meta:
        verbose_name = "Invoice Sequence"
        verbose_name_plural = "Invoice Sequences"

    def __str__(self):
        return f"FY {self.financial_year}: Last #{self.last_number}"


class InvoiceQuerySet(models.QuerySet):
    """
    QuerySet that blocks updates and deletions of posted invoices.
    Rule 7: Posted invoices are never deleted.
    """
    def update(self, **kwargs):
        raise PermissionError("Posted invoices are immutable and cannot be updated.")

    def delete(self):
        raise PermissionError("Posted invoices cannot be deleted. Corrections must use credit notes.")


class Invoice(models.Model):
    """
    GST Tax Invoice generated from an approved Sales Order.
    Rule 1: Use Decimal for ALL money and quantities. Never float. Money is rounded to paise with ROUND_HALF_UP.
    Rule 7: Posted invoices are immutable and never deleted.
    """
    STATUS_CHOICES = (
        ('POSTED', 'Posted'),
        ('CANCELLED', 'Cancelled'),
    )

    invoice_no = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
        help_text="Sequential GST invoice number e.g. TN/26-27/0001"
    )
    financial_year = models.CharField(
        max_length=10,
        db_index=True,
        help_text="Financial year format YY-YY (e.g. 26-27)"
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.PROTECT,
        related_name='invoices',
        help_text="Sales Order from which this invoice was generated"
    )
    customer = models.ForeignKey(
        'masters.Customer',
        on_delete=models.PROTECT,
        related_name='invoices',
        help_text="Customer being billed"
    )
    # Immutable historical snapshots
    customer_name = models.CharField(max_length=255)
    customer_gstin = models.CharField(max_length=15, blank=True, default="", verbose_name="Customer GSTIN")
    customer_state = models.CharField(max_length=100)
    customer_address = models.TextField(blank=True, default="")
    place_of_supply = models.CharField(max_length=100)

    invoice_date = models.DateField(default=timezone.now)

    taxable_total = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Sum of line taxable values"
    )
    cgst_total = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Total Central GST"
    )
    sgst_total = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Total State GST"
    )
    igst_total = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Total Integrated GST"
    )
    round_off = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Invoice rounding adjustment"
    )
    grand_total = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Grand total invoice amount (Taxable + Taxes + RoundOff)"
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='POSTED',
        db_index=True
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='created_invoices'
    )
    created_at = models.DateTimeField(default=timezone.now)

    objects = InvoiceQuerySet.as_manager()

    class Meta:
        ordering = ['-invoice_date', '-id']
        verbose_name = "GST Invoice"
        verbose_name_plural = "GST Invoices"

    def __str__(self):
        return f"{self.invoice_no} - {self.customer_name} (₹{self.grand_total})"

    def save(self, *args, **kwargs):
        if self.pk and Invoice.objects.filter(pk=self.pk, status='POSTED').exists():
            raise PermissionError("Posted invoices are immutable and cannot be updated.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Posted invoices cannot be deleted. Corrections must use credit notes.")


class InvoiceLine(models.Model):
    """
    Individual line item in a GST Invoice.
    """
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.CASCADE,
        related_name='lines'
    )
    item = models.ForeignKey(
        'masters.Item',
        on_delete=models.PROTECT,
        related_name='invoice_lines'
    )
    hsn_code = models.CharField(max_length=20, blank=True, default="")
    quantity = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        help_text="Billed quantity in selling unit"
    )
    unit = models.ForeignKey(
        'masters.Unit',
        on_delete=models.PROTECT,
        related_name='invoice_lines'
    )
    rate = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        help_text="Price per unit in INR"
    )
    taxable_value = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        help_text="quantity x rate"
    )
    cgst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))
    cgst_amount = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal('0.00'))
    sgst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))
    sgst_amount = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal('0.00'))
    igst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))
    igst_amount = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal('0.00'))
    line_total = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        help_text="taxable_value + taxes"
    )

    class Meta:
        ordering = ['id']
        verbose_name = "Invoice Line"
        verbose_name_plural = "Invoice Lines"

    def __str__(self):
        return f"{self.item.code}: {self.quantity} @ ₹{self.rate} = ₹{self.line_total}"
