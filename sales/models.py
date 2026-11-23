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
