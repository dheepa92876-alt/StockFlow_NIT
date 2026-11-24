from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Any, Dict, List, Optional

from django.db.models import Sum, Min, F
from django.urls import reverse
from django.utils import timezone

from core.services.money import quantize_money
from core.services.units import convert
from inventory.models import StockMovement
from inventory.services import get_balance, get_batch_balances
from masters.models import BOM, Item
from production.models import ProductionRun
from sales.models import Order, OrderLine, DispatchLine


def get_production_plan() -> Dict[str, Any]:
    """
    Production planning from pending orders (SUBMITTED, APPROVED, INVOICED not yet dispatched).
    Rule 1: Use Decimal for ALL money and quantities.
    Rule 4: Stock balance is strictly the SUM of StockMovement. Real-time.
    
    1. Demand: Computes total finished goods demand by product from pending orders.
    2. Shortage: Subtracts available finished goods stock to find shortage.
    3. Batches: Converts shortage into whole batches (rounding UP using BOM yield).
    4. Explodes through BOM: Calculates raw and packaging materials needed vs available stock.
    5. Flags material shortfalls with exact deficit and friendly summary.
    """
    # 1. Collect pending (unfulfilled / undispatched) orders
    pending_orders = (
        Order.objects.filter(status__in=['SUBMITTED', 'APPROVED', 'INVOICED'])
        .exclude(status='DISPATCHED')
        .select_related('customer')
        .prefetch_related('lines__item')
    )

    product_demands: Dict[Item, Decimal] = {}

    for order in pending_orders:
        for line in order.lines.all():
            product = line.item
            if product.type != 'FINISHED':
                continue
            demanded = line.approved_qty if (line.approved_qty and line.approved_qty > Decimal('0.00')) else line.ordered_qty
            
            # Subtract any quantity of this order line already dispatched
            dispatched_agg = (
                DispatchLine.objects.filter(dispatch__invoice__order=order, item=product)
                .aggregate(total=Sum('quantity'))['total'] or Decimal('0.00')
            )
            net_demand = max(Decimal('0.00'), demanded - dispatched_agg)
            product_demands[product] = product_demands.get(product, Decimal('0.00')) + net_demand

    # If no pending demand from orders, still inspect finished goods with shortage against zero or custom demand
    all_finished_goods = Item.objects.filter(type='FINISHED').select_related('base_unit', 'display_unit').order_by('name')
    plans = []
    total_shortage_items = 0

    for product in all_finished_goods:
        demand = product_demands.get(product, Decimal('0.00'))
        available_stock = get_balance(product)  # in base units / packets
        shortage = max(Decimal('0.00'), demand - available_stock)

        # Look up BOM
        bom = product.boms.filter(is_active=True).first()
        if not bom:
            link = product.bom_links.select_related('bom').filter(bom__is_active=True).first()
            if link:
                bom = link.bom

        if not bom:
            continue

        bom_yield = bom.expected_yield_packets or Decimal('200.00')
        if shortage > Decimal('0.00'):
            # Rounding UP to whole batches using the BOM yield
            # ceil(shortage / bom_yield)
            batches_needed = int(math.ceil(float(shortage) / float(bom_yield)))
            total_shortage_items += 1
        else:
            batches_needed = 0

        planned_output = Decimal(batches_needed) * bom_yield

        # Explode through BOM lines
        materials = []
        ingredient_phrases = []
        has_material_shortfall = False

        for bom_line in bom.lines.select_related('item', 'unit', 'item__base_unit', 'item__display_unit').all():
            mat = bom_line.item
            # Convert bom_line.qty_per_batch from bom_line.unit to mat.base_unit
            qty_per_batch_base = convert(bom_line.qty_per_batch, bom_line.unit, mat.base_unit, item=mat)
            needed_base = qty_per_batch_base * Decimal(batches_needed)
            available_base = get_balance(mat)
            shortfall_base = max(Decimal('0.00'), needed_base - available_base)
            is_short = available_base < needed_base

            if is_short and batches_needed > 0:
                has_material_shortfall = True

            # Convert to display unit
            needed_disp = convert(needed_base, mat.base_unit, mat.display_unit, item=mat)
            avail_disp = convert(available_base, mat.base_unit, mat.display_unit, item=mat)
            deficit_disp = convert(shortfall_base, mat.base_unit, mat.display_unit, item=mat)

            raw_code = mat.display_unit.code
            disp_unit_code = 'L' if raw_code.lower() in ('l', 'litre') else raw_code

            def _clean_num(d: Decimal) -> str:
                s = f"{d:.4f}".rstrip('0').rstrip('.')
                return s if s else "0"

            if is_short and batches_needed > 0:
                status_phrase = f"SHORT by {_clean_num(deficit_disp)} {disp_unit_code}"
            else:
                status_phrase = "OK"

            materials.append({
                'item': mat,
                'name': mat.name,
                'code': mat.code,
                'needed_base': needed_base,
                'available_base': available_base,
                'deficit_base': shortfall_base,
                'needed_display': needed_disp,
                'available_display': avail_disp,
                'deficit_display': deficit_disp,
                'display_unit': disp_unit_code,
                'is_short': is_short and (batches_needed > 0),
                'status_phrase': status_phrase,
            })

            ingredient_phrases.append(
                f"{mat.name} needed: {_clean_num(needed_disp)} {disp_unit_code}, available: {_clean_num(avail_disp)} {disp_unit_code} ({status_phrase})"
            )

        # Build summary sentence:
        # "To fulfil pending orders, make 2 batches of Murukku 200 g. Flour needed: 80 kg, available: 120 kg (OK). Oil needed: 20 L, available: 19.5 L (SHORT by 0.5 L)."
        if batches_needed > 0:
            summary_message = (
                f"To fulfil pending orders, make {batches_needed} batch{'es' if batches_needed != 1 else ''} of {product.name}. "
                + ". ".join(ingredient_phrases) + "."
            )
        else:
            summary_message = f"Stock is sufficient for {product.name}. No production batches required."

        create_run_url = reverse('production_run_new') + f"?product={product.id}&batches={max(1, batches_needed)}"

        plans.append({
            'product': product,
            'product_name': product.name,
            'product_code': product.code,
            'demand_pkts': demand,
            'available_stock': available_stock,
            'shortage': shortage,
            'batches_needed': batches_needed,
            'bom_yield': bom_yield,
            'planned_output': planned_output,
            'materials': materials,
            'has_material_shortfall': has_material_shortfall,
            'summary_message': summary_message,
            'create_run_url': create_run_url,
        })

    return {
        'plans': plans,
        'total_shortage_items': total_shortage_items,
        'pending_orders_count': pending_orders.count(),
    }


