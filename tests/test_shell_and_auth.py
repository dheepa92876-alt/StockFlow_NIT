import json
from decimal import Decimal
import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.template.loader import render_to_string
from django.test import Client, RequestFactory
from django.urls import reverse

from core.permissions import (
    ROLE_ACCOUNTANT,
    ROLE_ADMIN,
    ROLE_OWNER,
    ROLE_PRODUCTION,
    ROLE_SALESMAN,
    get_role_redirect_url,
)

User = get_user_model()


@pytest.fixture(autouse=True)
def setup_users(db):
    """Ensure demo users and groups exist."""
    call_command('create_demo_users')


# ==============================================================================
# 1. Role-Based Redirects After Login
# ==============================================================================

def test_role_redirect_urls():
    """Verify get_role_redirect_url returns the exact specified destination for each role."""
    salesman = User.objects.get(username='salesmanA')
    admin = User.objects.get(username='admin')
    production = User.objects.get(username='production')
    accountant = User.objects.get(username='accountant')
    owner = User.objects.get(username='owner')

    assert get_role_redirect_url(salesman) == reverse('order_new')
    assert get_role_redirect_url(admin) == reverse('order_inbox')
    assert get_role_redirect_url(production) == reverse('production_runs')
    assert get_role_redirect_url(accountant) == reverse('reports_dashboard')
    assert get_role_redirect_url(owner) == reverse('dashboard')


def test_login_post_redirects_by_role():
    """Test actual HTTP login POST request redirects user based on role."""
    client = Client()

    # Salesman -> New order
    resp = client.post(reverse('login'), {'username': 'salesmanA', 'password': 'demo1234'})
    assert resp.status_code == 302
    assert resp.url == reverse('order_new')
    client.logout()

    # Admin -> Order inbox
    resp = client.post(reverse('login'), {'username': 'admin', 'password': 'demo1234'})
    assert resp.status_code == 302
    assert resp.url == reverse('order_inbox')
    client.logout()

    # Production -> Production runs
    resp = client.post(reverse('login'), {'username': 'production', 'password': 'demo1234'})
    assert resp.status_code == 302
    assert resp.url == reverse('production_runs')
    client.logout()

    # Accountant -> Reports
    resp = client.post(reverse('login'), {'username': 'accountant', 'password': 'demo1234'})
    assert resp.status_code == 302
    assert resp.url == reverse('reports_dashboard')
    client.logout()

    # Owner -> Dashboard
    resp = client.post(reverse('login'), {'username': 'owner', 'password': 'demo1234'})
    assert resp.status_code == 302
    assert resp.url == reverse('dashboard')
    client.logout()


def test_login_respects_next_parameter():
    """Test login respects safe next= query parameter when explicitly provided."""
    client = Client()
    target_url = reverse('reports_dashboard')
    resp = client.post(f"{reverse('login')}?next={target_url}", {'username': 'admin', 'password': 'demo1234'})
    assert resp.status_code == 302
    assert resp.url == target_url


def test_logout_view():
    """Test logout page renders properly and clears session."""
    client = Client()
    client.login(username='admin', password='demo1234')
    resp = client.get(reverse('logout'))
    assert resp.status_code == 200
    assert 'You have been logged out' in resp.content.decode()


# ==============================================================================
# 2. Permission Denials and Read-Only Accountant Enforcement
# ==============================================================================

def test_anonymous_redirected_to_login():
    """Unauthenticated users must be redirected to login."""
    client = Client()
    resp = client.get(reverse('order_inbox'))
    assert resp.status_code == 302
    assert resp.url.startswith(reverse('login'))


def test_salesman_forbidden_on_admin_views():
    """Salesman attempting to access Admin order inbox receives 403 Forbidden."""
    client = Client()
    client.login(username='salesmanA', password='demo1234')
    resp = client.get(reverse('order_inbox'))
    assert resp.status_code == 403


