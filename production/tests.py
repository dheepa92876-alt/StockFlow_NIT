from datetime import date, timedelta
from decimal import Decimal
import pytest
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from core.models import AuditLog
from masters.models import Unit, Item, BOM, BOMLine, PriceList, PriceListLine
from inventory.models import StockMovement
from inventory.services.ledger import post_movement, get_balance
from production.models import ProductionRun, ProductionRunLine
from production.services.run import (
    create_production_run,
    post_run,
    edit_posted_run,
)
from production.services.costing import (
    run_cost,
    allocate_monthly_overheads,
    product_cost_summary,
)


@pytest.fixture
def units(db):
    """Fixture providing standard units for production tests."""
    u_g, _ = Unit.objects.get_or_create(code='g', defaults={'name': 'Gram', 'unit_type': 'MASS', 'is_base_unit': True})
    u_kg, _ = Unit.objects.get_or_create(code='kg', defaults={'name': 'Kilogram', 'unit_type': 'MASS', 'is_base_unit': False})
    u_ml, _ = Unit.objects.get_or_create(code='ml', defaults={'name': 'Millilitre', 'unit_type': 'VOLUME', 'is_base_unit': True})
    u_l, _ = Unit.objects.get_or_create(code='litre', defaults={'name': 'Litre', 'unit_type': 'VOLUME', 'is_base_unit': False})
    u_pc, _ = Unit.objects.get_or_create(code='piece', defaults={'name': 'Piece', 'unit_type': 'COUNT', 'is_base_unit': True})
    u_pkt, _ = Unit.objects.get_or_create(code='packet', defaults={'name': 'Packet', 'unit_type': 'COUNT', 'is_base_unit': False})
    return {'g': u_g, 'kg': u_kg, 'ml': u_ml, 'litre': u_l, 'piece': u_pc, 'packet': u_pkt}


@pytest.fixture
def benchmark_items(db, units):
    """
    Items matching the benchmark production run:
    - Flour: RAW (g / kg)
    - Oil: RAW (ml / litre)
    - Spice: RAW (g / kg)
    - Pouch: PACKAGING (piece / piece)
    - Carton: PACKAGING (piece / piece)
    - Finished Murukku: FINISHED (packet / packet, shelf life 90 days)
    """
    flour = Item.objects.create(
        name="Rice Flour",
        code="RM-FLOUR",
        type="RAW",
        base_unit=units['g'],
        display_unit=units['kg'],
    )
    oil = Item.objects.create(
        name="Refined Groundnut Oil",
        code="RM-OIL",
        type="RAW",
        base_unit=units['ml'],
        display_unit=units['litre'],
    )
    spice = Item.objects.create(
        name="Murukku Spice Mix",
        code="RM-SPICE",
        type="RAW",
        base_unit=units['g'],
        display_unit=units['kg'],
    )
    pouch = Item.objects.create(
        name="Murukku Printed Pouch 200g",
        code="PM-POUCH",
        type="PACKAGING",
        base_unit=units['piece'],
        display_unit=units['piece'],
    )
    carton = Item.objects.create(
        name="Outer Shipper Carton",
        code="PM-CARTON",
        type="PACKAGING",
        base_unit=units['piece'],
        display_unit=units['piece'],
    )
    finished = Item.objects.create(
        name="Butter Murukku 200g",
        code="FG-MURUKKU-200",
        type="FINISHED",
        base_unit=units['packet'],
        display_unit=units['packet'],
        shelf_life_days=90,
    )
    return {
        'flour': flour,
        'oil': oil,
        'spice': spice,
        'pouch': pouch,
        'carton': carton,
        'finished': finished,
    }


@pytest.fixture
def benchmark_bom(db, benchmark_items, units):
    """
    Standard BOM for Murukku manufacturing batch:
    Expected yield = 200 packets, tolerance = 3%.
    Requirements per batch:
    - Flour: 40 kg
    - Oil: 10 L
    - Spice: 1.2 kg
    - Pouches: 200 pcs
    - Cartons: 10 pcs
    """
    items = benchmark_items
    bom = BOM.objects.create(
        finished_product=items['finished'],
        name="Butter Murukku Standard Batch",
        expected_yield_packets=Decimal('200.00'),
        variance_tolerance_percent=Decimal('3.00'),
        is_active=True,
    )
    BOMLine.objects.create(bom=bom, item=items['flour'], qty_per_batch=Decimal('40.0000'), unit=units['kg'])
    BOMLine.objects.create(bom=bom, item=items['oil'], qty_per_batch=Decimal('10.0000'), unit=units['litre'])
    BOMLine.objects.create(bom=bom, item=items['spice'], qty_per_batch=Decimal('1.2000'), unit=units['kg'])
    BOMLine.objects.create(bom=bom, item=items['pouch'], qty_per_batch=Decimal('200.0000'), unit=units['piece'])
    BOMLine.objects.create(bom=bom, item=items['carton'], qty_per_batch=Decimal('10.0000'), unit=units['piece'])
    return bom


