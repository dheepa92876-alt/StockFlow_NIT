from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Union
from django.db.models import Sum

from core.services.money import quantize_money
from masters.models import Item
from production.models import ProductionRun, ProductionRunLine
from reports.services.helpers import parse_date_filter


def get_production_report(
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
) -> Dict[str, Any]:
    """
    Production Report: Planned vs actual consumption, yield, wastage, and variance flags.
    Derived from posted ProductionRun and ProductionRunLine records.
    """
    df = parse_date_filter(date_from)
    dt = parse_date_filter(date_to)

    runs_qs = ProductionRun.objects.filter(
        status='POSTED'
    ).select_related('product', 'bom', 'created_by').prefetch_related('lines__item', 'lines__unit')

    if df:
        runs_qs = runs_qs.filter(run_date__gte=df)
    if dt:
        runs_qs = runs_qs.filter(run_date__lte=dt)

    runs = list(runs_qs.order_by('run_date', 'id'))

    total_runs = len(runs)
    total_batches = Decimal('0.00')
    total_expected_output = Decimal('0.00')
    total_good_output = Decimal('0.00')
    total_labour_cost = Decimal('0.00')
    total_power_gas_cost = Decimal('0.00')
    total_other_overheads = Decimal('0.00')
    flagged_runs_count = 0
    wastage_entries = []

    # Aggregator for material consumption: item_id -> dict
    materials_agg: Dict[int, Dict[str, Any]] = {}

    for run in runs:
        total_batches += run.batches
        total_expected_output += run.expected_output
        total_good_output += run.actual_good_output
        total_labour_cost += run.labour_cost
        total_power_gas_cost += run.power_gas_cost
        total_other_overheads += run.other_overheads

        if run.yield_flagged:
            flagged_runs_count += 1

        if run.wastage_notes:
            wastage_entries.append({
                'run_no': run.run_no,
                'run_date': run.run_date,
                'product_name': run.product.name,
                'notes': run.wastage_notes,
            })

        for line in run.lines.all():
            item = line.item
            unit_code = line.unit.code
            if item.id not in materials_agg:
                materials_agg[item.id] = {
                    'item': item,
                    'code': item.code,
                    'name': item.name,
                    'unit': unit_code,
                    'planned_qty': Decimal('0.0000'),
                    'issued_qty': Decimal('0.0000'),
                    'flagged_count': 0,
                }
            m_entry = materials_agg[item.id]
            m_entry['planned_qty'] += line.planned_qty
            m_entry['issued_qty'] += line.issued_qty
            if line.flagged:
                m_entry['flagged_count'] += 1

    # Calculate overall yield variance
    if total_expected_output > Decimal('0.00'):
        y_diff = total_good_output - total_expected_output
        overall_yield_variance = (y_diff / total_expected_output) * Decimal('100')
        overall_yield_variance = overall_yield_variance.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    else:
        overall_yield_variance = Decimal('0.00')

    # Material consumption summary rows
    materials_summary = []
    for m in sorted(materials_agg.values(), key=lambda x: x['code']):
        diff = m['issued_qty'] - m['planned_qty']
        if m['planned_qty'] > Decimal('0.0000'):
            pct = (diff / m['planned_qty']) * Decimal('100')
            variance_pct = pct.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        else:
            variance_pct = Decimal('0.00')

        m['variance_percent'] = variance_pct
        m['variance_pct'] = variance_pct
        materials_summary.append(m)

    totals = {
        'total_runs': total_runs,
        'total_batches': total_batches,
        'total_expected_output': total_expected_output,
        'total_good_output': total_good_output,
        'overall_yield_variance': overall_yield_variance,
        'flagged_runs_count': flagged_runs_count,
        'total_labour_cost': quantize_money(total_labour_cost),
        'total_power_gas_cost': quantize_money(total_power_gas_cost),
        'total_other_overheads': quantize_money(total_other_overheads),
        'total_overheads': quantize_money(total_labour_cost + total_power_gas_cost + total_other_overheads),
    }

    return {
        'runs': runs,
        'materials_summary': materials_summary,
        'wastage_entries': wastage_entries,
        'totals': totals,
        'date_from': df,
        'date_to': dt,
    }
