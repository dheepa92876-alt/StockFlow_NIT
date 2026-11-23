from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class ProductionRunQuerySet(models.QuerySet):
    """
    QuerySet that prevents bulk deletion of ProductionRun records.
    Rule 7: Posted production runs are never deleted.
    """
    def delete(self):
        raise PermissionError("Production runs are never deleted. Corrections must use reversing movements or edit_posted_run.")


class ProductionRun(models.Model):
    """
    Production run converting raw and packaging materials into finished goods per BOM.
    Rule 1: Use Decimal for ALL money and quantities. Never float.
    Rule 7: Posted invoices, purchases and production runs are never deleted.
    """
    STATUS_CHOICES = (
        ('DRAFT', 'Draft'),
        ('POSTED', 'Posted'),
    )

    run_no = models.CharField(
        max_length=50,
        unique=True,
        help_text="Unique production run number e.g. PR-2026-0001"
    )
    product = models.ForeignKey(
        'masters.Item',
        on_delete=models.PROTECT,
        related_name='production_runs',
        limit_choices_to={'type': 'FINISHED'},
        help_text="Finished product being manufactured"
    )
    bom = models.ForeignKey(
        'masters.BOM',
        on_delete=models.PROTECT,
        related_name='production_runs',
        help_text="Bill of Materials used for this production run"
    )
    batches = models.DecimalField(
        max_digits=10,
        decimal_places=4,
        default=Decimal('1.0000'),
        help_text="Number of standard batches (Decimal)"
    )
    run_date = models.DateField(
        default=timezone.now,
        help_text="Production date"
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='DRAFT',
        db_index=True
    )
    expected_output = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Expected yield in packets (BOM yield x batches)"
    )
    actual_good_output = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Actual good finished packets produced"
    )
    wastage_notes = models.TextField(
        blank=True,
        default="",
        help_text="Notes on dough wastage, damaged pouches, oil loss, etc."
    )
    labour_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Direct labour cost in INR"
    )
    power_gas_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Electricity and LPG fuel costs in INR"
    )
    other_overheads = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Other indirect manufacturing overheads in INR"
    )
    batch_no = models.CharField(
        max_length=50,
        blank=True,
        default="",
        help_text="Batch / Lot number for finished goods stock"
    )
    expiry_date = models.DateField(
        null=True,
        blank=True,
        help_text="Finished goods expiry date (run_date + shelf_life_days)"
    )
    yield_variance_percent = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Yield variance % = (actual_good_output - expected_output) / expected_output * 100"
    )
    yield_flagged = models.BooleanField(
        default=False,
        help_text="True if yield variance exceeds BOM tolerance"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='production_runs'
    )
    created_at = models.DateTimeField(default=timezone.now)
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='posted_production_runs'
    )

    objects = ProductionRunQuerySet.as_manager()

    class Meta:
        ordering = ['-run_date', '-id']
        verbose_name = "Production Run"
        verbose_name_plural = "Production Runs"

    def __str__(self):
        return f"{self.run_no}: {self.product.name} ({self.actual_good_output}/{self.expected_output} pkts) [{self.status}]"

    def delete(self, *args, **kwargs):
        raise PermissionError("Production runs are never deleted. Corrections must use reversing movements or edit_posted_run.")


class ProductionRunLine(models.Model):
    """
    Individual raw material or packaging material component used in a ProductionRun.
    """
    run = models.ForeignKey(
        ProductionRun,
        on_delete=models.CASCADE,
        related_name='lines'
    )
    item = models.ForeignKey(
        'masters.Item',
        on_delete=models.PROTECT,
        related_name='production_run_lines',
        help_text="Material item issued (RAW or PACKAGING)"
    )
    planned_qty = models.DecimalField(
        max_digits=15,
        decimal_places=4,
        default=Decimal('0.0000'),
        help_text="Standard requirement from BOM x batches"
    )
    issued_qty = models.DecimalField(
        max_digits=15,
        decimal_places=4,
        default=Decimal('0.0000'),
        help_text="Actual quantity issued to production"
    )
    unit = models.ForeignKey(
        'masters.Unit',
        on_delete=models.PROTECT,
        related_name='production_run_lines',
        help_text="Unit of measurement used"
    )
    rate_used = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="Weighted average rate at posting time per line unit"
    )
    variance_percent = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Variance % = (issued_qty - planned_qty) / planned_qty * 100"
    )
    flagged = models.BooleanField(
        default=False,
        help_text="True if variance % exceeds BOM tolerance"
    )

    class Meta:
        ordering = ['id']
        verbose_name = "Production Run Line"
        verbose_name_plural = "Production Run Lines"

    def __str__(self):
        flag_str = " [FLAGGED]" if self.flagged else ""
        return f"{self.item.code}: Planned {self.planned_qty} {self.unit.code}, Issued {self.issued_qty} {self.unit.code} ({self.variance_percent}%){flag_str}"
