from datetime import date, timedelta
from decimal import Decimal
import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.models import AuditLog
from core.permissions import (
    ROLE_ACCOUNTANT,
    ROLE_ADMIN,
    ROLE_OWNER,
    ROLE_PRODUCTION,
    ROLE_SALESMAN,
)
from inventory.models import StockMovement
from masters.models import BOM, BOMLine, Customer, Item, Unit
from production.services.planning import (
    get_batch_expiry_report,
    get_low_stock_report,
    get_production_plan,
)
from sales.models import Invoice, InvoiceLine, Order, OrderLine
from sales.services import dispatch_invoice


@pytest.fixture
def planning_users(db, django_user_model):
    from django.contrib.auth.models import Group

    def _make(username, role_name):
        u = django_user_model.objects.create_user(username=username, password="password123")
        grp, _ = Group.objects.get_or_create(name=role_name)
        u.groups.add(grp)
        return u

    return {
        'admin': _make('admin_user', ROLE_ADMIN),
        'owner': _make('owner_user', ROLE_OWNER),
        'production': _make('prod_user', ROLE_PRODUCTION),
        'salesman': _make('sales_user', ROLE_SALESMAN),
    }


@pytest.mark.django_db
def test_low_stock_badge_triggers_and_clears_in_real_time(planning_users):
    """
    Part D Requirement:
    - Any raw material or packaging material whose live balance is at or below its reorder level
      gets a red badge and a count badge.
    - Low stock page shows item with current balance, reorder level, and suggested purchase qty (2x reorder level).
    - Real-time: alert appears immediately after an issue drops stock, and clears immediately when replenished.
    """
    client = Client()
    client.force_login(planning_users['production'])

    u_kg, _ = Unit.objects.get_or_create(code='kg', defaults={'name': 'Kilogram', 'unit_type': 'MASS'})
    u_g, _ = Unit.objects.get_or_create(code='g', defaults={'name': 'Gram', 'unit_type': 'MASS', 'is_base_unit': True})

    # Reorder level = 50 kg = 50,000 g
    oil, _ = Item.objects.get_or_create(
        code='RAW-OIL-ALERT',
        defaults={
            'name': 'Cooking Oil Alert',
            'type': 'RAW',
            'base_unit': u_g,
            'display_unit': u_kg,
            'reorder_level': Decimal('50000.0000'),
        }
    )

    # 1. Opening stock: 100 kg (100,000 g) > 50 kg threshold
    StockMovement.objects.create(
        item=oil,
        quantity=Decimal('100000.0000'),
        movement_type='OPENING',
        rate=Decimal('140.00'),
    )

    rep1 = get_low_stock_report()
    oil_rep1 = next((i for i in rep1['low_stock_items'] if i['code'] == 'RAW-OIL-ALERT'), None)
    assert oil_rep1 is None, "Should not be flagged as low stock when balance (100 kg) > reorder level (50 kg)"

    # 2. Issue movement drops balance by 60 kg -> remaining balance is 40 kg (40,000 g) <= 50 kg threshold
    StockMovement.objects.create(
        item=oil,
        quantity=Decimal('-60000.0000'),
        movement_type='PRODUCTION_ISSUE',
        rate=Decimal('140.00'),
    )

    rep2 = get_low_stock_report()
    oil_rep2 = next((i for i in rep2['low_stock_items'] if i['code'] == 'RAW-OIL-ALERT'), None)
    assert oil_rep2 is not None, "Must trigger low stock alert when balance (40 kg) <= reorder level (50 kg)"
    assert oil_rep2['balance_display'] == Decimal('40.00')
    assert oil_rep2['reorder_display'] == Decimal('50.00')
    # Suggested purchase to bring stock to 2x reorder level (2x 50 = 100 kg): 100 - 40 = 60 kg
    assert oil_rep2['suggested_purchase_display'] == Decimal('60.00')

    # View check
    resp_view = client.get(reverse('low_stock_list'))
    assert resp_view.status_code == 200
    content = resp_view.content.decode()
    assert 'Cooking Oil Alert' in content
    assert '40.00 kg' in content

    # 3. Replenish movement: inward purchase of 60 kg -> balance returns to 100 kg
    StockMovement.objects.create(
        item=oil,
        quantity=Decimal('60000.0000'),
        movement_type='PURCHASE',
        rate=Decimal('140.00'),
    )

    rep3 = get_low_stock_report()
    oil_rep3 = next((i for i in rep3['low_stock_items'] if i['code'] == 'RAW-OIL-ALERT'), None)
    assert oil_rep3 is None, "Alert must clear immediately after inward receipt replenishes stock"


