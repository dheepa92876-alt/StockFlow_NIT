import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Sum
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView

from core.models import AuditLog
from core.permissions import (
    ROLE_ADMIN,
    ROLE_OWNER,
    ROLE_PRODUCTION,
    ROLE_ACCOUNTANT,
    RoleRequiredMixin,
    is_accountant,
)
from core.services.money import quantize_money
from core.services.units import convert
from inventory.models import Purchase, PurchaseLine, StockMovement
from inventory.services.ledger import (
    get_balance,
    get_balances_by_type,
    get_batch_balances,
)
from inventory.services.purchase import (
    create_purchase,
    post_purchase,
)
from masters.models import (
    BOM,
    CustomerPrice,
    Item,
    PriceListLine,
    Supplier,
    Unit,
)
from production.models import ProductionRun, ProductionRunLine
from production.services.costing import run_cost
from production.services.planning import (
    get_production_plan,
    get_low_stock_report,
    get_batch_expiry_report,
)
from production.services.run import (
    create_production_run,
    edit_posted_run,
    post_run,
)


class ProductionBaseMixin(RoleRequiredMixin):
    """
    Base access mixin for production operations.
    Accessible to Production, Admin, and Owner roles.
    Accountant has read-only access for viewing.
    Salesman is denied (403).
    """
    allowed_roles = [ROLE_PRODUCTION, ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]


# ==============================================================================
# 1. Production Runs: List, Create, Detail, and Edit
# ==============================================================================

class ProductionRunListView(ProductionBaseMixin, TemplateView):
    """
    Production run list and execution dashboard.
    Lists all manufacturing runs with output, variances, and status.
    """
    template_name = 'production/run_list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        runs_qs = (
            ProductionRun.objects.select_related('product', 'bom', 'created_by')
            .prefetch_related('lines__item', 'lines__unit')
            .order_by('-run_date', '-id')
        )

        status_filter = self.request.GET.get('status', '').strip().upper()
        if status_filter in ('DRAFT', 'POSTED'):
            runs_qs = runs_qs.filter(status=status_filter)

        product_id = self.request.GET.get('product')
        if product_id:
            runs_qs = runs_qs.filter(product_id=product_id)

        all_runs = list(runs_qs)
        context['runs'] = all_runs
        context['total_runs_count'] = len(all_runs)
        context['posted_count'] = sum(1 for r in all_runs if r.status == 'POSTED')
        context['flagged_count'] = sum(1 for r in all_runs if r.yield_flagged)
        context['products'] = Item.objects.filter(type='FINISHED').order_by('name')
        context['selected_status'] = status_filter
        context['selected_product'] = product_id
        context['page_title'] = "Production Runs"
        return context


