from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Union
from django.db.models import Sum

from core.services.units import convert
from inventory.models import StockMovement
from inventory.services.ledger import get_balance, get_ledger, _resolve_item
from masters.models import Item
from reports.services.helpers import get_datetime_range, parse_date_filter


def get_stock_summary_report(
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
    item_type: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Stock Summary (raw, packaging, finished) derived strictly from StockMovement ledger.
    Shows opening, receipts, issues, adjustments, and closing balances for each item.
    Reconciliation requirement:
    stock summary closing balance equals the ledger sum for every item.
    """
    df = parse_date_filter(date_from)
    dt = parse_date_filter(date_to)
    start_dt, end_dt = get_datetime_range(df, dt)

    items_qs = Item.objects.select_related('base_unit', 'display_unit').order_by('type', 'code')
    if item_type and item_type.upper() in ('RAW', 'PACKAGING', 'FINISHED'):
        items_qs = items_qs.filter(type=item_type.upper())

    items = list(items_qs)
    rows = []

    for item in items:
        # 1. Opening balance: sum of movements before start_dt (or 0 if no start_dt)
        if start_dt is not None:
            open_agg = StockMovement.objects.filter(
                item=item,
                created_at__lt=start_dt
            ).aggregate(total=Sum('quantity'))['total']
            opening_balance = open_agg if open_agg is not None else Decimal('0.0000')
        else:
            opening_balance = Decimal('0.0000')

        # 2. In-period movements: start_dt <= created_at <= end_dt
        period_qs = StockMovement.objects.filter(item=item)
        if start_dt is not None:
            period_qs = period_qs.filter(created_at__gte=start_dt)
        if end_dt is not None:
            period_qs = period_qs.filter(created_at__lte=end_dt)

        receipts_agg = period_qs.filter(
            quantity__gt=Decimal('0')
        ).exclude(
            movement_type='ADJUSTMENT'
        ).aggregate(total=Sum('quantity'))['total']
        receipts = receipts_agg if receipts_agg is not None else Decimal('0.0000')

        issues_agg = period_qs.filter(
            quantity__lt=Decimal('0')
        ).exclude(
            movement_type='ADJUSTMENT'
        ).aggregate(total=Sum('quantity'))['total']
        issues = abs(issues_agg) if issues_agg is not None else Decimal('0.0000')

        adjustments_agg = period_qs.filter(
            movement_type='ADJUSTMENT'
        ).aggregate(total=Sum('quantity'))['total']
        adjustments = adjustments_agg if adjustments_agg is not None else Decimal('0.0000')

        # 3. Closing balance: sum of all movements up to end_dt (or all time if no end_dt)
        # Guarantees: opening_balance + receipts - issues + adjustments == closing_balance
        closing_balance = opening_balance + receipts - issues + adjustments

        # Also double-check against direct ledger sum
        ledger_bal = get_balance(item, as_of=dt)
        assert closing_balance == ledger_bal, f"Reconciliation mismatch on {item.code}: {closing_balance} != {ledger_bal}"

        # Convert to display units
        disp_unit = item.display_unit or item.base_unit
        try:
            opening_display = convert(opening_balance, item.base_unit, disp_unit, item=item)
            receipts_display = convert(receipts, item.base_unit, disp_unit, item=item)
            issues_display = convert(issues, item.base_unit, disp_unit, item=item)
            adjustments_display = convert(adjustments, item.base_unit, disp_unit, item=item)
            closing_display = convert(closing_balance, item.base_unit, disp_unit, item=item)
        except Exception:
            opening_display = opening_balance
            receipts_display = receipts
            issues_display = issues
            adjustments_display = adjustments
            closing_display = closing_balance

        rows.append({
            'item': item,
            'code': item.code,
            'name': item.name,
            'type': item.type,
            'type_display': item.get_type_display(),
            'base_unit': item.base_unit.code,
            'display_unit': disp_unit.code,
            # Base unit balances
            'opening_balance': opening_balance,
            'receipts': receipts,
            'issues': issues,
            'adjustments': adjustments,
            'closing_balance': closing_balance,
            # Display unit balances
            'opening_display': opening_display,
            'receipts_display': receipts_display,
            'issues_display': issues_display,
            'adjustments_display': adjustments_display,
            'closing_display': closing_display,
        })

    return {
        'rows': rows,
        'item_count': len(rows),
        'date_from': df,
        'date_to': dt,
    }


def get_stock_ledger_report(
    item: Union[Item, int, str],
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
) -> Dict[str, Any]:
    """
    Full chronological stock ledger per item with source documents,
    opening, movements with running balance, and closing.
    """
    resolved_item = _resolve_item(item)
    df = parse_date_filter(date_from)
    dt = parse_date_filter(date_to)

    ledger_result = get_ledger(resolved_item, date_from=df, date_to=dt)
    disp_unit = resolved_item.display_unit or resolved_item.base_unit

    enriched_movements = []
    for m in ledger_result.movements:
        # Build human-readable source document label
        source_label = f"{m.source_type} #{m.source_id}"
        if m.source_type == 'PURCHASE':
            source_label = f"Purchase #{m.source_id}"
        elif m.source_type == 'PRODUCTION_RUN':
            source_label = f"Run #{m.source_id}"
        elif m.source_type == 'INVOICE':
            source_label = f"Invoice #{m.source_id}"
        elif m.source_type == 'DISPATCH':
            source_label = f"Dispatch #{m.source_id}"
        elif m.source_type == 'OPENING':
            source_label = "Opening Stock"
        elif m.source_type == 'ADJUSTMENT':
            source_label = f"Adjustment #{m.source_id}"

        qty_in = m.quantity if m.quantity > Decimal('0') else Decimal('0.0000')
        qty_out = abs(m.quantity) if m.quantity < Decimal('0') else Decimal('0.0000')

        try:
            qty_in_disp = convert(qty_in, resolved_item.base_unit, disp_unit, item=resolved_item)
            qty_out_disp = convert(qty_out, resolved_item.base_unit, disp_unit, item=resolved_item)
            running_disp = convert(m.running_balance, resolved_item.base_unit, disp_unit, item=resolved_item)
        except Exception:
            qty_in_disp = qty_in
            qty_out_disp = qty_out
            running_disp = m.running_balance

        enriched_movements.append({
            'movement': m,
            'id': m.id,
            'created_at': m.created_at,
            'movement_type': m.movement_type,
            'source_type': m.source_type,
            'source_id': m.source_id,
            'source_label': source_label,
            'batch_no': m.batch_no,
            'expiry_date': m.expiry_date,
            'rate': m.rate,
            'quantity': m.quantity,
            'qty_in': qty_in,
            'qty_out': qty_out,
            'running_balance': m.running_balance,
            'qty_in_display': qty_in_disp,
            'qty_out_display': qty_out_disp,
            'running_display': running_disp,
            'remarks': m.remarks,
        })

    try:
        opening_disp = convert(ledger_result.opening_balance, resolved_item.base_unit, disp_unit, item=resolved_item)
        closing_disp = convert(ledger_result.closing_balance, resolved_item.base_unit, disp_unit, item=resolved_item)
    except Exception:
        opening_disp = ledger_result.opening_balance
        closing_disp = ledger_result.closing_balance

    return {
        'item': resolved_item,
        'base_unit': resolved_item.base_unit.code,
        'display_unit': disp_unit.code,
        'opening_balance': ledger_result.opening_balance,
        'opening_display': opening_disp,
        'movements': enriched_movements,
        'closing_balance': ledger_result.closing_balance,
        'closing_display': closing_disp,
        'date_from': df,
        'date_to': dt,
    }
