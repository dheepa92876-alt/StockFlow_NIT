from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class Unit(models.Model):
    """
    Physical unit of measurement.
    Base units are strictly: 'g' (Mass), 'ml' (Volume), 'piece' (Count).
    Rule 2: Store stock quantities in base units (g, ml, piece).
    """
    UNIT_TYPES = (
        ('MASS', 'Mass'),
        ('VOLUME', 'Volume'),
        ('COUNT', 'Count'),
    )

    code = models.CharField(max_length=20, unique=True, help_text="e.g. g, kg, ml, litre, piece, packet, carton")
    name = models.CharField(max_length=50, help_text="e.g. Gram, Kilogram, Millilitre, Litre, Piece, Packet, Carton")
    unit_type = models.CharField(max_length=20, choices=UNIT_TYPES)
    is_base_unit = models.BooleanField(default=False, help_text="True if this is the fundamental base unit (g, ml, piece)")

    class Meta:
        ordering = ['unit_type', 'code']

    def __str__(self):
        return f"{self.name} ({self.code})"


class UnitConversion(models.Model):
    """
    Conversion factor between units:
    1 from_unit = multiplier * to_unit
    Can be defined globally (item=None) or customized per item (e.g. 1 carton = 20 packets).
    """
    from_unit = models.ForeignKey(Unit, related_name='conversions_from', on_delete=models.CASCADE)
    to_unit = models.ForeignKey(Unit, related_name='conversions_to', on_delete=models.CASCADE)
    multiplier = models.DecimalField(
        max_digits=15, decimal_places=6,
        help_text="Multiplier such that: 1 from_unit = multiplier * to_unit"
    )
    item = models.ForeignKey(
        'Item', null=True, blank=True,
        related_name='unit_conversions', on_delete=models.CASCADE,
        help_text="Optional item specific conversion override"
    )

    class Meta:
        ordering = ['from_unit', 'to_unit']
        constraints = [
            models.UniqueConstraint(
                fields=['from_unit', 'to_unit', 'item'],
                name='unique_unit_conversion_per_item'
            )
        ]

    def __str__(self):
        item_suffix = f" for {self.item.name}" if self.item else " (Global)"
        return f"1 {self.from_unit.code} = {self.multiplier} {self.to_unit.code}{item_suffix}"


class Item(models.Model):
    """
    Item Master: Raw materials, Packaging materials, and Finished Goods.
    """
    ITEM_TYPES = (
        ('RAW', 'Raw Material'),
        ('PACKAGING', 'Packaging Material'),
        ('FINISHED', 'Finished Goods'),
    )

    PRODUCT_CATEGORIES = (
        ('SAVOURY', 'Savoury'),
        ('SWEET', 'Sweet'),
    )

    name = models.CharField(max_length=255)
    code = models.CharField(max_length=50, unique=True, help_text="Unique SKU / Item code")
    type = models.CharField(max_length=20, choices=ITEM_TYPES, default='RAW')
    product_category = models.CharField(
        max_length=20, choices=PRODUCT_CATEGORIES, null=True, blank=True,
        help_text="Product category (SAVOURY or SWEET, used for FINISHED items)"
    )
    preferred_supplier = models.ForeignKey(
        'masters.Supplier',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='supplied_items',
        help_text="Default/preferred vendor for raw and packaging materials"
    )
    base_unit = models.ForeignKey(
        Unit, related_name='items_as_base', on_delete=models.PROTECT,
        help_text="Base unit (g, ml, piece) for all internal ledger records"
    )
    display_unit = models.ForeignKey(
        Unit, related_name='items_as_display', on_delete=models.PROTECT,
        help_text="Default unit for display and reports (e.g. kg, packet, carton)"
    )
    hsn_code = models.CharField(max_length=20, blank=True, default="", verbose_name="HSN Code")
    gst_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('0.00'),
        help_text="GST rate percentage (e.g. 5.00 for 5%, 12.00 for 12%, 18.00 for 18%)"
    )
    pack_size_value = models.DecimalField(
        max_digits=12, decimal_places=4, default=Decimal('1.0000'),
        help_text="Package weight/volume value (e.g. 200 for 200g murukku packet)"
    )
    pack_size_unit = models.ForeignKey(
        Unit, related_name='items_as_pack_size', on_delete=models.PROTECT,
        null=True, blank=True, help_text="Unit for package size (e.g. g, ml)"
    )
    packets_per_carton = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Packets per outer carton (e.g. 20 for standard snack carton)"
    )
    reorder_level = models.DecimalField(
        max_digits=15, decimal_places=4, default=Decimal('0.0000'),
        help_text="Reorder threshold in base units (g, ml, piece)"
    )
    shelf_life_days = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Shelf life in days from manufacture date"
    )
    track_batches = models.BooleanField(
        default=True,
        help_text="Whether to enforce lot/batch tracking during movements"
    )

    class Meta:
        ordering = ['code']

    def __str__(self):
        return f"{self.name} ({self.code})"


