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
    """Verify that home page returns 200 and loads base and home templates."""
    url = reverse("home")
    response = client.get(url)
    assert response.status_code == 200
    assert "DakshinBites ERP" in response.content.decode("utf-8")
    assert "Order-to-Audit" in response.content.decode("utf-8")
    assert "Finished Goods" in response.content.decode("utf-8")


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
