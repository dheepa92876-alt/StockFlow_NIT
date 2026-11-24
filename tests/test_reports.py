from datetime import date, timedelta
from decimal import Decimal
import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.permissions import ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_OWNER, ROLE_PRODUCTION, ROLE_SALESMAN
from inventory.models import StockMovement
from inventory.services.ledger import get_balance, get_ledger, post_movement
from inventory.services.purchase import create_purchase, post_purchase
from masters.models import BOM, Customer, Item, Supplier, Unit
from production.services.costing import run_cost
from production.services.run import create_production_run, post_run
from reports.services import (
    get_ageing_report,
    get_collections_report,
    get_cost_and_margin_report,
    get_customer_wise_sales,
    get_outstanding_report,
    get_product_wise_sales,
    get_production_report,
    get_purchase_register_report,
    get_sales_register,
    get_stock_ledger_report,
    get_stock_summary_report,
)
from sales.models import CreditNote, Invoice, Payment
from sales.services.credit_note import return_goods
from sales.services.dispatch import dispatch_invoice
from sales.services.invoice import create_invoice
from sales.services.orders import approve_order, create_order
from sales.services.payment import record_payment

User = get_user_model()


@pytest.fixture(autouse=True)
def benchmark_seed(db):
    """Seed benchmark database for report testing."""
    call_command('seed_benchmark')


@pytest.fixture
def accountant_user():
    return User.objects.get(username='accountant')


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
def salesman_b():
    return User.objects.get(username='salesmanB')


@pytest.fixture
def production_user():
    return User.objects.get(username='production')


@pytest.fixture
def retailer_a():
    return Customer.objects.get(name='Retailer A')


@pytest.fixture
def distributor_b():
    return Customer.objects.get(name='Distributor B')


@pytest.fixture
def murukku():
    return Item.objects.get(code='FG-MURUKKU-200')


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


@pytest.fixture
def standard_flow_data(admin_user, production_user, salesman_a, salesman_b, retailer_a, distributor_b, murukku, flour, oil, spice, pouch, carton):
    """
    Executes a complete business flow:
    - Purchase raw materials with GST
    - Run production with yield and material variance
    - Create orders, invoices with GST, and dispatches
    - Issue goods return / credit note
    - Record customer payments in multiple modes
    """
    today = timezone.now().date()
    yesterday = today - timedelta(days=1)
    two_days_ago = today - timedelta(days=2)
    u_kg = Unit.objects.get(code='kg')
    u_l = Unit.objects.get(code='litre')
    u_pc = Unit.objects.get(code='piece')
    supplier = Supplier.objects.get(name='Trichy Flour Mills')
    bom = BOM.objects.get(finished_product=murukku, name='Murukku 200 g Standard BOM')

    # 1. Purchase Flour
    purchase = create_purchase(
        supplier=supplier,
        supplier_invoice_no="INV-PO-REP-01",
        date_val=two_days_ago,
        lines_data=[{
            'item': flour,
            'quantity': Decimal('60.0000'),
            'unit': u_kg,
            'rate': Decimal('45.00'),
            'gst_rate': Decimal('5.00'),
        }],
        user=admin_user,
    )
    post_purchase(purchase, user=admin_user)

    # 2. Production Run
    run = create_production_run(
        product=murukku,
        bom=bom,
        batches=Decimal('1.0000'),
        run_date=yesterday,
        run_no="PR-REP-01",
        actual_good_output=Decimal('188.00'),
        lines_data=[
            {'item': flour, 'planned_qty': Decimal('40.0000'), 'issued_qty': Decimal('40.0000'), 'unit': u_kg},
            {'item': oil, 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('10.5000'), 'unit': u_l},
            {'item': spice, 'planned_qty': Decimal('1.2000'), 'issued_qty': Decimal('1.2000'), 'unit': u_kg},
            {'item': pouch, 'planned_qty': Decimal('200.0000'), 'issued_qty': Decimal('194.0000'), 'unit': u_pc},
            {'item': carton, 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('9.0000'), 'unit': u_pc},
        ],
        wastage_notes="6 pouches damaged during packaging.",
        user=production_user,
    )
    run.labour_cost = Decimal('1200.00')
    run.power_gas_cost = Decimal('600.00')
    run.save()
    post_run(run, user=production_user)

    # 3. Order & Invoice 1 (Retailer A, Tamil Nadu - Intra-state)
    order_a = create_order(
        salesman=salesman_a,
        customer=retailer_a,
        lines=[{'item': murukku, 'ordered_qty': Decimal('100.00')}],
    )
    approve_order(order_a, admin=admin_user, mode='full')
    inv_a = create_invoice(order_a, user=admin_user, invoice_date=yesterday)
    dispatch_invoice(inv_a, user=admin_user)

    # 4. Partial Return / Credit Note on Invoice 1 (10 packets returned)
    cn = return_goods(
        invoice=inv_a,
        lines=[{'item': murukku, 'quantity': Decimal('10.00')}],
        user=admin_user,
        reason="Retailer damaged packaging on delivery",
    )

    # 5. Payment from Retailer A
    record_payment(
        customer=retailer_a,
        amount=Decimal('2000.00'),
        invoice=inv_a,
        mode='UPI',
        reference='UPI-REP-001',
        date=today,
        user=admin_user,
    )

    # 6. Order & Invoice 2 (Distributor B, Karnataka - Inter-state)
    order_b = create_order(
        salesman=salesman_b,
        customer=distributor_b,
        lines=[{'item': murukku, 'ordered_qty': Decimal('50.00')}],
    )
    approve_order(order_b, admin=admin_user, mode='full')
    inv_b = create_invoice(order_b, user=admin_user, invoice_date=today)
    dispatch_invoice(inv_b, user=admin_user)

    # 7. Payment from Distributor B
    record_payment(
        customer=distributor_b,
        amount=Decimal('1000.00'),
        invoice=inv_b,
        mode='BANK_TRANSFER',
        reference='NEFT-REP-002',
        date=today,
        user=admin_user,
    )

    return {
        'purchase': purchase,
        'run': run,
        'invoice_a': inv_a,
        'credit_note': cn,
        'invoice_b': inv_b,
    }


