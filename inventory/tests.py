from datetime import date, timedelta
from decimal import Decimal
import pytest
from django.db import transaction
from django.utils import timezone

from masters.models import Unit, Item
from inventory.models import StockMovement
from inventory.services.ledger import (
    InsufficientStockError,
    post_movement,
    get_balance,
    get_batch_balances,
    get_balances_by_type,
    get_ledger,
    get_weighted_avg_rate,
    get_stock_breakdown,
    verify_stock_identity,
)


@pytest.fixture
def base_units(db):
    """Fixture providing standard base and display units."""
    u_g, _ = Unit.objects.get_or_create(
        code='g',
        defaults={'name': 'Gram', 'unit_type': 'MASS', 'is_base_unit': True}
    )
    u_kg, _ = Unit.objects.get_or_create(
        code='kg',
        defaults={'name': 'Kilogram', 'unit_type': 'MASS', 'is_base_unit': False}
    )
    u_pc, _ = Unit.objects.get_or_create(
        code='piece',
        defaults={'name': 'Piece', 'unit_type': 'COUNT', 'is_base_unit': True}
    )
    u_pkt, _ = Unit.objects.get_or_create(
        code='packet',
        defaults={'name': 'Packet', 'unit_type': 'COUNT', 'is_base_unit': False}
    )
    return {'g': u_g, 'kg': u_kg, 'piece': u_pc, 'packet': u_pkt}


@pytest.fixture
def raw_item(db, base_units):
    """Fixture providing a standard raw material (Besan flour)."""
    return Item.objects.create(
        name="Besan Flour",
        code="RM-BESAN",
        type="RAW",
        base_unit=base_units['g'],
        display_unit=base_units['kg'],
        reorder_level=Decimal('10000.0000'),
    )


@pytest.fixture
def packaging_item(db, base_units):
    """Fixture providing a packaging item (Murukku Pouch 200g)."""
    return Item.objects.create(
        name="Murukku Pouch 200g",
        code="PM-POUCH-200",
        type="PACKAGING",
        base_unit=base_units['piece'],
        display_unit=base_units['piece'],
        reorder_level=Decimal('500.0000'),
    )


@pytest.fixture
def finished_item(db, base_units):
    """Fixture providing a finished product (Butter Murukku 200g)."""
    return Item.objects.create(
        name="Butter Murukku 200g",
        code="FG-MUR-200",
        type="FINISHED",
        base_unit=base_units['packet'],
        display_unit=base_units['packet'],
        pack_size_value=Decimal('200.0000'),
        pack_size_unit=base_units['g'],
    )


@pytest.mark.django_db
def test_posting_movement_changes_balance_immediately(raw_item):
    """
    Test Rule 4 & 9: Adding/posting stock changes get_balance immediately (real-time).
    Never cached, always sum of the ledger.
    """
    assert get_balance(raw_item) == Decimal('0.0000')

    # 1. Post Opening stock of 500 g
    m1 = post_movement(
        item=raw_item,
        qty=Decimal('500.0000'),
        movement_type='OPENING',
        source='INIT:1',
    )
    assert m1.pk is not None
    assert get_balance(raw_item) == Decimal('500.0000')

    # 2. Post Purchase of 300 g
    m2 = post_movement(
        item=raw_item,
        qty=Decimal('300.0000'),
        movement_type='PURCHASE',
        source=('PO', '101'),
        rate=Decimal('0.045000'),
    )
    assert get_balance(raw_item) == Decimal('800.0000')

    # 3. Post Production Issue of 250 g
    m3 = post_movement(
        item=raw_item,
        qty=Decimal('250.0000'),
        movement_type='PRODUCTION_ISSUE',
        source='PROD-RUN:1',
    )
    # Stored as negative quantity
    assert m3.quantity == Decimal('-250.0000')
    assert get_balance(raw_item) == Decimal('550.0000')


@pytest.mark.django_db
def test_append_only_enforcement(raw_item):
    """
    Test append-only constraint:
    Updating or deleting StockMovement records is blocked both at model level and queryset level.
    Rule 7: Posted records are never deleted; corrections use reversing movements.
    """
    m = post_movement(
        item=raw_item,
        qty=Decimal('100.0000'),
        movement_type='OPENING',
        source='INIT:1',
    )

    # 1. Attempt instance update -> PermissionError
    m.quantity = Decimal('999.0000')
    with pytest.raises(PermissionError, match="append-only"):
        m.save()

    # 2. Attempt instance delete -> PermissionError
    with pytest.raises(PermissionError, match="append-only"):
        m.delete()

    # 3. Attempt bulk queryset update -> PermissionError
    with pytest.raises(PermissionError, match="append-only"):
        StockMovement.objects.filter(pk=m.pk).update(quantity=Decimal('999.0000'))

    # 4. Attempt bulk queryset delete -> PermissionError
    with pytest.raises(PermissionError, match="append-only"):
        StockMovement.objects.filter(pk=m.pk).delete()

    # Ensure balance remains unchanged
    assert get_balance(raw_item) == Decimal('100.0000')


