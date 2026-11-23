from django.contrib import admin
from .models import ProductionRun, ProductionRunLine


class ProductionRunLineInline(admin.TabularInline):
    model = ProductionRunLine
    extra = 0
    fields = ('item', 'planned_qty', 'issued_qty', 'unit', 'rate_used', 'variance_percent', 'flagged')
    readonly_fields = ('variance_percent', 'flagged')


@admin.register(ProductionRun)
class ProductionRunAdmin(admin.ModelAdmin):
    list_display = (
        'run_no',
        'product',
        'run_date',
        'status',
        'expected_output',
        'actual_good_output',
        'yield_variance_percent',
        'yield_flagged',
        'batch_no',
        'expiry_date',
    )
    list_filter = ('status', 'yield_flagged', 'run_date')
    search_fields = ('run_no', 'product__name', 'product__code', 'batch_no')
    inlines = [ProductionRunLineInline]
    ordering = ('-run_date', '-id')

    def has_delete_permission(self, request, obj=None):
        return False