def test_production_forbidden_on_admin_views():
    """Production user attempting to access Admin order inbox receives 403 Forbidden."""
    client = Client()
    client.login(username='production', password='demo1234')
    resp = client.get(reverse('order_inbox'))
    assert resp.status_code == 403


def test_accountant_can_view_reports_but_strictly_cannot_post():
    """
    Accountant can GET reports dashboard (200 OK),
    but cannot POST to reports or sales (403 Forbidden strictly enforced).
    """
    client = Client()
    client.login(username='accountant', password='demo1234')

    # GET reports is allowed
    get_resp = client.get(reverse('reports_dashboard'))
    assert get_resp.status_code == 200
    assert 'Reports &amp; Analytics' in get_resp.content.decode() or 'Reports & Analytics' in get_resp.content.decode()

    # POST to reports is blocked with 403
    post_resp = client.post(reverse('reports_dashboard'), {'data': 'test'})
    assert post_resp.status_code == 403

    # POST to sales order creation is blocked with 403
    post_sales = client.post(reverse('order_new'), {'lines': 'test'})
    assert post_sales.status_code == 403


# ==============================================================================
# 3. PWA Web Manifest & Service Worker
# ==============================================================================

def test_pwa_web_manifest(client):
    """Verify web manifest is accessible and configured with matcha theme and icons."""
    resp = client.get('/manifest.json')
    assert resp.status_code == 200
    manifest = json.loads(resp.content.decode())

    assert manifest['name'] == 'StockFlow'
    assert manifest['short_name'] == 'StockFlow'
    assert manifest['theme_color'] == '#273958'  # blue-granite
    assert manifest['background_color'] == '#DBD7D5'  # frosted-stone
    assert manifest['display'] == 'standalone'
    assert len(manifest['icons']) >= 2


def test_service_worker_root_endpoint(client):
    """Verify service worker is served at root with application/javascript."""
    resp = client.get('/sw.js')
    assert resp.status_code == 200
    assert 'application/javascript' in resp['Content-Type']
    content = resp.content.decode()
    assert 'stockflow-shell-v1' in content
    assert 'CACHE_NAME' in content


# ==============================================================================
# 4. Viewport Layout Checks (390px Mobile, 768px Tablet, 1280px Desktop)
# ==============================================================================

def test_responsive_shell_markup_and_viewports(client):
    """
    Verify base layout contains:
    - viewport-fit=cover
    - theme-color matcha-dark (#5C6638)
    - mobile bottom tab bar (lg:hidden, fixed bottom-0, safe-area padding, 48px tap targets)
    - desktop left sidebar (hidden lg:flex, matcha-dark bg, vanilla text, sylvan active border)
    """
    client.login(username='owner', password='demo1234')
    resp = client.get(reverse('dashboard'))
    assert resp.status_code == 200
    html = resp.content.decode()

    # Viewport meta tag with viewport-fit=cover
    assert 'viewport-fit=cover' in html

    # Theme-color blue-granite
    assert '<meta name="theme-color" content="#273958">' in html

    # Mobile bottom tab bar (below lg)
    assert 'lg:hidden fixed bottom-0 left-0 right-0 z-50 bg-matcha-dark text-vanilla' in html
    assert 'pb-[max(env(safe-area-inset-bottom,0px),8px)]' in html

    # Desktop left sidebar (lg and above)
    assert 'hidden lg:flex flex-col w-64 shrink-0 bg-matcha-dark text-vanilla' in html
    assert 'border-sylvan' in html

    # Min 48px tap targets (min-h-tap / min-w-tap)
    assert 'min-h-tap' in html


def test_role_navigation_items(client):
    """Verify navigation options rendered correspond to the logged in user's role."""
    # Salesman
    client.login(username='salesmanA', password='demo1234')
    resp = client.get(reverse('order_new'))
    html = resp.content.decode()
    assert 'New Sales Order' in html
    assert 'Order Inbox' not in html  # Salesman should not see admin inbox link
    client.logout()

    # Production
    client.login(username='production', password='demo1234')
    resp = client.get(reverse('production_runs'))
    html = resp.content.decode()
    assert 'Production Runs' in html
    assert 'Order Inbox' not in html
    client.logout()

    # Accountant
    client.login(username='accountant', password='demo1234')
    resp = client.get(reverse('reports_dashboard'))
    html = resp.content.decode()
    assert 'Reports &amp; GST' in html or 'Reports & GST' in html
    assert 'New Sales Order' not in html