# ==============================================================================
# 1. MANDATORY RECONCILIATION TESTS
# ==============================================================================

@pytest.mark.django_db
def test_reconciliation_stock_summary_closing_equals_ledger_sum_all_items(standard_flow_data):
    """
    Mandatory Reconciliation Requirement:
    Stock summary closing balance equals the ledger sum for every item in masters.Item.
    Reconciles: opening_balance + receipts - issues + adjustments == closing_balance == get_balance(item).
    """
    all_items = list(Item.objects.all())
    assert len(all_items) > 0

    # 1. Full date range (no filters)
    summary_report = get_stock_summary_report()
    summary_map = {row['item'].id: row for row in summary_report['rows']}

    for item in all_items:
        assert item.id in summary_map, f"Item {item.code} missing from stock summary report"
        row = summary_map[item.id]

        expected_ledger_balance = get_balance(item)
        assert row['closing_balance'] == expected_ledger_balance, (
            f"Stock summary closing balance mismatch for {item.code}: "
            f"summary={row['closing_balance']} vs ledger={expected_ledger_balance}"
        )

        # Mathematical continuity invariant
        computed_closing = row['opening_balance'] + row['receipts'] - row['issues'] + row['adjustments']
        assert computed_closing == row['closing_balance'], (
            f"Continuity equation failed for {item.code}: "
            f"{row['opening_balance']} + {row['receipts']} - {row['issues']} + {row['adjustments']} != {row['closing_balance']}"
        )

    # 2. Date-filtered range: up to yesterday
    yesterday = timezone.now().date() - timedelta(days=1)
    filtered_summary = get_stock_summary_report(date_to=yesterday)
    filtered_map = {row['item'].id: row for row in filtered_summary['rows']}

    for item in all_items:
        row = filtered_map[item.id]
        expected_as_of = get_balance(item, as_of=yesterday)
        assert row['closing_balance'] == expected_as_of, (
            f"Date-filtered stock summary mismatch for {item.code} as of {yesterday}: "
            f"summary={row['closing_balance']} vs ledger_as_of={expected_as_of}"
        )


