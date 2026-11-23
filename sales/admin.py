from django.contrib import admin
from .models import Order, OrderLine


class OrderLineInline(admin.TabularInline):
    model = OrderLine
    extra = 0
    fields = ('item', 'ordered_qty', 'approved_qty', 'price', 'edited_by', 'edited_at')


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        'order_no',
        'customer',
        'salesman',
        'status',
        'created_at',
        'approved_at',
        'approved_by',
        'client_uuid',
    )
    list_filter = ('status', 'salesman', 'created_at')
    search_fields = ('order_no', 'customer__name', 'remarks', 'client_uuid')
    inlines = [OrderLineInline]
    ordering = ('-created_at', '-id')
