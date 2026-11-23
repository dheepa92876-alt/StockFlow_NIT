from datetime import date
from decimal import Decimal
import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db import transaction

from core.models import AuditLog, CompanySettings
from core.permissions import ROLE_SALESMAN, ROLE_ADMIN
from inventory.models import StockMovement
from inventory.services.ledger import post_movement, get_balance, InsufficientStockError
from masters.models import Unit, Item, Customer, CustomerPrice, PriceList, PriceListLine
from sales.models import (
    Order, OrderLine,
    Invoice, InvoiceLine, InvoiceSequence,
    Dispatch, DispatchLine,
    Payment,
    CreditNote, CreditNoteLine, CreditNoteSequence,
)
from sales.services.orders import (
    create_order,
    check_stock,
    approve_order,
    salesman_orders,
    customer_wise_sales,
)
from sales.services.invoice import (
    create_invoice,
    tax_preview,
    amount_in_words,
    get_financial_year,
    generate_next_invoice_no,
)
from sales.services.dispatch import dispatch_invoice
from sales.services.payment import (
    record_payment,
    get_invoice_outstanding,
    get_customer_outstanding,
    ageing,
)
from sales.services.credit_note import (
    cancel_invoice,
    return_goods,
    generate_next_credit_note_no,
)


@pytest.fixture
def units(db):
    """Fixture providing base and display units."""
    u_pkt, _ = Unit.objects.get_or_create(code='packet', defaults={'name': 'Packet', 'unit_type': 'COUNT', 'is_base_unit': True})
    u_g, _ = Unit.objects.get_or_create(code='g', defaults={'name': 'Gram', 'unit_type': 'MASS', 'is_base_unit': True})
    return {'packet': u_pkt, 'g': u_g}


@pytest.fixture
def finished_product(db, units):
    """Finished snack item."""
    return Item.objects.create(
        name="Butter Murukku 200g",
        code="FG-MURUKKU-200",
        type="FINISHED",
        base_unit=units['packet'],
        display_unit=units['packet'],
        pack_size_value=Decimal('200.0000'),
        pack_size_unit=units['g'],
    )


@pytest.fixture
def users(db):
    """Create test users and groups."""
    User = get_user_model()
    g_salesman, _ = Group.objects.get_or_create(name=ROLE_SALESMAN)
    g_admin, _ = Group.objects.get_or_create(name=ROLE_ADMIN)

    salesman_a, _ = User.objects.get_or_create(username="salesman_a", defaults={"email": "sa@example.com"})
    salesman_a.groups.add(g_salesman)

    salesman_b, _ = User.objects.get_or_create(username="salesman_b", defaults={"email": "sb@example.com"})
    salesman_b.groups.add(g_salesman)

    admin_user, _ = User.objects.get_or_create(username="admin_boss", defaults={"email": "admin@example.com"})
    admin_user.groups.add(g_admin)

    return {
        'salesman_a': salesman_a,
        'salesman_b': salesman_b,
        'admin': admin_user,
    }


@pytest.fixture
def customers(db, users):
    """Create customers assigned to specific salesmen."""
    c_a = Customer.objects.create(
        name="Madurai Krishna Sweets",
        type="RETAILER",
        state="Tamil Nadu",
        assigned_salesman=users['salesman_a'],
    )
    c_b = Customer.objects.create(
        name="Coimbatore Anandha Stores",
        type="DISTRIBUTOR",
        state="Tamil Nadu",
        assigned_salesman=users['salesman_b'],
    )
    return {'cust_a': c_a, 'cust_b': c_b}