@pytest.mark.django_db
def test_reconciliation_sales_register_total_equals_posted_invoices_minus_credit_notes(standard_flow_data):
    """
    Mandatory Reconciliation Requirement:
    The sales register total equals the sum of posted invoices minus credit notes.
    """
    posted_invoices = list(Invoice.objects.filter(status='POSTED'))
    credit_notes = list(CreditNote.objects.all())

    assert len(posted_invoices) >= 2
    assert len(credit_notes) >= 1

    expected_gross = sum((inv.grand_total for inv in posted_invoices), Decimal('0.00'))
    expected_credits = sum((cn.amount for cn in credit_notes), Decimal('0.00'))
    expected_net = expected_gross - expected_credits

    report = get_sales_register()
    totals = report.totals

    assert totals['gross_total'] == expected_gross
    assert totals['total_credits'] == expected_credits
    assert totals['net_total'] == expected_net
    assert len(report.invoices) == len(posted_invoices)
    assert len(report.credit_notes) == len(credit_notes)


@pytest.mark.django_db
def test_rule_4_and_9_adding_stock_changes_balance_and_summary_immediately(murukku, admin_user):
    """
    Rule 4 & 9: Real-time stock.
    Posting an inventory movement immediately updates get_balance() and the stock summary report.
    """
    initial_balance = get_balance(murukku)
    initial_summary = get_stock_summary_report()
    m_row_init = next(r for r in initial_summary['rows'] if r['item'].id == murukku.id)
    assert m_row_init['closing_balance'] == initial_balance

    # Post an immediate stock adjustment of +25 packets
    post_movement(
        item=murukku,
        qty=Decimal('25.0000'),
        movement_type='ADJUSTMENT',
        source=('MANUAL_TEST', 999),
        user=admin_user,
        remarks="Real-time stock audit verification",
    )

    new_balance = get_balance(murukku)
    assert new_balance == initial_balance + Decimal('25.0000')

    # Instant reflection in stock summary report without delay or caching
    new_summary = get_stock_summary_report()
    m_row_new = next(r for r in new_summary['rows'] if r['item'].id == murukku.id)
    assert m_row_new['closing_balance'] == new_balance
    assert m_row_new['adjustments'] == m_row_init['adjustments'] + Decimal('25.0000')


# ==============================================================================
# 2. SALES REPORTS SERVICES & VIEWS
# ==============================================================================

@pytest.mark.django_db
def test_sales_register_service_and_view(standard_flow_data, accountant_user):
    """Test get_sales_register service and SalesRegisterView (desktop table & mobile cards)."""
    client = Client()
    client.force_login(accountant_user)

    url = reverse('report_sales_register')
    resp = client.get(url)
    assert resp.status_code == 200
    assert 'Sales Register' in resp.content.decode()

    # Verify presence of invoices, credit note, and responsive classes
    inv_a = standard_flow_data['invoice_a']
    cn = standard_flow_data['credit_note']
    assert inv_a.invoice_no in resp.content.decode()
    assert cn.credit_note_no in resp.content.decode()

    # Mobile & desktop responsive elements
    content = resp.content.decode()
    assert 'md:hidden' in content
    assert '<table' in content

    # Test date filtering
    today = timezone.now().date()
    yesterday = today - timedelta(days=1)
    resp_filtered = client.get(f"{url}?date_from={yesterday}&date_to={yesterday}")
    assert resp_filtered.status_code == 200
    assert inv_a.invoice_no in resp_filtered.content.decode()


@pytest.mark.django_db
def test_customer_wise_sales_service_and_view(standard_flow_data, accountant_user, retailer_a, distributor_b):
    """Test get_customer_wise_sales service and CustomerSalesView."""
    report = get_customer_wise_sales()
    assert report['totals']['customer_count'] >= 2
    ret_row = next(r for r in report['rows'] if r['id'] == retailer_a.id)
    assert ret_row['invoices_count'] >= 1
    assert ret_row['credits_total'] > Decimal('0.00')
    assert ret_row['net_sales'] == ret_row['gross_total'] - ret_row['credits_total']

    client = Client()
    client.force_login(accountant_user)
    resp = client.get(reverse('report_customer_sales'))
    assert resp.status_code == 200
    assert 'Customer-wise Sales' in resp.content.decode()
    assert retailer_a.name in resp.content.decode()
    assert distributor_b.name in resp.content.decode()