@pytest.mark.django_db
def test_expired_batch_blocks_dispatch_unless_admin_override(planning_users):
    """
    Part D Requirement:
    - Block dispatch of expired batches (unless an Admin overrides with a recorded reason, logged to AuditLog).
    """
    admin_user = planning_users['admin']
    prod_user = planning_users['production']

    u_pkt, _ = Unit.objects.get_or_create(code='packet', defaults={'name': 'Packet', 'unit_type': 'COUNT', 'is_base_unit': True})

    murukku, _ = Item.objects.get_or_create(
        code='FG-MURUKKU-EXP',
        defaults={
            'name': 'Murukku 200 g Expired Test',
            'type': 'FINISHED',
            'base_unit': u_pkt,
            'display_unit': u_pkt,
            'track_batches': True,
        }
    )

    customer, _ = Customer.objects.get_or_create(
        name='Test Retailer Exp',
        defaults={'type': 'RETAILER', 'state': 'Tamil Nadu'}
    )

    # Inward stock of an EXPIRED batch (expired 10 days ago)
    today = timezone.now().date()
    past_date = today - timedelta(days=10)

    StockMovement.objects.create(
        item=murukku,
        quantity=Decimal('100.0000'),
        movement_type='PRODUCTION_OUTPUT',
        batch_no='BATCH-EXPIRED-99',
        expiry_date=past_date,
        rate=Decimal('30.00'),
    )

    # Create Invoice for 50 packets
    order = Order.objects.create(
        order_no='SO-EXP-001',
        customer=customer,
        salesman=admin_user,
        status='APPROVED',
    )
    OrderLine.objects.create(
        order=order,
        item=murukku,
        ordered_qty=Decimal('50.00'),
        approved_qty=Decimal('50.00'),
        price=Decimal('50.00'),
    )

    invoice = Invoice.objects.create(
        invoice_no='TN/26-27/9999',
        financial_year='26-27',
        order=order,
        customer=customer,
        customer_name=customer.name,
        customer_state=customer.state,
        place_of_supply=customer.state,
        invoice_date=today,
        taxable_total=Decimal('2500.00'),
        grand_total=Decimal('2625.00'),
        status='POSTED',
        created_by=admin_user,
    )
    InvoiceLine.objects.create(
        invoice=invoice,
        item=murukku,
        quantity=Decimal('50.00'),
        unit=u_pkt,
        rate=Decimal('50.00'),
        taxable_value=Decimal('2500.00'),
        line_total=Decimal('2625.00'),
    )

    # 1. Attempt dispatch WITHOUT override -> Must fail with ValueError
    with pytest.raises(ValueError, match="expired on"):
        dispatch_invoice(invoice, user=admin_user, override_expired=False)

    # 2. Non-admin user attempts dispatch with override -> Must fail with PermissionDenied
    with pytest.raises(PermissionDenied, match="Only an Administrator or Owner"):
        dispatch_invoice(
            invoice,
            user=prod_user,
            override_expired=True,
            override_reason="Supervisor approved sale",
        )

    # 3. Admin attempts dispatch with override but WITHOUT recorded reason -> Must fail
    with pytest.raises(ValueError, match="recorded reason is strictly required"):
        dispatch_invoice(
            invoice,
            user=admin_user,
            override_expired=True,
            override_reason="",
        )

    # 4. Admin attempts dispatch WITH override and recorded reason -> Succeeds and logs to AuditLog!
    dispatch = dispatch_invoice(
        invoice,
        user=admin_user,
        override_expired=True,
        override_reason="Lab test verified batch safety for fast consumption",
    )
    assert dispatch is not None
    assert dispatch.lines.count() == 1

    # Check AuditLog entry
    audit_entry = AuditLog.objects.filter(
        action='OVERRIDE_EXPIRED_DISPATCH',
        object_id=str(invoice.id)
    ).first()
    assert audit_entry is not None
    assert audit_entry.user == admin_user
    assert audit_entry.changes['batch_no'] == 'BATCH-EXPIRED-99'
    assert 'Lab test verified batch safety' in audit_entry.changes['reason']


