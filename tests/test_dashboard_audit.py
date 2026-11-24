from decimal import Decimal
import pytest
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
from core.services import audit
from inventory.models import StockMovement, Purchase
from masters.models import Item, Supplier, Unit


@pytest.fixture
def dashboard_users(db, django_user_model):
    """Create test users for role verification."""
    from django.contrib.auth.models import Group

    def _make_user(username, role_name):
        user = django_user_model.objects.create_user(username=username, password="password123")
        grp, _ = Group.objects.get_or_create(name=role_name)
        user.groups.add(grp)
        return user

    return {
        'owner': _make_user('test_owner', ROLE_OWNER),
        'admin': _make_user('test_admin', ROLE_ADMIN),
        'accountant': _make_user('test_accountant', ROLE_ACCOUNTANT),
        'salesman': _make_user('test_salesman', ROLE_SALESMAN),
        'production': _make_user('test_production', ROLE_PRODUCTION),
    }


@pytest.mark.django_db
def test_dashboard_returns_200_for_owner(dashboard_users):
    """
    Part C Requirement:
    - Dashboard returns 200 for Owner.
    - Context includes key metrics, Chart.js datasets, stock levels, variance alerts, and recent activity.
    """
    client = Client()
    client.force_login(dashboard_users['owner'])

    url = reverse('dashboard')
    response = client.get(url)

    assert response.status_code == 200
    assert 'Owner Operations Console' in response.content.decode()

    # Check key context variables
    context = response.context
    assert 'today_orders_count' in context
    assert 'sales_this_month' in context
    assert 'outstanding_dues' in context
    assert 'avg_cost_per_packet' in context
    assert 'stock_bars_raw' in context
    assert 'stock_bars_packaging' in context
    assert 'stock_finished' in context
    assert 'recent_activity' in context
    assert 'sales_chart_labels_json' in context
    assert 'cost_chart_labels_json' in context


@pytest.mark.django_db
def test_dashboard_htmx_fragment_endpoint_reflects_new_stock(dashboard_users):
    """
    Part C Requirement:
    - Dashboard HTMX fragment endpoint returns updated data (e.g. after a purchase is posted,
      the fragment reflects new stock without manual reload).
    """
    client = Client()
    client.force_login(dashboard_users['owner'])

    u_kg, _ = Unit.objects.get_or_create(code='kg', defaults={'name': 'Kilogram', 'unit_type': 'MASS'})
    u_g, _ = Unit.objects.get_or_create(code='g', defaults={'name': 'Gram', 'unit_type': 'MASS', 'is_base_unit': True})

    flour, _ = Item.objects.get_or_create(
        code='RAW-FLOUR-TEST',
        defaults={
            'name': 'Wheat Flour Test',
            'type': 'RAW',
            'base_unit': u_g,
            'display_unit': u_kg,
            'reorder_level': Decimal('50000.0000'),  # 50 kg
        }
    )

    # 1. Initial fragment request
    frag_url = reverse('dashboard_fragment')
    resp1 = client.get(frag_url)
    assert resp1.status_code == 200
    content1 = resp1.content.decode()
    assert 'Wheat Flour Test' in content1
    assert '0.00 kg' in content1 or '0 kg' in content1

    # 2. Record inward purchase movement (Rule 4: real-time ledger update)
    # 50 kg = 50,000 g
    StockMovement.objects.create(
        item=flour,
        quantity=Decimal('50000.0000'),
        movement_type='PURCHASE',
        rate=Decimal('45.00'),
        created_by=dashboard_users['owner']
    )

    # 3. Poll fragment again without full page reload
    resp2 = client.get(frag_url)
    assert resp2.status_code == 200
    content2 = resp2.content.decode()

    # The fragment immediately reflects 50.00 kg!
    assert '50.00 kg' in content2 or '50 kg' in content2


@pytest.mark.django_db
def test_audit_viewer_restricted_roles(dashboard_users):
    """
    Part C Requirement:
    - Audit viewer restricted to Owner and Admin; Accountant, Salesman, Production get 403 Forbidden.
    """
    client = Client()
    audit_url = reverse('audit_viewer')

    # Owner -> 200 OK
    client.force_login(dashboard_users['owner'])
    resp_owner = client.get(audit_url)
    assert resp_owner.status_code == 200

    # Admin -> 200 OK
    client.force_login(dashboard_users['admin'])
    resp_admin = client.get(audit_url)
    assert resp_admin.status_code == 200

    # Accountant -> 403 Forbidden
    client.force_login(dashboard_users['accountant'])
    resp_acc = client.get(audit_url)
    assert resp_acc.status_code == 403

    # Salesman -> 403 Forbidden
    client.force_login(dashboard_users['salesman'])
    resp_sales = client.get(audit_url)
    assert resp_sales.status_code == 403

    # Production -> 403 Forbidden
    client.force_login(dashboard_users['production'])
    resp_prod = client.get(audit_url)
    assert resp_prod.status_code == 403


@pytest.mark.django_db
def test_audit_viewer_displays_before_after_changes(dashboard_users):
    """
    Part C Requirement:
    - Audit viewer correctly displays before/after changes for an edit.
    """
    client = Client()
    client.force_login(dashboard_users['owner'])

    # Write an AuditLog entry simulating a production run edit
    audit.log(
        user=dashboard_users['admin'],
        action='UPDATE',
        obj=('ProductionRun', '101'),
        changes={
            'actual_good_output': {'before': '190.00', 'after': '195.00'},
            'labour_cost': {'before': '400.00', 'after': '450.00'},
        }
    )

    audit_url = reverse('audit_viewer')
    response = client.get(f"{audit_url}?model=ProductionRun")
    assert response.status_code == 200
    content = response.content.decode()

    # Verify target entity and action
    assert 'ProductionRun' in content
    assert '#101' in content
    assert 'UPDATE' in content

    # Verify before/after diffs rendered in human-readable format
    assert 'actual_good_output' in content
    assert '190.00' in content
    assert '195.00' in content
    assert 'labour_cost' in content
    assert '400.00' in content
    assert '450.00' in content
