from datetime import date, datetime, time
from decimal import Decimal
from django.db import models, transaction
from django.db.models import Sum, Min, F
from django.utils import timezone

from masters.models import Item
from inventory.models import StockMovement


class InsufficientStockError(ValueError):
    """Raised when an operation would cause inventory to drop below zero for RAW or PACKAGING."""
    pass


class LedgerResult(dict):
    """
    Result container for get_ledger that supports dict access,
    attribute access, and 3-tuple unpacking:
    opening, movements, closing = get_ledger(...)
    """
    def __init__(self, opening_balance, movements, closing_balance):
        super().__init__(
            opening_balance=opening_balance,
            movements=movements,
            closing_balance=closing_balance,
        )
        self.opening_balance = opening_balance
        self.movements = movements
        self.closing_balance = closing_balance

    def __iter__(self):
        return iter((self.opening_balance, self.movements, self.closing_balance))


class BalanceList(list):
    """
    List of item balance dictionaries supporting:
    - iteration over list of dicts [{'item': item, 'balance': bal, ...}]
    - indexing by item instance: balances[item] -> Decimal
    - indexing by item code: balances['SKU001'] -> Decimal
    - balances.as_dict() -> {item: balance}
    """
    def as_dict(self):
        return {entry['item']: entry['balance'] for entry in self}

    def __getitem__(self, key):
        if isinstance(key, int) and not isinstance(key, bool):
            return super().__getitem__(key)
        for entry in self:
            if entry['item'] == key:
                return entry['balance']
            if getattr(key, 'pk', None) and entry['item'].pk == key.pk:
                return entry['balance']
            if isinstance(key, str) and (entry['item'].code == key or entry.get('code') == key):
                return entry['balance']
        raise KeyError(f"Item {key} not found in balances.")


def _resolve_item(item):
    """Resolve item object if an ID or SKU string is passed."""
    if isinstance(item, Item):
        return item
    if isinstance(item, int):
        return Item.objects.get(pk=item)
    if isinstance(item, str):
        return Item.objects.get(code=item)
    return item


def _extract_source(source, source_type=None, source_id=None):
    """
    Extract source_type and source_id from source parameter or kwargs.
    Supports Model instances, tuples/lists (type, id), dicts, and strings.
    """
    if source_type and source_id:
        return str(source_type), str(source_id)

    if source is None:
        return str(source_type or 'MANUAL'), str(source_id or '0')

    if hasattr(source, '_meta'):
        st = source._meta.model_name.upper()
        si = str(source.pk)
        return st, si

    if isinstance(source, (list, tuple)) and len(source) >= 2:
        return str(source[0]), str(source[1])

    if isinstance(source, dict):
        st = str(source.get('source_type') or source.get('type') or 'MANUAL')
        si = str(source.get('source_id') or source.get('id') or '0')
        return st, si

    if isinstance(source, str):
        if ':' in source:
            st, si = source.split(':', 1)
            return st.strip(), si.strip()
        return source.strip(), str(source_id or source.strip())

    return str(source), str(source_id or '0')


def post_movement(
    item,
    qty,
    movement_type,
    source=None,
    rate=None,
    batch_no=None,
    expiry_date=None,
    user=None,
    allow_negative=False,
    source_type=None,
    source_id=None,
    remarks="",
):
    """
    Post a new stock movement to the ledger.
    Rule 1: Use Decimal for ALL money and quantities. Never float.
    Rule 2: Store stock quantities in base units (g, ml, piece).
    Rule 3: Balance is always SUM of StockMovement ledger.
    Rule 4: Stock is real-time: posted movement immediately reflects.
    Rule 5: Stock checks that lead to approval, dispatch or issue must lock rows
            (select_for_update inside transaction.atomic) so two users cannot use the same stock.
    Rule 8: Every stock movement stores its source document (type and id).

    Signs quantity appropriately:
    - Outward movements (PRODUCTION_ISSUE, DISPATCH, WASTAGE) are negative.
    - Inward movements (OPENING, PURCHASE, PRODUCTION_OUTPUT) are positive.
    - RETURN and ADJUSTMENT preserve their provided sign.
    """
    item = _resolve_item(item)
    decimal_qty = Decimal(str(qty))

    # Determine signed quantity
    if movement_type in ('PRODUCTION_ISSUE', 'DISPATCH', 'WASTAGE'):
        signed_qty = -abs(decimal_qty)
    elif movement_type in ('OPENING', 'PURCHASE', 'PRODUCTION_OUTPUT'):
        signed_qty = abs(decimal_qty)
    else:
        # RETURN, ADJUSTMENT
        signed_qty = decimal_qty

    decimal_rate = Decimal(str(rate)) if rate is not None else None
    resolved_source_type, resolved_source_id = _extract_source(source, source_type, source_id)

    with transaction.atomic():
        # Lock item row with select_for_update to prevent concurrent overspending
        locked_item = Item.objects.select_for_update().get(pk=item.pk)

        current_balance = get_balance(locked_item)
        new_balance = current_balance + signed_qty

        # Negative stock check for RAW and PACKAGING
        if locked_item.type in ('RAW', 'PACKAGING') and new_balance < Decimal('0'):
            if not allow_negative:
                raise InsufficientStockError(
                    f"Insufficient stock for {locked_item.name} ({locked_item.code}). "
                    f"Current balance: {current_balance}, attempted change: {signed_qty}, "
                    f"resulting balance would be: {new_balance}."
                )

        movement = StockMovement.objects.create(
            item=locked_item,
            quantity=signed_qty,
            movement_type=movement_type,
            rate=decimal_rate,
            source_type=resolved_source_type,
            source_id=resolved_source_id,
            batch_no=batch_no,
            expiry_date=expiry_date,
            created_by=user,
            remarks=remarks,
        )

        return movement