@pytest.mark.django_db
def test_product_wise_sales_service_and_view(standard_flow_data, accountant_user, murukku):
    """Test get_product_wise_sales service and ProductSalesView."""
    report = get_product_wise_sales()
    assert report['totals']['product_count'] >= 1
    m_row = next(r for r in report['rows'] if r['id'] == murukku.id)
    assert m_row['quantity'] == Decimal('150.0000')  # 100 + 50 packets sold
    assert m_row['avg_rate'] == Decimal('50.00')

    client = Client()
    client.force_login(accountant_user)
    resp = client.get(reverse('report_product_sales'))
    assert resp.status_code == 200
    assert 'Product-wise Sales' in resp.content.decode()
    assert murukku.name in resp.content.decode()


# ==============================================================================
# 3. PURCHASE REGISTER REPORT SERVICE & VIEW
# ==============================================================================

@pytest.mark.django_db
def test_purchase_register_service_and_view(standard_flow_data, accountant_user):
    """Test get_purchase_register_report service and PurchaseRegisterView."""
    report = get_purchase_register_report()
    assert len(report['rows']) >= 1
    p_row = report['rows'][0]
    assert p_row.supplier_invoice_no == "INV-PO-REP-01"
    assert p_row.taxable_amount == Decimal('2700.00')  # 60 kg * 45
    assert p_row.total_amount == Decimal('2835.00')  # 2700 + 5% GST (135)

    client = Client()
    client.force_login(accountant_user)
    resp = client.get(reverse('report_purchase_register'))
    assert resp.status_code == 200
    assert 'Purchase Register' in resp.content.decode()
    assert "INV-PO-REP-01" in resp.content.decode()


# ==============================================================================
# 4. STOCK SUMMARY AND STOCK LEDGER SERVICES & VIEWS
# ==============================================================================

@pytest.mark.django_db
def test_stock_summary_type_filtering(standard_flow_data, accountant_user):
    """Test type filtering (RAW, PACKAGING, FINISHED) in stock summary."""
    client = Client()
    client.force_login(accountant_user)

    url = reverse('report_stock_summary')

    # Filter RAW
    resp_raw = client.get(f"{url}?type=RAW")
    assert resp_raw.status_code == 200
    assert 'RM-FLOUR' in resp_raw.content.decode()
    assert 'PM-POUCH' not in resp_raw.content.decode()
    assert 'FG-MURUKKU-200' not in resp_raw.content.decode()

    # Filter PACKAGING
    resp_pkg = client.get(f"{url}?type=PACKAGING")
    assert resp_pkg.status_code == 200
    assert 'PM-POUCH' in resp_pkg.content.decode()
    assert 'RM-FLOUR' not in resp_pkg.content.decode()

    # Filter FINISHED
    resp_fg = client.get(f"{url}?type=FINISHED")
    assert resp_fg.status_code == 200
    assert 'FG-MURUKKU-200' in resp_fg.content.decode()


@pytest.mark.django_db
def test_stock_ledger_service_and_view(standard_flow_data, accountant_user, flour, murukku):
    """
    Test get_stock_ledger_report with source documents, running balances, and display conversions.
    """
    flour_ledger = get_stock_ledger_report(flour)
    assert flour_ledger['opening_balance'] == Decimal('0.0000')  # from beginning of time
    assert len(flour_ledger['movements']) >= 3  # Opening + Purchase + Production Issue
    assert flour_ledger['movements'][0]['movement_type'] == 'OPENING'
    assert flour_ledger['movements'][0]['quantity'] == Decimal('100000.0000')

    # Verify source document labels
    source_labels = [m['source_label'] for m in flour_ledger['movements']]
    assert any('Purchase #' in lbl for lbl in source_labels)
    assert any('Run #' in lbl for lbl in source_labels)

    # Verify running balance
    last_m = flour_ledger['movements'][-1]
    assert last_m['running_balance'] == flour_ledger['closing_balance']

    # View test
    client = Client()
    client.force_login(accountant_user)
    resp = client.get(f"{reverse('report_stock_ledger')}?item={flour.id}")
    assert resp.status_code == 200
    assert 'Item Stock Ledger' in resp.content.decode()
    assert flour.name in resp.content.decode()
    assert 'Purchase #' in resp.content.decode()
    assert 'Run #' in resp.content.decode()