def get_low_stock_report() -> Dict[str, Any]:
    """
    Returns every raw material and packaging material at or below reorder level.
    Rule 4: Strictly based on live sum of StockMovement.
    """
    items = Item.objects.filter(type__in=['RAW', 'PACKAGING']).select_related('base_unit', 'display_unit').order_by('type', 'name')
    low_items = []

    for item in items:
        bal_base = get_balance(item)
        if bal_base <= item.reorder_level:
            target_stock = Decimal('2.0') * item.reorder_level
            suggested_purchase_base = max(Decimal('0.0000'), target_stock - bal_base)

            bal_disp = convert(bal_base, item.base_unit, item.display_unit, item=item)
            reorder_disp = convert(item.reorder_level, item.base_unit, item.display_unit, item=item)
            suggested_disp = convert(suggested_purchase_base, item.base_unit, item.display_unit, item=item)

            low_items.append({
                'item': item,
                'name': item.name,
                'code': item.code,
                'type': item.get_type_display(),
                'balance_base': bal_base,
                'balance_display': quantize_money(bal_disp),
                'reorder_base': item.reorder_level,
                'reorder_display': quantize_money(reorder_disp),
                'suggested_purchase_base': suggested_purchase_base,
                'suggested_purchase_display': quantize_money(suggested_disp),
                'display_unit': item.display_unit.code,
                'create_purchase_url': reverse('purchase_receipt_new') + f"?item={item.id}&qty={quantize_money(suggested_disp)}",
            })

    return {
        'low_stock_items': low_items,
        'low_stock_count': len(low_items),
    }


def get_batch_expiry_report(as_of: Optional[date] = None) -> Dict[str, Any]:
    """
    Batch tracking and expiry analysis.
    - Expired batches: balance > 0 and expiry_date < today
    - Expiring soon batches: balance > 0 and today <= expiry_date <= today + 30 days
    - Active batches: all batches with balance > 0
    """
    today = as_of or timezone.now().date()
    window_30_days = today + timedelta(days=30)

    # All items with tracked batches
    items = Item.objects.filter(track_batches=True).select_related('base_unit', 'display_unit').order_by('name')

    expired_batches = []
    expiring_soon_batches = []
    active_batches = []

    for item in items:
        batches = get_batch_balances(item)
        for b in batches:
            bal_base = b['balance']
            if bal_base <= Decimal('0.0000'):
                continue

            expiry = b['expiry_date']
            bal_disp = convert(bal_base, item.base_unit, item.display_unit, item=item)

            entry = {
                'item': item,
                'name': item.name,
                'code': item.code,
                'item_type': item.get_type_display(),
                'batch_no': b['batch_no'],
                'balance_base': bal_base,
                'balance_display': quantize_money(bal_disp),
                'display_unit': item.display_unit.code,
                'expiry_date': expiry,
            }

            if expiry is not None:
                days_diff = (expiry - today).days
                entry['days_left'] = days_diff

                if days_diff < 0:
                    entry['status'] = 'EXPIRED'
                    entry['days_ago'] = abs(days_diff)
                    expired_batches.append(entry)
                elif 0 <= days_diff <= 30:
                    entry['status'] = 'EXPIRING_SOON'
                    expiring_soon_batches.append(entry)
                else:
                    entry['status'] = 'HEALTHY'
                    active_batches.append(entry)
            else:
                entry['status'] = 'NO_EXPIRY'
                entry['days_left'] = 9999
                active_batches.append(entry)

    # Sort expired batches by most expired first
    expired_batches.sort(key=lambda x: x.get('expiry_date') or today)
    # Sort expiring soon by closest expiry first
    expiring_soon_batches.sort(key=lambda x: x.get('expiry_date') or window_30_days)

    return {
        'expired_batches': expired_batches,
        'expired_count': len(expired_batches),
        'expiring_soon_batches': expiring_soon_batches,
        'expiring_soon_count': len(expiring_soon_batches),
        'active_batches': active_batches,
        'active_count': len(active_batches),
        'today': today,
    }
