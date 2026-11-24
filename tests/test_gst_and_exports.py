from datetime import date, timedelta
from decimal import Decimal
import io
import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone
import openpyxl

from inventory.services.ledger import get_balance, post_movement
from inventory.services.purchase import create_purchase, post_purchase
from masters.models import BOM, Customer, Item, Supplier, Unit
from production.services.run import create_production_run, post_run
from reports.services.gst import get_gst_summary_report
from reports.services.sales import get_sales_register
from sales.models import CreditNote, Invoice
from sales.services.credit_note import return_goods
from sales.services.dispatch import dispatch_invoice
from sales.services.invoice import create_invoice
from sales.services.orders import approve_order, create_order
from sales.services.payment import record_payment

User = get_user_model()


@pytest.fixture(autouse=True)
def benchmark_seed(db):
    call_command('seed_benchmark')


@pytest.fixture
def accountant_user():
    return User.objects.get(username='accountant')


@pytest.fixture
def admin_user():
    return User.objects.get(username='admin')


@pytest.fixture
def production_user():
    return User.objects.get(username='production')


@pytest.fixture
def salesman_a():
    return User.objects.get(username='salesmanA')


@pytest.fixture
def retailer_a():
    return Customer.objects.get(name='Retailer A')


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
def benchmark_flow_data(admin_user, production_user, salesman_a, retailer_a, murukku, flour, oil, spice, pouch, carton):
    """
    Executes benchmark flow:
    - Purchase 60 kg flour at 45
    - Run 1 batch murukku (188 packets)
    - Retailer A orders 150 packets, approved, invoiced, dispatched
    - Retailer A has sample GSTIN in Tamil Nadu (Intra-state, CGST + SGST)
    - Returns invoice and items
    """
    today = timezone.now().date()
    yesterday = today - timedelta(days=1)
    u_kg = Unit.objects.get(code='kg')
    u_l = Unit.objects.get(code='litre')
    u_pc = Unit.objects.get(code='piece')
    supplier = Supplier.objects.get(name='Trichy Flour Mills')
    bom = BOM.objects.get(finished_product=murukku, name='Murukku 200 g Standard BOM')

    # 1. Purchase
    purchase = create_purchase(
        supplier=supplier,
        supplier_invoice_no="PO-BENCH-GST-01",
        date_val=yesterday,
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

    # 2. Production
    run = create_production_run(
        product=murukku,
        bom=bom,
        batches=Decimal('1.0000'),
        run_date=yesterday,
        run_no="PR-BENCH-GST-01",
        actual_good_output=Decimal('188.00'),
        lines_data=[
            {'item': flour, 'planned_qty': Decimal('40.0000'), 'issued_qty': Decimal('40.0000'), 'unit': u_kg},
            {'item': oil, 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('10.5000'), 'unit': u_l},
            {'item': spice, 'planned_qty': Decimal('1.2000'), 'issued_qty': Decimal('1.2000'), 'unit': u_kg},
            {'item': pouch, 'planned_qty': Decimal('200.0000'), 'issued_qty': Decimal('194.0000'), 'unit': u_pc},
            {'item': carton, 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('9.0000'), 'unit': u_pc},
        ],
        wastage_notes="Benchmark production run",
        user=production_user,
    )
    post_run(run, user=production_user)

    # 3. Order for Retailer A (150 packets @ 50)
    order = create_order(
        salesman=salesman_a,
        customer=retailer_a,
        lines=[{'item': murukku, 'ordered_qty': Decimal('150.00')}],
    )
    approve_order(order, admin=admin_user, mode='full')
    invoice = create_invoice(order, user=admin_user, invoice_date=today)
    dispatch_invoice(invoice, user=admin_user)

    return {
        'purchase': purchase,
        'run': run,
        'order': order,
        'invoice': invoice,
    }


# ==============================================================================
# PART A TESTS: GST SUMMARY & B2B BENCHMARK
# ==============================================================================

@pytest.mark.django_db
def test_benchmark_invoice_in_b2b_summary(benchmark_flow_data):
    """
    Part A Requirement:
    The benchmark invoice appears as one B2B row with taxable 7500.00, CGST 187.50, SGST 187.50.
    """
    gst_report = get_gst_summary_report()
    assert len(gst_report.b2b_invoices) >= 1

    bench_row = next(r for r in gst_report.b2b_invoices if r['invoice_no'] == benchmark_flow_data['invoice'].invoice_no)
    assert bench_row['customer_name'] == "Retailer A"
    assert bench_row['customer_gstin'] != ""
    assert bench_row['taxable_value'] == Decimal('7500.00')
    assert bench_row['cgst_amount'] == Decimal('187.50')
    assert bench_row['sgst_amount'] == Decimal('187.50')
    assert bench_row['igst_amount'] == Decimal('0.00')
    assert bench_row['grand_total'] == Decimal('7875.00')


@pytest.mark.django_db
def test_gst_summary_totals_equal_posted_invoices_minus_credit_notes(benchmark_flow_data, admin_user, murukku):
    """
    Part A Requirement:
    GST summary totals equal posted invoice totals minus credit notes.
    """
    inv = benchmark_flow_data['invoice']

    # Issue a partial return / credit note of 10 packets (10 * 50 = 500 + 5% GST = 525)
    cn = return_goods(
        invoice=inv,
        lines=[{'item': murukku, 'quantity': Decimal('10.00')}],
        user=admin_user,
        reason="Damaged delivery",
    )

    posted_invoices = list(Invoice.objects.filter(status='POSTED'))
    credit_notes = list(CreditNote.objects.all())

    expected_gross_total = sum((i.grand_total for i in posted_invoices), Decimal('0.00'))
    expected_credits_total = sum((c.amount for c in credit_notes), Decimal('0.00'))
    expected_net_total = expected_gross_total - expected_credits_total

    gst_report = get_gst_summary_report()
    t = gst_report.totals

    assert t['gross_total'] == expected_gross_total
    assert t['total_credits'] == expected_credits_total
    assert t['net_total'] == expected_net_total
    assert len(gst_report.credit_notes) == len(credit_notes)

    # GSTR-3B table 3.1 validation
    g3b = gst_report.gstr3b
    assert g3b['net_supplies']['net_total'] == expected_net_total


@pytest.mark.django_db
def test_csv_and_excel_totals_equal_on_screen_totals(benchmark_flow_data, accountant_user):
    """
    Part A Requirement:
    CSV and Excel totals equal the on-screen totals.
    """
    client = Client()
    client.force_login(accountant_user)

    # 1. On-screen GST Summary
    gst_report = get_gst_summary_report()
    expected_net_total = gst_report.totals['net_total']

    # 2. CSV Export
    resp_csv = client.get(f"{reverse('report_gst_summary')}?export=csv")
    assert resp_csv.status_code == 200
    assert resp_csv['Content-Type'].startswith('text/csv')
    csv_text = resp_csv.content.decode('utf-8-sig')
    assert str(expected_net_total) in csv_text
    assert "NET OUTWARD SUPPLIES" in csv_text

    # 3. Excel Export
    resp_excel = client.get(f"{reverse('report_gst_summary')}?export=excel")
    assert resp_excel.status_code == 200
    assert 'spreadsheetml' in resp_excel['Content-Type']

    wb = openpyxl.load_workbook(io.BytesIO(resp_excel.content))
    assert 'GSTR-1 B2B' in wb.sheetnames
    assert 'GSTR-3B Summary' in wb.sheetnames

    # Check frozen panes on sheets
    for sname in wb.sheetnames:
        ws = wb[sname]
        assert ws.freeze_panes == 'A2', f"Sheet {sname} missing frozen header at A2"

    # Check GSTR-3B net total in Excel matches on-screen net total
    ws_3b = wb['GSTR-3B Summary']
    net_cell_val = None
    for row in ws_3b.iter_rows(values_only=True):
        if row[0] == "NET TAX PAYABLE":
            net_cell_val = row[-1]
            break
    assert Decimal(str(net_cell_val)) == expected_net_total


@pytest.mark.django_db
def test_every_report_has_csv_excel_pdf_exports(accountant_user):
    """
    Part A Requirement:
    Add export buttons (CSV, Excel via openpyxl, PDF via xhtml2pdf) to EVERY report
    from the reports app and to the GST summary. Exports respect the date filter.
    """
    client = Client()
    client.force_login(accountant_user)

    reports = [
        reverse('report_gst_summary'),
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
    ]

    today = timezone.now().date()
    yesterday = today - timedelta(days=1)
    filter_params = f"date_from={yesterday}&date_to={today}"

    for url in reports:
        # 1. CSV
        r_csv = client.get(f"{url}?export=csv&{filter_params}")
        assert r_csv.status_code == 200, f"CSV failed on {url}"
        assert r_csv['Content-Type'].startswith('text/csv'), f"CSV invalid type on {url}"
        assert len(r_csv.content) > 0

        # 2. Excel
        r_excel = client.get(f"{url}?export=excel&{filter_params}")
        assert r_excel.status_code == 200, f"Excel failed on {url}"
        assert 'spreadsheetml' in r_excel['Content-Type'], f"Excel invalid type on {url}"
        wb = openpyxl.load_workbook(io.BytesIO(r_excel.content))
        assert len(wb.sheetnames) >= 1
        assert wb.active.freeze_panes == 'A2'

        # 3. PDF
        r_pdf = client.get(f"{url}?export=pdf&{filter_params}")
        assert r_pdf.status_code == 200, f"PDF failed on {url}"
        assert r_pdf['Content-Type'] == 'application/pdf', f"PDF invalid type on {url}"
        assert len(r_pdf.content) > 500


@pytest.mark.django_db
def test_tally_exports_sales_register(benchmark_flow_data, accountant_user):
    """
    Part A Requirement:
    Tally-compatible export: Tally XML sales vouchers and an Excel import-format sheet.
    """
    client = Client()
    client.force_login(accountant_user)

    # 1. Tally XML
    resp_xml = client.get(f"{reverse('report_sales_register')}?export=tally_xml")
    assert resp_xml.status_code == 200
    assert resp_xml['Content-Type'] == 'application/xml'
    xml_content = resp_xml.content.decode('utf-8')
    assert '<ENVELOPE>' in xml_content
    assert '<VOUCHER VCHTYPE="Sales" ACTION="Create">' in xml_content
    assert '<PARTYLEDGERNAME>Retailer A</PARTYLEDGERNAME>' in xml_content
    assert benchmark_flow_data['invoice'].invoice_no in xml_content

    # 2. Tally Excel
    resp_excel = client.get(f"{reverse('report_sales_register')}?export=tally_excel")
    assert resp_excel.status_code == 200
    assert 'spreadsheetml' in resp_excel['Content-Type']
    wb = openpyxl.load_workbook(io.BytesIO(resp_excel.content))
    assert 'Tally Sales Import' in wb.sheetnames


@pytest.mark.django_db
def test_rule_4_and_9_adding_stock_changes_balance_immediately(murukku, admin_user):
    """
    Rule 4 & 9: Real-time stock balance changes immediately upon posting.
    """
    b_before = get_balance(murukku)
    post_movement(
        item=murukku,
        qty=Decimal('10.0000'),
        movement_type='ADJUSTMENT',
        source=('TEST', 1),
        user=admin_user,
    )
    b_after = get_balance(murukku)
    assert b_after == b_before + Decimal('10.0000')
