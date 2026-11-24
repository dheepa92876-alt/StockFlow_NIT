import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client
from django.urls import reverse


@pytest.fixture
def ui_users(db):
    User = get_user_model()
    admin_grp, _ = Group.objects.get_or_create(name='Admin')
    sales_grp, _ = Group.objects.get_or_create(name='Salesman')
    prod_grp, _ = Group.objects.get_or_create(name='Production')
    acc_grp, _ = Group.objects.get_or_create(name='Accountant')

    admin = User.objects.create_user(username='ui_admin', password='password123', is_staff=True)
    admin.groups.add(admin_grp)

    salesman = User.objects.create_user(username='ui_sales', password='password123')
    salesman.groups.add(sales_grp)

    prod = User.objects.create_user(username='ui_prod', password='password123')
    prod.groups.add(prod_grp)

    acc = User.objects.create_user(username='ui_acc', password='password123')
    acc.groups.add(acc_grp)

    return {
        'admin': admin,
        'salesman': salesman,
        'production': prod,
        'accountant': acc,
    }


@pytest.mark.django_db
def test_error_pages_render():
    """
    Part A Requirement:
    - Friendly 403, 404 and 500 error pages in the matcha/vanilla design style.
    """
    client = Client()

    # Test 403 page view function directly
    from core.views import error_403, error_404, error_500
    from django.test import RequestFactory

    rf = RequestFactory()

    req_403 = rf.get('/some-forbidden-url/')
    resp_403 = error_403(req_403)
    assert resp_403.status_code == 403
    content_403 = resp_403.content.decode()
    assert "403" in content_403
    assert "Access Restricted" in content_403
    assert "StockFlow" in content_403
    assert "Back to Dashboard" in content_403

    # Test 404 page
    req_404 = rf.get('/nonexistent-url-path/')
    resp_404 = error_404(req_404)
    assert resp_404.status_code == 404
    content_404 = resp_404.content.decode()
    assert "404" in content_404
    assert "Page Not Found" in content_404
    assert "StockFlow" in content_404

    # Test 500 page
    req_500 = rf.get('/error-500-test/')
    resp_500 = error_500(req_500)
    assert resp_500.status_code == 500
    content_500 = resp_500.content.decode()
    assert "500" in content_500
    assert "Unexpected Server Error" in content_500
    assert "StockFlow" in content_500
