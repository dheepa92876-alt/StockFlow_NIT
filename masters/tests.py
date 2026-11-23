from decimal import Decimal
import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from core.models import CompanySettings
from core.services.money import quantize_money
from core.services.units import convert, IncompatibleUnitsError
from masters.models import (
    Unit,
    UnitConversion,
    Item,
    Customer,
    Supplier,
    PriceList,
    PriceListLine,
    CustomerPrice,
    BOM,
    BOMLine,
    BOMProductLink,
)

User = get_user_model()


# -------------------------------------------------------------------------
# Unit Conversion Tests
# -------------------------------------------------------------------------

def test_unit_conversion_kg_to_g():
    """Verify kg to g and g to kg conversion using Decimal."""
    assert convert(Decimal('1'), 'kg', 'g') == Decimal('1000')
    assert convert(Decimal('2.5'), 'kg', 'g') == Decimal('2500')
    assert convert(Decimal('0.05'), 'kg', 'g') == Decimal('50')
    assert convert(Decimal('500'), 'g', 'kg') == Decimal('0.5')


def test_unit_conversion_L_to_ml():
    """Verify L/litre to ml and ml to L/litre conversion using Decimal."""
    assert convert(Decimal('1'), 'L', 'ml') == Decimal('1000')
    assert convert(Decimal('1.5'), 'litre', 'ml') == Decimal('1500')
    assert convert(Decimal('250'), 'ml', 'litre') == Decimal('0.25')
    assert convert(Decimal('500'), 'ml', 'L') == Decimal('0.5')


def test_unit_conversion_packets_and_carton():
    """Verify 20 packets = 1 carton (default) and configurable per-item carton sizes."""
    # Default 1 carton = 20 packets
    assert convert(Decimal('20'), 'packet', 'carton') == Decimal('1')
    assert convert(Decimal('1'), 'carton', 'packet') == Decimal('20')
    assert convert(Decimal('50'), 'carton', 'packet') == Decimal('1000')
    assert convert(Decimal('60'), 'packet', 'carton') == Decimal('3')

    # Mock item with packets_per_carton = 24
    class MockItem:
        packets_per_carton = 24

    item_24 = MockItem()
    assert convert(Decimal('1'), 'carton', 'packet', item=item_24) == Decimal('24')
    assert convert(Decimal('48'), 'packet', 'carton', item=item_24) == Decimal('2')


def test_unit_conversion_incompatible_units_raise_error():
    """Verify incompatible unit dimensions raise IncompatibleUnitsError (subclass of ValueError)."""
    with pytest.raises(IncompatibleUnitsError):
        convert(Decimal('1'), 'kg', 'ml')

    with pytest.raises(IncompatibleUnitsError):
        convert(Decimal('1'), 'kg', 'piece')

    with pytest.raises(IncompatibleUnitsError):
        convert(Decimal('10'), 'litre', 'carton')

    with pytest.raises(IncompatibleUnitsError):
        convert(Decimal('5'), 'packet', 'g')


# -------------------------------------------------------------------------
# Money Rounding Tests
# -------------------------------------------------------------------------

def test_money_rounding_half_up():
    """
    Verify Rule 1: Money is rounded to paise with ROUND_HALF_UP.
    Returns Decimal with 2 decimal places.
    """
    assert quantize_money(Decimal('10.245')) == Decimal('10.25')
    assert quantize_money(Decimal('10.244')) == Decimal('10.24')
    assert quantize_money(Decimal('10.2450')) == Decimal('10.25')
    assert quantize_money(Decimal('10.255')) == Decimal('10.26')
    assert quantize_money(Decimal('0.001')) == Decimal('0.00')
    assert quantize_money(Decimal('0.005')) == Decimal('0.01')
    assert quantize_money('199.995') == Decimal('200.00')
    assert quantize_money(100) == Decimal('100.00')
    assert quantize_money(None) == Decimal('0.00')


# -------------------------------------------------------------------------
# Models & Database Integration Tests
# -------------------------------------------------------------------------

@pytest.mark.django_db
def test_company_settings_singleton():
    """Verify CompanySettings functions as a single record configuration."""
    settings_obj = CompanySettings.load()
    assert settings_obj.company_name == "StockFlow Foods"
    assert settings_obj.state == "Tamil Nadu"
    assert settings_obj.invoice_prefix == "TN"

    # Update company settings
    settings_obj.company_name = "DakshinBites Factory"
    settings_obj.gstin = "33AAAAA0000A1Z5"
    settings_obj.save()

    reloaded = CompanySettings.load()
    assert reloaded.pk == 1
    assert reloaded.company_name == "DakshinBites Factory"
    assert CompanySettings.objects.count() == 1