@pytest.fixture
def initial_stock(db, benchmark_items):
    """Provide warehouse stock so production issues do not trigger negative stock block."""
    items = benchmark_items
    # Flour: 100 kg = 100,000 g @ 0.040/g
    post_movement(items['flour'], Decimal('100000.0000'), 'OPENING', 'INIT:1', rate=Decimal('0.040000'))
    # Oil: 50 L = 50,000 ml @ 0.120/ml
    post_movement(items['oil'], Decimal('50000.0000'), 'OPENING', 'INIT:2', rate=Decimal('0.120000'))
    # Spice: 10 kg = 10,000 g @ 0.200/g
    post_movement(items['spice'], Decimal('10000.0000'), 'OPENING', 'INIT:3', rate=Decimal('0.200000'))
    # Pouches: 500 pcs @ 1.50/pc
    post_movement(items['pouch'], Decimal('500.0000'), 'OPENING', 'INIT:4', rate=Decimal('1.500000'))
    # Cartons: 50 pcs @ 20.00/pc
    post_movement(items['carton'], Decimal('50.0000'), 'OPENING', 'INIT:5', rate=Decimal('20.000000'))


@pytest.fixture
def demo_user(db):
    User = get_user_model()
    user, _ = User.objects.get_or_create(username="production_mgr", defaults={"email": "prod@example.com"})
    return user


