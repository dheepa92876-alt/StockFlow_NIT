from django.contrib import admin
from .models import (
    Order, OrderLine,
    Invoice, InvoiceLine, InvoiceSequence,
    Dispatch, DispatchLine,
    Payment,
    CreditNote, CreditNoteLine, CreditNoteSequence,
)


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


class InvoiceLineInline(admin.TabularInline):
    model = InvoiceLine
    extra = 0
    fields = (
        'item', 'hsn_code', 'quantity', 'unit', 'rate', 'taxable_value',
        'cgst_rate', 'cgst_amount', 'sgst_rate', 'sgst_amount',
        'igst_rate', 'igst_amount', 'line_total'
    )
    readonly_fields = fields


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = (
        'invoice_no',
        'financial_year',
        'customer_name',
        'invoice_date',
        'taxable_total',
        'cgst_total',
        'sgst_total',
        'igst_total',
        'grand_total',
        'status',
    )
    list_filter = ('financial_year', 'status', 'invoice_date')
    search_fields = ('invoice_no', 'customer_name', 'customer_gstin')
    inlines = [InvoiceLineInline]
    ordering = ('-invoice_date', '-id')

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(InvoiceSequence)
class InvoiceSequenceAdmin(admin.ModelAdmin):
    list_display = ('financial_year', 'last_number')


class DispatchLineInline(admin.TabularInline):
    model = DispatchLine
    extra = 0
    fields = ('item', 'quantity', 'batch_no', 'expiry_date')
    readonly_fields = fields


@admin.register(Dispatch)
class DispatchAdmin(admin.ModelAdmin):
    list_display = ('dispatch_no', 'invoice', 'date', 'created_by', 'created_at')
    list_filter = ('date',)
    search_fields = ('dispatch_no', 'invoice__invoice_no')
    inlines = [DispatchLineInline]
    ordering = ('-date', '-id')


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('id', 'customer', 'invoice', 'amount', 'mode', 'reference', 'date', 'created_at')
    list_filter = ('mode', 'date')
    search_fields = ('customer__name', 'invoice__invoice_no', 'reference')
    ordering = ('-date', '-id')


class CreditNoteLineInline(admin.TabularInline):
    model = CreditNoteLine
    extra = 0
    fields = ('item', 'quantity', 'rate', 'amount', 'batch_no')
    readonly_fields = fields


@admin.register(CreditNote)
class CreditNoteAdmin(admin.ModelAdmin):
    list_display = ('credit_note_no', 'financial_year', 'invoice', 'customer', 'amount', 'note_type', 'date')
    list_filter = ('financial_year', 'note_type', 'date')
    search_fields = ('credit_note_no', 'invoice__invoice_no', 'customer__name')
    inlines = [CreditNoteLineInline]
    ordering = ('-date', '-id')


@admin.register(CreditNoteSequence)
class CreditNoteSequenceAdmin(admin.ModelAdmin):
    list_display = ('financial_year', 'last_number')

