from django.contrib import admin
from core.models import CompanySettings, AuditLog

# Configure Admin site branding
admin.site.site_header = "StockFlow"
admin.site.site_title = "StockFlow"
admin.site.index_title = "StockFlow"


@admin.register(CompanySettings)
class CompanySettingsAdmin(admin.ModelAdmin):
    list_display = ('company_name', 'gstin', 'state', 'phone', 'invoice_prefix')
    fieldsets = (
        ('Company Identity', {
            'fields': ('company_name', 'gstin', 'invoice_prefix')
        }),
        ('Location & Contact', {
            'fields': ('state', 'address', 'phone')
        }),
        ('Banking', {
            'fields': ('bank_details',)
        }),
    )

    def has_add_permission(self, request):
        return not CompanySettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('timestamp', 'user', 'action', 'model_name', 'object_id')
    list_filter = ('action', 'model_name', 'timestamp')
    search_fields = ('model_name', 'object_id', 'user__username', 'action')
    readonly_fields = ('user', 'action', 'model_name', 'object_id', 'changes', 'timestamp')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
