import json
from decimal import Decimal
import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from masters.models import Customer, Item, PriceList, PriceListLine
from sales.models import Order, OrderLine

User = get_user_model()


@pytest.fixture(autouse=True)
def setup_benchmark_data(db):
    """Seed Section 5 benchmark data."""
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
# 1. Sync Endpoint Idempotency (Repeated client_uuid)
# ==============================================================================

def test_sync_endpoint_idempotency_repeated_client_uuid(salesman_a, retailer_a, murukku):
    """
    Posting the same offline order with client_uuid repeatedly does not create duplicates.
    First call creates order; second call returns existing order with idempotent=True.
    """
    client = Client()
    client.force_login(salesman_a)

    client_uuid = "uuid-offline-sync-repeat-001"
    payload = {
        "client_uuid": client_uuid,
        "customer_id": retailer_a.id,
        "remarks": "Sync test order",
        "lines": [
            {
                "item_id": murukku.id,
                "ordered_qty": "15",
                "price": "50.00",
            }
        ],
    }

    # First POST
    resp1 = client.post(
        reverse('api_order_sync'),
        data=json.dumps(payload),
        content_type='application/json',
    )
    assert resp1.status_code == 200
    data1 = resp1.json()
    assert data1['success'] is True
    assert data1['idempotent'] is False
    assert data1['client_uuid'] == client_uuid
    order_id = data1['order_id']

    assert Order.objects.filter(client_uuid=client_uuid).count() == 1
    order = Order.objects.get(id=order_id)
    assert order.status == 'SUBMITTED'
    assert order.total_amount == Decimal('750.00')

    # Second POST (offline sync retry)
    resp2 = client.post(
        reverse('api_order_sync'),
        data=json.dumps(payload),
        content_type='application/json',
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2['success'] is True
    assert data2['idempotent'] is True
    assert data2['order_id'] == order_id
    assert data2['order_no'] == order.order_no

    # Verify no second order was created
    assert Order.objects.filter(client_uuid=client_uuid).count() == 1


# ==============================================================================
# 2. Price Change Handling: Preserve Salesman Price & Flag Admin
# ==============================================================================

def test_sync_preserves_salesman_price_and_flags_for_admin(salesman_a, retailer_a, murukku):
    """
    If a synced order's price changed since offline capture:
    - Keep the price shown to the salesman on the order line.
    - Set price_flagged = True on Order.
    - Set flagged = True and original_price = active_price on OrderLine.
    - Append price mismatch warning to Order remarks.
    """
    client = Client()
    client.force_login(salesman_a)

    # Active price in benchmark is 50.00.
    # Now simulate admin updating the active price list to 55.00:
    active_pricelist = PriceList.objects.filter(is_active=True).first()
    line = PriceListLine.objects.filter(price_list=active_pricelist, item=murukku).first()
    line.price = Decimal('55.00')
    line.save()

    # Salesman took order offline when price was ₹50.00:
    client_uuid = "uuid-offline-price-change-002"
    payload = {
        "client_uuid": client_uuid,
        "customer_id": retailer_a.id,
        "remarks": "Order placed offline at standard contract rate",
        "lines": [
            {
                "item_id": murukku.id,
                "ordered_qty": "20",
                "price": "50.00",  # captured offline at 50
            }
        ],
    }

    resp = client.post(
        reverse('api_order_sync'),
        data=json.dumps(payload),
        content_type='application/json',
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data['success'] is True
    assert data['price_flagged'] is True

    # Verify database state
    order = Order.objects.get(client_uuid=client_uuid)
    assert order.price_flagged is True
    assert "[PRICE CHANGED:" in order.remarks

    # Line item preserves salesman's captured price
    order_line = order.lines.get(item=murukku)
    assert order_line.price == Decimal('50.00')
    assert order_line.flagged is True
    assert order_line.original_price == Decimal('55.00')
    assert order_line.line_total == Decimal('1000.00')
    assert order.total_amount == Decimal('1000.00')


# ==============================================================================
# 3. Partial Failure Handling & Queue Retries
# ==============================================================================

def test_sync_partial_failure_handling(salesman_a, retailer_a, murukku):
    """
    Batch sync handles partial failures:
    Valid orders succeed and are created; invalid orders return failure with error details.
    """
    client = Client()
    client.force_login(salesman_a)

    valid_uuid = "uuid-batch-valid-003"
    invalid_uuid = "uuid-batch-invalid-004"

    valid_order = {
        "client_uuid": valid_uuid,
        "customer_id": retailer_a.id,
        "lines": [{"item_id": murukku.id, "ordered_qty": "10", "price": "50.00"}],
    }

    # Invalid: non-existent customer
    invalid_order = {
        "client_uuid": invalid_uuid,
        "customer_id": 999999,
        "lines": [{"item_id": murukku.id, "ordered_qty": "10", "price": "50.00"}],
    }

    payload = {"orders": [valid_order, invalid_order]}

    resp = client.post(
        reverse('api_order_sync'),
        data=json.dumps(payload),
        content_type='application/json',
    )
    assert resp.status_code == 200
    data = resp.json()

    # Returns per-order results
    assert len(data['results']) == 2
    res_valid = next(r for r in data['results'] if r['client_uuid'] == valid_uuid)
    res_invalid = next(r for r in data['results'] if r['client_uuid'] == invalid_uuid)

    assert res_valid['success'] is True
    assert res_invalid['success'] is False
    assert "does not exist" in res_invalid['error']

    # Database check: only valid order was created
    assert Order.objects.filter(client_uuid=valid_uuid).exists()
    assert not Order.objects.filter(client_uuid=invalid_uuid).exists()


def test_sync_single_order_validation_failure(salesman_a, retailer_a):
    """Invalid single order payload returns 422 with clear error details."""
    client = Client()
    client.force_login(salesman_a)

    # Empty lines payload
    payload = {
        "client_uuid": "uuid-empty-lines-005",
        "customer_id": retailer_a.id,
        "lines": [],
    }

    resp = client.post(
        reverse('api_order_sync'),
        data=json.dumps(payload),
        content_type='application/json',
    )
    assert resp.status_code == 422
    data = resp.json()
    assert data['success'] is False
    assert "at least one line" in data['error']


# ==============================================================================
# 4. Permissions & Customer Scoping
# ==============================================================================

def test_sync_endpoint_permissions(salesman_a, salesman_b, retailer_a, distributor_b, accountant_user, murukku):
    """
    - Unauthenticated cannot sync (302/403).
    - Accountant cannot sync (403 Forbidden).
    - Salesman cannot sync order for another salesman's customer (403 Forbidden).
    """
    client = Client()

    payload = {
        "client_uuid": "uuid-perm-check-006",
        "customer_id": retailer_a.id,
        "lines": [{"item_id": murukku.id, "ordered_qty": "5", "price": "50.00"}],
    }

    # 1. Unauthenticated request
    resp_anon = client.post(
        reverse('api_order_sync'),
        data=json.dumps(payload),
        content_type='application/json',
    )
    assert resp_anon.status_code in [302, 401, 403]

    # 2. Accountant user forbidden (Rule: Accountant is strictly read-only)
    client.force_login(accountant_user)
    resp_acc = client.post(
        reverse('api_order_sync'),
        data=json.dumps(payload),
        content_type='application/json',
    )
    assert resp_acc.status_code == 403

    # 3. Salesman A cannot sync order for Distributor B (assigned to Salesman B)
    client.force_login(salesman_a)
    payload_b = {
        "client_uuid": "uuid-perm-scoping-007",
        "customer_id": distributor_b.id,
        "lines": [{"item_id": murukku.id, "ordered_qty": "5", "price": "50.00"}],
    }
    resp_scoping = client.post(
        reverse('api_order_sync'),
        data=json.dumps(payload_b),
        content_type='application/json',
    )
    assert resp_scoping.status_code == 403
    assert "cannot order for customer" in resp_scoping.json()['error']


# ==============================================================================
# 5. Salesman Bootstrap API (Offline Caching)
# ==============================================================================

def test_salesman_bootstrap_api(salesman_a, retailer_a, distributor_b, murukku):
    """
    GET /api/salesman/bootstrap/ returns customer list, product catalog, and prices
    scoped strictly to the salesman.
    """
    client = Client()
    client.force_login(salesman_a)

    resp = client.get(reverse('api_salesman_bootstrap'))
    assert resp.status_code == 200
    data = resp.json()

    # Customers list: contains Retailer A, not Distributor B
    customer_ids = [c['id'] for c in data['customers']]
    assert retailer_a.id in customer_ids
    assert distributor_b.id not in customer_ids

    # Catalog contains finished goods products
    item_ids = [it['id'] for it in data['catalog']]
    assert murukku.id in item_ids

    # Customer prices map populated
    assert str(retailer_a.id) in data['customer_prices'] or retailer_a.id in data['customer_prices']


# ==============================================================================
# 6. Service Worker & Connection Indicator UI
# ==============================================================================

def test_service_worker_offline_assets():
    """Verify service worker pre-caches offline assets and handles background sync."""
    client = Client()
    resp = client.get('/sw.js')
    assert resp.status_code == 200
    content = resp.content.decode('utf-8')

    assert '/sales/orders/new/' in content
    assert '/api/salesman/bootstrap/' in content
    assert '/static/js/offline-store.js' in content
    assert 'addEventListener(\'sync\'' in content
    assert 'TRIGGER_SYNC' in content


def test_connection_indicator_markup_in_topbar(salesman_a):
    """Top bar contains connection status indicator and sync button."""
    client = Client()
    client.force_login(salesman_a)

    resp = client.get(reverse('order_new'))
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')

    assert 'id="connection-status-pill"' in html
    assert 'connectionMonitor()' in html
    assert 'pendingCount' in html
    assert 'Sync now' in html
