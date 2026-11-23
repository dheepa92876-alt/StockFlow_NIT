from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Union
from django.db import transaction
from django.utils import timezone

from core.services import audit
from core.services.units import convert
from inventory.models import StockMovement
from inventory.services.ledger import post_movement, get_weighted_avg_rate
from masters.models import BOM, Item, Unit, BOMProductLink
from production.models import ProductionRun, ProductionRunLine


class ProductionRunResult(dict):
    """
    Structured production run result returned by post_run and edit_posted_run.
    Accessible as dict, attributes, and renderable in the UI.
    """
    def __init__(self, run: ProductionRun, lines_result: List[Dict[str, Any]], yield_info: Dict[str, Any]):
        variances = {l['item_code']: l['variance_percent'] for l in lines_result}
        flags = [l['item_code'] for l in lines_result if l['flagged']]
        super().__init__(
            run=run,
            lines=lines_result,
            yield_info=yield_info,
            variances=variances,
            flags=flags,
            yield_variance=yield_info['yield_variance_percent'],
            yield_flagged=yield_info['yield_flagged'],
        )
        self.run = run
        self.lines = lines_result
        self.yield_info = yield_info
        self.variances = variances
        self.flags = flags
        self.yield_variance = yield_info['yield_variance_percent']
        self.yield_flagged = yield_info['yield_flagged']