class ProductionRunCreateView(ProductionBaseMixin, View):
    """
    Production run form (tablet-friendly, big inputs, 48px+ targets).
    Interactive Alpine.js calculation of planned vs actual quantities,
    variance percentages, tolerance alerts, and prominent yield variance.
    """
    template_name = 'production/run_form.html'

    def _get_products_data(self) -> List[Dict[str, Any]]:
        """Pre-package finished products and their BOM specifications as JSON."""
        finished_items = Item.objects.filter(type='FINISHED').select_related(
            'base_unit', 'display_unit'
        ).order_by('name')

        products_data = []
        for prod in finished_items:
            # Resolve primary BOM
            bom = prod.boms.filter(is_active=True).first()
            if not bom:
                # Check BOMProductLink
                link = prod.bom_links.select_related('bom').filter(bom__is_active=True).first()
                if link:
                    bom = link.bom

            if not bom:
                continue

            # Resolve expected yield
            from production.services.run import get_expected_yield
            expected_yield = get_expected_yield(bom, prod)

            # Selling price lookup
            price_line = (
                PriceListLine.objects.filter(item=prod, price_list__is_active=True)
                .order_by('-effective_from')
                .first()
            )
            sp = str(price_line.price) if price_line else "50.00"

            bom_lines = []
            for b_line in bom.lines.select_related('item', 'unit').all():
                bom_lines.append({
                    'item_id': b_line.item.id,
                    'item_code': b_line.item.code,
                    'item_name': b_line.item.name,
                    'item_type': b_line.item.type,
                    'qty_per_batch': str(b_line.qty_per_batch),
                    'unit_id': b_line.unit.id,
                    'unit_code': b_line.unit.code,
                })

            products_data.append({
                'id': prod.id,
                'code': prod.code,
                'name': prod.name,
                'category': prod.product_category or '',
                'selling_price': sp,
                'shelf_life_days': prod.shelf_life_days or 90,
                'bom_id': bom.id,
                'bom_name': bom.name,
                'tolerance_percent': str(bom.variance_tolerance_percent),
                'expected_yield_packets': str(expected_yield),
                'lines': bom_lines,
            })

        return products_data

    def get(self, request: HttpRequest) -> HttpResponse:
        products_data = self._get_products_data()
        initial_product = request.GET.get('product', '')
        initial_batches = request.GET.get('batches', '1.0')
        context = {
            'page_title': "New Production Run",
            'products_data_json': json.dumps(products_data),
            'products_data': products_data,
            'initial_product_id': initial_product,
            'initial_batches': initial_batches,
            'today': timezone.now().date().isoformat(),
        }
        return render(request, self.template_name, context)

    def post(self, request: HttpRequest) -> HttpResponse:
        if is_accountant(request.user) and not (request.user.is_superuser or request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER, ROLE_PRODUCTION]).exists()):
            raise PermissionDenied("Accountant role is strictly read-only.")

        product_id = request.POST.get('product_id')
        bom_id = request.POST.get('bom_id')
        batches_str = request.POST.get('batches', '1.0')
        run_date_str = request.POST.get('run_date')
        run_no = request.POST.get('run_no', '').strip()
        batch_no = request.POST.get('batch_no', '').strip()

        actual_good_output_str = request.POST.get('actual_good_output', '0')
        labour_cost_str = request.POST.get('labour_cost', '0')
        power_gas_cost_str = request.POST.get('power_gas_cost', '0')
        other_overheads_str = request.POST.get('other_overheads', '0')
        wastage_notes = request.POST.get('wastage_notes', '').strip()

        try:
            product = get_object_or_404(Item, pk=product_id, type='FINISHED')
            bom = get_object_or_404(BOM, pk=bom_id)
            batches = Decimal(str(batches_str))
            actual_good_output = Decimal(str(actual_good_output_str))
            labour_cost = quantize_money(Decimal(str(labour_cost_str)))
            power_gas_cost = quantize_money(Decimal(str(power_gas_cost_str)))
            other_overheads = quantize_money(Decimal(str(other_overheads_str)))
            run_date = date.fromisoformat(run_date_str) if run_date_str else timezone.now().date()
        except (ValueError, InvalidOperation) as e:
            messages.error(request, f"Invalid numeric or date values: {e}")
            return self.get(request)

        # Parse BOM lines and actual issued quantities
        lines_data = []
        bom_lines = bom.lines.select_related('item', 'unit').all()
        for b_line in bom_lines:
            item = b_line.item
            unit = b_line.unit
            planned_qty = b_line.qty_per_batch * batches

            actual_val_str = request.POST.get(f'line_actual_{item.id}')
            if actual_val_str is not None and actual_val_str.strip() != "":
                try:
                    issued_qty = Decimal(actual_val_str.strip())
                except (ValueError, InvalidOperation):
                    issued_qty = planned_qty
            else:
                issued_qty = planned_qty

            lines_data.append({
                'item': item,
                'unit': unit,
                'planned_qty': planned_qty,
                'issued_qty': issued_qty,
            })

        # Append damaged pouches / packaging notes if provided
        damaged_pouches = request.POST.get('damaged_pouches', '').strip()
        cartons_used = request.POST.get('cartons_used', '').strip()
        if damaged_pouches or cartons_used:
            extra_note = f"Damaged pouches: {damaged_pouches or '0'}, Cartons used: {cartons_used or 'N/A'}."
            wastage_notes = f"{wastage_notes} {extra_note}".strip()

        try:
            # 1. Create run through service layer inside transaction.atomic()
            run = create_production_run(
                product=product,
                bom=bom,
                batches=batches,
                run_date=run_date,
                run_no=run_no if run_no else None,
                actual_good_output=actual_good_output,
                lines_data=lines_data,
                wastage_notes=wastage_notes,
                labour_cost=labour_cost,
                power_gas_cost=power_gas_cost,
                other_overheads=other_overheads,
                batch_no=batch_no,
                user=request.user,
            )

            # 2. Post run through service layer
            post_run(run, user=request.user)

            messages.success(
                request,
                f"Production Run {run.run_no} posted successfully! "
                f"{actual_good_output} finished packets produced and posted to stock ledger."
            )
            return redirect('production_run_detail', pk=run.pk)

        except Exception as e:
            messages.error(request, f"Error posting production run: {e}")
            return self.get(request)