def get_balance(item, as_of=None) -> Decimal:
    """
    Get current stock balance for an item in base units.
    Rule 3: Balance is always the SUM of the StockMovement ledger. Never stored or cached.
    Rule 4: Real-time.
    """
    item = _resolve_item(item)
    qs = StockMovement.objects.filter(item=item)

    if as_of is not None:
        if isinstance(as_of, datetime):
            target_dt = as_of
        elif isinstance(as_of, date):
            naive_dt = datetime.combine(as_of, time.max)
            target_dt = timezone.make_aware(naive_dt) if timezone.is_naive(naive_dt) else naive_dt
        else:
            target_dt = as_of
        qs = qs.filter(created_at__lte=target_dt)

    total = qs.aggregate(total=Sum('quantity'))['total']
    return total if total is not None else Decimal('0.0000')


def get_batch_balances(item, include_zero=False):
    """
    Get stock balance per batch with expiry date,
    ordered by earliest expiry first (nulls last).
    """
    item = _resolve_item(item)
    qs = (
        StockMovement.objects.filter(item=item)
        .exclude(batch_no__isnull=True)
        .exclude(batch_no='')
        .values('batch_no')
        .annotate(
            balance=Sum('quantity'),
            expiry_date=Min('expiry_date'),
        )
    )

    if not include_zero:
        qs = qs.filter(balance__gt=Decimal('0'))

    # Order by earliest expiry first, nulls last
    qs = qs.order_by(F('expiry_date').asc(nulls_last=True), 'batch_no')

    batch_list = []
    for row in qs:
        batch_list.append({
            'batch_no': row['batch_no'],
            'balance': row['balance'],
            'expiry_date': row['expiry_date'],
        })

    return batch_list


def get_balances_by_type(item_type: str) -> BalanceList:
    """
    Get current stock balances for all items of a specified type (RAW, PACKAGING, FINISHED).
    Returns a BalanceList containing entry dicts, subscriptable by item or code.
    """
    items = Item.objects.filter(type=item_type).select_related('base_unit', 'display_unit').order_by('code')

    # Aggregate ledger balances per item
    movements_agg = (
        StockMovement.objects.filter(item__type=item_type)
        .values('item_id')
        .annotate(total_balance=Sum('quantity'))
    )
    balance_map = {row['item_id']: row['total_balance'] for row in movements_agg}

    result = BalanceList()
    for item in items:
        bal = balance_map.get(item.id, Decimal('0.0000'))
        result.append({
            'item': item,
            'code': item.code,
            'name': item.name,
            'balance': bal,
            'base_unit': item.base_unit.code,
            'display_unit': item.display_unit.code,
        })

    return result


