from datetime import date
from decimal import Decimal
import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone

from masters.models import Unit, Item, BOM, Customer, Supplier
from inventory.services.ledger import get_balance, get_weighted_avg_rate
from inventory.services.purchase import create_purchase, post_purchase
from production.services.run import create_production_run, post_run
from production.services.costing import run_cost
from sales.services.orders import create_order, approve_order, check_stock
from sales.services.invoice import create_invoice, tax_preview
from sales.services.dispatch import dispatch_invoice
from sales.services.payment import record_payment, get_invoice_outstanding, get_customer_outstanding


@pytest.mark.django_db
def test_end_to_end_benchmark_flow():
    """
    Executes steps 1 to 9 of the problem statement in order through the service layer
    and prints a clear results table comparing expected and actual values.
    """
    # Initialize benchmark data
    call_command('seed_benchmark')

    User = get_user_model()
    admin_user = User.objects.get(username='admin')
    production_user = User.objects.get(username='production')
    salesman_a = User.objects.get(username='salesmanA')
    salesman_b = User.objects.get(username='salesmanB')

    u_kg = Unit.objects.get(code='kg')
    u_l = Unit.objects.get(code='litre')
    u_pc = Unit.objects.get(code='piece')

    flour = Item.objects.get(code='RM-FLOUR')
    oil = Item.objects.get(code='RM-OIL')
    spice = Item.objects.get(code='RM-SPICE')
    pouch = Item.objects.get(code='PM-POUCH')
    carton = Item.objects.get(code='PM-CARTON')
    murukku = Item.objects.get(code='FG-MURUKKU-200')

    bom = BOM.objects.get(finished_product=murukku, name="Murukku 200 g Standard BOM")
    supplier = Supplier.objects.get(name="Trichy Flour Mills")
    cust_a = Customer.objects.get(name="Retailer A")
    cust_b = Customer.objects.get(name="Distributor B")

    today = timezone.now().date()
    table_rows = []

    def record_result(metric, expected, actual, unit=""):
        if not isinstance(expected, bool) and not isinstance(actual, bool) and isinstance(expected, (int, float, Decimal)) and isinstance(actual, (int, float, Decimal)):
            passed = (Decimal(str(expected)) == Decimal(str(actual)))
        else:
            passed = (expected == actual)
        status = "PASS" if passed else "FAIL"
        table_rows.append({
            'metric': metric,
            'expected': f"{expected} {unit}".strip(),
            'actual': f"{actual} {unit}".strip(),
            'status': status,
        })
        return passed

    # =========================================================================
    # Step 1: Purchase 60 kg flour at 45/kg
    # =========================================================================
    purchase = create_purchase(
        supplier=supplier,
        supplier_invoice_no="PO-BENCH-001",
        date_val=today,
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

    # 100 kg opening at 42 + 60 kg purchase at 45 = 160 kg total @ 43.125/kg (0.043125/g)
    flour_rate_g = get_weighted_avg_rate(flour)
    flour_rate_kg = flour_rate_g * Decimal('1000')
    record_result("Flour Weighted Avg Rate", Decimal('43.125'), flour_rate_kg.quantize(Decimal('0.001')), "₹/kg")

    # =========================================================================
    # Step 2 & 3: Production run
    # Issue 40 kg flour, 10.5 L oil, 1.2 kg spice mix
    # Actual output: 188 good packets, 6 pouches damaged (194 used), 9 cartons
    # =========================================================================
    run = create_production_run(
        product=murukku,
        bom=bom,
        batches=Decimal('1.0000'),
        run_date=today,
        run_no="PR-BENCHMARK-001",
        actual_good_output=Decimal('188.00'),
        lines_data=[
            {'item': flour, 'planned_qty': Decimal('40.0000'), 'issued_qty': Decimal('40.0000'), 'unit': u_kg},
            {'item': oil, 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('10.5000'), 'unit': u_l},
            {'item': spice, 'planned_qty': Decimal('1.2000'), 'issued_qty': Decimal('1.2000'), 'unit': u_kg},
            {'item': pouch, 'planned_qty': Decimal('200.0000'), 'issued_qty': Decimal('194.0000'), 'unit': u_pc},
            {'item': carton, 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('9.0000'), 'unit': u_pc},
        ],
        wastage_notes="6 pouches damaged during packaging. High oil absorption.",
        user=production_user,
    )
    post_run(run, user=production_user)
    run.refresh_from_db()

    # Finished Goods balance right after run: 50 opening + 188 = 238
    fg_after_run = get_balance(murukku)
    record_result("Finished Goods After Run", Decimal('238.0000'), fg_after_run, "pkts")

    # Variances
    oil_line = run.lines.get(item=oil)
    record_result("Oil Variance Flagged", True, oil_line.flagged)
    record_result("Oil Variance %", Decimal('5.00'), oil_line.variance_percent, "%")

    record_result("Yield Variance Flagged", True, run.yield_flagged)
    record_result("Yield Variance %", Decimal('-6.00'), run.yield_variance_percent, "%")

    # =========================================================================
    # Step 4 & 5: Salesman A orders 150 packets for Retailer A
    # Admin approves, invoice created (CGST + SGST), dispatch recorded
    # =========================================================================
    order_a = create_order(
        salesman=salesman_a,
        customer=cust_a,
        lines=[{'item': murukku, 'ordered_qty': Decimal('150.00')}],
    )
    approve_order(order_a, admin=admin_user, mode='full')
    invoice_a = create_invoice(order_a, user=admin_user, invoice_date=today)

    record_result("Retailer A Taxable Value", Decimal('7500.00'), invoice_a.taxable_total, "₹")
    record_result("Retailer A CGST Total", Decimal('187.50'), invoice_a.cgst_total, "₹")
    record_result("Retailer A SGST Total", Decimal('187.50'), invoice_a.sgst_total, "₹")
    record_result("Retailer A Grand Total", Decimal('7875.00'), invoice_a.grand_total, "₹")

    # Dispatch invoice A
    dispatch_invoice(invoice_a, user=admin_user)
    fg_after_dispatch = get_balance(murukku)
    record_result("Finished Goods After Dispatch", Decimal('88.0000'), fg_after_dispatch, "pkts")

    # =========================================================================
    # Step 6: Salesman B orders 120 for Distributor B
    # Shortage of 32 flagged, IGST preview shown
    # =========================================================================
    order_b = create_order(
        salesman=salesman_b,
        customer=cust_b,
        lines=[{'item': murukku, 'ordered_qty': Decimal('120.00')}],
    )
    stock_check_b = check_stock(order_b)
    distributor_shortage = stock_check_b.shortages.get(murukku, Decimal('0.00'))
    record_result("Distributor B Shortage Flagged", True, stock_check_b.has_shortage)
    record_result("Distributor B Shortage Qty", Decimal('32.00'), distributor_shortage, "pkts")

    preview_b = tax_preview(order_b)
    record_result("Distributor B Taxable Preview", Decimal('6000.00'), preview_b.taxable_total, "₹")
    record_result("Distributor B IGST Preview", Decimal('300.00'), preview_b.igst_total, "₹")
    record_result("Distributor B CGST Preview", Decimal('0.00'), preview_b.cgst_total, "₹")
    record_result("Distributor B SGST Preview", Decimal('0.00'), preview_b.sgst_total, "₹")

    # =========================================================================
    # Step 7: Payment of 4000 from Retailer A
    # Outstanding becomes 3875
    # =========================================================================
    record_payment(
        customer=cust_a,
        amount=Decimal('4000.00'),
        invoice=invoice_a,
        mode='BANK_TRANSFER',
        reference='UTR-RET-A-001',
        date=today,
        user=admin_user,
    )
    outstanding_a = get_invoice_outstanding(invoice_a)
    record_result("Retailer A Invoice Outstanding", Decimal('3875.00'), outstanding_a, "₹")
    record_result("Retailer A Customer Outstanding", Decimal('3875.00'), get_customer_outstanding(cust_a), "₹")

    # =========================================================================
    # Step 8: Costing
    # Add labour 1200 and gas/power 600, cost per packet computed
    # =========================================================================
    run.labour_cost = Decimal('1200.00')
    run.power_gas_cost = Decimal('600.00')
    run.save(update_fields=['labour_cost', 'power_gas_cost'])

    costing = run_cost(run)
    record_result("Material Cost", Decimal('4055.00'), costing.material_cost, "₹")
    record_result("Overhead Cost", Decimal('1800.00'), costing.overhead_cost, "₹")
    record_result("Total Production Cost", Decimal('5855.00'), costing.total_cost, "₹")
    record_result("Good Output Packets", Decimal('188.00'), costing.good_packets, "pkts")
    record_result("Cost Per Packet", Decimal('31.14'), costing.cost_per_packet, "₹")

    # =========================================================================
    # Step 9: Closing Raw & Packaging Inventory Asserts
    # =========================================================================
    # Flour: 160 kg - 40 kg = 120 kg = 120,000 g
    flour_closing_kg = get_balance(flour) / Decimal('1000')
    record_result("Flour Closing Balance", Decimal('120.0000'), flour_closing_kg, "kg")

    # Oil: 30 L - 10.5 L = 19.5 L = 19,500 ml
    oil_closing_l = get_balance(oil) / Decimal('1000')
    record_result("Oil Closing Balance", Decimal('19.5000'), oil_closing_l, "L")

    # Spice: 5 kg - 1.2 kg = 3.8 kg = 3,800 g
    spice_closing_kg = get_balance(spice) / Decimal('1000')
    record_result("Spice Closing Balance", Decimal('3.8000'), spice_closing_kg, "kg")

    # Pouches: 500 - 194 = 306
    pouches_closing = get_balance(pouch)
    record_result("Pouches Closing Balance", Decimal('306.0000'), pouches_closing, "pcs")

    # Cartons: 30 - 9 = 21
    cartons_closing = get_balance(carton)
    record_result("Cartons Closing Balance", Decimal('21.0000'), cartons_closing, "pcs")

    # =========================================================================
    # Print Results Table
    # =========================================================================
    header = f"{'#':<3} | {'Metric / Assertion':<35} | {'Expected':<20} | {'Actual':<20} | {'Status':<6}"
    sep = "-" * len(header)
    output_lines = ["\n" + sep, header, sep]

    for idx, row in enumerate(table_rows, 1):
        line = f"{idx:<3} | {row['metric']:<35} | {row['expected']:<20} | {row['actual']:<20} | {row['status']:<6}"
        output_lines.append(line)
    output_lines.append(sep + "\n")

    table_text = "\n".join(output_lines)
    print(table_text)

    # Fail test if any metric assertion failed
    failed_rows = [r for r in table_rows if r['status'] != 'PASS']
    assert not failed_rows, f"Failed {len(failed_rows)} benchmark assertions: {failed_rows}"