@pytest.mark.django_db
def test_stock_check_shortage(finished_product, customers, users):
    """
    Test: finished stock 88 and an order of 120 returns shortage 32.
    """
    item = finished_product
    cust = customers['cust_a']
    salesman = users['salesman_a']

    # 1. Provide initial finished goods stock in ledger: 88 packets
    post_movement(
        item=item,
        qty=Decimal('88.0000'),
        movement_type='PRODUCTION_OUTPUT',
        source=('INIT', '1'),
        batch_no='LOT-001',
    )
    assert get_balance(item) == Decimal('88.0000')

    # 2. Create Order of 120 packets
    order = create_order(
        salesman=salesman,
        customer=cust,
        lines=[{'item': item, 'ordered_qty': Decimal('120.00'), 'price': Decimal('50.00')}],
    )
    assert order.status == 'SUBMITTED'

    # 3. Check stock
    check_results = check_stock(order)
    assert len(check_results) == 1

    line_result = check_results[0]
    assert line_result['ordered'] == Decimal('120.00')
    assert line_result['available'] == Decimal('88.00')
    assert line_result['shortage'] == Decimal('32.00')
    assert line_result['has_shortage'] is True


@pytest.mark.django_db
def test_partial_approval_of_88_works(finished_product, customers, users):
    """
    Test: partial approval of 88 works.
    """
    item = finished_product
    cust = customers['cust_a']
    salesman = users['salesman_a']
    admin = users['admin']

    # Finished stock = 88 packets
    post_movement(
        item=item,
        qty=Decimal('88.0000'),
        movement_type='PRODUCTION_OUTPUT',
        source=('INIT', '1'),
    )

    # Order = 120 packets
    order = create_order(
        salesman=salesman,
        customer=cust,
        lines=[{'item': item, 'ordered_qty': Decimal('120.00'), 'price': Decimal('50.00')}],
    )

    # Partial approval
    approved_order = approve_order(order, admin=admin, mode='partial')

    assert approved_order.status == 'PARTIALLY_APPROVED'
    line = approved_order.lines.first()
    assert line.ordered_qty == Decimal('120.00')
    assert line.approved_qty == Decimal('88.00')

    # AuditLog entry verified
    assert AuditLog.objects.filter(model_name='Order', object_id=str(order.pk), action='APPROVE').exists()


@pytest.mark.django_db(transaction=True)
def test_two_sequential_approvals_cannot_exceed_stock(finished_product, customers, users):
    """
    Test: two sequential approvals cannot exceed stock.
    Row-level locking with select_for_update inside transaction.atomic ensures committed stock is protected.
    """
    item = finished_product
    cust_a = customers['cust_a']
    cust_b = customers['cust_b']
    admin = users['admin']

    # Initial stock: 100 packets
    post_movement(
        item=item,
        qty=Decimal('100.0000'),
        movement_type='PRODUCTION_OUTPUT',
        source=('INIT', '1'),
    )
    assert get_balance(item) == Decimal('100.0000')

    # Order 1: wants 70 packets
    order1 = create_order(
        salesman=users['salesman_a'],
        customer=cust_a,
        lines=[{'item': item, 'ordered_qty': Decimal('70.00'), 'price': Decimal('50.00')}],
    )

    # Order 2: wants 50 packets
    order2 = create_order(
        salesman=users['salesman_b'],
        customer=cust_b,
        lines=[{'item': item, 'ordered_qty': Decimal('50.00'), 'price': Decimal('50.00')}],
    )

    # Approval 1: Admin fully approves Order 1 for 70 packets
    approve_order(order1, admin=admin, mode='full')
    order1.refresh_from_db()
    assert order1.status == 'APPROVED'
    assert order1.lines.first().approved_qty == Decimal('70.00')

    # Approval 2: Admin attempts full approval on Order 2 for 50 packets.
    # Since only 30 packets remain uncommitted (100 - 70 = 30), full approval must fail!
    with pytest.raises(InsufficientStockError):
        approve_order(order2, admin=admin, mode='full')

    # Approval 2 retry with partial mode: Approves up to the remaining 30 packets
    approve_order(order2, admin=admin, mode='partial')
    order2.refresh_from_db()
    assert order2.status == 'PARTIALLY_APPROVED'
    assert order2.lines.first().approved_qty == Decimal('30.00')

    # Total approved across both orders = 70 + 30 = 100 packets (never exceeds stock)
    total_approved = sum(OrderLine.objects.filter(item=item).values_list('approved_qty', flat=True))
    assert total_approved == Decimal('100.00')