# ==============================================================================
# 5. PRODUCTION REPORT SERVICE & VIEW
# ==============================================================================

@pytest.mark.django_db
def test_production_report_service_and_view(standard_flow_data, accountant_user):
    """Test get_production_report: planned vs actual, yield variance, wastage, flags."""
    rep = get_production_report()
    assert rep['totals']['total_runs'] >= 1
    assert rep['totals']['flagged_runs_count'] >= 1
    assert rep['totals']['overall_yield_variance'] == Decimal('-6.00')
    assert len(rep['wastage_entries']) >= 1
    assert "6 pouches damaged" in rep['wastage_entries'][0]['notes']

    # Material variance in oil (+5% variance flagged)
    oil_mat = next(m for m in rep['materials_summary'] if m['code'] == 'RM-OIL')
    assert oil_mat['planned_qty'] == Decimal('10.0000')
    assert oil_mat['issued_qty'] == Decimal('10.5000')
    assert oil_mat['variance_pct'] == Decimal('5.00')

    client = Client()
    client.force_login(accountant_user)
    resp = client.get(reverse('report_production'))
    assert resp.status_code == 200
    assert 'Production Report' in resp.content.decode()
    assert 'PR-REP-01' in resp.content.decode()
    assert '6 pouches damaged' in resp.content.decode()


# ==============================================================================
# 6. COLLECTIONS, OUTSTANDING & AGEING REPORTS
# ==============================================================================

@pytest.mark.django_db
def test_collections_report_service_and_view(standard_flow_data, accountant_user):
    """Test get_collections_report: payment listing, mode breakdown."""
    rep = get_collections_report()
    assert rep['payment_count'] >= 2
    assert rep['total_amount'] == Decimal('3000.00')  # 2000 UPI + 1000 Bank
    assert rep['modes_summary']['UPI'] == Decimal('2000.00')
    assert rep['modes_summary']['BANK_TRANSFER'] == Decimal('1000.00')

    client = Client()
    client.force_login(accountant_user)
    resp = client.get(reverse('report_collections'))
    assert resp.status_code == 200
    assert 'Collections Report' in resp.content.decode()
    assert 'UPI-REP-001' in resp.content.decode()
    assert 'NEFT-REP-002' in resp.content.decode()


@pytest.mark.django_db
def test_outstanding_report_service_and_view(standard_flow_data, accountant_user, retailer_a):
    """Test get_outstanding_report: customer billed, collected, credit notes, outstanding."""
    rep = get_outstanding_report()
    assert rep['totals']['customer_count'] >= 2
    ret_row = next(r for r in rep['rows'] if r['customer'].id == retailer_a.id)

    # Retailer A: billed 5250 (100 * 50 = 5000 + 5% GST = 5250), credit note 525, collected 2000 -> outstanding 2725
    assert ret_row['billed'] == Decimal('5250.00')
    assert ret_row['credits'] == Decimal('525.00')
    assert ret_row['collected'] == Decimal('2000.00')
    assert ret_row['outstanding'] == Decimal('2725.00')

    client = Client()
    client.force_login(accountant_user)
    resp = client.get(reverse('report_outstanding'))
    assert resp.status_code == 200
    assert 'Customer Outstanding' in resp.content.decode()
    assert retailer_a.name in resp.content.decode()


@pytest.mark.django_db
def test_ageing_report_service_and_view(standard_flow_data, accountant_user, retailer_a):
    """Test get_ageing_report: 0-30, 31-60, 61-90, 90+ buckets."""
    rep = get_ageing_report()
    assert len(rep['rows']) >= 1
    ret_row = next(r for r in rep['rows'] if r['customer'].id == retailer_a.id)
    assert ret_row['bucket_0_30'] == Decimal('2725.00')
    assert ret_row['total'] == Decimal('2725.00')

    client = Client()
    client.force_login(accountant_user)
    resp = client.get(reverse('report_ageing'))
    assert resp.status_code == 200
    assert 'Customer Ageing' in resp.content.decode()
    assert retailer_a.name in resp.content.decode()