class ProductionRunDetailView(ProductionBaseMixin, TemplateView):
    """
    Production run detail view displaying:
    - Status and Run summary
    - Costing result card (cost per packet, margin, material vs overhead split)
    - Yield variance and tolerance indicator
    - Ingredient lines with variances and valuation rates
    - Generated stock movements with links
    - Complete audit history trail
    """
    template_name = 'production/run_detail.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        run = get_object_or_404(
            ProductionRun.objects.select_related('product', 'bom', 'created_by', 'posted_by'),
            pk=kwargs.get('pk')
        )
        context['run'] = run
        context['page_title'] = f"Run {run.run_no}"

        # Calculate run costing metrics
        cost_breakdown = run_cost(run)
        context['costing'] = cost_breakdown

        # Material lines
        context['lines'] = run.lines.select_related('item', 'unit').order_by('id')

        # Stock movements created
        context['movements'] = StockMovement.objects.filter(
            source_type__in=['PRODUCTION_RUN', 'PRODUCTION_RUN_REVERSAL'],
            source_id=str(run.pk)
        ).select_related('item', 'item__base_unit', 'created_by').order_by('id')

        # Audit log trail
        context['audit_logs'] = AuditLog.objects.filter(
            model_name='ProductionRun',
            object_id=str(run.pk)
        ).select_related('user').order_by('-timestamp')

        return context


class ProductionRunEditView(ProductionBaseMixin, View):
    """
    Edit a posted production run via edit_posted_run service function.
    Reverses previous ledger movements and reposts fresh movements,
    recording complete history in AuditLog.
    """
    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        if is_accountant(request.user) and not (request.user.is_superuser or request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER, ROLE_PRODUCTION]).exists()):
            raise PermissionDenied("Accountant role is strictly read-only.")

        run = get_object_or_404(ProductionRun, pk=pk)
        if run.status != 'POSTED':
            messages.error(request, "Only posted runs can be modified via reversal.")
            return redirect('production_run_detail', pk=run.pk)

        try:
            actual_good_output = Decimal(request.POST.get('actual_good_output', str(run.actual_good_output)))
            labour_cost = quantize_money(Decimal(request.POST.get('labour_cost', str(run.labour_cost))))
            power_gas_cost = quantize_money(Decimal(request.POST.get('power_gas_cost', str(run.power_gas_cost))))
            other_overheads = quantize_money(Decimal(request.POST.get('other_overheads', str(run.other_overheads))))
            wastage_notes = request.POST.get('wastage_notes', run.wastage_notes).strip()

            # Parse lines data
            lines_data = []
            for line in run.lines.select_related('item', 'unit').all():
                issued_str = request.POST.get(f'line_issued_{line.id}')
                issued_qty = Decimal(issued_str) if issued_str is not None else line.issued_qty
                lines_data.append({
                    'item': line.item,
                    'unit': line.unit,
                    'planned_qty': line.planned_qty,
                    'issued_qty': issued_qty,
                })

            changes = {
                'actual_good_output': actual_good_output,
                'labour_cost': labour_cost,
                'power_gas_cost': power_gas_cost,
                'other_overheads': other_overheads,
                'wastage_notes': wastage_notes,
                'lines': lines_data,
            }

            edit_posted_run(run, changes, user=request.user)
            messages.success(request, f"Production Run #{run.run_no} updated successfully with reversal and repost.")
        except Exception as e:
            messages.error(request, f"Failed to edit posted run: {e}")

        return redirect('production_run_detail', pk=run.pk)


