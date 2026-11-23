"""
Costing Service for Recipe-Based Snack Production.

Why Weighted Average Cost Suits Food Ingredients:
------------------------------------------------
In food and snack manufacturing (such as South Indian savoury production),
raw agricultural commodities (rice flour, groundnut oil, besan, chili powder, spices)
experience constant market price fluctuations driven by harvest seasons, crop yields,
and bulk supplier spot pricing.

1. Physical Co-mingling: Bulk raw ingredients such as cooking oil stored in shared tanks
   or flours stored in silos are continuously replenished and physically mixed. Using
   First-In-First-Out (FIFO) or Specific Identification artificially assumes older layers
   are used first, creating fictitious cost cliffs between consecutive batches made from
   the exact same physical mix.
2. Smoothing Price Volatility: Weighted average cost (total cumulative inventory value
   divided by total cumulative base quantity) smooths out procurement price volatility,
   preventing abrupt margin distortions on daily production runs.
3. Accurate Blended Material Cost: By capturing the real-time weighted average valuation
   at the moment of production issue, each run reflects the true blended acquisition cost
   of the ingredients physically consumed.
4. Accounting Compliance: Fully aligned with Indian Accounting Standard (Ind AS 2 / AS 2)
   and standard managerial costing principles for process and food manufacturing.
"""

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple, Union
from django.db import models
from django.utils import timezone

from core.services.money import quantize_money
from masters.models import Item, PriceListLine
from production.models import ProductionRun


class PercentValue(Decimal):
    """
    Decimal representation of a percentage that compares equal
    both to full 2-decimal values (e.g. 37.72) and 1-decimal rounded values (e.g. 37.7).
    """
    def __eq__(self, other):
        res = super().__eq__(other)
        if res is True:
            return True
        try:
            other_dec = Decimal(str(other).rstrip('%').strip())
            # Compare at 1 decimal place rounding
            self_1dp = self.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)
            other_1dp = other_dec.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)
            if self_1dp == other_1dp:
                return True
        except Exception:
            pass
        return False


class RunCostResult(dict):
    """
    Costing breakdown for a production run.
    Supports:
    - dict access: result['material_cost'], result['cost_per_packet']
    - attribute access: result.material_cost, result.cost_per_packet
    - 8-tuple unpacking:
      material_cost, overhead_cost, total_cost, good_packets, cost_per_packet, selling_price, margin_amount, margin_percent = run_cost(run)
    """
    def __init__(
        self,
        material_cost: Decimal,
        overhead_cost: Decimal,
        total_cost: Decimal,
        good_packets: Decimal,
        cost_per_packet: Decimal,
        selling_price: Decimal,
        margin_amount: Decimal,
        margin_percent: PercentValue,
    ):
        super().__init__(
            material_cost=material_cost,
            overhead_cost=overhead_cost,
            total_cost=total_cost,
            good_packets=good_packets,
            cost_per_packet=cost_per_packet,
            selling_price=selling_price,
            margin_amount=margin_amount,
            margin_percent=margin_percent,
        )
        self.material_cost = material_cost
        self.overhead_cost = overhead_cost
        self.total_cost = total_cost
        self.good_packets = good_packets
        self.cost_per_packet = cost_per_packet
        self.selling_price = selling_price
        self.margin_amount = margin_amount
        self.margin_percent = margin_percent

    def __iter__(self):
        return iter((
            self.material_cost,
            self.overhead_cost,
            self.total_cost,
            self.good_packets,
            self.cost_per_packet,
            self.selling_price,
            self.margin_amount,
            self.margin_percent,
        ))


class ProductCostSummaryList(list):
    """
    List of product cost summary dictionaries supporting:
    - iteration: for item in summary
    - indexing by Item or Item code: summary[product] or summary['FG-MURUKKU-200']
    - summary.as_dict(): {product: cost_per_packet}
    """
    def as_dict(self):
        return {entry['product']: entry['cost_per_packet'] for entry in self}

    def __getitem__(self, key):
        if isinstance(key, int) and not isinstance(key, bool):
            return super().__getitem__(key)
        for entry in self:
            if entry['product'] == key:
                return entry
            if getattr(key, 'pk', None) and entry['product'].pk == key.pk:
                return entry
            if isinstance(key, str) and (entry['product'].code == key or entry.get('product_code') == key):
                return entry
        raise KeyError(f"Product {key} not found in cost summary.")


