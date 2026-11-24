import pytest
from decimal import Decimal
from django.test import Client
from django.urls import reverse
from django.contrib.auth import get_user_model

from core.models import AuditLog, CompanySettings
from masters.models import Customer, Item, PriceList, PriceListLine
from inventory.services.ledger import post_movement, get_balance
from sales.models import Order, OrderLine, Invoice, CreditNote, Payment, Dispatch
from sales.services import create_order, check_stock, create_invoice

User = get_user_model()


@pytest.fixture(autouse=True)
def benchmark_seed(db):
    """Ensure benchmark data is seeded for all admin screen tests."""
    from django.core.management import call_command
    call_command('seed_benchmark')


@pytest.fixture
def admin_user():
    return User.objects.get(username='admin')


@pytest.fixture
def salesman_a():
    return User.objects.get(username='salesmanA')


@pytest.fixture
def salesman_b():
    return User.objects.get(username='salesmanB')


@pytest.fixture
def accountant_user():
    return User.objects.get(username='accountant')


@pytest.fixture
def retailer_a():
    return Customer.objects.get(name='Retailer A')


@pytest.fixture
def distributor_b():
    return Customer.objects.get(name='Distributor B')


@pytest.fixture
def murukku():
    return Item.objects.get(code='FG-MURUKKU-200')


# ==============================================================================
# 1. View Permissions Tests
# ==============================================================================

def test_admin_view_permissions_allowed_and_denied(client, admin_user, salesman_a, accountant_user):
    """
    Verify permissions:
    - Admin/Owner: allowed on inbox, invoices, payments, customers, price-lists
    - Salesman: 403 Forbidden on all admin screens
    - Accountant: allowed on invoices, payments, customers, price-lists; forbidden on inbox
    - Anonymous: redirected to login
    """
    admin_urls = [
        reverse('order_inbox'),
        reverse('invoice_list'),
        reverse('payments_view'),
        reverse('customers_list'),
        reverse('pricelist_view'),
    ]

    # Anonymous -> Redirect to login
    for url in admin_urls:
        resp = client.get(url)
        assert resp.status_code == 302
        assert '/login/?next=' in resp.url

    # Salesman -> 403 Forbidden
    client.force_login(salesman_a)
    for url in admin_urls:
        resp = client.get(url)
        assert resp.status_code == 403, f"Salesman should get 403 on {url}"

    # Accountant -> Can access reports/invoices/payments, but NOT order inbox
    client.force_login(accountant_user)
    assert client.get(reverse('order_inbox')).status_code == 403
    assert client.get(reverse('invoice_list')).status_code == 200
    assert client.get(reverse('payments_view')).status_code == 200
    assert client.get(reverse('customers_list')).status_code == 200
    assert client.get(reverse('pricelist_view')).status_code == 200

    # Admin -> Allowed on all
    client.force_login(admin_user)
    for url in admin_urls:
        resp = client.get(url)
        assert resp.status_code == 200, f"Admin should get 200 on {url}"


# ==============================================================================
# 2. Order Inbox: Filters, Waiting Count & HTMX 5s Polling
# ==============================================================================

def test_order_inbox_filters_waiting_count_and_htmx_polling(client, admin_user, salesman_a, salesman_b, retailer_a, distributor_b, murukku):
    """
    Order inbox features:
    - Filters by status, customer, date
    - Live count of orders waiting review (SUBMITTED, ON_HOLD)
    - HTMX polling every 5 seconds
    """
    # Create orders in different states
    o1 = create_order(salesman=salesman_a, customer=retailer_a, lines=[{'item': murukku, 'ordered_qty': Decimal('10')}])
    o2 = create_order(salesman=salesman_b, customer=distributor_b, lines=[{'item': murukku, 'ordered_qty': Decimal('15')}])

    client.force_login(admin_user)
    resp = client.get(reverse('order_inbox'))
    assert resp.status_code == 200
    assert 'waiting review' in resp.content.decode()
    assert o1.order_no in resp.content.decode()
    assert o2.order_no in resp.content.decode()

    # Filter by customer retailer_a
    resp_filt = client.get(f"{reverse('order_inbox')}?customer={retailer_a.id}")
    assert resp_filt.status_code == 200
    content_filt = resp_filt.content.decode()
    assert o1.order_no in content_filt
    assert o2.order_no not in content_filt

    # HTMX Polling GET with HX-Request header
    resp_htmx = client.get(reverse('order_inbox'), HTTP_HX_REQUEST='true')
    assert resp_htmx.status_code == 200
    htmx_content = resp_htmx.content.decode()
    assert 'hx-trigger="every 5s"' in htmx_content
    assert o1.order_no in htmx_content


# ==============================================================================
# 3. Order Detail: Stock Check, Editable Qty/Price, GST Preview & Approval
# ==============================================================================

