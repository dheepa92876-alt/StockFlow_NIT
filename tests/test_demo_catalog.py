import re
from decimal import Decimal
import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command

from masters.models import (
    Item,
    BOM,
    Customer,
    Supplier,
    PriceListLine,
    CustomerPrice,
)
from inventory.models import StockMovement
from inventory.services.ledger import get_balance, get_weighted_avg_rate


GSTIN_REGEX = re.compile(r'^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$')


@pytest.fixture(autouse=True)
def setup_catalog(db):
    call_command('seed_benchmark')
    call_command('seed_demo_catalog')


@pytest.mark.django_db
def test_finished_products_and_boms():
    """
    Assert finished products exist, each with an active BOM with positive yield,
    >= 4 lines, selling price, and shelf life.
    """
    finished_items = Item.objects.filter(type='FINISHED')
    assert finished_items.count() >= 12

    # Verify Murukku 200 g is categorized as SAVOURY
    murukku = Item.objects.get(code='FG-MURUKKU-200')
    assert murukku.product_category == 'SAVOURY'

    for item in finished_items:
        # 1. Active BOM with positive yield and at least 4 ingredient lines
        bom = item.boms.filter(is_active=True).first()
        assert bom is not None, f"Item {item.name} has no active BOM"
        assert bom.expected_yield_packets > 0, f"BOM {bom.name} has non-positive yield"
        line_count = bom.lines.count()
        assert line_count >= 4, f"BOM {bom.name} has {line_count} lines, expected at least 4"

        # 2. Positive shelf life
        assert item.shelf_life_days and item.shelf_life_days > 0

        # 3. Pack size
        assert item.pack_size_value and item.pack_size_value > 0
        assert item.pack_size_unit is not None

        # 4. Active selling price
        price_line = PriceListLine.objects.filter(item=item, price_list__is_active=True).first()
        assert price_line is not None and price_line.price > 0, f"Item {item.name} has no active price"


@pytest.mark.django_db
def test_retailer_assortments_and_themes():
    """
    Verify 24 retailers exist with custom store themes, and EACH retailer
    has EXACTLY 12 products: 6 Savouries and 6 Sweets assigned to them.
    Also verify every salesman (salesmanA to salesmanF) has at least 3 to 4 retailers.
    """
    retailer_names = [
        # Salesman A
        "Ayyanar Snacks Corner",
        "Pandian Bakery and Sweets",
        "Meenakshi Sweets & Savouries",
        "Dindigul Thalappakatti Snacks",
        # Salesman B
        "Bengaluru Anand Sweets Corner",
        "Malabar Fresh Mart",
        "Andhra Ruchulu Sweets and Hots",
        "Mysuru Royal Sweets & Hots",
        # Salesman C
        "Vinayaga Departmental Store",
        "Annapoorna Provision Mart",
        "Erode Sastha Sweets & Namkeen",
        "Tiruppur Kumaran Snacks",
        # Salesman D
        "Mylapore Sweets Emporium",
        "Marina Fresh Mart",
        "Kanchipuram Heritage Sweets",
        "Tambaram Murukku Center",
        # Salesman E
        "Delhi Mithai House",
        "Kaveri Sweets and Snacks",
        "Kumbakonam Degree Coffee & Sweets",
        "Karur Amaravathi Snacks & Sweets",
        # Salesman F
        "Thenral Super Market",
        "Nellai Krishna Sweets & Snacks",
        "Nagercoil Nendran Chips Corner",
        "Pearl City Sweets & Savouries",
    ]

    for name in retailer_names:
        cust = Customer.objects.filter(name=name, type='RETAILER').first()
        assert cust is not None, f"Retailer {name} not found"
        assert cust.store_theme, f"Retailer {name} missing store theme"

        # Check total assigned products count is exactly 12
        allowed = cust.allowed_products.all()
        assert allowed.count() == 12, f"Retailer {name} has {allowed.count()} products, expected 12"

        # Check category split is exactly 6 Savoury and 6 Sweet
        savoury_count = allowed.filter(product_category='SAVOURY').count()
        sweet_count = allowed.filter(product_category='SWEET').count()
        assert savoury_count == 6, f"Retailer {name} has {savoury_count} savouries, expected 6"
        assert sweet_count == 6, f"Retailer {name} has {sweet_count} sweets, expected 6"

    # Also verify all distributors have exactly 12 products (6 savoury + 6 sweet)
    distributors = Customer.objects.filter(type='DISTRIBUTOR')
    for dist in distributors:
        allowed = dist.allowed_products.all()
        assert allowed.count() == 12, f"Distributor {dist.name} has {allowed.count()} products, expected 12"
        savoury_count = allowed.filter(product_category='SAVOURY').count()
        sweet_count = allowed.filter(product_category='SWEET').count()
        assert savoury_count == 6, f"Distributor {dist.name} has {savoury_count} savouries, expected 6"
        assert sweet_count == 6, f"Distributor {dist.name} has {sweet_count} sweets, expected 6"

    # Verify each salesman has at least 3 to 4 retailers assigned
    User = get_user_model()
    for code in ['salesmanA', 'salesmanB', 'salesmanC', 'salesmanD', 'salesmanE', 'salesmanF']:
        sm = User.objects.get(username=code)
        retailer_count = Customer.objects.filter(assigned_salesman=sm, type='RETAILER').count()
        assert retailer_count >= 3, f"Salesman {code} has only {retailer_count} retailers, expected at least 3"


