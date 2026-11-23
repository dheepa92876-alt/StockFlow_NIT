import pytest
from datetime import date
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.models import AuditLog
from inventory.models import Purchase, StockMovement
from inventory.services.ledger import get_balance, get_weighted_avg_rate
from masters.models import BOM, Customer, Item, Supplier, Unit
from production.models import ProductionRun, ProductionRunLine
from production.services.costing import run_cost
from production.services.run import create_production_run, post_run

User = get_user_model()


@pytest.fixture(autouse=True)
def benchmark_seed(db):
    """Seed benchmark data for all production screen tests."""
    from django.core.management import call_command
    call_command('seed_benchmark')


@pytest.fixture
def production_user():
    return User.objects.get(username='production')


@pytest.fixture
def admin_user():
    return User.objects.get(username='admin')


@pytest.fixture
def owner_user():
    return User.objects.get(username='owner')


@pytest.fixture
def salesman_a():
    return User.objects.get(username='salesmanA')


@pytest.fixture
def accountant_user():
    return User.objects.get(username='accountant')


@pytest.fixture
def murukku():
    return Item.objects.get(code='FG-MURUKKU-200')


@pytest.fixture
def bom(murukku):
    return BOM.objects.get(finished_product=murukku)


@pytest.fixture
def supplier():
    return Supplier.objects.get(name='Trichy Flour Mills')


@pytest.fixture
def flour():
    return Item.objects.get(code='RM-FLOUR')


@pytest.fixture
def oil():
    return Item.objects.get(code='RM-OIL')


@pytest.fixture
def spice():
    return Item.objects.get(code='RM-SPICE')


@pytest.fixture
def pouch():
    return Item.objects.get(code='PM-POUCH')


@pytest.fixture
def carton():
    return Item.objects.get(code='PM-CARTON')


# ==============================================================================
# 1. View Permissions Tests
# ==============================================================================

@pytest.mark.django_db
def test_production_screens_permissions(production_user, admin_user, owner_user, salesman_a, accountant_user):
    """
    Verify role-based access:
    - Production, Admin, and Owner have full access to production screens.
    - Salesman is forbidden (403 Forbidden).
    - Unauthenticated is redirected to login.
    - Accountant has read-only access (GET allowed, POST forbidden).
    """
    client = Client()

    # Unauthenticated -> redirect to login
    resp = client.get(reverse('production_runs'))
    assert resp.status_code == 302
    assert reverse('login') in resp.url

    # Salesman -> 403 Forbidden
    client.force_login(salesman_a)
    assert client.get(reverse('production_runs')).status_code == 403
    assert client.get(reverse('production_run_new')).status_code == 403
    assert client.get(reverse('production_stock')).status_code == 403
    assert client.get(reverse('production_receipts')).status_code == 403
    assert client.get(reverse('production_suppliers')).status_code == 403

    # Production user -> 200 OK
    client.force_login(production_user)
    assert client.get(reverse('production_runs')).status_code == 200
    assert client.get(reverse('production_run_new')).status_code == 200
    assert client.get(reverse('production_stock')).status_code == 200
    assert client.get(reverse('production_stock_table')).status_code == 200
    assert client.get(reverse('production_receipts')).status_code == 200
    assert client.get(reverse('purchase_receipt_new')).status_code == 200
    assert client.get(reverse('production_suppliers')).status_code == 200

    # Admin user -> 200 OK
    client.force_login(admin_user)
    assert client.get(reverse('production_runs')).status_code == 200
    assert client.get(reverse('production_stock')).status_code == 200

    # Owner user -> 200 OK
    client.force_login(owner_user)
    assert client.get(reverse('production_runs')).status_code == 200
    assert client.get(reverse('production_stock')).status_code == 200

    # Accountant user -> GET allowed (200), POST forbidden (403)
    client.force_login(accountant_user)
    assert client.get(reverse('production_runs')).status_code == 200
    assert client.get(reverse('production_stock')).status_code == 200
    resp_post = client.post(reverse('supplier_new'), {'name': 'Test Supplier'})
    assert resp_post.status_code == 403


