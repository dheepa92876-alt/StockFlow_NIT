from django.contrib import admin
from .models import StockMovement, Purchase, PurchaseLine


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'created_at',
        'item',
        'quantity',
        'movement_type',
        'batch_no',
        'expiry_date',
        'rate',
        'source_type',
        'source_id',
        'created_by',
    )
    list_filter = ('movement_type', 'item__type', 'created_at')
    search_fields = ('item__name', 'item__code', 'batch_no', 'source_id', 'remarks')
    ordering = ('-created_at', '-id')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class PurchaseLineInline(admin.TabularInline):
    model = PurchaseLine
    extra = 0
    fields = ('item', 'quantity', 'unit', 'rate', 'gst_rate', 'taxable_value', 'tax_amount', 'line_total', 'batch_no', 'expiry_date')


@admin.register(Purchase)
class PurchaseAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'supplier',
        'supplier_invoice_no',
        'date',
        'status',
        'taxable_amount',
        'total_tax',
        'total_amount',
        'created_at',
    )
    list_filter = ('status', 'supplier__state', 'date')
    search_fields = ('supplier__name', 'supplier_invoice_no', 'notes')
    ordering = ('-date', '-id')
    inlines = [PurchaseLineInline]

    def has_delete_permission(self, request, obj=None):
        return False