def test_order_detail_stock_check_and_approval_through_view(client, admin_user, salesman_a, retailer_a, murukku):
    """
    Order detail:
    - Real-time stock check panel (olive when covered, red when shortage)
    - GST calculation preview (CGST + SGST for Tamil Nadu)
    - Approval through the view (Admin POST)
    """
    # Initial balance for murukku is 50 pkts (from seed_benchmark)
    # Create order for 20 pkts -> fully covered
    order = create_order(salesman=salesman_a, customer=retailer_a, lines=[{'item': murukku, 'ordered_qty': Decimal('20')}])

    client.force_login(admin_user)
    detail_url = reverse('order_detail', kwargs={'order_id': order.id})
    resp = client.get(detail_url)
    assert resp.status_code == 200
    content = resp.content.decode()

    # Verify Stock-Check panel reflects covered stock
    assert 'Covered (OK)' in content
    # Verify GST preview displays Tamil Nadu Intra-state breakdown
    assert 'CGST' in content
    assert 'SGST' in content
    assert 'GST Calculation Preview' in content

    # Approve full order through view POST
    line = order.lines.first()
    post_data = {
        'action': 'full',
        f'line_{line.id}_qty': '20',
        f'line_{line.id}_price': '50.00',
    }
    resp_approve = client.post(detail_url, post_data, follow=True)
    assert resp_approve.status_code == 200
    order.refresh_from_db()
    assert order.status == 'APPROVED'
    line.refresh_from_db()
    assert line.approved_qty == Decimal('20.00')


def test_order_partial_approval_and_line_edit_through_view(client, admin_user, salesman_a, retailer_a, murukku):
    """
    Admin can edit price and approve available quantity when stock is insufficient.
    """
    # Benchmark stock is 50 pkts. Order 80 pkts -> shortage of 30 pkts
    order = create_order(salesman=salesman_a, customer=retailer_a, lines=[{'item': murukku, 'ordered_qty': Decimal('80')}])

    client.force_login(admin_user)
    detail_url = reverse('order_detail', kwargs={'order_id': order.id})
    resp = client.get(detail_url)
    assert resp.status_code == 200
    assert 'Short by 30' in resp.content.decode()

    # Attempting full approval should fail due to InsufficientStockError
    line = order.lines.first()
    resp_full = client.post(detail_url, {'action': 'full'}, follow=True)
    assert 'Cannot approve order' in resp_full.content.decode()
    order.refresh_from_db()
    assert order.status == 'SUBMITTED'

    # Partial approval approves up to available 50 pkts, with admin editing price to 52.00
    resp_partial = client.post(detail_url, {
        'action': 'partial',
        f'line_{line.id}_qty': '80',
        f'line_{line.id}_price': '52.00',
    }, follow=True)
    assert resp_partial.status_code == 200
    order.refresh_from_db()
    line.refresh_from_db()
    assert order.status == 'PARTIALLY_APPROVED'
    assert line.approved_qty == Decimal('50.00')
    assert line.price == Decimal('52.00')


# ==============================================================================
# 4. Invoicing, PDF Preview/Download & Share Links
# ==============================================================================

def test_create_invoice_and_pdf_generation_through_view(client, admin_user, salesman_a, retailer_a, murukku):
    """
    After approval:
    - Create invoice via POST
    - View invoice with WhatsApp & Email share links
    - PDF generation & download via xhtml2pdf
    """
    order = create_order(salesman=salesman_a, customer=retailer_a, lines=[{'item': murukku, 'ordered_qty': Decimal('20')}])
    # Approve order
    from sales.services import approve_order
    approve_order(order, admin_user, mode='full')

    client.force_login(admin_user)

    # 1. Create Invoice through view POST
    create_inv_url = reverse('order_create_invoice', kwargs={'order_id': order.id})
    resp_inv = client.post(create_inv_url, follow=True)
    assert resp_inv.status_code == 200

    invoice = Invoice.objects.filter(order=order).first()
    assert invoice is not None
    assert invoice.status == 'POSTED'
    assert 'TN/' in invoice.invoice_no

    # 2. Invoice Detail View
    inv_detail_url = reverse('invoice_detail', kwargs={'invoice_id': invoice.id})
    resp_detail = client.get(inv_detail_url)
    assert resp_detail.status_code == 200
    detail_content = resp_detail.content.decode()
    assert invoice.invoice_no in detail_content
    assert 'wa.me' in detail_content
    assert 'mailto:' in detail_content
    assert 'Download PDF' in detail_content

    # 3. PDF Download View
    pdf_url = reverse('invoice_pdf', kwargs={'invoice_id': invoice.id})
    resp_pdf = client.get(f"{pdf_url}?download=1")
    assert resp_pdf.status_code == 200
    assert resp_pdf['Content-Type'] == 'application/pdf'
    assert 'attachment' in resp_pdf['Content-Disposition']
    assert len(resp_pdf.content) > 500  # Valid binary PDF output


# ==============================================================================
# 5. FEFO Dispatch & Invoice Cancellation via Credit Note
# ==============================================================================