# ==============================================================================
# 2. Purchase Receipt Entry & Real-Time Stock Page Test (Rule 4 & Rule 9)
# ==============================================================================

@pytest.mark.django_db
def test_purchase_receipt_entry_and_immediate_stock_reflection(production_user, supplier, flour):
    """
    Test purchase receipt entry through the view:
    - Verifies purchase is created and posted via post_purchase.
    - Tests Rule 4 & Rule 9: The stock page reflects a new purchase immediately
      without caching or delay.
    """
    client = Client()
    client.force_login(production_user)

    # 1. Initial flour balance is 100 kg (100,000 g) from OPENING movements
    initial_flour_bal = get_balance(flour)
    assert initial_flour_bal == Decimal('100000.0000')

    # Initial stock page view
    resp_stock_initial = client.get(reverse('production_stock'))
    assert resp_stock_initial.status_code == 200
    assert b"RM-FLOUR" in resp_stock_initial.content
    assert b"100.00" in resp_stock_initial.content

    # Partial table view
    resp_table_initial = client.get(reverse('production_stock_table'))
    assert resp_table_initial.status_code == 200
    assert b"100.00" in resp_table_initial.content

    # 2. Post a new purchase receipt for 60 kg flour at 45/kg
    u_kg = Unit.objects.get(code='kg')
    receipt_data = {
        'supplier_id': supplier.id,
        'supplier_invoice_no': 'PO-TEST-001',
        'date': timezone.now().date().isoformat(),
        'notes': 'Test Flour procurement',
        'item_id[]': [flour.id],
        'quantity[]': ['60.00'],
        'unit_id[]': [u_kg.id],
        'rate[]': ['45.00'],
        'gst_rate[]': ['5.00'],
        'batch_no[]': ['LOT-FL-99'],
        'expiry_date[]': [''],
    }

    post_resp = client.post(reverse('purchase_receipt_new'), receipt_data, follow=True)
    assert post_resp.status_code == 200

    # Verify purchase was created and posted
    purchase = Purchase.objects.get(supplier_invoice_no='PO-TEST-001')
    assert purchase.status == 'POSTED'
    assert purchase.taxable_amount == Decimal('2700.00')  # 60 * 45 = 2700
    assert purchase.total_amount == Decimal('2835.00')   # 2700 + 5% GST (135) = 2835

    # Verify StockMovement was created in base units (60 kg -> 60,000 g)
    movement = StockMovement.objects.get(source_type='PURCHASE', source_id=str(purchase.pk))
    assert movement.quantity == Decimal('60000.0000')
    assert movement.item == flour

    # 3. Rule 4 & 9: Verify stock page reflects 160.00 kg immediately!
    new_flour_bal = get_balance(flour)
    assert new_flour_bal == Decimal('160000.0000')

    resp_stock_after = client.get(reverse('production_stock'))
    assert resp_stock_after.status_code == 200
    assert b"160.00" in resp_stock_after.content

    resp_table_after = client.get(reverse('production_stock_table'))
    assert resp_table_after.status_code == 200
    assert b"160.00" in resp_table_after.content

    # Detail page of receipt
    detail_resp = client.get(reverse('purchase_receipt_detail', kwargs={'pk': purchase.pk}))
    assert detail_resp.status_code == 200
    assert b"PO-TEST-001" in detail_resp.content
    assert b"60000" in detail_resp.content


# ==============================================================================
# 3. Production Run Form POST & Costing / Variances Test
# ==============================================================================