def get_ledger(item, date_from=None, date_to=None) -> LedgerResult:
    """
    Get full chronological stock ledger for an item.
    Returns:
    LedgerResult with opening_balance, list of movements with running_balance, and closing_balance.
    Can be unpacked as:
    opening, movements, closing = get_ledger(item, date_from, date_to)
    """
    item = _resolve_item(item)

    start_dt = None
    if date_from is not None:
        if isinstance(date_from, datetime):
            start_dt = date_from
        elif isinstance(date_from, date):
            naive_dt = datetime.combine(date_from, time.min)
            start_dt = timezone.make_aware(naive_dt) if timezone.is_naive(naive_dt) else naive_dt

    end_dt = None
    if date_to is not None:
        if isinstance(date_to, datetime):
            end_dt = date_to
        elif isinstance(date_to, date):
            naive_dt = datetime.combine(date_to, time.max)
            end_dt = timezone.make_aware(naive_dt) if timezone.is_naive(naive_dt) else naive_dt

    # Calculate opening balance prior to start_dt
    if start_dt is not None:
        opening_qs = StockMovement.objects.filter(item=item, created_at__lt=start_dt)
        opening_total = opening_qs.aggregate(total=Sum('quantity'))['total']
        opening_balance = opening_total if opening_total is not None else Decimal('0.0000')
    else:
        opening_balance = Decimal('0.0000')

    # Query movements in window
    movements_qs = StockMovement.objects.filter(item=item)
    if start_dt is not None:
        movements_qs = movements_qs.filter(created_at__gte=start_dt)
    if end_dt is not None:
        movements_qs = movements_qs.filter(created_at__lte=end_dt)

    movements = list(movements_qs.order_by('created_at', 'id'))

    # Calculate running balance
    current = opening_balance
    for m in movements:
        current += m.quantity
        m.running_balance = current

    closing_balance = current

    return LedgerResult(
        opening_balance=opening_balance,
        movements=movements,
        closing_balance=closing_balance,
    )


def get_weighted_avg_rate(item) -> Decimal:
    """
    Calculate weighted average cost rate from OPENING and PURCHASE movements.
    Formula: total value / total quantity.
    Returns rate per base unit (e.g. per gram).
    """
    item = _resolve_item(item)
    inward_movements = StockMovement.objects.filter(
        item=item,
        movement_type__in=['OPENING', 'PURCHASE'],
        quantity__gt=Decimal('0'),
        rate__isnull=False,
    )

    total_value = Decimal('0.000000')
    total_qty = Decimal('0.0000')

    for m in inward_movements:
        total_value += m.quantity * m.rate
        total_qty += m.quantity

    if total_qty > Decimal('0'):
        return total_value / total_qty

    return Decimal('0.000000')


def get_stock_breakdown(item, date_from=None, date_to=None) -> dict:
    """
    Verify identity: opening + receipts - issues +/- adjustments = closing.
    Returns the breakdown dictionary.
    """
    item = _resolve_item(item)

    start_dt = None
    if date_from is not None:
        if isinstance(date_from, datetime):
            start_dt = date_from
        elif isinstance(date_from, date):
            naive_dt = datetime.combine(date_from, time.min)
            start_dt = timezone.make_aware(naive_dt) if timezone.is_naive(naive_dt) else naive_dt

    end_dt = None
    if date_to is not None:
        if isinstance(date_to, datetime):
            end_dt = date_to
        elif isinstance(date_to, date):
            naive_dt = datetime.combine(date_to, time.max)
            end_dt = timezone.make_aware(naive_dt) if timezone.is_naive(naive_dt) else naive_dt

    if start_dt is not None:
        opening_agg = StockMovement.objects.filter(
            item=item, created_at__lt=start_dt
        ).aggregate(total=Sum('quantity'))['total']
        opening = opening_agg if opening_agg is not None else Decimal('0.0000')
        qs = StockMovement.objects.filter(item=item, created_at__gte=start_dt)
    else:
        # Lifetime breakdown: opening movements form the opening balance
        opening_agg = StockMovement.objects.filter(
            item=item, movement_type='OPENING'
        ).aggregate(total=Sum('quantity'))['total']
        opening = opening_agg if opening_agg is not None else Decimal('0.0000')
        qs = StockMovement.objects.filter(item=item).exclude(movement_type='OPENING')

    if end_dt is not None:
        qs = qs.filter(created_at__lte=end_dt)

    receipts = Decimal('0.0000')
    issues = Decimal('0.0000')
    adjustments = Decimal('0.0000')

    for m in qs:
        if m.movement_type in ('PURCHASE', 'PRODUCTION_OUTPUT'):
            receipts += abs(m.quantity)
        elif m.movement_type in ('PRODUCTION_ISSUE', 'DISPATCH', 'WASTAGE'):
            issues += abs(m.quantity)
        elif m.movement_type == 'RETURN':
            if m.quantity >= Decimal('0'):
                receipts += m.quantity
            else:
                issues += abs(m.quantity)
        elif m.movement_type == 'ADJUSTMENT':
            adjustments += m.quantity
        elif start_dt is not None and m.movement_type == 'OPENING':
            # Opening movement occurring during the requested window
            receipts += m.quantity

    calculated_closing = opening + receipts - issues + adjustments
    closing = get_balance(item, as_of=end_dt) if end_dt else get_balance(item)

    is_valid = (calculated_closing == closing)

    return {
        'opening': opening,
        'receipts': receipts,
        'issues': issues,
        'adjustments': adjustments,
        'closing': closing,
        'calculated_closing': calculated_closing,
        'is_valid': is_valid,
    }


# Alias for explicit verification
verify_stock_identity = get_stock_breakdown