class Customer(models.Model):
    """
    Customer master (Retailers and Distributors).
    """
    CUSTOMER_TYPES = (
        ('RETAILER', 'Retailer'),
        ('DISTRIBUTOR', 'Distributor'),
    )

    name = models.CharField(max_length=255)
    type = models.CharField(max_length=20, choices=CUSTOMER_TYPES, default='RETAILER')
    gstin = models.CharField(max_length=15, blank=True, default="", verbose_name="GSTIN")
    city = models.CharField(max_length=100, blank=True, default="", help_text="City or town")
    state = models.CharField(max_length=100, default="Tamil Nadu")
    address = models.TextField(blank=True, default="")
    phone = models.CharField(max_length=20, blank=True, default="")
    store_theme = models.CharField(max_length=100, blank=True, default="", help_text="Retailer specialty or store theme")
    allowed_products = models.ManyToManyField(
        'Item', blank=True, related_name='assigned_customers',
        help_text="Curated product assortment for this customer. If empty, all products are accessible."
    )
    assigned_salesman = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='assigned_customers'
    )

    class Meta:
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.city and self.address:
            lines = [line.strip() for line in self.address.splitlines() if line.strip()]
            if lines:
                parts = [p.strip() for p in lines[0].split(',') if p.strip()]
                if parts:
                    self.city = parts[0]
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.get_type_display()})"


class Supplier(models.Model):
    """
    Vendor / Supplier master for Raw Materials and Packaging items.
    """
    name = models.CharField(max_length=255)
    gstin = models.CharField(max_length=15, blank=True, default="", verbose_name="GSTIN")
    city = models.CharField(max_length=100, blank=True, default="", help_text="City or town")
    state = models.CharField(max_length=100, default="Tamil Nadu")
    phone = models.CharField(max_length=20, blank=True, default="")
    address = models.TextField(blank=True, default="")

    class Meta:
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.city and self.address:
            lines = [line.strip() for line in self.address.splitlines() if line.strip()]
            if lines:
                parts = [p.strip() for p in lines[0].split(',') if p.strip()]
                if parts:
                    self.city = parts[0]
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.gstin or 'No GSTIN'})"


class PriceList(models.Model):
    """
    Price List header (e.g. Standard Distributor, Retail Price List).
    """
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ['name']

    def __str__(self):
        status = "Active" if self.is_active else "Inactive"
        return f"{self.name} ({status})"


class PriceListLine(models.Model):
    """
    Individual item price in a price list.
    """
    price_list = models.ForeignKey(PriceList, related_name='lines', on_delete=models.CASCADE)
    item = models.ForeignKey(Item, related_name='price_lines', on_delete=models.CASCADE)
    price = models.DecimalField(
        max_digits=12, decimal_places=2,
        help_text="Price per selling/display unit in INR (Rounded to paise with ROUND_HALF_UP)"
    )
    effective_from = models.DateField(default=timezone.now)

    class Meta:
        ordering = ['-effective_from', 'item']
        constraints = [
            models.UniqueConstraint(
                fields=['price_list', 'item', 'effective_from'],
                name='unique_price_list_line_effective_date'
            )
        ]

    def __str__(self):
        return f"{self.price_list.name}: {self.item.code} = ₹{self.price} from {self.effective_from}"


class CustomerPrice(models.Model):
    """
    Customer-specific price override for an item.
    """
    customer = models.ForeignKey(Customer, related_name='price_overrides', on_delete=models.CASCADE)
    item = models.ForeignKey(Item, related_name='customer_prices', on_delete=models.CASCADE)
    price = models.DecimalField(
        max_digits=12, decimal_places=2,
        help_text="Overridden selling price in INR"
    )
    effective_from = models.DateField(default=timezone.now)

    class Meta:
        ordering = ['-effective_from', 'customer', 'item']
        constraints = [
            models.UniqueConstraint(
                fields=['customer', 'item', 'effective_from'],
                name='unique_customer_price_effective_date'
            )
        ]

    def __str__(self):
        return f"{self.customer.name} - {self.item.code}: ₹{self.price} from {self.effective_from}"