@pytest.mark.django_db
def test_repeated_client_uuid_idempotent(finished_product, customers, users):
    """
    Test: a repeated client_uuid does not create a duplicate (offline idempotency).
    """
    item = finished_product
    cust = customers['cust_a']
    salesman = users['salesman_a']
    client_uuid = "client-uuid-999-sync"

    # First submission
    order1 = create_order(
        salesman=salesman,
        customer=cust,
        lines=[{'item': item, 'ordered_qty': Decimal('50.00'), 'price': Decimal('50.00')}],
        client_uuid=client_uuid,
    )
    assert order1.pk is not None
    assert Order.objects.filter(client_uuid=client_uuid).count() == 1

    # Second submission with same client_uuid
    order2 = create_order(
        salesman=salesman,
        customer=cust,
        lines=[{'item': item, 'ordered_qty': Decimal('50.00'), 'price': Decimal('50.00')}],
        client_uuid=client_uuid,
    )

    # Returns same order instance without creating a duplicate
    assert order2.pk == order1.pk
    assert Order.objects.filter(client_uuid=client_uuid).count() == 1


@pytest.mark.django_db
def test_salesman_scoping_and_selectors(finished_product, customers, users):
    """
    Test:
    - a salesman cannot see another salesman's orders
    - a salesman cannot order for an unassigned customer
    - customer_wise_sales selector
    """
    item = finished_product
    cust_a = customers['cust_a']
    cust_b = customers['cust_b']
    sa = users['salesman_a']
    sb = users['salesman_b']
    admin = users['admin']

    # 1. Salesman A orders for Cust A
    order_a = create_order(
        salesman=sa,
        customer=cust_a,
        lines=[{'item': item, 'ordered_qty': Decimal('40.00'), 'price': Decimal('50.00')}],
    )

    # 2. Salesman B orders for Cust B
    order_b = create_order(
        salesman=sb,
        customer=cust_b,
        lines=[{'item': item, 'ordered_qty': Decimal('60.00'), 'price': Decimal('50.00')}],
    )

    # 3. Check salesman_orders selector scoping
    orders_sa = list(salesman_orders(sa))
    assert order_a in orders_sa
    assert order_b not in orders_sa  # Salesman A cannot see Salesman B's order

    orders_sb = list(salesman_orders(sb))
    assert order_b in orders_sb
    assert order_a not in orders_sb  # Salesman B cannot see Salesman A's order

    orders_admin = list(salesman_orders(admin))
    assert order_a in orders_admin
    assert order_b in orders_admin   # Admin sees all orders

    # 4. Salesman cannot order for another salesman's customer
    with pytest.raises(PermissionDenied):
        create_order(
            salesman=sa,
            customer=cust_b,  # assigned to sb
            lines=[{'item': item, 'ordered_qty': Decimal('10.00'), 'price': Decimal('50.00')}],
        )

    # 5. Customer-wise sales selector after approval
    post_movement(item, Decimal('150.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))
    approve_order(order_a, admin=admin, line_overrides={order_a.lines.first().id: {'approved_qty': Decimal('40.00')}}, mode='full')
    approve_order(order_b, admin=admin, line_overrides={order_b.lines.first().id: {'approved_qty': Decimal('60.00')}}, mode='full')

    sales_summary_admin = customer_wise_sales(admin)
    assert len(sales_summary_admin) == 2

    sales_summary_sa = customer_wise_sales(sa)
    assert len(sales_summary_sa) == 1
    assert sales_summary_sa[0]['customer'] == cust_a


@pytest.mark.django_db
def test_price_resolution_customer_price_then_pricelist(finished_product, customers, users):
    """
    Test: create_order takes price from CustomerPrice, else PriceList.
    """
    item = finished_product
    cust_a = customers['cust_a']
    cust_b = customers['cust_b']

    # 1. Setup global active price list: price = 50.00
    plist = PriceList.objects.create(name="Standard Retail", is_active=True)
    PriceListLine.objects.create(price_list=plist, item=item, price=Decimal('50.00'))

    # 2. Setup CustomerPrice override for Customer B: price = 44.00
    CustomerPrice.objects.create(customer=cust_b, item=item, price=Decimal('44.00'))

    # Order for Customer A (no override) -> gets 50.00 from PriceList
    ord_a = create_order(
        salesman=users['salesman_a'],
        customer=cust_a,
        lines=[{'item': item, 'ordered_qty': Decimal('10.00')}],
    )
    assert ord_a.lines.first().price == Decimal('50.00')

    # Order for Customer B (has override) -> gets 44.00 from CustomerPrice
    ord_b = create_order(
        salesman=users['salesman_b'],
        customer=cust_b,
        lines=[{'item': item, 'ordered_qty': Decimal('10.00')}],
    )
    assert ord_b.lines.first().price == Decimal('44.00')


@pytest.mark.django_db
def test_gst_invoice_tamil_nadu_intra_state(finished_product, customers, users):
    """
    Test: 150 packets x 50 at 5% in Tamil Nadu gives:
    taxable 7500.00, CGST 187.50, SGST 187.50, total 7875.00.
    """
    CompanySettings.load()  # defaults to Tamil Nadu
    item = finished_product
    item.gst_rate = Decimal('5.00')
    item.save()

    cust = customers['cust_a']  # Tamil Nadu customer
    admin = users['admin']

    # Provide stock and create approved order
    post_movement(item, Decimal('200.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))
    order = create_order(
        salesman=users['salesman_a'],
        customer=cust,
        lines=[{'item': item, 'ordered_qty': Decimal('150.00'), 'price': Decimal('50.00')}],
    )
    approve_order(order, admin=admin, mode='full')

    # Tax preview check
    preview = tax_preview(order)
    assert preview.taxable_total == Decimal('7500.00')
    assert preview.cgst_total == Decimal('187.50')
    assert preview.sgst_total == Decimal('187.50')
    assert preview.igst_total == Decimal('0.00')
    assert preview.total_tax == Decimal('375.00')
    assert preview.grand_total == Decimal('7875.00')

    # Create Invoice
    invoice = create_invoice(order, user=admin, invoice_date=date(2026, 11, 23))

    assert invoice.taxable_total == Decimal('7500.00')
    assert invoice.cgst_total == Decimal('187.50')
    assert invoice.sgst_total == Decimal('187.50')
    assert invoice.igst_total == Decimal('0.00')
    assert invoice.grand_total == Decimal('7875.00')
    assert invoice.status == 'POSTED'

    # Check order status changed to INVOICED
    order.refresh_from_db()
    assert order.status == 'INVOICED'

    # Check AuditLog
    assert AuditLog.objects.filter(model_name='Invoice', object_id=str(invoice.pk), action='INVOICE').exists()

    # Amount in words check
    words = amount_in_words(invoice.grand_total)
    assert "Seven Thousand Eight Hundred Seventy Five Rupees Only" in words


@pytest.mark.django_db
def test_gst_invoice_karnataka_inter_state(finished_product, users):
    """
    Test: 150 packets x 50 at 5% for a Karnataka customer gives:
    IGST 375.00 and total 7875.00.
    """
    CompanySettings.load()  # defaults to Tamil Nadu
    item = finished_product
    item.gst_rate = Decimal('5.00')
    item.save()

    # Create Karnataka customer
    cust_ka = Customer.objects.create(
        name="Bengaluru Hot Chips",
        type="RETAILER",
        state="Karnataka",
        assigned_salesman=users['salesman_a'],
    )
    admin = users['admin']

    post_movement(item, Decimal('200.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))
    order = create_order(
        salesman=users['salesman_a'],
        customer=cust_ka,
        lines=[{'item': item, 'ordered_qty': Decimal('150.00'), 'price': Decimal('50.00')}],
    )
    approve_order(order, admin=admin, mode='full')

    # Tax preview check
    preview = tax_preview(order)
    assert preview.taxable_total == Decimal('7500.00')
    assert preview.cgst_total == Decimal('0.00')
    assert preview.sgst_total == Decimal('0.00')
    assert preview.igst_total == Decimal('375.00')
    assert preview.grand_total == Decimal('7875.00')

    # Create Invoice
    invoice = create_invoice(order, user=admin, invoice_date=date(2026, 11, 23))

    assert invoice.taxable_total == Decimal('7500.00')
    assert invoice.cgst_total == Decimal('0.00')
    assert invoice.sgst_total == Decimal('0.00')
    assert invoice.igst_total == Decimal('375.00')
    assert invoice.grand_total == Decimal('7875.00')


@pytest.mark.django_db
def test_numbering_rolls_over_on_1_april(finished_product, customers, users):
    """
    Test: Numbering rolls over on 1 April (per financial year counter).
    e.g. TN/26-27/0001 -> TN/27-28/0001.
    """
    item = finished_product
    cust = customers['cust_a']
    admin = users['admin']
    post_movement(item, Decimal('500.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))

    # Invoice 1 on 31 March 2027 (FY 26-27)
    order1 = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('10.00'), 'price': Decimal('50.00')}])
    approve_order(order1, admin=admin, mode='full')
    inv1 = create_invoice(order1, user=admin, invoice_date=date(2027, 3, 31))

    assert inv1.financial_year == '26-27'
    assert inv1.invoice_no.endswith('/26-27/0001')

    # Invoice 2 on 1 April 2027 (FY 27-28) -> Counter rolls over to 0001
    order2 = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('10.00'), 'price': Decimal('50.00')}])
    approve_order(order2, admin=admin, mode='full')
    inv2 = create_invoice(order2, user=admin, invoice_date=date(2027, 4, 1))

    assert inv2.financial_year == '27-28'
    assert inv2.invoice_no.endswith('/27-28/0001')


@pytest.mark.django_db
def test_two_invoices_get_sequential_numbers(finished_product, customers, users):
    """
    Test: two invoices in the same financial year get strictly sequential numbers.
    """
    item = finished_product
    cust = customers['cust_a']
    admin = users['admin']
    post_movement(item, Decimal('500.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))

    order1 = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('10.00'), 'price': Decimal('50.00')}])
    approve_order(order1, admin=admin, mode='full')
    inv1 = create_invoice(order1, user=admin, invoice_date=date(2026, 11, 23))

    order2 = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('10.00'), 'price': Decimal('50.00')}])
    approve_order(order2, admin=admin, mode='full')
    inv2 = create_invoice(order2, user=admin, invoice_date=date(2026, 11, 23))

    seq1 = int(inv1.invoice_no.split('/')[-1])
    seq2 = int(inv2.invoice_no.split('/')[-1])
    assert seq2 == seq1 + 1