def quantize_variance(val: Union[Decimal, float, int, str]) -> Decimal:
    """Quantize variance percentage to 2 decimal places with ROUND_HALF_UP."""
    if val is None:
        return Decimal('0.00')
    return Decimal(str(val)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def get_expected_yield(bom: BOM, product: Item) -> Decimal:
    """
    Resolve expected yield per standard batch for a specific finished product.
    Checks BOMProductLink first, then falls back to bom.expected_yield_packets.
    """
    link = BOMProductLink.objects.filter(bom=bom, product=product).first()
    if link:
        return link.yield_per_batch
    return bom.expected_yield_packets


def create_production_run(
    product: Item,
    bom: BOM,
    batches: Union[Decimal, int, str] = Decimal('1.0000'),
    run_date: Optional[Union[date, str]] = None,
    run_no: Optional[str] = None,
    actual_good_output: Union[Decimal, int, str] = Decimal('0.00'),
    lines_data: Optional[List[Dict[str, Any]]] = None,
    wastage_notes: str = "",
    labour_cost: Decimal = Decimal('0.00'),
    power_gas_cost: Decimal = Decimal('0.00'),
    other_overheads: Decimal = Decimal('0.00'),
    batch_no: str = "",
    user: Any = None,
) -> ProductionRun:
    """
    Create a new ProductionRun in DRAFT status with planned component lines.
    """
    if run_date is None:
        run_date = timezone.now().date()
    elif isinstance(run_date, str):
        run_date = date.fromisoformat(run_date)

    batches_dec = Decimal(str(batches))
    actual_output_dec = Decimal(str(actual_good_output))

    if not run_no:
        timestamp_str = timezone.now().strftime("%Y%m%d%H%M%S")
        run_no = f"PR-{timestamp_str}"

    if not batch_no:
        batch_no = f"LOT-{run_date.strftime('%Y%m%d')}-{product.code}"

    # Calculate expiry date if product has shelf_life_days
    expiry_date = None
    if getattr(product, 'shelf_life_days', None):
        expiry_date = run_date + timedelta(days=product.shelf_life_days)

    expected_output = get_expected_yield(bom, product) * batches_dec

    with transaction.atomic():
        run = ProductionRun.objects.create(
            run_no=run_no,
            product=product,
            bom=bom,
            batches=batches_dec,
            run_date=run_date,
            status='DRAFT',
            expected_output=expected_output,
            actual_good_output=actual_output_dec,
            wastage_notes=wastage_notes,
            labour_cost=labour_cost,
            power_gas_cost=power_gas_cost,
            other_overheads=other_overheads,
            batch_no=batch_no,
            expiry_date=expiry_date,
            created_by=user,
        )

        if lines_data:
            for l_data in lines_data:
                item = l_data['item']
                unit = l_data['unit']
                planned_qty = Decimal(str(l_data.get('planned_qty', l_data.get('issued_qty', '0'))))
                issued_qty = Decimal(str(l_data.get('issued_qty', planned_qty)))

                ProductionRunLine.objects.create(
                    run=run,
                    item=item,
                    planned_qty=planned_qty,
                    issued_qty=issued_qty,
                    unit=unit,
                )
        else:
            # Auto-populate from BOM scaled requirements
            scaled_lines = bom.scale_requirements(batch_count=batches_dec)
            for s_line in scaled_lines:
                ProductionRunLine.objects.create(
                    run=run,
                    item=s_line['item'],
                    planned_qty=s_line['scaled_qty'],
                    issued_qty=s_line['scaled_qty'],
                    unit=s_line['unit'],
                )

        audit.log(user, 'CREATE', run, changes={'run_no': run.run_no, 'product': product.code, 'batches': str(batches_dec)})
        return run


def _build_structured_result(run: ProductionRun) -> ProductionRunResult:
    """Build structured result dict containing lines, variances, flags, and yield."""
    lines_result = []
    for line in run.lines.select_related('item', 'unit').all():
        lines_result.append({
            'line': line,
            'item': line.item,
            'item_code': line.item.code,
            'item_name': line.item.name,
            'planned_qty': line.planned_qty,
            'issued_qty': line.issued_qty,
            'unit': line.unit.code,
            'rate_used': line.rate_used,
            'variance_percent': line.variance_percent,
            'flagged': line.flagged,
        })

    yield_info = {
        'expected_output': run.expected_output,
        'actual_good_output': run.actual_good_output,
        'yield_variance_percent': run.yield_variance_percent,
        'yield_flagged': run.yield_flagged,
    }

    return ProductionRunResult(run=run, lines_result=lines_result, yield_info=yield_info)


def post_run(run: ProductionRun, user: Any = None) -> ProductionRunResult:
    """
    Post a production run:
    - Runs inside transaction.atomic() with row locks (select_for_update).
    - Posts negative PRODUCTION_ISSUE movements for raw materials and packaging actually used.
    - Posts positive PRODUCTION_OUTPUT movement for good finished packets with batch_no and expiry_date.
    - Computes variance % = (actual - planned) / planned x 100 for each line.
    - Computes yield variance % = (actual_output - expected) / expected x 100.
    - Flags lines/yield when abs(variance) exceeds BOM tolerance (default 3%).
    - Stores rate_used on each line.
    - Writes AuditLog.
    - Returns structured result.
    """
    with transaction.atomic():
        locked_run = ProductionRun.objects.select_for_update().get(pk=run.pk)

        if locked_run.status == 'POSTED':
            raise ValueError(f"ProductionRun #{locked_run.run_no} is already posted.")

        # Ensure batch_no and expiry_date
        if not locked_run.batch_no:
            locked_run.batch_no = f"LOT-{locked_run.run_date.strftime('%Y%m%d')}-{locked_run.product.code}"

        if not locked_run.expiry_date and getattr(locked_run.product, 'shelf_life_days', None):
            locked_run.expiry_date = locked_run.run_date + timedelta(days=locked_run.product.shelf_life_days)

        # 1. Compute yield variance % = (actual_good_output - expected_output) / expected_output x 100
        tolerance = locked_run.bom.variance_tolerance_percent
        if locked_run.expected_output > Decimal('0'):
            y_diff = locked_run.actual_good_output - locked_run.expected_output
            locked_run.yield_variance_percent = quantize_variance((y_diff / locked_run.expected_output) * Decimal('100'))
        else:
            locked_run.yield_variance_percent = Decimal('0.00')

        locked_run.yield_flagged = abs(locked_run.yield_variance_percent) > tolerance
        locked_run.save()

        lines = locked_run.lines.select_related('item', 'unit', 'item__base_unit').all()
        if not lines.exists():
            raise ValueError(f"Cannot post production run #{locked_run.run_no} without ingredient lines.")

        total_rm_cost = Decimal('0.00')

        # 2. Process each line: variances, rates, and negative PRODUCTION_ISSUE stock movements
        for line in lines:
            # Line variance % = (issued_qty - planned_qty) / planned_qty x 100
            if line.planned_qty > Decimal('0'):
                diff = line.issued_qty - line.planned_qty
                line.variance_percent = quantize_variance((diff / line.planned_qty) * Decimal('100'))
            else:
                line.variance_percent = Decimal('0.00') if line.issued_qty == Decimal('0') else Decimal('100.00')

            line.flagged = abs(line.variance_percent) > tolerance

            # Valuation rate: weighted average from stock ledger
            rate_per_base = get_weighted_avg_rate(line.item)
            unit_multiplier = convert(Decimal('1'), line.unit, line.item.base_unit, item=line.item)
            rate_per_line_unit = rate_per_base * unit_multiplier
            line.rate_used = rate_per_line_unit
            line.save()

            total_rm_cost += line.issued_qty * rate_per_line_unit

            # Convert issued quantity to base unit
            base_issued_qty = convert(line.issued_qty, line.unit, line.item.base_unit, item=line.item)

            # Post negative PRODUCTION_ISSUE movement
            post_movement(
                item=line.item,
                qty=base_issued_qty,
                movement_type='PRODUCTION_ISSUE',
                source=locked_run,
                rate=rate_per_base,
                user=user,
                source_type='PRODUCTION_RUN',
                source_id=str(locked_run.pk),
                remarks=f"Production issue for run {locked_run.run_no} ({line.item.name})",
            )

        # 3. Post positive PRODUCTION_OUTPUT movement for finished goods
        # Calculate cost per output unit for ledger valuation
        output_rate_per_unit = None
        if locked_run.actual_good_output > Decimal('0'):
            total_prod_cost = total_rm_cost + locked_run.labour_cost + locked_run.power_gas_cost + locked_run.other_overheads
            output_rate_per_unit = total_prod_cost / locked_run.actual_good_output

        # Convert output to finished product's base unit
        output_base_qty = convert(
            locked_run.actual_good_output,
            locked_run.product.display_unit or locked_run.product.base_unit,
            locked_run.product.base_unit,
            item=locked_run.product,
        )

        post_movement(
            item=locked_run.product,
            qty=output_base_qty,
            movement_type='PRODUCTION_OUTPUT',
            source=locked_run,
            rate=output_rate_per_unit,
            batch_no=locked_run.batch_no,
            expiry_date=locked_run.expiry_date,
            user=user,
            source_type='PRODUCTION_RUN',
            source_id=str(locked_run.pk),
            remarks=f"Finished goods output for run {locked_run.run_no}",
        )

        # 4. Mark status POSTED
        locked_run.status = 'POSTED'
        locked_run.posted_at = timezone.now()
        locked_run.posted_by = user
        locked_run.save()

        audit.log(
            user,
            'POST',
            locked_run,
            changes={
                'status': 'POSTED',
                'actual_good_output': str(locked_run.actual_good_output),
                'yield_variance_percent': str(locked_run.yield_variance_percent),
                'yield_flagged': locked_run.yield_flagged,
                'batch_no': locked_run.batch_no,
            }
        )

        return _build_structured_result(locked_run)


def edit_posted_run(
    run: ProductionRun,
    changes: Dict[str, Any],
    user: Any = None,
) -> ProductionRunResult:
    """
    Edit a posted production run:
    - Reverses previously posted movements using ADJUSTMENT movements.
    - Applies changes to run header and lines.
    - Reposts fresh movements and recalculates variances.
    - Writes an entry to AuditLog.
    Rule 7: Production runs are never deleted. Corrections use reversing movements.
    """
    with transaction.atomic():
        locked_run = ProductionRun.objects.select_for_update().get(pk=run.pk)

        if locked_run.status != 'POSTED':
            raise ValueError(f"Run #{locked_run.run_no} is not posted. Only posted runs can be edited via edit_posted_run.")

        # 1. Reverse all previous stock movements for this run
        old_movements = StockMovement.objects.filter(
            source_type='PRODUCTION_RUN',
            source_id=str(locked_run.pk),
        )

        for old_m in old_movements:
            reversal_qty = -old_m.quantity
            post_movement(
                item=old_m.item,
                qty=reversal_qty,
                movement_type='ADJUSTMENT',
                source=locked_run,
                rate=old_m.rate,
                batch_no=old_m.batch_no,
                expiry_date=old_m.expiry_date,
                user=user,
                source_type='PRODUCTION_RUN_REVERSAL',
                source_id=str(locked_run.pk),
                remarks=f"Reversal of movement #{old_m.pk} for run #{locked_run.run_no} edit",
                allow_negative=True,
            )

        # 2. Apply header changes
        for field, value in changes.items():
            if field != 'lines' and hasattr(locked_run, field):
                setattr(locked_run, field, value)

        locked_run.save()

        # 3. Apply line changes if provided
        if 'lines' in changes:
            lines_data = changes['lines']
            locked_run.lines.all().delete()
            for l_data in lines_data:
                item = l_data['item']
                unit = l_data['unit']
                planned_qty = Decimal(str(l_data['planned_qty']))
                issued_qty = Decimal(str(l_data['issued_qty']))
                ProductionRunLine.objects.create(
                    run=locked_run,
                    item=item,
                    planned_qty=planned_qty,
                    issued_qty=issued_qty,
                    unit=unit,
                )

        # Temporarily mark DRAFT to call post_run logic cleanly
        locked_run.status = 'DRAFT'
        locked_run.save()

        # Repost with fresh movements and calculations
        result = post_run(locked_run, user=user)

        audit.log(
            user,
            'EDIT_POSTED',
            locked_run,
            changes={
                'action': 'reversal_and_repost',
                'new_actual_output': str(locked_run.actual_good_output),
                'new_yield_variance': str(locked_run.yield_variance_percent),
            }
        )

        return result