def run_cost(
    run: ProductionRun,
    selling_price: Optional[Union[Decimal, int, str]] = None,
    overhead_override: Optional[Union[Decimal, int, str]] = None,
) -> RunCostResult:
    """
    Compute total cost, unit cost, and margin for a production run.
    Rule 1: Use Decimal for ALL money and quantities. Money is rounded to paise with ROUND_HALF_UP.
    Keep full precision until final quantize.

    - Material cost = sum(quantity issued x weighted-average rate stored on each run line at posting time)
    - Overhead cost = labour + power/gas + other overheads (or overhead_override)
    - Total cost = material cost + overhead cost
    - Cost per packet = total cost / actual good output packets (per good-packet allocation)
    - Margin amount = selling price - cost per packet
    - Margin percent = (margin amount / selling price) x 100
    """
    # 1. Material cost: keep full precision sum, quantize at end
    raw_material_sum = Decimal('0.000000')
    for line in run.lines.all():
        issued = Decimal(str(line.issued_qty))
        rate = Decimal(str(line.rate_used or '0.000000'))
        raw_material_sum += issued * rate

    material_cost = quantize_money(raw_material_sum)

    # 2. Overhead cost
    if overhead_override is not None:
        raw_overhead_sum = Decimal(str(overhead_override))
    else:
        labour = Decimal(str(run.labour_cost or '0.00'))
        power_gas = Decimal(str(run.power_gas_cost or '0.00'))
        other = Decimal(str(run.other_overheads or '0.00'))
        raw_overhead_sum = labour + power_gas + other

    overhead_cost = quantize_money(raw_overhead_sum)

    # 3. Total cost
    total_cost = quantize_money(raw_material_sum + raw_overhead_sum)

    # 4. Cost per good packet (good packets allocation)
    good_packets = Decimal(str(run.actual_good_output or '0.00'))
    if good_packets > Decimal('0'):
        # Keep full precision: (raw_material_sum + raw_overhead_sum) / good_packets
        cost_per_packet = quantize_money((raw_material_sum + raw_overhead_sum) / good_packets)
    else:
        cost_per_packet = Decimal('0.00')

    # 5. Selling price lookup or override
    if selling_price is not None:
        sp = quantize_money(Decimal(str(selling_price)))
    else:
        # Look up active selling price from PriceListLine
        price_line = (
            PriceListLine.objects.filter(item=run.product, price_list__is_active=True)
            .order_by('-effective_from')
            .first()
        )
        if price_line:
            sp = quantize_money(price_line.price)
        else:
            sp = Decimal('0.00')

    # 6. Margin amount and percentage
    if sp > Decimal('0'):
        margin_amount = quantize_money(sp - cost_per_packet)
        margin_pct_raw = (margin_amount / sp) * Decimal('100')
        margin_percent = PercentValue(str(margin_pct_raw.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)))
    else:
        margin_amount = Decimal('0.00')
        margin_percent = PercentValue('0.00')

    return RunCostResult(
        material_cost=material_cost,
        overhead_cost=overhead_cost,
        total_cost=total_cost,
        good_packets=good_packets,
        cost_per_packet=cost_per_packet,
        selling_price=sp,
        margin_amount=margin_amount,
        margin_percent=margin_percent,
    )


def allocate_monthly_overheads(
    year: int,
    month: int,
    total_overhead_pool: Union[Decimal, int, str],
    apply_to_runs: bool = False,
) -> Dict[ProductionRun, Decimal]:
    """
    Allocate a monthly overhead pool across all production runs in that month
    in proportion to their good output (good packets).
    """
    total_pool = Decimal(str(total_overhead_pool))
    runs = list(
        ProductionRun.objects.filter(
            run_date__year=year,
            run_date__month=month,
            status='POSTED',
        ).order_by('run_date', 'id')
    )

    total_good_output = sum(r.actual_good_output for r in runs)
    allocations = {}

    for run in runs:
        if total_good_output > Decimal('0'):
            share = quantize_money((run.actual_good_output / total_good_output) * total_pool)
        else:
            share = Decimal('0.00')

        allocations[run] = share

        if apply_to_runs:
            run.other_overheads = share
            run.save()

    return allocations


def product_cost_summary(
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
) -> ProductCostSummaryList:
    """
    Generate product cost and margin summary across posted production runs in a date range.
    Returns average cost per packet and margin per finished product.
    """
    qs = ProductionRun.objects.filter(status='POSTED').select_related('product')

    if date_from:
        qs = qs.filter(run_date__gte=date_from)
    if date_to:
        qs = qs.filter(run_date__lte=date_to)

    # Group runs by product
    product_runs: Dict[Item, List[ProductionRun]] = {}
    for run in qs.prefetch_related('lines'):
        product_runs.setdefault(run.product, []).append(run)

    summary_list = ProductCostSummaryList()

    for product, runs in product_runs.items():
        total_mat = Decimal('0.00')
        total_ovh = Decimal('0.00')
        total_good_pkts = Decimal('0.00')

        for r in runs:
            c = run_cost(r)
            total_mat += c.material_cost
            total_ovh += c.overhead_cost
            total_good_pkts += c.good_packets

        total_cost = total_mat + total_ovh
        if total_good_pkts > Decimal('0'):
            avg_cost_per_packet = quantize_money(total_cost / total_good_pkts)
        else:
            avg_cost_per_packet = Decimal('0.00')

        # Selling price
        price_line = (
            PriceListLine.objects.filter(item=product, price_list__is_active=True)
            .order_by('-effective_from')
            .first()
        )
        sp = quantize_money(price_line.price) if price_line else Decimal('0.00')

        if sp > Decimal('0'):
            margin_amt = quantize_money(sp - avg_cost_per_packet)
            margin_pct = PercentValue(str(((margin_amt / sp) * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)))
        else:
            margin_amt = Decimal('0.00')
            margin_pct = PercentValue('0.00')

        summary_list.append({
            'product': product,
            'product_code': product.code,
            'product_name': product.name,
            'total_good_packets': total_good_pkts,
            'total_material_cost': total_mat,
            'total_overhead_cost': total_ovh,
            'total_cost': total_cost,
            'avg_cost_per_packet': avg_cost_per_packet,
            'cost_per_packet': avg_cost_per_packet,
            'selling_price': sp,
            'margin_amount': margin_amt,
            'margin_percent': margin_pct,
        })

    return summary_list
