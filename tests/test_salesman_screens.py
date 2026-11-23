from decimal import Decimal
import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from core.models import AuditLog
from masters.models import Customer, Item
from sales.models import Order, OrderLine

User = get_user_model()


@pytest.fixture(autouse=True)
def setup_benchmark_data(db):
    """Seed benchmark dataset containing items, price lists, customers, and users."""
    call_command('seed_benchmark')


@pytest.fixture
def salesman_a():
    return User.objects.get(username='salesmanA')


@pytest.fixture
def salesman_b():
    return User.objects.get(username='salesmanB')


@pytest.fixture
def admin_user():
    return User.objects.get(username='admin')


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
# 1. Anonymous Access & Login Redirects
# ==============================================================================

def test_anonymous_redirected_to_login():
    """Unauthenticated access to any salesman view redirects to login."""
    client = Client()
    for url_name in ['order_new', 'my_orders', 'salesman_customer_sales']:
        url = reverse(url_name)
        response = client.get(url)
        assert response.status_code == 302
        assert '/login/?next=' in response.url


# ==============================================================================
# 2. Role-Based Permissions & Scoping
# ==============================================================================

def test_salesman_view_permissions_and_customer_scoping(salesman_a, retailer_a, distributor_b):
    """
    Salesman can access new order, my orders, and customer sales.
    The customer picker only lists customers assigned to that salesman.
    """
    client = Client()
    client.force_login(salesman_a)

    # 1. New Order screen
    response = client.get(reverse('order_new'))
    assert response.status_code == 200
    customers = list(response.context['customers'])
    assert retailer_a in customers
    assert distributor_b not in customers
    content = response.content.decode('utf-8')
    assert "New Sales Order" in content
    assert retailer_a.name in content
    assert distributor_b.name not in content

    # 2. My Orders screen
    response = client.get(reverse('my_orders'))
    assert response.status_code == 200
    assert "My Sales Orders" in response.content.decode('utf-8')

    # 3. Customer-wise Sales screen
    response = client.get(reverse('salesman_customer_sales'))
    assert response.status_code == 200
    rows = response.context['rows']
    assigned_custs = [r['customer'] for r in rows]
    assert retailer_a in assigned_custs
    assert distributor_b not in assigned_custs


def test_salesman_forbidden_on_admin_order_inbox(salesman_a):
    """Salesmen cannot access the admin Order Inbox (403 Forbidden)."""
    client = Client()
    client.force_login(salesman_a)
    response = client.get(reverse('order_inbox'))
    assert response.status_code == 403


def test_accountant_forbidden_on_order_creation_and_my_orders(accountant_user):
    """Accountants cannot access New Order creation or My Orders."""
    client = Client()
    client.force_login(accountant_user)

    response = client.get(reverse('order_new'))
    assert response.status_code == 403

    response = client.get(reverse('my_orders'))
    assert response.status_code == 403


def test_salesman_order_detail_scoping(salesman_a, salesman_b, retailer_a, distributor_b, murukku, admin_user):
    """
    Salesman can view their own order detail, but receives 403 on another salesman's order.
    Admin can view any order.
    """
    from sales.services.orders import create_order

    order_a = create_order(
        salesman=salesman_a,
        customer=retailer_a,
        lines=[{'item': murukku, 'ordered_qty': Decimal('10'), 'price': Decimal('50.00')}],
    )
    order_b = create_order(
        salesman=salesman_b,
        customer=distributor_b,
        lines=[{'item': murukku, 'ordered_qty': Decimal('20'), 'price': Decimal('50.00')}],
    )

    client = Client()

    # Salesman A views own order
    client.force_login(salesman_a)
    resp_a = client.get(reverse('order_detail', kwargs={'order_id': order_a.id}))
    assert resp_a.status_code == 200
    assert order_a.order_no in resp_a.content.decode('utf-8')

    # Salesman A views Salesman B's order -> 403 Forbidden
    resp_forbidden = client.get(reverse('order_detail', kwargs={'order_id': order_b.id}))
    assert resp_forbidden.status_code == 403

    # Admin views Salesman A's order -> 200 OK
    client.force_login(admin_user)
    resp_admin = client.get(reverse('order_detail', kwargs={'order_id': order_a.id}))
    assert resp_admin.status_code == 200


# ==============================================================================
# 3. Order Creation Through View (Standard POST & HTMX POST)
# ==============================================================================

def test_order_creation_standard_post(salesman_a, retailer_a, murukku):
    """Salesman creates an order via standard POST; redirected to order_detail."""
    client = Client()
    client.force_login(salesman_a)

    post_data = {
        'customer_id': str(retailer_a.id),
        f'qty_{murukku.id}': '12',
        'remarks': 'First standard delivery order',
    }

    response = client.post(reverse('order_new'), data=post_data)
    assert response.status_code == 302

    # Verify order in database
    order = Order.objects.filter(customer=retailer_a, salesman=salesman_a).latest('id')
    assert order.status == 'SUBMITTED'
    assert order.remarks == 'First standard delivery order'
    assert response.url == reverse('order_detail', kwargs={'order_id': order.id})

    # Verify order line
    line = order.lines.get(item=murukku)
    assert line.ordered_qty == Decimal('12')
    assert line.approved_qty == Decimal('0.00')
    assert line.price == Decimal('50.00')
    assert line.line_total == Decimal('600.00')
    assert order.total_amount == Decimal('600.00')

    # Verify audit log recorded
    assert AuditLog.objects.filter(action='CREATE', object_id=str(order.id)).exists()


