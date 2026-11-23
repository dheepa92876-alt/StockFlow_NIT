from django.contrib import admin
from core.models import CompanySettings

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
        # Allow adding only if no instance exists yet
        return not CompanySettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
