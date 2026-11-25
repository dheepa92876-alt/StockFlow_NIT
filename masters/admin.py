from django.contrib import admin
from masters.models import (
    Unit,
    UnitConversion,
    Item,
    Customer,
    Supplier,
    PriceList,
    PriceListLine,
    CustomerPrice,
    BOM,
    BOMLine,
    BOMProductLink,
)


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'unit_type', 'is_base_unit')
    list_filter = ('unit_type', 'is_base_unit')
    search_fields = ('code', 'name')


@admin.register(UnitConversion)
class UnitConversionAdmin(admin.ModelAdmin):
    list_display = ('from_unit', 'multiplier', 'to_unit', 'item')
    list_filter = ('from_unit', 'to_unit')
    search_fields = ('from_unit__code', 'to_unit__code', 'item__name', 'item__code')


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = (
        'code', 'name', 'type', 'product_category', 'preferred_supplier',
        'base_unit', 'display_unit',
        'pack_size_value', 'pack_size_unit', 'packets_per_carton',
        'gst_rate', 'reorder_level', 'track_batches'
    )
    list_filter = ('type', 'product_category', 'preferred_supplier', 'base_unit', 'track_batches', 'gst_rate')
    search_fields = ('code', 'name', 'hsn_code')
    fieldsets = (
        ('Identification', {
            'fields': ('name', 'code', 'type', 'product_category', 'preferred_supplier', 'hsn_code')
        }),
        ('Units & Packaging', {
            'fields': (
                'base_unit', 'display_unit',
                'pack_size_value', 'pack_size_unit',
                'packets_per_carton'
            )
        }),
        ('Taxation & Costing', {
            'fields': ('gst_rate', 'reorder_level')
        }),
        ('Quality & Batches', {
            'fields': ('shelf_life_days', 'track_batches')
        }),
    )


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ('name', 'type', 'store_theme', 'gstin', 'city', 'state', 'phone', 'assigned_salesman')
    list_filter = ('type', 'store_theme', 'state', 'city')
    search_fields = ('name', 'store_theme', 'gstin', 'phone', 'city', 'address')
    filter_horizontal = ('allowed_products',)


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ('name', 'gstin', 'city', 'state', 'phone')
    list_filter = ('state', 'city')
    search_fields = ('name', 'gstin', 'phone', 'city', 'address')


class PriceListLineInline(admin.TabularInline):
    model = PriceListLine
    extra = 1


@admin.register(PriceList)
class PriceListAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active', 'description')
    list_filter = ('is_active',)
    search_fields = ('name', 'description')
    inlines = [PriceListLineInline]


@admin.register(PriceListLine)
class PriceListLineAdmin(admin.ModelAdmin):
    list_display = ('price_list', 'item', 'price', 'effective_from')
    list_filter = ('price_list', 'effective_from')
    search_fields = ('item__name', 'item__code', 'price_list__name')


@admin.register(CustomerPrice)
class CustomerPriceAdmin(admin.ModelAdmin):
    list_display = ('customer', 'item', 'price', 'effective_from')
    list_filter = ('effective_from',)
    search_fields = ('customer__name', 'item__name', 'item__code')


class BOMLineInline(admin.TabularInline):
    model = BOMLine
    extra = 1


class BOMProductLinkInline(admin.TabularInline):
    model = BOMProductLink
    extra = 1


@admin.register(BOM)
class BOMAdmin(admin.ModelAdmin):
    list_display = ('name', 'finished_product', 'expected_yield_packets', 'variance_tolerance_percent', 'is_active')
    list_filter = ('is_active', 'variance_tolerance_percent')
    search_fields = ('name', 'finished_product__name', 'finished_product__code', 'process_notes')
    fields = ('name', 'finished_product', 'expected_yield_packets', 'variance_tolerance_percent', 'process_notes', 'is_active')
    inlines = [BOMLineInline, BOMProductLinkInline]


@admin.register(BOMLine)
class BOMLineAdmin(admin.ModelAdmin):
    list_display = ('bom', 'item', 'qty_per_batch', 'unit')
    list_filter = ('unit', 'item__type')
    search_fields = ('bom__name', 'item__name', 'item__code')


@admin.register(BOMProductLink)
class BOMProductLinkAdmin(admin.ModelAdmin):
    list_display = ('bom', 'product', 'yield_per_batch')
    search_fields = ('bom__name', 'product__name', 'product__code')
