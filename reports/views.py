from datetime import date
from typing import Any, Dict
from django.shortcuts import get_object_or_404, render
from django.views.generic import TemplateView

from core.permissions import (
    ROLE_ACCOUNTANT,
    ROLE_ADMIN,
    ROLE_OWNER,
    RoleRequiredMixin,
)
from masters.models import Item
from reports.services import (
    export_ageing_report,
    export_collections_report,
    export_customer_sales,
    export_gst_summary,
    export_outstanding_report,
    export_product_costing,
    export_product_sales,
    export_production_report,
    export_purchase_register,
    export_sales_register,
    export_stock_ledger,
    export_stock_summary,
    get_ageing_report,
    get_collections_report,
    get_cost_and_margin_report,
    get_customer_wise_sales,
    get_gst_summary_report,
    get_outstanding_report,
    get_product_wise_sales,
    get_production_report,
    get_purchase_register_report,
    get_sales_register,
    get_stock_ledger_report,
    get_stock_summary_report,
)


class AccountantReportBaseMixin(RoleRequiredMixin):
    """
    Access mixin for Accountant reporting suite.
    Allowed roles: Accountant, Admin, Owner.
    Accountant is strictly read-only (enforced by RoleRequiredMixin).
    Salesman and Production roles are denied with 403 Forbidden.
    """
    allowed_roles = [ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_OWNER]


# ==============================================================================
# 1. Reports Dashboard
# ==============================================================================

class ReportsDashboardView(AccountantReportBaseMixin, TemplateView):
    """
    Central reporting hub for Accountant and Management.
    Provides shortcuts and summaries for all financial and operational reports.
    """
    template_name = 'reports/dashboard.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        sales_reg = get_sales_register()
        purch_reg = get_purchase_register_report()
        outstanding_rep = get_outstanding_report()

        context['page_title'] = "Reports & Analytics"
        context['sales_totals'] = sales_reg.totals
        context['purchase_totals'] = purch_reg['totals']
        context['outstanding_totals'] = outstanding_rep['totals']
        return context


# ==============================================================================
# 2. Sales & GST Reports
# ==============================================================================