# ==============================================================================
# 2. Raw Material and Packaging Stock Page (Real-Time + HTMX 5s Polling)
# ==============================================================================

def get_stock_context_data() -> Dict[str, Any]:
    """
    Fetch real-time ledger balances for RAW and PACKAGING materials.
    Rule 3 & Rule 4: Calculated in real-time from StockMovement sum. Never cached.
    """
    raw_balances = get_balances_by_type('RAW')
    pkg_balances = get_balances_by_type('PACKAGING')
    all_balances = list(raw_balances) + list(pkg_balances)

    total_raw_count = len(raw_balances)
    total_pkg_count = len(pkg_balances)
    low_stock_items = []

    for entry in all_balances:
        item = entry['item']
        reorder = item.reorder_level
        bal = entry['balance']

        # Convert base balance to display balance using core.services.units.convert
        try:
            if item.display_unit and item.display_unit != item.base_unit:
                display_bal = convert(bal, item.base_unit, item.display_unit, item=item)
            else:
                display_bal = bal
        except Exception:
            display_bal = bal
        entry['display_balance'] = display_bal

        entry['is_low_stock'] = (reorder > Decimal('0') and bal <= reorder)
        if entry['is_low_stock']:
            low_stock_items.append(entry)

    return {
        'balances': all_balances,
        'raw_balances': raw_balances,
        'pkg_balances': pkg_balances,
        'total_items_count': len(all_balances),
        'total_raw_count': total_raw_count,
        'total_pkg_count': total_pkg_count,
        'low_stock_count': len(low_stock_items),
        'timestamp': timezone.now(),
    }


class RawPackagingStockView(ProductionBaseMixin, TemplateView):
    """
    Stock page for raw and packaging materials.
    Includes auto-refresh HTMX polling every 5 seconds so new receipts appear immediately.
    """
    template_name = 'production/stock_live.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(get_stock_context_data())
        context['page_title'] = "Raw & Packaging Stock"
        return context


class RawPackagingStockTableView(ProductionBaseMixin, View):
    """
    Partial table view for HTMX 5s polling.
    Returns live updated stock rows.
    """
    def get(self, request: HttpRequest) -> HttpResponse:
        context = get_stock_context_data()
        return render(request, 'production/partials/stock_table.html', context)


# ==============================================================================
# 3. Receipts: Raw & Packaging Purchase Entry, Detail, and Suppliers
# ==============================================================================

class PurchaseReceiptListView(ProductionBaseMixin, TemplateView):
    """
    List of goods receipts (purchases) for raw materials and packaging.
    """
    template_name = 'production/receipt_list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        receipts = (
            Purchase.objects.select_related('supplier', 'created_by')
            .prefetch_related('lines__item', 'lines__unit')
            .order_by('-date', '-id')
        )
        context['receipts'] = receipts
        context['page_title'] = "Purchase Receipts"
        return context