@pytest.mark.django_db
def test_masters_item_customer_supplier_pricelist():
    """Verify creation and relations of Unit, Item, Customer, Supplier, and PriceLists."""
    # Units
    u_g = Unit.objects.create(code='g', name='Gram', unit_type='MASS', is_base_unit=True)
    u_kg = Unit.objects.create(code='kg', name='Kilogram', unit_type='MASS', is_base_unit=False)
    u_pkt = Unit.objects.create(code='packet', name='Packet', unit_type='COUNT', is_base_unit=False)
    u_ctn = Unit.objects.create(code='carton', name='Carton', unit_type='COUNT', is_base_unit=False)

    # Unit Conversion in DB
    UnitConversion.objects.create(from_unit=u_kg, to_unit=u_g, multiplier=Decimal('1000'))
    assert convert(Decimal('2'), u_kg, u_g) == Decimal('2000')

    # Item
    item = Item.objects.create(
        name='Butter Murukku 200g',
        code='FG-MUR-200',
        type='FINISHED',
        base_unit=u_g,
        display_unit=u_pkt,
        hsn_code='2106',
        gst_rate=Decimal('5.00'),
        pack_size_value=Decimal('200.0000'),
        pack_size_unit=u_g,
        packets_per_carton=20,
        reorder_level=Decimal('50000.0000'),
        track_batches=True,
    )
    assert item.base_unit.code == 'g'
    assert item.packets_per_carton == 20

    # User & Customer
    user = User.objects.create_user(username='salesman1', password='password123')
    customer = Customer.objects.create(
        name='Madurai Snacks Mart',
        type='DISTRIBUTOR',
        gstin='33BBBBB1111B1Z2',
        state='Tamil Nadu',
        assigned_salesman=user
    )
    assert customer.assigned_salesman == user

    # Supplier
    supplier = Supplier.objects.create(
        name='Coimbatore Rice Flour Mills',
        gstin='33CCCCC2222C1Z3',
        state='Tamil Nadu'
    )
    assert supplier.name == 'Coimbatore Rice Flour Mills'

    # Price List & Line
    today = timezone.now().date()
    plist = PriceList.objects.create(name='Distributor Price List 2026', is_active=True)
    PriceListLine.objects.create(
        price_list=plist,
        item=item,
        price=Decimal('65.00'),
        effective_from=today
    )

    # Customer Price Override
    cust_price = CustomerPrice.objects.create(
        customer=customer,
        item=item,
        price=Decimal('62.50'),
        effective_from=today
    )
    assert cust_price.price == Decimal('62.50')



@pytest.mark.django_db
def test_bom_total_per_batch_scaling_and_pack_size_link():
    """
    Verify BOM total per batch scaling and product pack size reusability.
    A BOM can be linked to multiple finished pack sizes (e.g. 200g and 500g) via BOMProductLink.
    """
    u_g = Unit.objects.get_or_create(code='g', defaults={'name': 'Gram', 'unit_type': 'MASS', 'is_base_unit': True})[0]
    u_ml = Unit.objects.get_or_create(code='ml', defaults={'name': 'Millilitre', 'unit_type': 'VOLUME', 'is_base_unit': True})[0]
    u_pkt = Unit.objects.get_or_create(code='packet', defaults={'name': 'Packet', 'unit_type': 'COUNT'})[0]

    # Raw materials
    rice_flour = Item.objects.create(name='Rice Flour', code='RM-FLOUR', type='RAW', base_unit=u_g, display_unit=u_g)
    butter = Item.objects.create(name='Butter', code='RM-BUTTER', type='RAW', base_unit=u_g, display_unit=u_g)
    oil = Item.objects.create(name='Refined Oil', code='RM-OIL', type='RAW', base_unit=u_ml, display_unit=u_ml)

    # Finished products: 200g and 500g pack sizes
    murukku_200g = Item.objects.create(
        name='Butter Murukku 200g', code='FG-MUR-200G', type='FINISHED',
        base_unit=u_g, display_unit=u_pkt, pack_size_value=Decimal('200.0000'), pack_size_unit=u_g
    )
    murukku_500g = Item.objects.create(
        name='Butter Murukku 500g', code='FG-MUR-500G', type='FINISHED',
        base_unit=u_g, display_unit=u_pkt, pack_size_value=Decimal('500.0000'), pack_size_unit=u_g
    )

    # BOM Header
    bom = BOM.objects.create(
        name='Standard Murukku Dough Batch',
        finished_product=murukku_200g,
        expected_yield_packets=Decimal('1000.00'),
        variance_tolerance_percent=Decimal('3.00')
    )

    # BOM Lines (ingredients per standard batch)
    line1 = BOMLine.objects.create(bom=bom, item=rice_flour, qty_per_batch=Decimal('160000.0000'), unit=u_g)
    line2 = BOMLine.objects.create(bom=bom, item=butter, qty_per_batch=Decimal('30000.0000'), unit=u_g)
    line3 = BOMLine.objects.create(bom=bom, item=oil, qty_per_batch=Decimal('20000.0000'), unit=u_ml)

    # 1. Scale requirements for 1 standard batch
    scaled_1 = bom.scale_requirements(Decimal('1.00'))
    assert len(scaled_1) == 3
    scaled_map_1 = {entry['item'].code: entry['scaled_qty'] for entry in scaled_1}
    assert scaled_map_1['RM-FLOUR'] == Decimal('160000.0000')
    assert scaled_map_1['RM-BUTTER'] == Decimal('30000.0000')
    assert scaled_map_1['RM-OIL'] == Decimal('20000.0000')

    # 2. Scale requirements for 2.5 batches
    scaled_2_5 = bom.scale_requirements(Decimal('2.50'))
    scaled_map_2_5 = {entry['item'].code: entry['scaled_qty'] for entry in scaled_2_5}
    assert scaled_map_2_5['RM-FLOUR'] == Decimal('400000.0000')
    assert scaled_map_2_5['RM-BUTTER'] == Decimal('75000.0000')
    assert scaled_map_2_5['RM-OIL'] == Decimal('50000.0000')

    # 3. Product pack size reusability via BOMProductLink
    link_200 = BOMProductLink.objects.create(bom=bom, product=murukku_200g, yield_per_batch=Decimal('1000.00'))
    link_500 = BOMProductLink.objects.create(bom=bom, product=murukku_500g, yield_per_batch=Decimal('400.00'))

    assert bom.product_links.count() == 2
    assert link_200.yield_per_batch == Decimal('1000.00')
    assert link_500.yield_per_batch == Decimal('400.00')
    assert murukku_500g.linked_boms.first() == bom