class SalesRegisterView(AccountantReportBaseMixin, TemplateView):
    """
    Sales register report with date range filter and export support.
    """
    template_name = 'reports/sales_register.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        date_from = request.GET.get('date_from', '').strip()
        date_to = request.GET.get('date_to', '').strip()
        result = get_sales_register(date_from=date_from or None, date_to=date_to or None)

        if export in ('csv', 'excel', 'xlsx', 'pdf', 'tally_xml', 'tally_excel'):
            return export_sales_register(result, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()

        result = get_sales_register(date_from=date_from or None, date_to=date_to or None)
        context['page_title'] = "Sales Register"
        context['invoices'] = result.invoices
        context['credit_notes'] = result.credit_notes
        context['totals'] = result.totals
        context['date_from'] = date_from
        context['date_to'] = date_to
        return context


class GSTSummaryView(AccountantReportBaseMixin, TemplateView):
    """
    GST Summary Report mapping to GSTR-1 (B2B, B2C, HSN, Credit Notes) and GSTR-3B.
    """
    template_name = 'reports/gst_summary.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        date_from = request.GET.get('date_from', '').strip()
        date_to = request.GET.get('date_to', '').strip()
        result = get_gst_summary_report(date_from=date_from or None, date_to=date_to or None)

        if export in ('csv', 'excel', 'xlsx', 'pdf'):
            return export_gst_summary(result, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()

        result = get_gst_summary_report(date_from=date_from or None, date_to=date_to or None)
        context['page_title'] = "GST Summary (GSTR-1 & GSTR-3B)"
        context['b2b_invoices'] = result.b2b_invoices
        context['b2c_invoices'] = result.b2c_invoices
        context['b2c_summary'] = result.b2c_summary
        context['hsn_summary'] = result.hsn_summary
        context['credit_notes'] = result.credit_notes
        context['gstr3b'] = result.gstr3b
        context['totals'] = result.totals
        context['date_from'] = date_from
        context['date_to'] = date_to
        return context


class CustomerSalesView(AccountantReportBaseMixin, TemplateView):
    """
    Customer-wise sales report with date range filter and exports.
    """
    template_name = 'reports/customer_sales.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        date_from = request.GET.get('date_from', '').strip()
        date_to = request.GET.get('date_to', '').strip()
        result = get_customer_wise_sales(date_from=date_from or None, date_to=date_to or None)

        if export in ('csv', 'excel', 'xlsx', 'pdf'):
            return export_customer_sales(result, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()

        result = get_customer_wise_sales(date_from=date_from or None, date_to=date_to or None)
        context['page_title'] = "Customer-wise Sales"
        context['rows'] = result['rows']
        context['totals'] = result['totals']
        context['date_from'] = date_from
        context['date_to'] = date_to
        return context


class ProductSalesView(AccountantReportBaseMixin, TemplateView):
    """
    Product-wise sales report with date range filter and exports.
    """
    template_name = 'reports/product_sales.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        date_from = request.GET.get('date_from', '').strip()
        date_to = request.GET.get('date_to', '').strip()
        result = get_product_wise_sales(date_from=date_from or None, date_to=date_to or None)

        if export in ('csv', 'excel', 'xlsx', 'pdf'):
            return export_product_sales(result, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()

        result = get_product_wise_sales(date_from=date_from or None, date_to=date_to or None)
        context['page_title'] = "Product-wise Sales"
        context['rows'] = result['rows']
        context['totals'] = result['totals']
        context['date_from'] = date_from
        context['date_to'] = date_to
        return context


# ==============================================================================
# 3. Purchase Register Report
# ==============================================================================

class PurchaseRegisterView(AccountantReportBaseMixin, TemplateView):
    """
    Purchase register report with date range filter and exports.
    """
    template_name = 'reports/purchase_register.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        date_from = request.GET.get('date_from', '').strip()
        date_to = request.GET.get('date_to', '').strip()
        result = get_purchase_register_report(date_from=date_from or None, date_to=date_to or None)

        if export in ('csv', 'excel', 'xlsx', 'pdf'):
            return export_purchase_register(result, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()

        result = get_purchase_register_report(date_from=date_from or None, date_to=date_to or None)
        context['page_title'] = "Purchase Register"
        context['rows'] = result['rows']
        context['totals'] = result['totals']
        context['date_from'] = date_from
        context['date_to'] = date_to
        return context


# ==============================================================================
# 4. Stock Reports: Summary & Ledger
# ==============================================================================

class StockSummaryView(AccountantReportBaseMixin, TemplateView):
    """
    Stock summary report (raw, packaging, finished) with date range filter and exports.
    """
    template_name = 'reports/stock_summary.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        date_from = request.GET.get('date_from', '').strip()
        date_to = request.GET.get('date_to', '').strip()
        item_type = request.GET.get('type', '').strip().upper()

        result = get_stock_summary_report(
            date_from=date_from or None,
            date_to=date_to or None,
            item_type=item_type or None
        )

        if export in ('csv', 'excel', 'xlsx', 'pdf'):
            return export_stock_summary(result, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()
        item_type = self.request.GET.get('type', '').strip().upper()

        result = get_stock_summary_report(
            date_from=date_from or None,
            date_to=date_to or None,
            item_type=item_type or None
        )
        context['page_title'] = "Stock Summary"
        context['rows'] = result['rows']
        context['item_count'] = result['item_count']
        context['selected_type'] = item_type
        context['date_from'] = date_from
        context['date_to'] = date_to
        return context


class StockLedgerView(AccountantReportBaseMixin, TemplateView):
    """
    Full stock ledger per item with source documents, opening,
    movements with running balance, closing, and exports.
    """
    template_name = 'reports/stock_ledger.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        item_id = request.GET.get('item')
        date_from = request.GET.get('date_from', '').strip()
        date_to = request.GET.get('date_to', '').strip()

        items = Item.objects.select_related('base_unit', 'display_unit').order_by('type', 'code')
        selected_item = None
        if item_id:
            try:
                selected_item = items.get(pk=item_id)
            except Item.DoesNotExist:
                pass
        if not selected_item and items.exists():
            selected_item = items.first()

        if export in ('csv', 'excel', 'xlsx', 'pdf') and selected_item:
            ledger_data = get_stock_ledger_report(
                item=selected_item,
                date_from=date_from or None,
                date_to=date_to or None
            )
            return export_stock_ledger(ledger_data, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        item_id = self.request.GET.get('item')
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()

        items = Item.objects.select_related('base_unit', 'display_unit').order_by('type', 'code')
        context['items'] = items

        selected_item = None
        if item_id:
            try:
                selected_item = items.get(pk=item_id)
            except Item.DoesNotExist:
                pass

        if not selected_item and items.exists():
            selected_item = items.first()

        context['selected_item'] = selected_item
        context['date_from'] = date_from
        context['date_to'] = date_to

        if selected_item:
            ledger_data = get_stock_ledger_report(
                item=selected_item,
                date_from=date_from or None,
                date_to=date_to or None
            )
            context['ledger'] = ledger_data
            context['page_title'] = f"Stock Ledger: {selected_item.name}"
        else:
            context['ledger'] = None
            context['page_title'] = "Stock Ledger"

        return context


# ==============================================================================
# 5. Production Report
# ==============================================================================

class ProductionReportView(AccountantReportBaseMixin, TemplateView):
    """
    Production report: planned vs actual consumption, yield, wastage, variance flags, and exports.
    """
    template_name = 'reports/production_report.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        date_from = request.GET.get('date_from', '').strip()
        date_to = request.GET.get('date_to', '').strip()
        result = get_production_report(date_from=date_from or None, date_to=date_to or None)

        if export in ('csv', 'excel', 'xlsx', 'pdf'):
            return export_production_report(result, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()

        result = get_production_report(date_from=date_from or None, date_to=date_to or None)
        context['page_title'] = "Production Report"
        context['runs'] = result['runs']
        context['materials_summary'] = result['materials_summary']
        context['wastage_entries'] = result['wastage_entries']
        context['totals'] = result['totals']
        context['date_from'] = date_from
        context['date_to'] = date_to
        return context


# ==============================================================================
# 6. Collections, Outstanding, and Ageing Reports
# ==============================================================================

class CollectionsReportView(AccountantReportBaseMixin, TemplateView):
    """
    Collections report with date range filter and exports.
    """
    template_name = 'reports/collections_report.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        date_from = request.GET.get('date_from', '').strip()
        date_to = request.GET.get('date_to', '').strip()
        result = get_collections_report(date_from=date_from or None, date_to=date_to or None)

        if export in ('csv', 'excel', 'xlsx', 'pdf'):
            return export_collections_report(result, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()

        result = get_collections_report(date_from=date_from or None, date_to=date_to or None)
        context['page_title'] = "Collections Report"
        context['payments'] = result['payments']
        context['total_amount'] = result['total_amount']
        context['payment_count'] = result['payment_count']
        context['modes_summary'] = result['modes_summary']
        context['date_from'] = date_from
        context['date_to'] = date_to
        return context


class OutstandingReportView(AccountantReportBaseMixin, TemplateView):
    """
    Customer outstanding balance report with exports.
    """
    template_name = 'reports/outstanding_report.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        as_of = request.GET.get('as_of', '').strip()
        result = get_outstanding_report(as_of=as_of or None)

        if export in ('csv', 'excel', 'xlsx', 'pdf'):
            return export_outstanding_report(result, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        as_of = self.request.GET.get('as_of', '').strip()

        result = get_outstanding_report(as_of=as_of or None)
        context['page_title'] = "Customer Outstanding"
        context['rows'] = result['rows']
        context['totals'] = result['totals']
        context['as_of'] = result['as_of']
        return context


class AgeingReportView(AccountantReportBaseMixin, TemplateView):
    """
    Customer invoice ageing report (0-30, 31-60, 61-90, 90+ days) with exports.
    """
    template_name = 'reports/ageing_report.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        as_of = request.GET.get('as_of', '').strip()
        result = get_ageing_report(as_of=as_of or None)

        if export in ('csv', 'excel', 'xlsx', 'pdf'):
            return export_ageing_report(result, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        as_of = self.request.GET.get('as_of', '').strip()

        result = get_ageing_report(as_of=as_of or None)
        context['page_title'] = "Customer Ageing Report"
        context['rows'] = result['rows']
        context['totals'] = result['totals']
        context['as_of'] = result['as_of']
        return context


# ==============================================================================
# 7. Product Costing and Margin Report
# ==============================================================================

class ProductCostingReportView(AccountantReportBaseMixin, TemplateView):
    """
    Cost per packet and margin per finished product variant with exports.
    """
    template_name = 'reports/product_costing.html'

    def get(self, request, *args, **kwargs):
        export = request.GET.get('export', '').lower().strip()
        date_from = request.GET.get('date_from', '').strip()
        date_to = request.GET.get('date_to', '').strip()
        result = get_cost_and_margin_report(date_from=date_from or None, date_to=date_to or None)

        if export in ('csv', 'excel', 'xlsx', 'pdf'):
            return export_product_costing(result, export)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()

        result = get_cost_and_margin_report(date_from=date_from or None, date_to=date_to or None)
        context['page_title'] = "Product Costing & Margins"
        context['products'] = result['products']
        context['date_from'] = date_from
        context['date_to'] = date_to
        return context