class PurchaseReceiptCreateView(ProductionBaseMixin, View):
    """
    Goods receipt entry for raw materials and packaging.
    Form captures supplier, invoice number, batch, expiry, quantity, unit, and rate.
    Posts through post_purchase(purchase, user) inside transaction.atomic().
    """
    template_name = 'production/receipt_form.html'

    def get(self, request: HttpRequest) -> HttpResponse:
        context = {
            'page_title': "New Purchase Receipt",
            'suppliers': Supplier.objects.all().order_by('name'),
            'items': Item.objects.filter(type__in=['RAW', 'PACKAGING']).select_related('base_unit', 'display_unit').order_by('code'),
            'units': Unit.objects.all().order_by('name'),
            'today': timezone.now().date().isoformat(),
        }
        return render(request, self.template_name, context)

    def post(self, request: HttpRequest) -> HttpResponse:
        if is_accountant(request.user) and not (request.user.is_superuser or request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER, ROLE_PRODUCTION]).exists()):
            raise PermissionDenied("Accountant role is strictly read-only.")

        supplier_id = request.POST.get('supplier_id')
        supplier_invoice_no = request.POST.get('supplier_invoice_no', '').strip()
        date_str = request.POST.get('date')
        notes = request.POST.get('notes', '').strip()

        if not supplier_id or not supplier_invoice_no:
            messages.error(request, "Supplier and Invoice Number are required.")
            return self.get(request)

        supplier = get_object_or_404(Supplier, pk=supplier_id)
        receipt_date = date.fromisoformat(date_str) if date_str else timezone.now().date()

        # Parse item lines (support multiple lines submitted)
        item_ids = request.POST.getlist('item_id[]')
        quantities = request.POST.getlist('quantity[]')
        unit_ids = request.POST.getlist('unit_id[]')
        rates = request.POST.getlist('rate[]')
        batch_nos = request.POST.getlist('batch_no[]')
        expiries = request.POST.getlist('expiry_date[]')
        gst_rates = request.POST.getlist('gst_rate[]')

        # Fallback to single inputs if row arrays not found
        if not item_ids and request.POST.get('item_id'):
            item_ids = [request.POST.get('item_id')]
            quantities = [request.POST.get('quantity')]
            unit_ids = [request.POST.get('unit_id')]
            rates = [request.POST.get('rate')]
            batch_nos = [request.POST.get('batch_no', '')]
            expiries = [request.POST.get('expiry_date', '')]
            gst_rates = [request.POST.get('gst_rate', '0.00')]

        lines_data = []
        for i in range(len(item_ids)):
            raw_item_id = item_ids[i]
            if not raw_item_id:
                continue
            item = get_object_or_404(Item, pk=raw_item_id)
            qty = Decimal(str(quantities[i]))
            unit = get_object_or_404(Unit, pk=unit_ids[i])
            rate = Decimal(str(rates[i]))
            gst_rate_val = Decimal(str(gst_rates[i])) if i < len(gst_rates) and gst_rates[i] else item.gst_rate
            batch_no = batch_nos[i].strip() if i < len(batch_nos) else ""
            expiry_str = expiries[i].strip() if i < len(expiries) else ""
            expiry_date = date.fromisoformat(expiry_str) if expiry_str else None

            lines_data.append({
                'item': item,
                'quantity': qty,
                'unit': unit,
                'rate': rate,
                'gst_rate': gst_rate_val,
                'batch_no': batch_no,
                'expiry_date': expiry_date,
            })

        if not lines_data:
            messages.error(request, "At least one item line must be entered.")
            return self.get(request)

        try:
            with transaction.atomic():
                purchase = create_purchase(
                    supplier=supplier,
                    supplier_invoice_no=supplier_invoice_no,
                    date_val=receipt_date,
                    lines_data=lines_data,
                    user=request.user,
                    notes=notes,
                )
                post_purchase(purchase, user=request.user)

            messages.success(
                request,
                f"Purchase receipt #{supplier_invoice_no} posted successfully! Stock ledger updated."
            )
            return redirect('purchase_receipt_detail', pk=purchase.pk)
        except Exception as e:
            messages.error(request, f"Error posting purchase receipt: {e}")
            return self.get(request)


