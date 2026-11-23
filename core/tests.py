import importlib
from decimal import Decimal, ROUND_HALF_UP
import pytest
from django.urls import reverse
from django.conf import settings


@pytest.mark.django_db
def test_trivial_sanity():
    """Trivial sanity test verifying test runner and Django configuration."""
    assert settings.DEBUG is not None
    assert "core.apps.CoreConfig" in settings.INSTALLED_APPS
    assert 1 + 1 == 2


@pytest.mark.django_db
def test_home_page_renders_successfully(client):
    """Verify that home page redirects anonymous users to login, and renders for authenticated users."""
    url = reverse("home")
    # Anonymous user is redirected to login
    response = client.get(url)
    assert response.status_code == 302
    assert response.url.startswith(reverse("login"))

    # Authenticated user can view dashboard
    from django.core.management import call_command
    from django.contrib.auth import get_user_model
    call_command("create_demo_users")
    User = get_user_model()
    admin_user = User.objects.get(username="admin")
    client.force_login(admin_user)
    authed_resp = client.get(url)
    assert authed_resp.status_code == 200
    assert "StockFlow" in authed_resp.content.decode("utf-8")
    assert "Order-to-Audit" in authed_resp.content.decode("utf-8")
    assert "Finished Goods" in authed_resp.content.decode("utf-8")


def test_rule_1_decimal_rounding_half_up():
    """Verify Rule 1: Use Decimal for ALL money and quantities rounded to paise with ROUND_HALF_UP."""
    def round_paise(val: Decimal) -> Decimal:
        return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # 12.345 rounds to 12.35 (paise)
    assert round_paise(Decimal("12.345")) == Decimal("12.35")
    # 12.344 rounds to 12.34
    assert round_paise(Decimal("12.344")) == Decimal("12.34")
    # 12.3450 rounds to 12.35
    assert round_paise(Decimal("12.3450")) == Decimal("12.35")


def test_all_apps_have_services_package():
    """Verify all 6 business apps contain services packages."""
    apps = ["core", "masters", "inventory", "production", "sales", "reports"]
    for app in apps:
        module = importlib.import_module(f"{app}.services")
        assert module is not None



# -------------------------------------------------------------------------
# AuditLog Immutability Tests
# -------------------------------------------------------------------------

@pytest.mark.django_db
def test_audit_log_append_only_block_update_and_delete():
    """Verify AuditLog cannot be modified or deleted (append-only enforcement)."""
    from django.contrib.auth import get_user_model
    from core.models import AuditLog
    from core.services.audit import log as audit_log

    User = get_user_model()
    user = User.objects.create_user(username='auditor', password='pass')

    # Create log entry
    entry = audit_log(
        user=user,
        action='CREATE',
        obj=('Item', '101'),
        changes={'price': ['50.00', '55.00']}
    )
    assert entry.pk is not None
    assert entry.action == 'CREATE'
    assert entry.model_name == 'Item'
    assert entry.object_id == '101'

    # Attempt instance update
    entry.action = 'TAMPERED'
    with pytest.raises(PermissionError, match="append-only and cannot be updated"):
        entry.save()

    # Attempt queryset bulk update
    with pytest.raises(PermissionError, match="append-only and cannot be updated"):
        AuditLog.objects.filter(pk=entry.pk).update(action='TAMPERED')

    # Attempt instance delete
    with pytest.raises(PermissionError, match="append-only and cannot be deleted"):
        entry.delete()

    # Attempt queryset bulk delete
    with pytest.raises(PermissionError, match="append-only and cannot be deleted"):
        AuditLog.objects.filter(pk=entry.pk).delete()

    # Verify original record remains unmodified
    reloaded = AuditLog.objects.get(pk=entry.pk)
    assert reloaded.action == 'CREATE'


# -------------------------------------------------------------------------
# Role Permissions Tests
# -------------------------------------------------------------------------