@pytest.mark.django_db
def test_customers_and_salesmen():
    """
    Assert all demo customers + 2 benchmark customers exist with unique names,
    valid regex GSTINs (or empty for unregistered), multi-state representation,
    and assigned salesmen.
    """
    customers = Customer.objects.all()
    assert customers.count() >= 24

    # Case-insensitive name uniqueness
    names = [c.name.strip().lower() for c in customers]
    assert len(names) == len(set(names)), "Customer names must be case-insensitively unique"

    # Multi-state coverage
    states = set(customers.values_list('state', flat=True))
    assert {'Tamil Nadu', 'Karnataka', 'Kerala', 'Andhra Pradesh'}.issubset(states)

    # GSTIN format verification
    for c in customers:
        if c.gstin:
            assert GSTIN_REGEX.match(c.gstin), f"Invalid GSTIN '{c.gstin}' for {c.name}"
            # Check state prefix
            state_prefixes = {
                'Tamil Nadu': '33',
                'Karnataka': '29',
                'Kerala': '32',
                'Andhra Pradesh': '37',
            }
            if c.state in state_prefixes:
                assert c.gstin.startswith(state_prefixes[c.state]), f"GSTIN {c.gstin} doesn't match state {c.state}"

    # Assigned salesmen verification
    User = get_user_model()
    for code in ['salesmanA', 'salesmanB', 'salesmanC', 'salesmanD', 'salesmanE', 'salesmanF']:
        u = User.objects.filter(username=code).first()
        assert u is not None
        assert u.groups.filter(name='Salesman').exists()


@pytest.mark.django_db
def test_distributor_customer_pricing():
    """
    Verify 6% discount tier for distributors on new finished products.
    """
    distributors = Customer.objects.filter(type='DISTRIBUTOR').exclude(name='Distributor B')
    assert distributors.count() >= 6

    discounted_items = Item.objects.filter(type='FINISHED').exclude(code='FG-MURUKKU-200')
    assert discounted_items.count() > 10

    for dist in distributors:
        cps = CustomerPrice.objects.filter(customer=dist)
        assert cps.count() > 10
        for cp in cps:
            base_price = PriceListLine.objects.filter(item=cp.item, price_list__is_active=True).first().price
            expected_price = (base_price * Decimal('0.94')).quantize(Decimal('0.01'))
            assert cp.price == expected_price, f"Expected {expected_price}, got {cp.price} for {dist.name} on {cp.item.name}"


@pytest.mark.django_db
def test_suppliers_and_materials():
    """
    Assert 12 suppliers + 1 benchmark supplier exist with valid GSTINs.
    Assert 24 raw materials and 6 packaging items exist with preferred suppliers,
    base units, reorder levels, and opening stock movements.
    """
    suppliers = Supplier.objects.all()
    assert suppliers.count() >= 13
    for s in suppliers:
        assert GSTIN_REGEX.match(s.gstin), f"Invalid supplier GSTIN {s.gstin} for {s.name}"

    new_raw = Item.objects.filter(type='RAW').exclude(code__in=['RM-FLOUR', 'RM-OIL', 'RM-SPICE'])
    assert new_raw.count() == 24

    new_pkg = Item.objects.filter(type='PACKAGING').exclude(code__in=['PM-POUCH', 'PM-CARTON'])
    assert new_pkg.count() == 6

    for itm in list(new_raw) + list(new_pkg):
        assert itm.preferred_supplier is not None, f"Item {itm.name} missing preferred supplier"
        assert itm.reorder_level > 0, f"Item {itm.name} missing reorder level"
        assert itm.base_unit.is_base_unit, f"Item {itm.name} base_unit must be base unit"

        # Check opening stock movement exists
        bal = get_balance(itm)
        assert bal > 0, f"Item {itm.name} has zero opening stock"
        rate = get_weighted_avg_rate(itm)
        assert rate > 0, f"Item {itm.name} has zero weighted rate"


@pytest.mark.django_db
def test_idempotence_and_benchmark_safety():
    """
    Ensure seed_demo_catalog can be run multiple times without duplicating
    records, stock movements, or altering benchmark data balances.
    """
    flour = Item.objects.get(code='RM-FLOUR')
    oil = Item.objects.get(code='RM-OIL')
    spice = Item.objects.get(code='RM-SPICE')
    pouch = Item.objects.get(code='PM-POUCH')
    carton = Item.objects.get(code='PM-CARTON')
    murukku = Item.objects.get(code='FG-MURUKKU-200')

    # Record benchmark balances
    bal_flour = get_balance(flour)
    bal_oil = get_balance(oil)
    bal_spice = get_balance(spice)
    bal_pouch = get_balance(pouch)
    bal_carton = get_balance(carton)
    bal_murukku = get_balance(murukku)

    assert bal_flour == Decimal('100000.0000')  # 100 kg
    assert bal_oil == Decimal('30000.0000')      # 30 L
    assert bal_spice == Decimal('5000.0000')     # 5 kg
    assert bal_pouch == Decimal('500.0000')
    assert bal_carton == Decimal('30.0000')
    assert bal_murukku == Decimal('50.0000')

    initial_item_count = Item.objects.count()
    initial_bom_count = BOM.objects.count()
    initial_movement_count = StockMovement.objects.count()
    initial_customer_count = Customer.objects.count()
    initial_supplier_count = Supplier.objects.count()

    # Run seed_demo_catalog again
    call_command('seed_demo_catalog')

    # Assert no duplication
    assert Item.objects.count() == initial_item_count
    assert BOM.objects.count() == initial_bom_count
    assert StockMovement.objects.count() == initial_movement_count
    assert Customer.objects.count() == initial_customer_count
    assert Supplier.objects.count() == initial_supplier_count

    # Assert benchmark balances are completely untouched
    assert get_balance(flour) == bal_flour
    assert get_balance(oil) == bal_oil
    assert get_balance(spice) == bal_spice
    assert get_balance(pouch) == bal_pouch
    assert get_balance(carton) == bal_carton
    assert get_balance(murukku) == bal_murukku