def test_order_creation_htmx_post(salesman_a, retailer_a, murukku):
    """Salesman creates an order via HTMX POST; returns 200 with order_success partial."""
    client = Client()
    client.force_login(salesman_a)

    client_uuid = 'uuid-salesman-htmx-test-001'
    post_data = {
        'customer_id': str(retailer_a.id),
        f'qty_{murukku.id}': '25',
        'remarks': 'Urgent HTMX order',
        'client_uuid': client_uuid,
    }

    response = client.post(reverse('order_new'), data=post_data, HTTP_HX_REQUEST='true')
    assert response.status_code == 200

    html = response.content.decode('utf-8')
    assert "Order Placed Successfully" in html
    assert retailer_a.name in html
    assert "Submitted" in html
    assert "1250.00" in html

    # Verify database
    order = Order.objects.get(client_uuid=client_uuid)
    assert order.customer == retailer_a
    assert order.salesman == salesman_a
    assert order.status == 'SUBMITTED'
    assert order.total_amount == Decimal('1250.00')


def test_order_creation_offline_idempotency(salesman_a, retailer_a, murukku):
    """Submitting with the same client_uuid is idempotent and returns existing order."""
    client = Client()
    client.force_login(salesman_a)

    client_uuid = 'uuid-offline-idempotent-999'
    post_data = {
        'customer_id': str(retailer_a.id),
        f'qty_{murukku.id}': '10',
        'client_uuid': client_uuid,
    }

    # First POST
    resp1 = client.post(reverse('order_new'), data=post_data, HTTP_HX_REQUEST='true')
    assert resp1.status_code == 200
    orders_count = Order.objects.filter(client_uuid=client_uuid).count()
    assert orders_count == 1

    # Second POST with identical client_uuid (offline retry simulation)
    resp2 = client.post(reverse('order_new'), data=post_data, HTTP_HX_REQUEST='true')
    assert resp2.status_code == 200
    assert Order.objects.filter(client_uuid=client_uuid).count() == 1


# ==============================================================================
# 4. Form Validation & Permission Denial on Unassigned Customer
# ==============================================================================

def test_order_creation_validation_missing_customer(salesman_a, murukku):
    """POST without customer returns validation error."""
    client = Client()
    client.force_login(salesman_a)

    post_data = {
        f'qty_{murukku.id}': '10',
    }
    response = client.post(reverse('order_new'), data=post_data, HTTP_HX_REQUEST='true')
    assert response.status_code == 422
    assert "Please select a customer." in response.content.decode('utf-8')


def test_order_creation_validation_zero_quantities(salesman_a, retailer_a, murukku):
    """POST with 0 quantity returns validation error."""
    client = Client()
    client.force_login(salesman_a)

    post_data = {
        'customer_id': str(retailer_a.id),
        f'qty_{murukku.id}': '0',
    }
    response = client.post(reverse('order_new'), data=post_data, HTTP_HX_REQUEST='true')
    assert response.status_code == 422
    assert "Please select at least one item with quantity greater than zero." in response.content.decode('utf-8')


def test_order_creation_denied_for_unassigned_customer(salesman_a, distributor_b, murukku):
    """Salesman cannot place order for customer assigned to another salesman."""
    client = Client()
    client.force_login(salesman_a)

    post_data = {
        'customer_id': str(distributor_b.id),
        f'qty_{murukku.id}': '10',
    }
    response = client.post(reverse('order_new'), data=post_data, HTTP_HX_REQUEST='true')
    assert response.status_code == 422
    assert "Invalid customer selected or you do not have permission for this customer." in response.content.decode('utf-8')


# ==============================================================================
# 5. HTMX Polling & Status Refresh in My Orders
# ==============================================================================

def test_my_orders_htmx_polling_configuration(salesman_a):
    """Verify orders list contains HTMX polling configuration of every 10s."""
    client = Client()
    client.force_login(salesman_a)

    response = client.get(reverse('my_orders'))
    assert response.status_code == 200
    html = response.content.decode('utf-8')
    assert 'hx-trigger="every 10s"' in html
    assert 'hx-select="#orders-list-container"' in html
    assert 'id="orders-list-container"' in html


# ==============================================================================
# 6. Customer-Wise Sales Calculations & Visual Bar
# ==============================================================================

def test_customer_wise_sales_screen(salesman_a, retailer_a, murukku):
    """Verify monthly customer sales aggregates and displays proportional bar."""
    from sales.services.orders import create_order

    # Create order of 20 packets @ 50 = 1000
    create_order(
        salesman=salesman_a,
        customer=retailer_a,
        lines=[{'item': murukku, 'ordered_qty': Decimal('20'), 'price': Decimal('50.00')}],
    )

    client = Client()
    client.force_login(salesman_a)

    response = client.get(reverse('salesman_customer_sales'))
    assert response.status_code == 200
    html = response.content.decode('utf-8')

    assert retailer_a.name in html
    assert "1000.00" in html
    assert "100.00%" in html
    assert 'style="width: 100.00%;"' in html


# ==============================================================================
# 7. Customer Prices HTMX Helper
# ==============================================================================

def test_customer_prices_htmx_helper(salesman_a, retailer_a):
    """Customer prices view returns product cards partial with customer pricing."""
    client = Client()
    client.force_login(salesman_a)

    url = reverse('customer_prices', kwargs={'customer_id': retailer_a.id})
    response = client.get(url)
    assert response.status_code == 200
    assert "product-cards-grid" in response.content.decode('utf-8')