@pytest.mark.django_db
def test_negative_stock_block(raw_item, packaging_item):
    """
    Test negative-stock block:
    Block any movement that makes a RAW or PACKAGING balance negative unless allow_negative=True.
    """
    # Initialize RAW item with 100 g
    post_movement(
        item=raw_item,
        qty=Decimal('100.0000'),
        movement_type='OPENING',
        source='INIT:1',
    )

    # Attempt to issue 150 g from 100 g -> Must raise InsufficientStockError
    with pytest.raises(InsufficientStockError) as exc_info:
        post_movement(
            item=raw_item,
            qty=Decimal('150.0000'),
            movement_type='PRODUCTION_ISSUE',
            source='PROD-RUN:1',
        )
    assert "Insufficient stock" in str(exc_info.value)
    # Balance remains 100 g
    assert get_balance(raw_item) == Decimal('100.0000')

    # Packaging item negative check
    post_movement(
        item=packaging_item,
        qty=Decimal('50.0000'),
        movement_type='OPENING',
        source='INIT:2',
    )
    with pytest.raises(InsufficientStockError):
        post_movement(
            item=packaging_item,
            qty=Decimal('60.0000'),
            movement_type='PRODUCTION_ISSUE',
            source='PROD-RUN:2',
        )
    assert get_balance(packaging_item) == Decimal('50.0000')

    # With allow_negative=True, movement succeeds
    m_neg = post_movement(
        item=raw_item,
        qty=Decimal('150.0000'),
        movement_type='PRODUCTION_ISSUE',
        source='PROD-RUN:CORRECTION',
        allow_negative=True,
    )
    assert m_neg.quantity == Decimal('-150.0000')
    assert get_balance(raw_item) == Decimal('-50.0000')


@pytest.mark.django_db
def test_running_balance_and_identity_breakdown(raw_item):
    """
    Test running balance in get_ledger and verify the identity:
    opening + receipts - issues +/- adjustments = closing
    """
    today = timezone.now().date()

    # Post chronological movements
    post_movement(raw_item, Decimal('1000.0000'), 'OPENING', 'INIT:1')
    post_movement(raw_item, Decimal('500.0000'), 'PURCHASE', 'PO:101')
    post_movement(raw_item, Decimal('300.0000'), 'PRODUCTION_ISSUE', 'PROD:1')
    post_movement(raw_item, Decimal('-50.0000'), 'ADJUSTMENT', 'AUDIT:1')
    post_movement(raw_item, Decimal('100.0000'), 'RETURN', 'RET:1')
    post_movement(raw_item, Decimal('50.0000'), 'WASTAGE', 'WASTE:1')

    # Test get_ledger and 3-tuple unpacking
    opening, movements, closing = get_ledger(raw_item)

    assert opening == Decimal('0.0000')
    assert len(movements) == 6

    # Verify running balances on each movement
    expected_running = [
        Decimal('1000.0000'),  # +1000
        Decimal('1500.0000'),  # +500
        Decimal('1200.0000'),  # -300
        Decimal('1150.0000'),  # -50
        Decimal('1250.0000'),  # +100
        Decimal('1200.0000'),  # -50
    ]
    actual_running = [m.running_balance for m in movements]
    assert actual_running == expected_running
    assert closing == Decimal('1200.0000')

    # Test dictionary / attribute access on LedgerResult
    ledger_res = get_ledger(raw_item)
    assert ledger_res.opening_balance == Decimal('0.0000')
    assert ledger_res.closing_balance == Decimal('1200.0000')
    assert ledger_res['closing_balance'] == Decimal('1200.0000')

    # Verify stock identity breakdown
    breakdown = get_stock_breakdown(raw_item)
    assert breakdown['is_valid'] is True
    assert breakdown['opening'] == Decimal('1000.0000')
    assert breakdown['receipts'] == Decimal('600.0000')  # 500 purchase + 100 return
    assert breakdown['issues'] == Decimal('350.0000')    # 300 issue + 50 wastage
    assert breakdown['adjustments'] == Decimal('-50.0000')
    assert breakdown['closing'] == Decimal('1200.0000')

    # Identity check formula: opening + receipts - issues + adjustments = closing
    formula_result = (
        breakdown['opening']
        + breakdown['receipts']
        - breakdown['issues']
        + breakdown['adjustments']
    )
    assert formula_result == breakdown['closing']
    assert verify_stock_identity(raw_item)['is_valid'] is True


