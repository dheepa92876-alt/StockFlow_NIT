from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import json
from typing import Any, Dict, List

from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from core.models import AuditLog
from core.services.money import quantize_money
from core.services.units import convert
from inventory.models import Purchase
from inventory.services import get_balance
from masters.models import Customer, Item
from production.models import ProductionRun, ProductionRunLine
from production.services.costing import run_cost
from reports.services.costing import get_cost_and_margin_report
from sales.models import CreditNote, Invoice, Order, Payment
from sales.services.payment import get_customer_outstanding


def get_owner_dashboard_data() -> Dict[str, Any]:
    """
    Computes real-time data for the Owner/Admin factory operations console.
    Rule 1: Use Decimal for all money and quantities.
    Rule 4: Stock balance is strictly the sum of StockMovement. Real-time.
    """
    today = timezone.now().date()
    month_start = today.replace(day=1)

    # 1. Key Metrics
    today_orders_count = Order.objects.filter(created_at__date=today).count()

    inv_sum = Invoice.objects.filter(
        status='POSTED',
        invoice_date__gte=month_start,
        invoice_date__lte=today
    ).aggregate(total=Sum('grand_total'))['total'] or Decimal('0.00')

    cn_sum = CreditNote.objects.filter(
        date__gte=month_start,
        date__lte=today
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    sales_this_month = quantize_money(inv_sum - cn_sum)

    # Outstanding dues across all customers
    tot_billed = Invoice.objects.filter(status='POSTED').aggregate(total=Sum('grand_total'))['total'] or Decimal('0.00')
    tot_paid = Payment.objects.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    tot_credited = CreditNote.objects.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    outstanding_dues = quantize_money(max(Decimal('0.00'), tot_billed - tot_paid - tot_credited))

    # Average cost per packet from recent completed runs
    recent_posted_runs = list(ProductionRun.objects.filter(status='POSTED').order_by('-run_date', '-id')[:10])
    if recent_posted_runs:
        costs = []
        for r in recent_posted_runs:
            c = run_cost(r)
            if c.cost_per_packet > Decimal('0.00'):
                costs.append(c.cost_per_packet)
        if costs:
            avg_cost_per_packet = quantize_money(sum(costs, Decimal('0.00')) / len(costs))
        else:
            avg_cost_per_packet = Decimal('0.00')
    else:
        # Check standard costing
        cost_rep = get_cost_and_margin_report()
        costs = [p['cost_per_packet'] for p in cost_rep['products'] if p['cost_per_packet'] > Decimal('0.00')]
        avg_cost_per_packet = quantize_money(sum(costs, Decimal('0.00')) / len(costs)) if costs else Decimal('0.00')

    # 2. Stock Level Bars (Raw & Packaging against reorder_level)
    raw_items = Item.objects.filter(type='RAW').select_related('base_unit', 'display_unit').order_by('name')
    stock_bars_raw = []
    for item in raw_items:
        bal_base = get_balance(item)
        bal_disp = convert(bal_base, item.base_unit, item.display_unit, item=item)
        reorder_disp = convert(item.reorder_level, item.base_unit, item.display_unit, item=item)
        is_low = bal_base <= item.reorder_level

        # Calculate visually meaningful percentage for progress bar
        # 100% when balance is >= 2 * reorder_level
        if item.reorder_level > Decimal('0.0000'):
            pct = int((bal_base / (Decimal('2.0') * item.reorder_level)) * 100)
            pct = max(0, min(100, pct))
        else:
            pct = 100 if bal_base > Decimal('0.0000') else 0

        stock_bars_raw.append({
            'item': item,
            'name': item.name,
            'code': item.code,
            'balance_base': bal_base,
            'balance_display': quantize_money(bal_disp),
            'display_unit': item.display_unit.code,
            'reorder_display': quantize_money(reorder_disp),
            'is_low': is_low,
            'percent': pct,
        })

    pkg_items = Item.objects.filter(type='PACKAGING').select_related('base_unit', 'display_unit').order_by('name')
    stock_bars_packaging = []
    for item in pkg_items:
        bal_base = get_balance(item)
        bal_disp = convert(bal_base, item.base_unit, item.display_unit, item=item)
        reorder_disp = convert(item.reorder_level, item.base_unit, item.display_unit, item=item)
        is_low = bal_base <= item.reorder_level

        if item.reorder_level > Decimal('0.0000'):
            pct = int((bal_base / (Decimal('2.0') * item.reorder_level)) * 100)
            pct = max(0, min(100, pct))
        else:
            pct = 100 if bal_base > Decimal('0.0000') else 0

        stock_bars_packaging.append({
            'item': item,
            'name': item.name,
            'code': item.code,
            'balance_base': bal_base,
            'balance_display': quantize_money(bal_disp),
            'display_unit': item.display_unit.code,
            'reorder_display': quantize_money(reorder_disp),
            'is_low': is_low,
            'percent': pct,
        })

    # Finished Goods stock
    finished_items = Item.objects.filter(type='FINISHED').select_related('base_unit', 'display_unit').order_by('name')
    stock_finished = []
    for item in finished_items:
        bal_base = get_balance(item)
        bal_disp = convert(bal_base, item.base_unit, item.display_unit, item=item)
        stock_finished.append({
            'item': item,
            'name': item.name,
            'code': item.code,
            'balance_packets': quantize_money(bal_disp),
            'display_unit': item.display_unit.code,
        })

    # 3. Variance Alerts: recent runs where yield or ingredient variance exceeded tolerance
    variance_alerts = []
    all_recent_runs = ProductionRun.objects.filter(status='POSTED').prefetch_related('lines__item').order_by('-run_date', '-id')[:15]
    for r in all_recent_runs:
        # Check yield variance
        if r.yield_flagged or (r.yield_variance_percent and abs(r.yield_variance_percent) > Decimal('2.00')):
            sign = "+" if r.yield_variance_percent > 0 else ""
            variance_alerts.append({
                'run': r,
                'run_id': r.id,
                'run_no': r.run_no,
                'message': f"Yield {sign}{r.yield_variance_percent:.1f}% on {r.run_no}",
                'type': 'Yield Variance',
                'percent': r.yield_variance_percent,
            })

        # Check line variances
        for line in r.lines.all():
            if line.flagged or (line.variance_percent and abs(line.variance_percent) > Decimal('2.00')):
                sign = "+" if line.variance_percent > 0 else ""
                variance_alerts.append({
                    'run': r,
                    'run_id': r.id,
                    'run_no': r.run_no,
                    'message': f"{line.item.name} {sign}{line.variance_percent:.1f}% on {r.run_no}",
                    'type': 'Ingredient Variance',
                    'percent': line.variance_percent,
                })

    # 4. Recent Activity Feed (Last 10 events: orders, invoices, receipts, runs, payments)
    events = []

    for ord_obj in Order.objects.select_related('customer').order_by('-created_at')[:8]:
        events.append({
            'timestamp': ord_obj.created_at,
            'type': 'ORDER',
            'type_badge': 'Order',
            'badge_class': 'bg-blue-100 text-blue-800',
            'title': f"Order #{ord_obj.order_no} ({ord_obj.customer.name})",
            'subtitle': f"Status: {ord_obj.get_status_display()}",
            'url': reverse('order_detail', args=[ord_obj.id]),
        })

    for inv in Invoice.objects.select_related('customer').order_by('-created_at')[:8]:
        events.append({
            'timestamp': inv.created_at,
            'type': 'INVOICE',
            'type_badge': 'Invoice',
            'badge_class': 'bg-sylvan/20 text-sylvan-dark',
            'title': f"Tax Invoice #{inv.invoice_no}",
            'subtitle': f"Billed to {inv.customer_name} for ₹{inv.grand_total}",
            'url': reverse('invoice_detail', args=[inv.id]),
        })

    for purch in Purchase.objects.select_related('supplier').order_by('-created_at')[:8]:
        events.append({
            'timestamp': purch.created_at,
            'type': 'RECEIPT',
            'type_badge': 'Purchase',
            'badge_class': 'bg-amber-100 text-amber-800',
            'title': f"Goods Receipt #{purch.supplier_invoice_no}",
            'subtitle': f"Supplier: {purch.supplier.name} (₹{purch.total_amount})",
            'url': reverse('purchase_receipt_detail', args=[purch.id]),
        })

    for pr in ProductionRun.objects.select_related('product').order_by('-created_at')[:8]:
        events.append({
            'timestamp': pr.created_at,
            'type': 'PRODUCTION',
            'type_badge': 'Run',
            'badge_class': 'bg-purple-100 text-purple-800',
            'title': f"Production #{pr.run_no}",
            'subtitle': f"{pr.product.name} ({pr.actual_good_output} good pkts)",
            'url': reverse('production_run_detail', args=[pr.id]),
        })

    for pay in Payment.objects.select_related('customer').order_by('-created_at')[:8]:
        events.append({
            'timestamp': pay.created_at,
            'type': 'PAYMENT',
            'type_badge': 'Payment',
            'badge_class': 'bg-emerald-100 text-emerald-800',
            'title': f"Payment Receipt #{pay.id}",
            'subtitle': f"Received ₹{pay.amount} ({pay.get_mode_display()}) from {pay.customer.name}",
            'url': reverse('payments_view'),
        })

    # Sort all by timestamp descending, keep top 10
    events.sort(key=lambda x: x['timestamp'], reverse=True)
    recent_activity = events[:10]

    # 5. Charts using Chart.js
    # a) Sales over time (last 30 days)
    chart_days = 30
    sales_labels = []
    sales_data = []
    for i in range(chart_days - 1, -1, -1):
        day_date = today - timedelta(days=i)
        day_inv = Invoice.objects.filter(
            status='POSTED',
            invoice_date=day_date
        ).aggregate(total=Sum('grand_total'))['total'] or Decimal('0.00')

        day_cn = CreditNote.objects.filter(
            date=day_date
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

        net_day = max(Decimal('0.00'), day_inv - day_cn)
        sales_labels.append(day_date.strftime('%d %b'))
        sales_data.append(net_day)

    # b) Cost vs selling price per product
    costing_data = get_cost_and_margin_report()
    cost_labels = []
    mat_costs = []
    ovh_costs = []
    margins = []
    selling_prices = []

    for p in costing_data['products']:
        cost_labels.append(p['product_name'])
        good_pkts = p.get('total_good_packets') or Decimal('1.00')
        if good_pkts > Decimal('0'):
            mat_pkt = ((p.get('total_material_cost') or Decimal('0.00')) / good_pkts).quantize(Decimal('0.01'))
            ovh_pkt = ((p.get('total_overhead_cost') or Decimal('0.00')) / good_pkts).quantize(Decimal('0.01'))
        else:
            mat_pkt = Decimal('0.00')
            ovh_pkt = Decimal('0.00')
        mat_costs.append(mat_pkt)
        ovh_costs.append(ovh_pkt)
        margins.append(p.get('margin_amount') or Decimal('0.00'))
        selling_prices.append(p.get('selling_price') or Decimal('0.00'))

    return {
        'today_orders_count': today_orders_count,
        'sales_this_month': sales_this_month,
        'outstanding_dues': outstanding_dues,
        'avg_cost_per_packet': avg_cost_per_packet,
        'stock_bars_raw': stock_bars_raw,
        'stock_bars_packaging': stock_bars_packaging,
        'stock_finished': stock_finished,
        'variance_alerts': variance_alerts,
        'recent_activity': recent_activity,
        'sales_chart_labels_json': json.dumps(sales_labels),
        'sales_chart_data_json': json.dumps(sales_data, cls=DjangoJSONEncoder),
        'cost_chart_labels_json': json.dumps(cost_labels),
        'cost_chart_mat_json': json.dumps(mat_costs, cls=DjangoJSONEncoder),
        'cost_chart_ovh_json': json.dumps(ovh_costs, cls=DjangoJSONEncoder),
        'cost_chart_margin_json': json.dumps(margins, cls=DjangoJSONEncoder),
        'cost_chart_sp_json': json.dumps(selling_prices, cls=DjangoJSONEncoder),
    }