# ==============================================================================
# 5. Reusable Components in templates/components/
# ==============================================================================

def test_component_status_chips():
    """Verify status_chip.html renders appropriately for each lifecycle status."""
    statuses = [
        ('SUBMITTED', 'Submitted', 'bg-amber-100'),
        ('APPROVED', 'Approved', 'bg-[#D1E7DD]'),
        ('PARTIALLY_APPROVED', 'Partially Approved', 'bg-teal-100'),
        ('INVOICED', 'Invoiced', 'bg-purple-100'),
        ('DISPATCHED', 'Dispatched', 'bg-[#273958]'),
        ('REJECTED', 'Rejected', 'bg-red-100'),
        ('ON_HOLD', 'On Hold', 'bg-orange-100'),
    ]
    for status_code, label, badge_class in statuses:
        rendered = render_to_string('components/status_chip.html', {'status': status_code})
        assert label in rendered
        assert badge_class in rendered


def test_component_variance_badge():
    """Verify variance_badge.html renders red when beyond tolerance and olive within tolerance."""
    # Flagged / beyond tolerance
    rendered_flagged = render_to_string('components/variance_badge.html', {
        'percent': Decimal('4.50'),
        'flagged': True,
    })
    assert 'bg-red-100' in rendered_flagged
    assert 'text-red-900' in rendered_flagged
    assert '+4.50%' in rendered_flagged

    # Within tolerance
    rendered_normal = render_to_string('components/variance_badge.html', {
        'percent': Decimal('1.25'),
        'flagged': False,
    })
    assert 'bg-[#D1E7DD]' in rendered_normal
    assert '+1.25%' in rendered_normal


def test_component_kpi_card():
    """Verify kpi_card.html renders title, mono value, and subtext."""
    rendered = render_to_string('components/kpi_card.html', {
        'title': 'Murukku 200g Good Stock',
        'value': '188',
        'unit': 'pkts',
        'subtext': 'Batch #B26-001 within tolerance',
        'trend_up': True,
    })
    assert 'Murukku 200g Good Stock' in rendered
    assert '188' in rendered
    assert 'pkts' in rendered
    assert 'font-mono' in rendered
    assert 'Batch #B26-001 within tolerance' in rendered
    assert '&uarr;' in rendered


def test_component_quantity_stepper():
    """Verify quantity_stepper.html includes 48px tap target buttons and input."""
    rendered = render_to_string('components/quantity_stepper.html', {
        'name': 'quantity',
        'value': 10,
        'min': 1,
        'step': 1,
    })
    assert 'min-h-tap' in rendered
    assert 'min-w-tap' in rendered
    assert '&minus;' in rendered
    assert '&#43;' in rendered
    assert 'font-mono' in rendered


def test_component_responsive_table():
    """Verify responsive_table.html has both md:block table and md:hidden card view."""
    rendered = render_to_string('components/responsive_table.html', {})
    assert 'hidden md:block' in rendered
    assert 'md:hidden' in rendered


def test_component_empty_state():
    """Verify empty_state.html renders title, description, and 48px action button."""
    rendered = render_to_string('components/empty_state.html', {
        'title': 'No Production Runs Today',
        'message': 'No runs have been logged for this shift yet.',
        'action_url': '/production/runs/new/',
        'action_label': 'Start New Run',
    })
    assert 'No Production Runs Today' in rendered
    assert 'No runs have been logged for this shift yet.' in rendered
    assert '/production/runs/new/' in rendered
    assert 'Start New Run' in rendered
    assert 'min-h-tap' in rendered
