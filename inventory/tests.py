from datetime import date, timedelta
from decimal import Decimal
import pytest
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from core.models import AuditLog, CompanySettings
from masters.models import Unit, Item, Supplier
from inventory.models import StockMovement, Purchase, PurchaseLine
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
from inventory.services.purchase import (
    create_purchase,
    post_purchase,
    edit_posted_purchase,
    purchase_register,
    is_intra_state_supplier,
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


@pytest.fixture
def supplier_tn(db):
    """Intra-state supplier in Tamil Nadu."""
    return Supplier.objects.create(
        name="Trichy Flour Mills",
        gstin="33AAAAA1234A1Z5",
        state="Tamil Nadu",
        phone="9876543210",
        address="10 Rockfort Road, Trichy, TN",
    )


@pytest.fixture
def supplier_ka(db):
    """Inter-state supplier in Karnataka."""
    return Supplier.objects.create(
        name="Bengaluru Packaging Co",
        gstin="29BBBBB5678B1Z2",
        state="Karnataka",
        phone="9876543211",
        address="25 Industrial Area, Peenya, Bengaluru, KA",
    )


@pytest.fixture
def demo_user(db):
    """Standard user for audit trails."""
    User = get_user_model()
    user, _ = User.objects.get_or_create(username="purchaser1", defaults={"email": "purchaser@example.com"})
    return user


@pytest.mark.django_db
def test_buy_60kg_flour_balance_and_weighted_average_rate(raw_item, base_units, supplier_tn, demo_user):
    """
    Test:
    Buy 60 kg flour at ₹45/kg:
    - balance increases by 60,000 g immediately
    - weighted-average rate becomes ₹43.125/kg (with opening 100 kg at ₹42/kg)
    """
    # 1. Post Opening stock: 100 kg at ₹42/kg
    # In base units: 100,000 g at ₹0.042/g
    post_movement(
        item=raw_item,
        qty=Decimal('100000.0000'),
        movement_type='OPENING',
        source='INIT:1',
        rate=Decimal('0.042000'),
        user=demo_user,
    )
    assert get_balance(raw_item) == Decimal('100000.0000')

    # 2. Create Purchase for 60 kg @ ₹45/kg
    purchase = create_purchase(
        supplier=supplier_tn,
        supplier_invoice_no="INV-2026-001",
        date_val=date(2026, 11, 23),
        lines_data=[{
            'item': raw_item,
            'quantity': Decimal('60.0000'),
            'unit': base_units['kg'],
            'rate': Decimal('45.00'),
            'gst_rate': Decimal('5.00'),
            'batch_no': 'FLOUR-B1',
            'expiry_date': date(2027, 5, 23),
        }],
        user=demo_user,
    )
    assert purchase.status == 'DRAFT'
    # Balance before posting is still 100,000 g
    assert get_balance(raw_item) == Decimal('100000.0000')

    # 3. Post the purchase
    post_purchase(purchase, user=demo_user)
    purchase.refresh_from_db()
    assert purchase.status == 'POSTED'

    # Balance increases by 60,000 g immediately (Rule 4: real-time)
    assert get_balance(raw_item) == Decimal('160000.0000')

    # Weighted-average rate: (100,000 * 0.042 + 60,000 * 0.045) / 160,000 = 6900 / 160,000 = 0.043125 / g
    rate_per_g = get_weighted_avg_rate(raw_item)
    assert rate_per_g == Decimal('0.043125')

    rate_per_kg = rate_per_g * Decimal('1000')
    assert rate_per_kg == Decimal('43.125')

    # Check AuditLog
    assert AuditLog.objects.filter(model_name='Purchase', object_id=str(purchase.pk), action='POST').exists()


@pytest.mark.django_db
def test_edit_posted_purchase_reverses_and_reposts(raw_item, base_units, supplier_tn, demo_user):
    """
    Test:
    Editing a posted purchase reverses the old movements and reposts,
    with an AuditLog entry.
    """
    purchase = create_purchase(
        supplier=supplier_tn,
        supplier_invoice_no="INV-REV-001",
        date_val=date(2026, 11, 23),
        lines_data=[{
            'item': raw_item,
            'quantity': Decimal('60.0000'),
            'unit': base_units['kg'],
            'rate': Decimal('45.00'),
            'gst_rate': Decimal('5.00'),
            'batch_no': 'FLOUR-B1',
            'expiry_date': date(2027, 5, 23),
        }],
        user=demo_user,
    )
    post_purchase(purchase, user=demo_user)
    assert get_balance(raw_item) == Decimal('60000.0000')

    # Edit posted purchase to 80 kg @ ₹45/kg
    new_lines = [{
        'item': raw_item,
        'quantity': Decimal('80.0000'),
        'unit': base_units['kg'],
        'rate': Decimal('45.00'),
        'gst_rate': Decimal('5.00'),
        'batch_no': 'FLOUR-B1-REVISED',
        'expiry_date': date(2027, 5, 23),
    }]
    edit_posted_purchase(purchase, new_lines, user=demo_user)

    # Balance is now exactly 80,000 g
    assert get_balance(raw_item) == Decimal('80000.0000')

    # Inspect stock movements:
    # 1. Original PURCHASE (+60000 g)
    # 2. Reversal ADJUSTMENT (-60000 g)
    # 3. Fresh PURCHASE (+80000 g)
    movements = StockMovement.objects.filter(item=raw_item).order_by('id')
    assert movements.count() == 3

    assert movements[0].movement_type == 'PURCHASE'
    assert movements[0].quantity == Decimal('60000.0000')

    assert movements[1].movement_type == 'ADJUSTMENT'
    assert movements[1].quantity == Decimal('-60000.0000')
    assert movements[1].source_type == 'PURCHASE_REVERSAL'

    assert movements[2].movement_type == 'PURCHASE'
    assert movements[2].quantity == Decimal('80000.0000')
    assert movements[2].batch_no == 'FLOUR-B1-REVISED'

    # Check AuditLog for edit
    assert AuditLog.objects.filter(model_name='Purchase', object_id=str(purchase.pk), action='EDIT_POSTED').exists()


@pytest.mark.django_db
def test_purchase_register_totals_and_gst_split(raw_item, packaging_item, base_units, supplier_tn, supplier_ka, demo_user):
    """
    Test purchase_register(date_from, date_to) returning rows and totals:
    - Intra-state (Tamil Nadu -> Tamil Nadu): CGST + SGST
    - Inter-state (Tamil Nadu company <- Karnataka supplier): IGST
    """
    CompanySettings.load()  # defaults to Tamil Nadu

    # Purchase 1: Intra-state from supplier_tn (Tamil Nadu)
    # 100 kg flour @ ₹50/kg, GST 5%
    # Taxable = ₹5,000.00
    # CGST (2.5%) = ₹125.00, SGST (2.5%) = ₹125.00, IGST = ₹0.00, Total = ₹5,250.00
    p1 = create_purchase(
        supplier=supplier_tn,
        supplier_invoice_no="TN-INV-101",
        date_val=date(2026, 11, 20),
        lines_data=[{
            'item': raw_item,
            'quantity': Decimal('100.0000'),
            'unit': base_units['kg'],
            'rate': Decimal('50.00'),
            'gst_rate': Decimal('5.00'),
        }],
        user=demo_user,
    )
    post_purchase(p1, user=demo_user)

    assert p1.taxable_amount == Decimal('5000.00')
    assert p1.cgst_amount == Decimal('125.00')
    assert p1.sgst_amount == Decimal('125.00')
    assert p1.igst_amount == Decimal('0.00')
    assert p1.total_tax == Decimal('250.00')
    assert p1.total_amount == Decimal('5250.00')

    # Purchase 2: Inter-state from supplier_ka (Karnataka)
    # 1000 pouches @ ₹4/piece, GST 18%
    # Taxable = ₹4,000.00
    # CGST = ₹0.00, SGST = ₹0.00, IGST (18%) = ₹720.00, Total = ₹4,720.00
    p2 = create_purchase(
        supplier=supplier_ka,
        supplier_invoice_no="KA-INV-202",
        date_val=date(2026, 11, 22),
        lines_data=[{
            'item': packaging_item,
            'quantity': Decimal('1000.0000'),
            'unit': base_units['piece'],
            'rate': Decimal('4.00'),
            'gst_rate': Decimal('18.00'),
        }],
        user=demo_user,
    )
    post_purchase(p2, user=demo_user)

    assert p2.taxable_amount == Decimal('4000.00')
    assert p2.cgst_amount == Decimal('0.00')
    assert p2.sgst_amount == Decimal('0.00')
    assert p2.igst_amount == Decimal('720.00')
    assert p2.total_tax == Decimal('720.00')
    assert p2.total_amount == Decimal('4720.00')

    # Test purchase register in range
    rows, totals = purchase_register(date_from=date(2026, 11, 1), date_to=date(2026, 11, 30))

    assert len(rows) == 2
    assert totals['count'] == 2
    assert totals['total_taxable'] == Decimal('9000.00')
    assert totals['total_cgst'] == Decimal('125.00')
    assert totals['total_sgst'] == Decimal('125.00')
    assert totals['total_igst'] == Decimal('720.00')
    assert totals['total_tax'] == Decimal('970.00')
    assert totals['total_amount'] == Decimal('9970.00')


@pytest.mark.django_db
def test_purchases_are_never_deleted(raw_item, base_units, supplier_tn, demo_user):
    """
    Test Rule 7:
    Purchases are never deleted.
    """
    purchase = create_purchase(
        supplier=supplier_tn,
        supplier_invoice_no="NO-DEL-01",
        date_val=date(2026, 11, 23),
        lines_data=[{
            'item': raw_item,
            'quantity': Decimal('10.0000'),
            'unit': base_units['kg'],
            'rate': Decimal('40.00'),
            'gst_rate': Decimal('5.00'),
        }],
        user=demo_user,
    )

    with pytest.raises(PermissionError, match="never deleted"):
        purchase.delete()

    with pytest.raises(PermissionError, match="never deleted"):
        Purchase.objects.filter(pk=purchase.pk).delete()