class BOM(models.Model):
    """
    Bill of Materials (BOM) for finished snack manufacturing.
    Defines recipe / raw-materials required per standard production batch.
    Keeps BOM separate from product pack size so multiple pack sizes (e.g. 200g, 500g)
    can reuse the same BOM through BOMProductLink.
    """
    finished_product = models.ForeignKey(
        Item,
        related_name='boms',
        on_delete=models.CASCADE,
        limit_choices_to={'type': 'FINISHED'},
        null=True,
        blank=True,
        help_text="Primary finished product (or link to multiple pack sizes via BOMProductLink)"
    )
    name = models.CharField(max_length=255, help_text="Recipe / Batch Name, e.g. Standard Butter Murukku Batch")
    expected_yield_packets = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('1000.00'),
        help_text="Expected yield in packets per batch for primary product"
    )
    variance_tolerance_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('3.00'),
        help_text="Allowed variance percentage before flagging (default 3%)"
    )
    is_active = models.BooleanField(default=True)
    process_notes = models.TextField(
        blank=True,
        default="",
        help_text="Standard operating procedures, recipe steps, or processing notes"
    )
    products = models.ManyToManyField(
        Item,
        through='BOMProductLink',
        related_name='linked_boms',
        blank=True,
        help_text="Finished items linked to this BOM with specific yields per batch"
    )

    class Meta:
        ordering = ['name']
        verbose_name = "Bill of Materials"
        verbose_name_plural = "Bills of Materials"

    def __str__(self):
        prod_name = self.finished_product.name if self.finished_product else "Multi-Product"
        return f"{self.name} ({prod_name}) - Yield: {self.expected_yield_packets} pkts"

    def scale_requirements(self, batch_count=Decimal('1.00')) -> list:
        """
        Scale ingredient quantities by batch_count.
        Returns a list of dicts with item, qty_per_batch, scaled_qty, and unit.
        """
        if not isinstance(batch_count, Decimal):
            batch_count = Decimal(str(batch_count))

        scaled = []
        for line in self.lines.select_related('item', 'unit').all():
            scaled.append({
                'item': line.item,
                'qty_per_batch': line.qty_per_batch,
                'scaled_qty': line.qty_per_batch * batch_count,
                'unit': line.unit,
            })
        return scaled


class BOMLine(models.Model):
    """
    Item ingredient / component in a Bill of Materials.
    Must be of type RAW or PACKAGING.
    """
    bom = models.ForeignKey(BOM, related_name='lines', on_delete=models.CASCADE)
    item = models.ForeignKey(
        Item,
        related_name='bom_lines',
        on_delete=models.PROTECT,
        limit_choices_to={'type__in': ['RAW', 'PACKAGING']},
        help_text="Component item (Raw Material or Packaging)"
    )
    qty_per_batch = models.DecimalField(
        max_digits=15,
        decimal_places=4,
        help_text="Quantity required per standard batch (Decimal)"
    )
    unit = models.ForeignKey(
        Unit,
        related_name='bom_lines',
        on_delete=models.PROTECT,
        help_text="Unit of measurement for this BOM line"
    )

    class Meta:
        ordering = ['bom', 'item']
        constraints = [
            models.UniqueConstraint(
                fields=['bom', 'item'],
                name='unique_item_per_bom'
            )
        ]

    def __str__(self):
        return f"{self.item.name}: {self.qty_per_batch} {self.unit.code} per batch"


class BOMProductLink(models.Model):
    """
    Through table linking a BOM to finished items of different pack sizes,
    with a configurable yield per batch for each product.
    """
    bom = models.ForeignKey(BOM, related_name='product_links', on_delete=models.CASCADE)
    product = models.ForeignKey(
        Item,
        related_name='bom_links',
        on_delete=models.CASCADE,
        limit_choices_to={'type': 'FINISHED'},
        help_text="Finished product variant (e.g. 200g, 500g, 1kg)"
    )
    yield_per_batch = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        help_text="Expected yield in packets/units per standard batch for this product size"
    )

    class Meta:
        ordering = ['bom', 'product']
        constraints = [
            models.UniqueConstraint(
                fields=['bom', 'product'],
                name='unique_bom_product_link'
            )
        ]

    def __str__(self):
        return f"{self.bom.name} -> {self.product.name}: {self.yield_per_batch} pkts/batch"