# ==============================================================================
# 7. PRODUCT COSTING AND MARGIN REPORT
# ==============================================================================

@pytest.mark.django_db
def test_product_costing_service_and_view(standard_flow_data, accountant_user, murukku):
    """Test get_cost_and_margin_report: cost per packet, selling price, margin."""
    rep = get_cost_and_margin_report()
    assert len(rep['products']) >= 1
    m_info = next(p for p in rep['products'] if p['item'].id == murukku.id)

    assert m_info['cost_per_packet'] == Decimal('31.14')
    assert m_info['selling_price'] == Decimal('50.00')
    assert m_info['margin_amount'] == Decimal('18.86')
    assert m_info['margin_percent'] == Decimal('37.72')

    client = Client()
    client.force_login(accountant_user)
    resp = client.get(reverse('report_product_costing'))
    assert resp.status_code == 200
    assert 'Product Costing &amp; Margins' in resp.content.decode() or 'Product Costing & Margins' in resp.content.decode()
    assert murukku.name in resp.content.decode()
    assert '31.14' in resp.content.decode()


# ==============================================================================
# 8. REPORTS DASHBOARD
# ==============================================================================

@pytest.mark.django_db
def test_reports_dashboard_view(standard_flow_data, accountant_user):
    """Test dashboard view returns 200 and loads KPI summaries."""
    client = Client()
    client.force_login(accountant_user)

    resp = client.get(reverse('reports_dashboard'))
    assert resp.status_code == 200
    content = resp.content.decode()
    assert 'Reports &amp; Analytics' in content or 'Reports & Analytics' in content
    assert 'Sales Register' in content
    assert 'Stock Summary' in content
    assert 'Production Report' in content


# ==============================================================================
# 9. ROLE PERMISSIONS & READ-ONLY ENFORCEMENT
# ==============================================================================

@pytest.mark.django_db
def test_accountant_read_only_enforcement(accountant_user):
    """
    Enforces that Accountant has GET access to all reports,
    but any POST request raises 403 Forbidden (strictly read-only).
    """
    client = Client()
    client.force_login(accountant_user)

    report_urls = [
        reverse('reports_dashboard'),
        reverse('report_sales_register'),
        reverse('report_customer_sales'),
        reverse('report_product_sales'),
        reverse('report_purchase_register'),
        reverse('report_stock_summary'),
        reverse('report_stock_ledger'),
        reverse('report_production'),
        reverse('report_collections'),
        reverse('report_outstanding'),
        reverse('report_ageing'),
        reverse('report_product_costing'),
        reverse('report_gst_summary'),
    ]

    for url in report_urls:
        # GET is allowed (200 OK)
        resp_get = client.get(url)
        assert resp_get.status_code == 200, f"Accountant GET failed on {url}"

        # POST is rejected (403 Forbidden - strictly read-only)
        resp_post = client.post(url, {'action': 'malicious_mutation'})
        assert resp_post.status_code == 403, f"Accountant POST was not blocked on {url}"


@pytest.mark.django_db
def test_admin_and_owner_can_access_reports(admin_user, owner_user):
    """Admin and Owner roles have access to view reports."""
    client = Client()

    for user in (admin_user, owner_user):
        client.force_login(user)
        resp = client.get(reverse('reports_dashboard'))
        assert resp.status_code == 200


@pytest.mark.django_db
def test_salesman_and_production_forbidden_from_reports(salesman_a, production_user):
    """Salesman and Production roles are denied access to all report views (403)."""
    client = Client()

    for user in (salesman_a, production_user):
        client.force_login(user)
        resp = client.get(reverse('reports_dashboard'))
        assert resp.status_code == 403

        resp_sales = client.get(reverse('report_sales_register'))
        assert resp_sales.status_code == 403

        resp_stock = client.get(reverse('report_stock_summary'))
        assert resp_stock.status_code == 403


@pytest.mark.django_db
def test_unauthenticated_user_redirected_to_login():
    """Unauthenticated visitor is redirected to login."""
    client = Client()
    resp = client.get(reverse('reports_dashboard'))
    assert resp.status_code == 302
    assert '/login' in resp.url