@pytest.mark.django_db
def test_production_run_form_posts_through_post_run(production_user, murukku, bom, flour, oil, spice, pouch, carton):
    """
    Test submitting the production run form:
    - Posts through post_run.
    - Creates negative PRODUCTION_ISSUE movements for ingredients.
    - Creates positive PRODUCTION_OUTPUT movement for finished goods.
    - Updates stock ledger immediately.
    - Calculates variances and flags if beyond tolerance.
    - Calculates costing: cost per packet, selling price, margin, material vs overhead.
    """
    client = Client()
    client.force_login(production_user)

    # Initial finished goods balance is 50 pkts
    assert get_balance(murukku) == Decimal('50.0000')

    # Initial flour is 100 kg (100,000 g)
    assert get_balance(flour) == Decimal('100000.0000')

    # 1 batch of Murukku 200 g:
    # Planned: flour 40 kg, oil 10 L, spice 1.2 kg, pouch 200 pc, carton 10 pc
    # Actual issue:
    # flour 40 kg, oil 10.5 L (flagged +5%), spice 1.2 kg, pouch 194 pc, carton 9 pc
    # Actual good output: 188 pkts (flagged -6% yield)
    # Damaged pouches: 6
    # Labour: ₹200.00, Power/gas: ₹150.00
    form_data = {
        'product_id': murukku.id,
        'bom_id': bom.id,
        'batches': '1.0',
        'run_date': timezone.now().date().isoformat(),
        'run_no': 'PR-TEST-1001',
        'actual_good_output': '188.00',
        'damaged_pouches': '6',
        'cartons_used': '9',
        'labour_cost': '200.00',
        'power_gas_cost': '150.00',
        'other_overheads': '0.00',
        'batch_no': 'LOT-TEST-MURUKKU-01',
        'wastage_notes': '6 pouches damaged during packaging. High oil absorption.',
        f'line_actual_{flour.id}': '40.00',
        f'line_actual_{oil.id}': '10.50',
        f'line_actual_{spice.id}': '1.20',
        f'line_actual_{pouch.id}': '194.00',
        f'line_actual_{carton.id}': '9.00',
    }

    resp = client.post(reverse('production_run_new'), form_data, follow=True)
    assert resp.status_code == 200

    # 1. Verify ProductionRun is created and POSTED
    run = ProductionRun.objects.get(run_no='PR-TEST-1001')
    assert run.status == 'POSTED'
    assert run.actual_good_output == Decimal('188.00')
    assert run.expected_output == Decimal('200.00')

    # 2. Verify Variances
    # Yield variance: (188 - 200) / 200 * 100 = -6.00% -> Flagged (tolerance is 3%)
    assert run.yield_variance_percent == Decimal('-6.00')
    assert run.yield_flagged is True

    # Oil line variance: (10.5 - 10.0) / 10.0 * 100 = +5.00% -> Flagged
    oil_line = run.lines.get(item=oil)
    assert oil_line.variance_percent == Decimal('5.00')
    assert oil_line.flagged is True

    # Flour line variance: 40 - 40 = 0% -> Not flagged
    flour_line = run.lines.get(item=flour)
    assert flour_line.variance_percent == Decimal('0.00')
    assert flour_line.flagged is False

    # 3. Verify Stock Ledger Movements
    # Finished goods increased by 188 pkts: 50 + 188 = 238 pkts
    fg_balance = get_balance(murukku)
    assert fg_balance == Decimal('238.0000')

    # Output movement
    output_mov = StockMovement.objects.get(
        source_type='PRODUCTION_RUN',
        source_id=str(run.pk),
        movement_type='PRODUCTION_OUTPUT'
    )
    assert output_mov.quantity == Decimal('188.0000')
    assert output_mov.item == murukku

    # Flour decreased by 40 kg (40,000 g): 100,000 - 40,000 = 60,000 g
    flour_balance = get_balance(flour)
    assert flour_balance == Decimal('60000.0000')

    # 4. Verify Costing & Result Card
    costing = run_cost(run)
    assert costing.good_packets == Decimal('188.00')
    assert costing.overhead_cost == Decimal('350.00')  # 200 + 150
    assert costing.material_cost > Decimal('0.00')
    assert costing.cost_per_packet > Decimal('0.00')
    assert costing.selling_price == Decimal('50.00')
    assert costing.margin_amount > Decimal('0.00')
    assert costing.margin_percent > Decimal('0.00')

    # 5. Detail view renders result card and stock movements
    detail_resp = client.get(reverse('production_run_detail', kwargs={'pk': run.pk}))
    assert detail_resp.status_code == 200
    assert b"PR-TEST-1001" in detail_resp.content
    assert b"Production Costing" in detail_resp.content
    assert str(costing.cost_per_packet).encode() in detail_resp.content
    assert b"Stock Movements Created" in detail_resp.content
    assert b"Audit Log History" in detail_resp.content