@pytest.mark.django_db
def test_benchmark_production_run_and_variances(benchmark_items, benchmark_bom, units, initial_stock, demo_user):
    """
    Test: benchmark run
    (40 kg flour, 10.5 L oil, 1.2 kg spice, 194 pouches, 9 cartons, 188 good packets):
    - flour -40 kg, oil -10.5 L, finished +188;
    - oil variance +5% flagged, yield -6% flagged, flour 0% not flagged;
    - stock changes immediately after post_run;
    - editing reverses correctly.
    """
    items = benchmark_items
    bom = benchmark_bom

    # Create run with benchmark inputs
    run = create_production_run(
        product=items['finished'],
        bom=bom,
        batches=Decimal('1.0000'),
        run_date=date(2026, 11, 23),
        run_no="PR-BENCH-001",
        actual_good_output=Decimal('188.00'),
        lines_data=[
            {'item': items['flour'], 'planned_qty': Decimal('40.0000'), 'issued_qty': Decimal('40.0000'), 'unit': units['kg']},
            {'item': items['oil'], 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('10.5000'), 'unit': units['litre']},
            {'item': items['spice'], 'planned_qty': Decimal('1.2000'), 'issued_qty': Decimal('1.2000'), 'unit': units['kg']},
            {'item': items['pouch'], 'planned_qty': Decimal('200.0000'), 'issued_qty': Decimal('194.0000'), 'unit': units['piece']},
            {'item': items['carton'], 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('9.0000'), 'unit': units['piece']},
        ],
        wastage_notes="6 pouches damaged during sealing. High oil absorption.",
        user=demo_user,
    )

    assert run.status == 'DRAFT'
    assert run.expected_output == Decimal('200.00')

    # Post the production run
    result = post_run(run, user=demo_user)
    run.refresh_from_db()

    assert run.status == 'POSTED'

    # 1. Check Variances
    # Flour: (40 - 40) / 40 * 100 = 0.00% -> NOT FLAGGED
    assert result.variances['RM-FLOUR'] == Decimal('0.00')
    assert 'RM-FLOUR' not in result.flags

    # Oil: (10.5 - 10.0) / 10.0 * 100 = +5.00% -> FLAGGED (> 3% tolerance)
    assert result.variances['RM-OIL'] == Decimal('5.00')
    assert 'RM-OIL' in result.flags

    # Spice: (1.2 - 1.2) / 1.2 * 100 = 0.00% -> NOT FLAGGED
    assert result.variances['RM-SPICE'] == Decimal('0.00')

    # Pouches: (194 - 200) / 200 * 100 = -3.00% -> NOT FLAGGED (<= 3%)
    assert result.variances['PM-POUCH'] == Decimal('-3.00')
    assert 'PM-POUCH' not in result.flags

    # Cartons: (9 - 10) / 10 * 100 = -10.00% -> FLAGGED
    assert result.variances['PM-CARTON'] == Decimal('-10.00')
    assert 'PM-CARTON' in result.flags

    # Yield variance: (188 - 200) / 200 * 100 = -6.00% -> FLAGGED (> 3% tolerance)
    assert result.yield_variance == Decimal('-6.00')
    assert result.yield_flagged is True
    assert run.yield_variance_percent == Decimal('-6.00')
    assert run.yield_flagged is True

    # 2. Check Stock Changes Immediately after post_run (Rule 4: real-time)
    # Flour: 100,000 g - 40,000 g = 60,000 g
    assert get_balance(items['flour']) == Decimal('60000.0000')

    # Oil: 50,000 ml - 10,500 ml = 39,500 ml
    assert get_balance(items['oil']) == Decimal('39500.0000')

    # Spice: 10,000 g - 1,200 g = 8,800 g
    assert get_balance(items['spice']) == Decimal('8800.0000')

    # Pouches: 500 pcs - 194 pcs = 306 pcs
    assert get_balance(items['pouch']) == Decimal('306.0000')

    # Cartons: 50 pcs - 9 pcs = 41 pcs
    assert get_balance(items['carton']) == Decimal('41.0000')

    # Finished Goods (Murukku): 0 + 188 = 188 packets
    assert get_balance(items['finished']) == Decimal('188.0000')

    # Check Finished goods movement batch and expiry
    fg_mov = StockMovement.objects.filter(item=items['finished'], movement_type='PRODUCTION_OUTPUT').first()
    assert fg_mov is not None
    assert fg_mov.quantity == Decimal('188.0000')
    assert fg_mov.batch_no == run.batch_no
    assert fg_mov.expiry_date == date(2026, 11, 23) + timedelta(days=90)

    # Check AuditLog
    assert AuditLog.objects.filter(model_name='ProductionRun', object_id=str(run.pk), action='POST').exists()


