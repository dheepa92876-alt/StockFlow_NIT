from django.contrib import admin
from .models import StockMovement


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
        # Stock movements must be created via services/forms, but allow superuser if needed or False
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