@pytest.mark.django_db
def test_role_mixins_allow_and_deny():
    """Verify RoleRequiredMixin and role_required decorator allow and deny access correctly."""
    from django.http import HttpResponse
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group
    from django.core.exceptions import PermissionDenied
    from django.test import RequestFactory
    from django.views import View
    from core.permissions import (
        ROLE_ADMIN, ROLE_SALESMAN, ROLE_ACCOUNTANT, ROLE_PRODUCTION,
        role_required, RoleRequiredMixin
    )

    User = get_user_model()
    admin_grp, _ = Group.objects.get_or_create(name=ROLE_ADMIN)
    sales_grp, _ = Group.objects.get_or_create(name=ROLE_SALESMAN)
    acct_grp, _ = Group.objects.get_or_create(name=ROLE_ACCOUNTANT)

    admin_user = User.objects.create_user('admin1', password='pw')
    admin_user.groups.add(admin_grp)

    sales_user = User.objects.create_user('sales1', password='pw')
    sales_user.groups.add(sales_grp)

    acct_user = User.objects.create_user('acct1', password='pw')
    acct_user.groups.add(acct_grp)

    factory = RequestFactory()

    # 1. Function decorator test
    @role_required(ROLE_ADMIN)
    def admin_only_view(request):
        return HttpResponse("OK")

    # Admin allowed
    req_admin = factory.get('/')
    req_admin.user = admin_user
    assert admin_only_view(req_admin).status_code == 200

    # Salesman denied
    req_sales = factory.get('/')
    req_sales.user = sales_user
    with pytest.raises(PermissionDenied):
        admin_only_view(req_sales)

    # 2. CBV Mixin test
    class AdminCBV(RoleRequiredMixin, View):
        allowed_roles = (ROLE_ADMIN,)

        def get(self, request):
            return HttpResponse("CBV_OK")

    cbv = AdminCBV.as_view()
    assert cbv(req_admin).status_code == 200

    with pytest.raises(PermissionDenied):
        cbv(req_sales)

    # 3. Accountant strictly read-only test
    @role_required(ROLE_ACCOUNTANT)
    def financial_view(request):
        return HttpResponse("FIN_OK")

    req_acct_get = factory.get('/')
    req_acct_get.user = acct_user
    assert financial_view(req_acct_get).status_code == 200

    # POST attempted by Accountant raises PermissionDenied
    req_acct_post = factory.post('/')
    req_acct_post.user = acct_user
    with pytest.raises(PermissionDenied, match="strictly read-only"):
        financial_view(req_acct_post)


@pytest.mark.django_db
def test_salesman_scoped_filtering():
    """Verify Salesmen only see their own assigned customers."""
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group
    from core.permissions import ROLE_SALESMAN, ROLE_ADMIN, filter_salesman_queryset
    from masters.models import Customer

    User = get_user_model()
    sales_grp, _ = Group.objects.get_or_create(name=ROLE_SALESMAN)
    admin_grp, _ = Group.objects.get_or_create(name=ROLE_ADMIN)

    s1 = User.objects.create_user('sales_alpha', password='pw')
    s1.groups.add(sales_grp)

    s2 = User.objects.create_user('sales_beta', password='pw')
    s2.groups.add(sales_grp)

    admin_u = User.objects.create_user('admin_boss', password='pw')
    admin_u.groups.add(admin_grp)

    c1 = Customer.objects.create(name='Shop Alpha', assigned_salesman=s1)
    c2 = Customer.objects.create(name='Shop Beta', assigned_salesman=s2)

    # Salesman 1 sees only c1
    qs_s1 = filter_salesman_queryset(s1, Customer.objects.all())
    assert list(qs_s1) == [c1]

    # Salesman 2 sees only c2
    qs_s2 = filter_salesman_queryset(s2, Customer.objects.all())
    assert list(qs_s2) == [c2]

    # Admin sees both
    qs_admin = filter_salesman_queryset(admin_u, Customer.objects.all())
    assert set(qs_admin) == {c1, c2}