# ==============================================================================
# 4. Edit Posted Run via edit_posted_run Test
# ==============================================================================

@pytest.mark.django_db
def test_edit_posted_run_view(production_user, murukku, bom, flour, oil, spice, pouch, carton):
    """
    Test editing a posted run:
    - View calls edit_posted_run.
    - Creates reversing ADJUSTMENT movements.
    - Reposts fresh movements and updates balances.
    - Records EDIT_POSTED entry in AuditLog.
    """
    client = Client()
    client.force_login(production_user)

    # 1. Create and post an initial run
    run = create_production_run(
        product=murukku,
        bom=bom,
        batches=Decimal('1.0'),
        actual_good_output=Decimal('190.00'),
        lines_data=[
            {'item': flour, 'planned_qty': Decimal('40.0'), 'issued_qty': Decimal('40.0'), 'unit': Unit.objects.get(code='kg')},
            {'item': oil, 'planned_qty': Decimal('10.0'), 'issued_qty': Decimal('10.0'), 'unit': Unit.objects.get(code='litre')},
            {'item': spice, 'planned_qty': Decimal('1.2'), 'issued_qty': Decimal('1.2'), 'unit': Unit.objects.get(code='kg')},
            {'item': pouch, 'planned_qty': Decimal('200.0'), 'issued_qty': Decimal('195.0'), 'unit': Unit.objects.get(code='piece')},
            {'item': carton, 'planned_qty': Decimal('10.0'), 'issued_qty': Decimal('10.0'), 'unit': Unit.objects.get(code='piece')},
        ],
        labour_cost=Decimal('200.00'),
        power_gas_cost=Decimal('150.00'),
        user=production_user,
    )
    post_run(run, user=production_user)
    assert run.actual_good_output == Decimal('190.00')
    assert get_balance(murukku) == Decimal('240.0000')  # 50 + 190

    # 2. Edit posted run via view: change actual output to 195 packets
    edit_data = {
        'actual_good_output': '195.00',
        'labour_cost': '220.00',
        'power_gas_cost': '160.00',
        'other_overheads': '0.00',
        'wastage_notes': 'Recalibrated packing scale.',
    }
    for line in run.lines.all():
        edit_data[f'line_issued_{line.id}'] = str(line.issued_qty)

    resp = client.post(reverse('production_run_edit', kwargs={'pk': run.pk}), edit_data, follow=True)
    assert resp.status_code == 200

    run.refresh_from_db()
    assert run.actual_good_output == Decimal('195.00')
    assert run.labour_cost == Decimal('220.00')

    # Finished goods balance should reflect 195: 50 + 195 = 245
    assert get_balance(murukku) == Decimal('245.0000')

    # AuditLog must contain EDIT_POSTED
    audit = AuditLog.objects.filter(model_name='ProductionRun', object_id=str(run.pk), action='EDIT_POSTED').first()
    assert audit is not None


# ==============================================================================
# 5. Supplier List and Add Form Test
# ==============================================================================

@pytest.mark.django_db
def test_supplier_list_and_add(production_user):
    """
    Test viewing supplier list and creating a new supplier.
    """
    client = Client()
    client.force_login(production_user)

    # View list
    resp = client.get(reverse('production_suppliers'))
    assert resp.status_code == 200
    assert b"Trichy Flour Mills" in resp.content

    # Add new supplier
    supplier_data = {
        'name': 'Madurai Spices Ltd',
        'gstin': '33MADUR0000A1Z1',
        'state': 'Tamil Nadu',
        'phone': '9876543210',
        'address': '45 Spice Market, Madurai',
    }
    resp_add = client.post(reverse('supplier_new'), supplier_data, follow=True)
    assert resp_add.status_code == 200
    assert Supplier.objects.filter(name='Madurai Spices Ltd').exists()