def test_fefo_dispatch_and_invoice_cancellation_creates_credit_note(client, admin_user, salesman_a, retailer_a, murukku):
    """
    - Dispatch invoice via FEFO through view
    - Cancel invoice with reason creates Credit Note, cancels invoice, and restores stock
    """
    order = create_order(salesman=salesman_a, customer=retailer_a, lines=[{'item': murukku, 'ordered_qty': Decimal('20')}])
    from sales.services import approve_order
    approve_order(order, admin_user, mode='full')
    invoice = create_invoice(order, admin_user)

    initial_stock = get_balance(murukku)

    client.force_login(admin_user)

    # 1. Dispatch through view
    dispatch_url = reverse('invoice_dispatch', kwargs={'invoice_id': invoice.id})
    resp_dispatch = client.post(dispatch_url, follow=True)
    assert resp_dispatch.status_code == 200
    assert 'Dispatch' in resp_dispatch.content.decode()

    # Stock immediately decreased
    post_dispatch_stock = get_balance(murukku)
    assert post_dispatch_stock == initial_stock - Decimal('20.00')

    # 2. Cancel invoice with reason creates Credit Note
    cancel_url = reverse('invoice_cancel', kwargs={'invoice_id': invoice.id})
    resp_cancel = client.post(cancel_url, {'reason': 'Client rejected batch on delivery'}, follow=True)
    assert resp_cancel.status_code == 200

    invoice.refresh_from_db()
    assert invoice.status == 'CANCELLED'

    # Credit Note created
    cn = CreditNote.objects.filter(invoice=invoice).first()
    assert cn is not None
    assert cn.credit_note_no.startswith('CN/')
    assert cn.amount == invoice.grand_total

    # Reversing movements restore stock
    restored_stock = get_balance(murukku)
    assert restored_stock == initial_stock

    # AuditLog written
    assert AuditLog.objects.filter(model_name='Invoice', object_id=str(invoice.id), action='CANCEL_INVOICE').exists()


# ==============================================================================
# 6. Payments Screen & Customer Ageing
# ==============================================================================

def test_payments_screen_recording_and_customer_ageing(client, admin_user, salesman_a, retailer_a, murukku):
    """
    Record payment against an invoice and verify customer outstanding and ageing
    on the same screen.
    """
    order = create_order(salesman=salesman_a, customer=retailer_a, lines=[{'item': murukku, 'ordered_qty': Decimal('20')}])
    from sales.services import approve_order
    approve_order(order, admin_user, mode='full')
    invoice = create_invoice(order, admin_user)

    client.force_login(admin_user)
    payments_url = reverse('payments_view')

    # View payments screen for retailer_a
    resp_view = client.get(f"{payments_url}?customer_id={retailer_a.id}")
    assert resp_view.status_code == 200
    content = resp_view.content.decode()
    assert invoice.invoice_no in content
    assert 'Ageing Analysis' in content

    # Post payment of 500.00
    pay_data = {
        'customer_id': str(retailer_a.id),
        'invoice_id': str(invoice.id),
        'amount': '500.00',
        'mode': 'UPI',
        'reference': 'UPI-REF-998877',
        'allocate_oldest_first': 'on',
    }
    resp_pay = client.post(payments_url, pay_data, follow=True)
    assert resp_pay.status_code == 200
    assert 'successfully recorded' in resp_pay.content.decode()

    # Verify payment object
    payment = Payment.objects.filter(customer=retailer_a, reference='UPI-REF-998877').first()
    assert payment is not None
    assert payment.amount == Decimal('500.00')


# ==============================================================================
# 7. Customers & Price Lists Directories
# ==============================================================================

def test_customers_and_price_lists_views(client, admin_user):
    """
    Verify customer directory and price list directory render successfully
    with styled link to Django Admin for other master records.
    """
    client.force_login(admin_user)

    # Customers list
    resp_cust = client.get(reverse('customers_list'))
    assert resp_cust.status_code == 200
    assert 'Retailer A' in resp_cust.content.decode()
    assert 'Total Outstanding' in resp_cust.content.decode()

    # Price lists
    resp_prices = client.get(reverse('pricelist_view'))
    assert resp_prices.status_code == 200
    content_prices = resp_prices.content.decode()
    assert 'Manage Master Data in Django Admin' in content_prices
    assert '/admin/' in content_prices
    assert 'FG-MURUKKU-200' in content_prices


def test_admin_user_has_full_django_admin_access(client, admin_user):
    """
    Verify factory admin user can access Django admin and view/edit master data
    without getting 'unauthorized' or 'You don't have permission to view or edit anything'.
    """
    client.force_login(admin_user)
    resp = client.get('/admin/')
    assert resp.status_code == 200
    content = resp.content.decode()

    assert "You don’t have permission to view or edit anything" not in content
    assert "You don't have permission to view or edit anything" not in content
    assert "Masters" in content

    # Test changelist views for key master models
    for app_model in ['masters/item', 'masters/unit', 'masters/bom', 'masters/customer', 'masters/supplier']:
        r = client.get(f'/admin/{app_model}/')
        assert r.status_code == 200, f"Admin could not access /admin/{app_model}/ (status {r.status_code})"