@pytest.mark.django_db
def test_edit_posted_run_reverses_and_reposts(benchmark_items, benchmark_bom, units, initial_stock, demo_user):
    """
    Test: editing a posted production run reverses the old movements and reposts,
    with an AuditLog entry.
    """
    items = benchmark_items
    bom = benchmark_bom

    # 1. Post initial run
    run = create_production_run(
        product=items['finished'],
        bom=bom,
        batches=Decimal('1.0000'),
        run_date=date(2026, 11, 23),
        run_no="PR-EDIT-001",
        actual_good_output=Decimal('188.00'),
        lines_data=[
            {'item': items['flour'], 'planned_qty': Decimal('40.0000'), 'issued_qty': Decimal('40.0000'), 'unit': units['kg']},
            {'item': items['oil'], 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('10.5000'), 'unit': units['litre']},
            {'item': items['spice'], 'planned_qty': Decimal('1.2000'), 'issued_qty': Decimal('1.2000'), 'unit': units['kg']},
            {'item': items['pouch'], 'planned_qty': Decimal('200.0000'), 'issued_qty': Decimal('194.0000'), 'unit': units['piece']},
            {'item': items['carton'], 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('9.0000'), 'unit': units['piece']},
        ],
        user=demo_user,
    )
    post_run(run, user=demo_user)
    assert get_balance(items['finished']) == Decimal('188.0000')
    assert get_balance(items['oil']) == Decimal('39500.0000')

    # 2. Edit posted run:
    # Adjust actual good output to 195 packets, and oil to 10.2 L (10,200 ml)
    changes = {
        'actual_good_output': Decimal('195.00'),
        'wastage_notes': "Recounted good packets: 195. Oil adjusted to 10.2 L.",
        'lines': [
            {'item': items['flour'], 'planned_qty': Decimal('40.0000'), 'issued_qty': Decimal('40.0000'), 'unit': units['kg']},
            {'item': items['oil'], 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('10.2000'), 'unit': units['litre']},
            {'item': items['spice'], 'planned_qty': Decimal('1.2000'), 'issued_qty': Decimal('1.2000'), 'unit': units['kg']},
            {'item': items['pouch'], 'planned_qty': Decimal('200.0000'), 'issued_qty': Decimal('198.0000'), 'unit': units['piece']},
            {'item': items['carton'], 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('10.0000'), 'unit': units['piece']},
        ]
    }

    edit_result = edit_posted_run(run, changes, user=demo_user)
    run.refresh_from_db()

    # Verify updated balances
    # Finished goods: 0 -> reversed 188 -> +195 = 195 packets
    assert get_balance(items['finished']) == Decimal('195.0000')

    # Oil: initial 50,000 ml - 10,200 ml = 39,800 ml
    assert get_balance(items['oil']) == Decimal('39800.0000')

    # Pouches: 500 - 198 = 302 pcs
    assert get_balance(items['pouch']) == Decimal('302.0000')

    # Yield variance: (195 - 200) / 200 * 100 = -2.50% (within 3% tolerance -> NOT FLAGGED)
    assert edit_result.yield_variance == Decimal('-2.50')
    assert edit_result.yield_flagged is False
    assert run.yield_flagged is False

    # Oil variance: (10.2 - 10.0) / 10.0 * 100 = +2.00% (within 3% tolerance -> NOT FLAGGED)
    assert edit_result.variances['RM-OIL'] == Decimal('2.00')
    assert 'RM-OIL' not in edit_result.flags

    # Verify reversing movements exist in StockMovement
    reversal_movs = StockMovement.objects.filter(source_type='PRODUCTION_RUN_REVERSAL', source_id=str(run.pk))
    assert reversal_movs.exists()
    assert reversal_movs.count() == 6  # 5 ingredients + 1 finished output reversed

    # Check AuditLog has EDIT_POSTED
    assert AuditLog.objects.filter(model_name='ProductionRun', object_id=str(run.pk), action='EDIT_POSTED').exists()


@pytest.mark.django_db
def test_production_run_never_deleted(benchmark_items, benchmark_bom, demo_user):
    """
    Test Rule 7:
    Production runs are never deleted.
    """
    run = create_production_run(
        product=benchmark_items['finished'],
        bom=benchmark_bom,
        user=demo_user,
    )

    with pytest.raises(PermissionError, match="never deleted"):
        run.delete()

    with pytest.raises(PermissionError, match="never deleted"):
        ProductionRun.objects.filter(pk=run.pk).delete()