class PurchaseReceiptDetailView(ProductionBaseMixin, TemplateView):
    """
    Detail view of a posted purchase receipt with lines and stock ledger movements.
    """
    template_name = 'production/receipt_detail.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        purchase = get_object_or_404(
            Purchase.objects.select_related('supplier', 'created_by', 'posted_by'),
            pk=kwargs.get('pk')
        )
        context['purchase'] = purchase
        context['lines'] = purchase.lines.select_related('item', 'unit').order_by('id')
        context['movements'] = StockMovement.objects.filter(
            source_type='PURCHASE',
            source_id=str(purchase.pk)
        ).select_related('item', 'item__base_unit').order_by('id')
        context['page_title'] = f"Receipt #{purchase.supplier_invoice_no}"
        return context


# ==============================================================================
# 4. Supplier Master List and Add Form
# ==============================================================================

class SupplierListView(ProductionBaseMixin, TemplateView):
    """
    Suppliers list with search and add form.
    """
    template_name = 'production/supplier_list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        search_query = self.request.GET.get('q', '').strip()
        qs = Supplier.objects.all().order_by('name')
        if search_query:
            qs = qs.filter(name__icontains=search_query) | qs.filter(gstin__icontains=search_query)
        context['suppliers'] = qs
        context['search_query'] = search_query
        context['page_title'] = "Suppliers"
        return context


class SupplierCreateView(ProductionBaseMixin, View):
    """
    Create a new supplier.
    """
    def post(self, request: HttpRequest) -> HttpResponse:
        if is_accountant(request.user) and not (request.user.is_superuser or request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER, ROLE_PRODUCTION]).exists()):
            raise PermissionDenied("Accountant role is strictly read-only.")

        name = request.POST.get('name', '').strip()
        gstin = request.POST.get('gstin', '').strip().upper()
        state = request.POST.get('state', 'Tamil Nadu').strip()
        phone = request.POST.get('phone', '').strip()
        address = request.POST.get('address', '').strip()

        if not name:
            messages.error(request, "Supplier name is required.")
            return redirect('production_suppliers')

        supplier = Supplier.objects.create(
            name=name,
            gstin=gstin,
            state=state,
            phone=phone,
            address=address,
        )
        messages.success(request, f"Supplier '{supplier.name}' added successfully.")
        return redirect('production_suppliers')


class ProductionPlanningView(ProductionBaseMixin, View):
    """
    MRP production planning view from unfulfilled sales orders.
    Calculates finished goods shortage, batches required (rounded up),
    and exploded BOM material requirements with shortage flags.
    """
    template_name = 'production/planning.html'

    def get(self, request: HttpRequest) -> HttpResponse:
        data = get_production_plan()
        data['page_title'] = "Production Planning from Orders"
        return render(request, self.template_name, data)


class LowStockView(ProductionBaseMixin, View):
    """
    Low-stock alert view showing RAW and PACKAGING items at or below reorder level.
    """
    template_name = 'production/low_stock.html'

    def get(self, request: HttpRequest) -> HttpResponse:
        data = get_low_stock_report()
        data['page_title'] = "Low Stock Alerts"
        return render(request, self.template_name, data)


class BatchExpiryView(ProductionBaseMixin, View):
    """
    FEFO Batch tracking and expiry control view.
    Categorizes batches into Expired, Expiring in 30 Days, and Active Healthy.
    """
    template_name = 'production/batch_expiry.html'

    def get(self, request: HttpRequest) -> HttpResponse:
        data = get_batch_expiry_report()
        data['page_title'] = "Batch Tracking & Expiry"
        return render(request, self.template_name, data)