@pytest.mark.django_db
def test_batch_ordering_by_expiry(raw_item):
    """
    Test get_batch_balances(item):
    balance per batch with expiry, ordered by earliest expiry first (nulls last).
    """
    # Create batches with different expiries
    exp_june = date(2026, 6, 30)
    exp_sept = date(2026, 9, 30)
    exp_dec = date(2026, 12, 31)

    # Post out of order
    post_movement(raw_item, Decimal('200.0000'), 'PURCHASE', 'PO:1', batch_no='BATCH-DEC', expiry_date=exp_dec)
    post_movement(raw_item, Decimal('100.0000'), 'PURCHASE', 'PO:2', batch_no='BATCH-JUN', expiry_date=exp_june)
    post_movement(raw_item, Decimal('50.0000'), 'PURCHASE', 'PO:3', batch_no='BATCH-NOEXP', expiry_date=None)
    post_movement(raw_item, Decimal('150.0000'), 'PURCHASE', 'PO:4', batch_no='BATCH-SEP', expiry_date=exp_sept)

    batches = get_batch_balances(raw_item)

    # Earliest first (June, September, December), nulls last (None)
    batch_order = [b['batch_no'] for b in batches]
    assert batch_order == ['BATCH-JUN', 'BATCH-SEP', 'BATCH-DEC', 'BATCH-NOEXP']

    # Check batch balances
    batch_map = {b['batch_no']: b['balance'] for b in batches}
    assert batch_map['BATCH-JUN'] == Decimal('100.0000')
    assert batch_map['BATCH-SEP'] == Decimal('150.0000')
    assert batch_map['BATCH-DEC'] == Decimal('200.0000')
    assert batch_map['BATCH-NOEXP'] == Decimal('50.0000')


@pytest.mark.django_db
def test_weighted_average_rate(raw_item):
    """
    Test weighted-average rate calculation:
    opening 100 kg at 42/kg plus 60 kg at 45/kg gives 43.125/kg (store per gram internally).
    """
    # 100 kg at ₹42/kg stored in grams (base unit) -> rate per g = 42/1000 = 0.042
    post_movement(
        item=raw_item,
        qty=Decimal('100000.0000'),  # 100 kg in grams
        movement_type='OPENING',
        source='INIT:1',
        rate=Decimal('0.042000'),    # ₹0.042 / g
    )

    # 60 kg at ₹45/kg stored in grams -> rate per g = 45/1000 = 0.045
    post_movement(
        item=raw_item,
        qty=Decimal('60000.0000'),   # 60 kg in grams
        movement_type='PURCHASE',
        source='PO:202',
        rate=Decimal('0.045000'),    # ₹0.045 / g
    )

    # Calculate weighted average rate per base unit (per gram)
    rate_per_g = get_weighted_avg_rate(raw_item)

    # Expected: (100000 * 0.042 + 60000 * 0.045) / 160000
    # = (4200 + 2700) / 160000 = 6900 / 160000 = 0.043125
    assert rate_per_g == Decimal('0.043125')

    # Convert to rate per kg (display/edge)
    rate_per_kg = rate_per_g * Decimal('1000')
    assert rate_per_kg == Decimal('43.125')


@pytest.mark.django_db(transaction=True)
def test_concurrency_sequential_transactions(raw_item):
    """
    Test concurrency using two sequential transactions:
    The second transaction fails when stock is insufficient.
    Demonstrates row-level locking (select_for_update inside transaction.atomic)
    protecting against overdrawing stock.
    """
    # Initial stock: 100 g
    post_movement(raw_item, Decimal('100.0000'), 'OPENING', 'INIT:1')
    assert get_balance(raw_item) == Decimal('100.0000')

    # Transaction 1: Issue 70 g -> Succeeds
    with transaction.atomic():
        post_movement(raw_item, Decimal('70.0000'), 'PRODUCTION_ISSUE', 'PROD:1')

    assert get_balance(raw_item) == Decimal('30.0000')

    # Transaction 2: Try to issue 50 g when only 30 g available -> Fails
    with pytest.raises(InsufficientStockError):
        with transaction.atomic():
            post_movement(raw_item, Decimal('50.0000'), 'PRODUCTION_ISSUE', 'PROD:2')

    # Final balance remains 30 g (Transaction 2 rolled back)
    assert get_balance(raw_item) == Decimal('30.0000')


@pytest.mark.django_db
def test_get_balances_by_type(raw_item, packaging_item, finished_item):
    """
    Test get_balances_by_type(item_type) returns balances for items of that type.
    """
    post_movement(raw_item, Decimal('250.0000'), 'OPENING', 'INIT:1')
    post_movement(packaging_item, Decimal('500.0000'), 'OPENING', 'INIT:2')
    post_movement(finished_item, Decimal('100.0000'), 'PRODUCTION_OUTPUT', 'PROD:1')

    raw_balances = get_balances_by_type('RAW')
    assert len(raw_balances) >= 1
    assert raw_balances[raw_item] == Decimal('250.0000')
    assert raw_balances[raw_item.code] == Decimal('250.0000')

    pkg_balances = get_balances_by_type('PACKAGING')
    assert pkg_balances[packaging_item] == Decimal('500.0000')

    fg_balances = get_balances_by_type('FINISHED')
    assert fg_balances[finished_item] == Decimal('100.0000')