@pytest.mark.django_db
def test_posted_invoice_cannot_be_edited_or_deleted(finished_product, customers, users):
    """
    Test Rule 7:
    Posted invoices are immutable and cannot be edited or deleted.
    """
    item = finished_product
    cust = customers['cust_a']
    admin = users['admin']
    post_movement(item, Decimal('100.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))

    order = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('10.00'), 'price': Decimal('50.00')}])
    approve_order(order, admin=admin, mode='full')
    inv = create_invoice(order, user=admin, invoice_date=date(2026, 11, 23))

    # Edit attempt -> raises PermissionError
    inv.customer_name = "Modified Customer"
    with pytest.raises(PermissionError, match="immutable"):
        inv.save()

    # Delete attempt -> raises PermissionError
    with pytest.raises(PermissionError, match="cannot be deleted"):
        inv.delete()

    # QuerySet update attempt -> raises PermissionError
    with pytest.raises(PermissionError, match="immutable"):
        Invoice.objects.filter(pk=inv.pk).update(customer_name="Modified Customer")

    # QuerySet delete attempt -> raises PermissionError
    with pytest.raises(PermissionError, match="cannot be deleted"):
        Invoice.objects.filter(pk=inv.pk).delete()


@pytest.mark.django_db
def test_invoice_outstanding_with_payment(finished_product, customers, users):
    """
    Test: invoice 7875 with payment 4000 gives outstanding 3875.
    150 packets @ ₹50 = ₹7500 taxable + 5% GST (₹375) = ₹7875 grand total.
    Payment of ₹4000 leaves ₹3875 outstanding.
    """
    item = finished_product
    item.gst_rate = Decimal('5.00')
    item.save()

    cust = customers['cust_a']
    admin = users['admin']

    post_movement(item, Decimal('200.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))
    order = create_order(
        salesman=users['salesman_a'],
        customer=cust,
        lines=[{'item': item, 'ordered_qty': Decimal('150.00'), 'price': Decimal('50.00')}],
    )
    approve_order(order, admin=admin, mode='full')
    inv = create_invoice(order, user=admin, invoice_date=date(2026, 11, 23))

    assert inv.grand_total == Decimal('7875.00')
    assert get_invoice_outstanding(inv) == Decimal('7875.00')
    assert get_customer_outstanding(cust) == Decimal('7875.00')

    # Record payment of 4000
    payment = record_payment(
        customer=cust,
        amount=Decimal('4000.00'),
        mode='BANK_TRANSFER',
        reference='UTR-998877',
        date=date(2026, 11, 24),
        invoice=inv,
        user=admin,
    )

    assert payment.amount == Decimal('4000.00')
    assert payment.invoice == inv
    assert get_invoice_outstanding(inv) == Decimal('3875.00')
    assert get_customer_outstanding(cust) == Decimal('3875.00')


@pytest.mark.django_db
def test_fefo_dispatch_takes_earliest_expiry_batch_first(finished_product, customers, users):
    """
    Test: FEFO dispatch takes the earliest-expiry batch first.
    Batch B2 expires 2027-06-01 (later)
    Batch B1 expires 2027-01-01 (earlier)
    Dispatching 60 packets should take all 40 from B1, then 20 from B2.
    """
    item = finished_product
    cust = customers['cust_a']
    admin = users['admin']

    # Inward batch B2 (later expiry)
    post_movement(
        item=item,
        qty=Decimal('50.0000'),
        movement_type='PRODUCTION_OUTPUT',
        source=('PROD', '2'),
        batch_no='BATCH-2027-06',
        expiry_date=date(2027, 6, 1),
    )
    # Inward batch B1 (earlier expiry)
    post_movement(
        item=item,
        qty=Decimal('40.0000'),
        movement_type='PRODUCTION_OUTPUT',
        source=('PROD', '1'),
        batch_no='BATCH-2027-01',
        expiry_date=date(2027, 1, 1),
    )

    order = create_order(
        salesman=users['salesman_a'],
        customer=cust,
        lines=[{'item': item, 'ordered_qty': Decimal('60.00'), 'price': Decimal('50.00')}],
    )
    approve_order(order, admin=admin, mode='full')
    inv = create_invoice(order, user=admin)

    # Dispatch invoice
    dispatch = dispatch_invoice(inv, user=admin)

    lines = list(dispatch.lines.order_by('id'))
    assert len(lines) == 2

    # Earliest batch picked first
    assert lines[0].batch_no == 'BATCH-2027-01'
    assert lines[0].quantity == Decimal('40.00')
    assert lines[0].expiry_date == date(2027, 1, 1)

    # Remaining picked from next batch
    assert lines[1].batch_no == 'BATCH-2027-06'
    assert lines[1].quantity == Decimal('20.00')
    assert lines[1].expiry_date == date(2027, 6, 1)


@pytest.mark.django_db
def test_partial_dispatch_and_full_dispatch_order_status(finished_product, customers, users):
    """
    Test: partial dispatch leaves order INVOICED; subsequent full dispatch sets order to DISPATCHED.
    """
    item = finished_product
    cust = customers['cust_a']
    admin = users['admin']

    post_movement(item, Decimal('150.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))

    order = create_order(
        salesman=users['salesman_a'],
        customer=cust,
        lines=[{'item': item, 'ordered_qty': Decimal('100.00'), 'price': Decimal('50.00')}],
    )
    approve_order(order, admin=admin, mode='full')
    inv = create_invoice(order, user=admin)

    order.refresh_from_db()
    assert order.status == 'INVOICED'

    # Partial dispatch 40 packets
    disp1 = dispatch_invoice(
        inv,
        user=admin,
        lines=[{'item': item, 'quantity': Decimal('40.00')}],
    )
    assert disp1.lines.count() == 1
    assert disp1.lines.first().quantity == Decimal('40.00')

    order.refresh_from_db()
    assert order.status == 'INVOICED'  # Not yet fully dispatched

    # Remaining dispatch 60 packets
    disp2 = dispatch_invoice(inv, user=admin)
    assert disp2.lines.first().quantity == Decimal('60.00')

    order.refresh_from_db()
    assert order.status == 'DISPATCHED'  # Now fully dispatched


@pytest.mark.django_db
def test_cancelling_dispatched_invoice_restores_finished_stock(finished_product, customers, users):
    """
    Test: cancelling a dispatched invoice restores finished stock (88 back to 238).
    Initial stock: 238 packets.
    Order & dispatched: 150 packets -> stock drops to 88.
    Invoice cancelled -> stock restores back to 238 packets.
    """
    item = finished_product
    cust = customers['cust_a']
    admin = users['admin']

    # Initial stock: 238 packets
    post_movement(
        item=item,
        qty=Decimal('238.0000'),
        movement_type='PRODUCTION_OUTPUT',
        source=('INIT', '1'),
        batch_no='BATCH-INITIAL',
        expiry_date=date(2027, 5, 1),
    )
    assert get_balance(item) == Decimal('238.0000')

    order = create_order(
        salesman=users['salesman_a'],
        customer=cust,
        lines=[{'item': item, 'ordered_qty': Decimal('150.00'), 'price': Decimal('50.00')}],
    )
    approve_order(order, admin=admin, mode='full')
    inv = create_invoice(order, user=admin)

    # Dispatch invoice (150 packets)
    dispatch_invoice(inv, user=admin)

    # Stock is now 88 packets!
    current_bal = get_balance(item)
    assert current_bal == Decimal('88.0000')

    # Cancel invoice
    cn = cancel_invoice(inv, reason="Customer cancelled shipment", user=admin)

    assert cn.amount == inv.grand_total
    assert cn.note_type == 'FULL'
    assert cn.credit_note_no.startswith('CN/')

    inv.refresh_from_db()
    assert inv.status == 'CANCELLED'

    # Finished stock is restored: 88 back to 238!
    restored_bal = get_balance(item)
    assert restored_bal == Decimal('238.0000')


@pytest.mark.django_db
def test_ageing_buckets(finished_product, customers, users):
    """
    Test: ageing(as_of) buckets by invoice date: 0-30, 31-60, 61-90, 90+ days.
    """
    item = finished_product
    cust = customers['cust_a']
    admin = users['admin']

    post_movement(item, Decimal('1000.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))

    as_of = date(2026, 12, 1)

    # Create 4 orders and invoices at different dates
    # Inv 1: Nov 20, 2026 (11 days old -> 0-30)
    o1 = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('20.00'), 'price': Decimal('50.00')}])
    approve_order(o1, admin=admin, mode='full')
    inv1 = create_invoice(o1, user=admin, invoice_date=date(2026, 11, 20))

    # Inv 2: Oct 15, 2026 (47 days old -> 31-60)
    o2 = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('40.00'), 'price': Decimal('50.00')}])
    approve_order(o2, admin=admin, mode='full')
    inv2 = create_invoice(o2, user=admin, invoice_date=date(2026, 10, 15))

    # Inv 3: Sep 10, 2026 (82 days old -> 61-90)
    o3 = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('60.00'), 'price': Decimal('50.00')}])
    approve_order(o3, admin=admin, mode='full')
    inv3 = create_invoice(o3, user=admin, invoice_date=date(2026, 9, 10))

    # Inv 4: Jul 1, 2026 (153 days old -> 90+)
    o4 = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('80.00'), 'price': Decimal('50.00')}])
    approve_order(o4, admin=admin, mode='full')
    inv4 = create_invoice(o4, user=admin, invoice_date=date(2026, 7, 1))

    report = ageing(as_of=as_of, customer=cust)
    row = report[cust]

    assert row['0-30'] == inv1.grand_total
    assert row['31-60'] == inv2.grand_total
    assert row['61-90'] == inv3.grand_total
    assert row['90+'] == inv4.grand_total
    assert row['total'] == inv1.grand_total + inv2.grand_total + inv3.grand_total + inv4.grand_total