@pytest.mark.django_db
def test_production_planning_shortage_roundup_and_material_deficits(planning_users):
    """
    Part D Requirement:
    - Planning view looks at all approved/submitted orders not yet dispatched.
    - Computes finished goods demand, subtracts finished goods stock to find shortage.
    - Rounds UP to whole batches using BOM yield.
    - Explodes required batches through BOM to calculate materials needed vs available.
    - Flags exact deficit:
      "To fulfil pending orders, make 2 batches of Murukku 200 g. Flour needed: 80 kg, available: 120 kg (OK). Oil needed: 20 L, available: 19.5 L (SHORT by 0.5 L)."
    - "Create run from plan" button pre-fills production run form.
    """
    admin_user = planning_users['admin']

    u_pkt, _ = Unit.objects.get_or_create(code='packet', defaults={'name': 'Packet', 'unit_type': 'COUNT', 'is_base_unit': True})
    u_kg, _ = Unit.objects.get_or_create(code='kg', defaults={'name': 'Kilogram', 'unit_type': 'MASS'})
    u_g, _ = Unit.objects.get_or_create(code='g', defaults={'name': 'Gram', 'unit_type': 'MASS', 'is_base_unit': True})
    u_l, _ = Unit.objects.get_or_create(code='l', defaults={'name': 'Litre', 'unit_type': 'VOLUME'})
    u_ml, _ = Unit.objects.get_or_create(code='ml', defaults={'name': 'Millilitre', 'unit_type': 'VOLUME', 'is_base_unit': True})

    # Finished Product: Murukku 200 g
    murukku, _ = Item.objects.get_or_create(
        code='FG-MURUKKU-PLAN',
        defaults={
            'name': 'Murukku 200 g',
            'type': 'FINISHED',
            'base_unit': u_pkt,
            'display_unit': u_pkt,
        }
    )

    # Raw materials: Flour (base g, disp kg), Oil (base ml, disp l)
    flour, _ = Item.objects.get_or_create(
        code='RAW-FLOUR-PLAN',
        defaults={
            'name': 'Flour',
            'type': 'RAW',
            'base_unit': u_g,
            'display_unit': u_kg,
        }
    )
    oil, _ = Item.objects.get_or_create(
        code='RAW-OIL-PLAN',
        defaults={
            'name': 'Oil',
            'type': 'RAW',
            'base_unit': u_ml,
            'display_unit': u_l,
        }
    )

    # BOM for Murukku 200 g: 1 batch = 200 packets.
    # Flour: 40 kg (40,000 g), Oil: 10 L (10,000 ml)
    bom, _ = BOM.objects.get_or_create(
        finished_product=murukku,
        name='Murukku 200g Recipe',
        defaults={'expected_yield_packets': Decimal('200.00'), 'is_active': True}
    )
    BOMLine.objects.get_or_create(
        bom=bom,
        item=flour,
        defaults={'qty_per_batch': Decimal('40.0000'), 'unit': u_kg}
    )
    BOMLine.objects.get_or_create(
        bom=bom,
        item=oil,
        defaults={'qty_per_batch': Decimal('10.0000'), 'unit': u_l}
    )

    # Available stock:
    # Finished goods: 50 packets
    StockMovement.objects.create(
        item=murukku,
        quantity=Decimal('50.0000'),
        movement_type='OPENING',
    )
    # Flour: 120 kg = 120,000 g
    StockMovement.objects.create(
        item=flour,
        quantity=Decimal('120000.0000'),
        movement_type='OPENING',
    )
    # Oil: 19.5 L = 19,500 ml
    StockMovement.objects.create(
        item=oil,
        quantity=Decimal('19500.0000'),
        movement_type='OPENING',
    )

    # Customer places order for 350 packets (Demand = 350 pkts)
    # Available = 50 pkts -> Shortage = 300 pkts.
    # Batches needed = ceil(300 / 200) = 2 batches!
    customer, _ = Customer.objects.get_or_create(name='Plan Retailer', defaults={'type': 'RETAILER'})
    order = Order.objects.create(
        order_no='SO-PLAN-001',
        customer=customer,
        salesman=admin_user,
        status='SUBMITTED',
    )
    OrderLine.objects.create(
        order=order,
        item=murukku,
        ordered_qty=Decimal('350.00'),
        approved_qty=Decimal('350.00'),
        price=Decimal('50.00'),
    )

    # Compute production plan
    plan_result = get_production_plan()
    plan = next((p for p in plan_result['plans'] if p['product_code'] == 'FG-MURUKKU-PLAN'), None)
    assert plan is not None

    assert plan['demand_pkts'] == Decimal('350.00')
    assert plan['available_stock'] == Decimal('50.00')
    assert plan['shortage'] == Decimal('300.00')
    assert plan['batches_needed'] == 2, "Shortage of 300 with BOM yield 200 must round UP to 2 batches"

    # Materials for 2 batches:
    # Flour needed: 2 * 40 kg = 80 kg. Available: 120 kg -> OK
    # Oil needed: 2 * 10 L = 20 L. Available: 19.5 L -> SHORT by 0.5 L
    mat_flour = next(m for m in plan['materials'] if m['code'] == 'RAW-FLOUR-PLAN')
    mat_oil = next(m for m in plan['materials'] if m['code'] == 'RAW-OIL-PLAN')

    assert mat_flour['needed_display'] == Decimal('80.00')
    assert mat_flour['available_display'] == Decimal('120.00')
    assert mat_flour['is_short'] is False
    assert mat_flour['status_phrase'] == 'OK'

    assert mat_oil['needed_display'] == Decimal('20.00')
    assert mat_oil['available_display'] == Decimal('19.50')
    assert mat_oil['is_short'] is True
    assert 'SHORT by 0.5' in mat_oil['status_phrase']

    # Exact friendly sentence verification:
    # "To fulfil pending orders, make 2 batches of Murukku 200 g. Flour needed: 80 kg, available: 120 kg (OK). Oil needed: 20 L, available: 19.5 L (SHORT by 0.5 L)."
    msg = plan['summary_message']
    assert 'To fulfil pending orders, make 2 batches of Murukku 200 g' in msg
    assert 'Flour needed: 80 kg, available: 120 kg (OK)' in msg
    assert 'Oil needed: 20 L, available: 19.5 L (SHORT by 0.5' in msg

    # View verification
    client = Client()
    client.force_login(admin_user)
    resp = client.get(reverse('production_planning'))
    assert resp.status_code == 200
    content = resp.content.decode()
    assert 'To fulfil pending orders, make 2 batches of Murukku 200 g' in content
    assert 'Create Run from Plan' in content
    assert f"product={murukku.id}&amp;batches=2" in content or f"product={murukku.id}&batches=2" in content