@pytest.mark.django_db
def test_benchmark_costing_and_margin(benchmark_items, benchmark_bom, units, initial_stock, demo_user):
    """
    Test costing with benchmark data:
    flour 40 kg at 43.125 = 1725.00,
    oil 10.5 L at 140 = 1470.00,
    spice 1.2 kg at 200 = 240.00,
    pouches 194 at 2.50 = 485.00,
    cartons 9 at 15 = 135.00;
    materials 4055.00;
    overheads 1200 + 600 = 1800.00;
    total 5855.00;
    cost per packet = 5855 / 188 = 31.14;
    margin vs 50 selling price = 18.86 (37.7%).
    """
    items = benchmark_items
    bom = benchmark_bom

    # Create run with benchmark parameters and overheads
    run = create_production_run(
        product=items['finished'],
        bom=bom,
        batches=Decimal('1.0000'),
        run_date=date(2026, 11, 23),
        run_no="PR-COST-001",
        actual_good_output=Decimal('188.00'),
        labour_cost=Decimal('1200.00'),
        power_gas_cost=Decimal('600.00'),
        other_overheads=Decimal('0.00'),
        lines_data=[
            {'item': items['flour'], 'planned_qty': Decimal('40.0000'), 'issued_qty': Decimal('40.0000'), 'unit': units['kg']},
            {'item': items['oil'], 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('10.5000'), 'unit': units['litre']},
            {'item': items['spice'], 'planned_qty': Decimal('1.2000'), 'issued_qty': Decimal('1.2000'), 'unit': units['kg']},
            {'item': items['pouch'], 'planned_qty': Decimal('200.0000'), 'issued_qty': Decimal('194.0000'), 'unit': units['piece']},
            {'item': items['carton'], 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('9.0000'), 'unit': units['piece']},
        ],
        user=demo_user,
    )

    # Post run
    post_run(run, user=demo_user)

    # Set rate_used on lines to match benchmark rates:
    # flour: 43.125, oil: 140, spice: 200, pouch: 2.50, carton: 15
    rates = {
        'RM-FLOUR': Decimal('43.125000'),
        'RM-OIL': Decimal('140.000000'),
        'RM-SPICE': Decimal('200.000000'),
        'PM-POUCH': Decimal('2.500000'),
        'PM-CARTON': Decimal('15.000000'),
    }
    for line in run.lines.all():
        line.rate_used = rates[line.item.code]
        line.save()

    # Call run_cost with selling price = 50.00
    res = run_cost(run, selling_price=Decimal('50.00'))

    # Verify benchmark values:
    # materials 4055.00
    assert res.material_cost == Decimal('4055.00')
    # overheads 1200 + 600 = 1800.00
    assert res.overhead_cost == Decimal('1800.00')
    # total 5855.00
    assert res.total_cost == Decimal('5855.00')
    # good packets = 188
    assert res.good_packets == Decimal('188.00')
    # cost per packet = 5855 / 188 = 31.14
    assert res.cost_per_packet == Decimal('31.14')
    # selling price = 50.00
    assert res.selling_price == Decimal('50.00')
    # margin vs 50 selling price = 18.86
    assert res.margin_amount == Decimal('18.86')
    # margin percent = 37.7%
    assert res.margin_percent == Decimal('37.7')
    assert res.margin_percent == Decimal('37.72')

    # Test 8-tuple unpacking:
    mat, ovh, tot, pkts, cost, sp, marg, pct = run_cost(run, selling_price=Decimal('50.00'))
    assert mat == Decimal('4055.00')
    assert ovh == Decimal('1800.00')
    assert tot == Decimal('5855.00')
    assert pkts == Decimal('188.00')
    assert cost == Decimal('31.14')
    assert sp == Decimal('50.00')
    assert marg == Decimal('18.86')
    assert pct == Decimal('37.7')


@pytest.mark.django_db
def test_monthly_overhead_pool_allocation_and_summary(benchmark_items, benchmark_bom, units, initial_stock, demo_user):
    """
    Test: monthly overhead pool allocated across that month's runs in proportion to good output,
    and product_cost_summary(date_from, date_to).
    """
    items = benchmark_items
    bom = benchmark_bom

    # Create price list for product selling price
    plist = PriceList.objects.create(name="Standard Retail", is_active=True)
    PriceListLine.objects.create(price_list=plist, item=items['finished'], price=Decimal('50.00'))

    # Run 1: 200 good packets in Nov 2026
    r1 = create_production_run(
        product=items['finished'],
        bom=bom,
        run_date=date(2026, 11, 10),
        run_no="PR-POOL-01",
        actual_good_output=Decimal('200.00'),
        user=demo_user,
    )
    post_run(r1, user=demo_user)

    # Run 2: 300 good packets in Nov 2026
    r2 = create_production_run(
        product=items['finished'],
        bom=bom,
        run_date=date(2026, 11, 20),
        run_no="PR-POOL-02",
        actual_good_output=Decimal('300.00'),
        user=demo_user,
    )
    post_run(r2, user=demo_user)

    # Total good packets in month = 200 + 300 = 500 packets
    # Monthly pool = ₹10,000.00
    allocations = allocate_monthly_overheads(2026, 11, total_overhead_pool=Decimal('10000.00'), apply_to_runs=True)

    # r1 share: 200/500 * 10000 = ₹4,000.00
    assert allocations[r1] == Decimal('4000.00')
    # r2 share: 300/500 * 10000 = ₹6,000.00
    assert allocations[r2] == Decimal('6000.00')

    r1.refresh_from_db()
    assert r1.other_overheads == Decimal('4000.00')

    # Test product_cost_summary
    summary = product_cost_summary(date_from=date(2026, 11, 1), date_to=date(2026, 11, 30))
    assert len(summary) >= 1
    p_summary = summary[items['finished']]
    assert p_summary['product_code'] == 'FG-MURUKKU-200'
    assert p_summary['total_good_packets'] == Decimal('500.00')
    assert p_summary['selling_price'] == Decimal('50.00')
    assert p_summary['cost_per_packet'] > Decimal('0.00')