@pytest.mark.django_db
def test_stock_decreases_immediately_after_dispatch(finished_product, customers, users):
    """
    Test Rule 4 & 9:
    Stock decreases immediately after dispatch is posted.
    """
    item = finished_product
    item.gst_rate = Decimal('5.00')
    item.save()

    cust = customers['cust_a']
    admin = users['admin']

    post_movement(item, Decimal('100.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))
    assert get_balance(item) == Decimal('100.0000')

    order = create_order(
        salesman=users['salesman_a'],
        customer=cust,
        lines=[{'item': item, 'ordered_qty': Decimal('30.00'), 'price': Decimal('50.00')}],
    )
    approve_order(order, admin=admin, mode='full')
    inv = create_invoice(order, user=admin)

    # Balance before dispatch is still 100
    assert get_balance(item) == Decimal('100.0000')

    # Post dispatch
    dispatch_invoice(inv, user=admin)

    # Immediately balance drops by 30
    assert get_balance(item) == Decimal('70.0000')


@pytest.mark.django_db
def test_payment_allocation_oldest_first(finished_product, customers, users):
    """
    Test: record_payment allocates across open invoices oldest first.
    """
    item = finished_product
    item.gst_rate = Decimal('5.00')
    item.save()

    cust = customers['cust_a']
    admin = users['admin']

    post_movement(item, Decimal('500.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))

    # Invoice 1: 20 packets @ ₹50 + 5% = ₹1050.00 (Date: Nov 1)
    o1 = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('20.00'), 'price': Decimal('50.00')}])
    approve_order(o1, admin=admin, mode='full')
    inv1 = create_invoice(o1, user=admin, invoice_date=date(2026, 11, 1))

    # Invoice 2: 40 packets @ ₹50 + 5% = ₹2100.00 (Date: Nov 10)
    o2 = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('40.00'), 'price': Decimal('50.00')}])
    approve_order(o2, admin=admin, mode='full')
    inv2 = create_invoice(o2, user=admin, invoice_date=date(2026, 11, 10))

    assert get_invoice_outstanding(inv1) == Decimal('1050.00')
    assert get_invoice_outstanding(inv2) == Decimal('2100.00')
    assert get_customer_outstanding(cust) == Decimal('3150.00')

    # Pay 1500 allocated oldest first:
    # 1050 goes to inv1 (fully paid), 450 goes to inv2
    payments = record_payment(
        customer=cust,
        amount=Decimal('1500.00'),
        allocate_oldest_first=True,
        user=admin,
    )

    assert len(payments) == 2
    assert payments[0].invoice == inv1
    assert payments[0].amount == Decimal('1050.00')
    assert payments[1].invoice == inv2
    assert payments[1].amount == Decimal('450.00')

    assert get_invoice_outstanding(inv1) == Decimal('0.00')
    assert get_invoice_outstanding(inv2) == Decimal('1650.00')
    assert get_customer_outstanding(cust) == Decimal('1650.00')


@pytest.mark.django_db
def test_return_goods_partial_credit_note(finished_product, customers, users):
    """
    Test: return_goods posts RETURN stock movements and issues a partial credit note.
    """
    item = finished_product
    item.gst_rate = Decimal('5.00')
    item.save()

    cust = customers['cust_a']
    admin = users['admin']

    post_movement(item, Decimal('100.0000'), 'PRODUCTION_OUTPUT', ('INIT', '1'))
    order = create_order(salesman=users['salesman_a'], customer=cust, lines=[{'item': item, 'ordered_qty': Decimal('50.00'), 'price': Decimal('50.00')}])
    approve_order(order, admin=admin, mode='full')
    inv = create_invoice(order, user=admin)
    dispatch_invoice(inv, user=admin)

    # 100 - 50 = 50 packets remaining
    assert get_balance(item) == Decimal('50.0000')

    # Customer returns 10 packets
    cn = return_goods(
        invoice=inv,
        lines=[{'item': item, 'quantity': Decimal('10.00')}],
        user=admin,
        reason="Damaged packets returned",
    )

    assert cn.note_type == 'PARTIAL'
    # 10 pkts * ₹50 = ₹500 + 5% tax = ₹525.00
    assert cn.amount == Decimal('525.00')

    # Stock is increased by 10 packets
    assert get_balance(item) == Decimal('60.0000')


