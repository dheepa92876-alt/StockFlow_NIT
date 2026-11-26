import math
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from masters.models import (
    Unit,
    UnitConversion,
    Item,
    BOM,
    BOMLine,
    Customer,
    Supplier,
    PriceList,
    PriceListLine,
    CustomerPrice,
)
from inventory.models import StockMovement
from inventory.services.ledger import post_movement


class Command(BaseCommand):
    help = "Seeds the rich demo catalog (12 retailers with unique 6+6 sweets & savouries, distributors, recipes, opening stock)."

    def handle(self, *args, **options):
        self.stdout.write("Seeding StockFlow Demo Catalog...")

        # 1. Ensure demo users and groups exist
        call_command('create_demo_users')
        User = get_user_model()
        salesman_grp, _ = Group.objects.get_or_create(name='Salesman')

        salesmen = {}
        for sm_code in ['salesmanA', 'salesmanB', 'salesmanC', 'salesmanD', 'salesmanE', 'salesmanF']:
            sm, created = User.objects.get_or_create(
                username=sm_code,
                defaults={
                    'email': f'{sm_code}@stockflow.local',
                    'is_staff': False,
                    'is_superuser': False,
                }
            )
            sm.set_password('demo1234')
            sm.groups.add(salesman_grp)
            sm.save()
            salesmen[sm_code] = sm

        admin_user = User.objects.filter(username='admin').first() or User.objects.filter(is_superuser=True).first()

        # 2. Units and conversions
        u_g, _ = Unit.objects.get_or_create(code='g', defaults={'name': 'Gram', 'unit_type': 'MASS', 'is_base_unit': True})
        u_kg, _ = Unit.objects.get_or_create(code='kg', defaults={'name': 'Kilogram', 'unit_type': 'MASS', 'is_base_unit': False})
        u_ml, _ = Unit.objects.get_or_create(code='ml', defaults={'name': 'Millilitre', 'unit_type': 'VOLUME', 'is_base_unit': True})
        u_l, _ = Unit.objects.get_or_create(code='litre', defaults={'name': 'Litre', 'unit_type': 'VOLUME', 'is_base_unit': False})
        u_pc, _ = Unit.objects.get_or_create(code='piece', defaults={'name': 'Piece', 'unit_type': 'COUNT', 'is_base_unit': True})
        u_pkt, _ = Unit.objects.get_or_create(code='packet', defaults={'name': 'Packet', 'unit_type': 'COUNT', 'is_base_unit': False})
        u_ctn, _ = Unit.objects.get_or_create(code='carton', defaults={'name': 'Carton', 'unit_type': 'COUNT', 'is_base_unit': False})

        UnitConversion.objects.get_or_create(
            from_unit=u_kg, to_unit=u_g, item=None,
            defaults={'multiplier': Decimal('1000.000000')}
        )
        UnitConversion.objects.get_or_create(
            from_unit=u_l, to_unit=u_ml, item=None,
            defaults={'multiplier': Decimal('1000.000000')}
        )
        UnitConversion.objects.get_or_create(
            from_unit=u_ctn, to_unit=u_pkt, item=None,
            defaults={'multiplier': Decimal('20.000000')}
        )

        # 3. Murukku 200 g Safety Check: Only set product_category to SAVOURY
        murukku = Item.objects.filter(code="FG-MURUKKU-200").first()
        if murukku:
            if murukku.product_category != 'SAVOURY':
                murukku.product_category = 'SAVOURY'
                murukku.save(update_fields=['product_category'])
                self.stdout.write("Set Murukku 200 g category to SAVOURY.")

        # 4. Suppliers (Step 4)
        supplier_data = [
            ("Sri Lakshmi Flour Mills", "Madurai", "Tamil Nadu", "33DEMOS0001A1Z1", "9876543101"),
            ("Villupuram Groundnut Traders", "Villupuram", "Tamil Nadu", "33DEMOS0002A1Z2", "9876543102"),
            ("Kongu Oil Traders", "Erode", "Tamil Nadu", "33DEMOS0003A1Z3", "9876543103"),
            ("Coastal Coconut Oils", "Pollachi", "Tamil Nadu", "33DEMOS0004A1Z4", "9876543104"),
            ("Cauvery Dairy Supplies", "Tiruchirappalli", "Tamil Nadu", "33DEMOS0005A1Z5", "9876543105"),
            ("Thanjavur Sugar Depot", "Thanjavur", "Tamil Nadu", "33DEMOS0006A1Z6", "9876543106"),
            ("Spice Garden Traders", "Dindigul", "Tamil Nadu", "33DEMOS0007A1Z7", "9876543107"),
            ("Nendran Farms Collective", "Kanyakumari", "Tamil Nadu", "33DEMOS0008A1Z8", "9876543108"),
            ("Salem Tapioca Growers", "Salem", "Tamil Nadu", "33DEMOS0009A1Z9", "9876543109"),
            ("Mangalore Cashew House", "Mangaluru", "Karnataka", "29DEMOS0010A1Z0", "9876543110"),
            ("Pack-Right Packaging", "Coimbatore", "Tamil Nadu", "33DEMOS0011A1Z1", "9876543111"),
            ("Sivakasi Cartons and Labels", "Sivakasi", "Tamil Nadu", "33DEMOS0012A1Z2", "9876543112"),
        ]

        suppliers = {}
        for s_name, s_city, s_state, s_gstin, s_phone in supplier_data:
            supp, _ = Supplier.objects.update_or_create(
                name=s_name,
                defaults={
                    'city': s_city,
                    'state': s_state,
                    'gstin': s_gstin,
                    'phone': s_phone,
                    'address': f"Industrial Estate, {s_city}, {s_state}",
                }
            )
            suppliers[s_name] = supp
        self.stdout.write(self.style.SUCCESS(f"Verified {len(suppliers)} suppliers."))

        # 5. Raw Materials
        raw_materials_data = [
            ("Besan (gram flour)", u_kg, Decimal('85.00'), Decimal('200.00'), Decimal('40.00'), "Sri Lakshmi Flour Mills", "RM-BESAN"),
            ("Rice flour", u_kg, Decimal('55.00'), Decimal('250.00'), Decimal('60.00'), "Sri Lakshmi Flour Mills", "RM-RICE-FLOUR"),
            ("Maida", u_kg, Decimal('46.00'), Decimal('60.00'), Decimal('15.00'), "Sri Lakshmi Flour Mills", "RM-MAIDA"),
            ("Urad dal flour", u_kg, Decimal('120.00'), Decimal('40.00'), Decimal('10.00'), "Sri Lakshmi Flour Mills", "RM-URAD-FLOUR"),
            ("Roasted gram (pottukadalai)", u_kg, Decimal('110.00'), Decimal('50.00'), Decimal('12.00'), "Villupuram Groundnut Traders", "RM-ROASTED-GRAM"),
            ("Groundnuts", u_kg, Decimal('140.00'), Decimal('60.00'), Decimal('12.00'), "Villupuram Groundnut Traders", "RM-GROUNDNUTS"),
            ("Poha (aval)", u_kg, Decimal('60.00'), Decimal('40.00'), Decimal('10.00'), "Sri Lakshmi Flour Mills", "RM-POHA"),
            ("Curry leaves", u_kg, Decimal('80.00'), Decimal('8.00'), Decimal('2.00'), "Spice Garden Traders", "RM-CURRY-LEAVES"),
            ("Raw banana (nendran)", u_kg, Decimal('35.00'), Decimal('500.00'), Decimal('120.00'), "Nendran Farms Collective", "RM-RAW-BANANA"),
            ("Tapioca (cassava)", u_kg, Decimal('28.00'), Decimal('450.00'), Decimal('100.00'), "Salem Tapioca Growers", "RM-TAPIOCA"),
            ("Sunflower oil", u_l, Decimal('130.00'), Decimal('300.00'), Decimal('60.00'), "Kongu Oil Traders", "RM-SUNFLOWER-OIL"),
            ("Coconut oil", u_l, Decimal('210.00'), Decimal('180.00'), Decimal('40.00'), "Coastal Coconut Oils", "RM-COCONUT-OIL"),
            ("Sugar", u_kg, Decimal('44.00'), Decimal('450.00'), Decimal('80.00'), "Thanjavur Sugar Depot", "RM-SUGAR"),
            ("Jaggery", u_kg, Decimal('70.00'), Decimal('120.00'), Decimal('25.00'), "Thanjavur Sugar Depot", "RM-JAGGERY"),
            ("Ghee", u_kg, Decimal('560.00'), Decimal('180.00'), Decimal('35.00'), "Cauvery Dairy Supplies", "RM-GHEE"),
            ("Milk (full cream)", u_l, Decimal('56.00'), Decimal('500.00'), Decimal('120.00'), "Cauvery Dairy Supplies", "RM-MILK"),
            ("Milk powder", u_kg, Decimal('380.00'), Decimal('60.00'), Decimal('12.00'), "Cauvery Dairy Supplies", "RM-MILK-POWDER"),
            ("Samba wheat", u_kg, Decimal('48.00'), Decimal('80.00'), Decimal('20.00'), "Sri Lakshmi Flour Mills", "RM-SAMBA-WHEAT"),
            ("Cashew nuts", u_kg, Decimal('800.00'), Decimal('30.00'), Decimal('5.00'), "Mangalore Cashew House", "RM-CASHEW-NUTS"),
            ("Cardamom (elaichi)", u_kg, Decimal('2200.00'), Decimal('4.00'), Decimal('0.50'), "Spice Garden Traders", "RM-CARDAMOM"),
            ("Salt", u_kg, Decimal('22.00'), Decimal('80.00'), Decimal('15.00'), "Spice Garden Traders", "RM-SALT"),
            ("Red chilli powder", u_kg, Decimal('260.00'), Decimal('25.00'), Decimal('5.00'), "Spice Garden Traders", "RM-CHILLI-POWDER"),
            ("Turmeric powder", u_kg, Decimal('180.00'), Decimal('10.00'), Decimal('1.50'), "Spice Garden Traders", "RM-TURMERIC-POWDER"),
            ("Baking soda", u_kg, Decimal('60.00'), Decimal('5.00'), Decimal('1.00'), "Spice Garden Traders", "RM-BAKING-SODA"),
        ]

        raw_items = {}
        today = timezone.now().date()
        for r_name, r_unit, r_rate, r_stock, r_reorder, supp_name, r_code in raw_materials_data:
            base_u = u_g if r_unit == u_kg else u_ml
            multiplier = Decimal('1000')
            base_reorder = (r_reorder * multiplier).quantize(Decimal('0.0001'))

            item, _ = Item.objects.update_or_create(
                code=r_code,
                defaults={
                    'name': r_name,
                    'type': 'RAW',
                    'base_unit': base_u,
                    'display_unit': r_unit,
                    'preferred_supplier': suppliers.get(supp_name),
                    'reorder_level': base_reorder,
                    'gst_rate': Decimal('5.00'),
                    'track_batches': True,
                    'shelf_life_days': 180,
                }
            )
            raw_items[r_name] = (item, r_rate)

            # Opening stock
            exists = StockMovement.objects.filter(
                item=item,
                movement_type='OPENING',
                source_type='DEMO_CATALOG',
            ).exists()
            if not exists:
                base_qty = (r_stock * multiplier).quantize(Decimal('0.0001'))
                unit_rate = (r_rate / multiplier).quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)
                post_movement(
                    item=item,
                    qty=base_qty,
                    movement_type='OPENING',
                    source=('DEMO_CATALOG', 'OPENING'),
                    rate=unit_rate,
                    batch_no="DEMO-OPEN",
                    expiry_date=today + timedelta(days=180),
                    user=admin_user,
                    remarks="Demo catalog raw material opening stock",
                )

        # 6. Packaging Materials
        packaging_data = [
            ("Pouch 200 g printed (snacks)", Decimal('2.80'), Decimal('2500.00'), Decimal('400.00'), "Pack-Right Packaging", "PM-POUCH-200-PRINTED"),
            ("Sweet box 250 g", Decimal('9.00'), Decimal('1000.00'), Decimal('150.00'), "Sivakasi Cartons and Labels", "PM-SWEET-BOX-250"),
            ("Sweet tin 500 g", Decimal('14.00'), Decimal('500.00'), Decimal('60.00'), "Pack-Right Packaging", "PM-SWEET-TIN-500"),
            ("Adhirasam box 300 g", Decimal('10.00'), Decimal('300.00'), Decimal('50.00'), "Sivakasi Cartons and Labels", "PM-ADHIRASAM-BOX-300"),
            ("Master carton (20 pouches)", Decimal('16.00'), Decimal('250.00'), Decimal('40.00'), "Sivakasi Cartons and Labels", "PM-MASTER-CARTON-20-POUCH"),
            ("Master carton (20 boxes)", Decimal('22.00'), Decimal('180.00'), Decimal('30.00'), "Sivakasi Cartons and Labels", "PM-MASTER-CARTON-20-BOX"),
        ]

        pkg_items = {}
        for p_name, p_rate, p_stock, p_reorder, supp_name, p_code in packaging_data:
            item, _ = Item.objects.update_or_create(
                code=p_code,
                defaults={
                    'name': p_name,
                    'type': 'PACKAGING',
                    'base_unit': u_pc,
                    'display_unit': u_pc,
                    'preferred_supplier': suppliers.get(supp_name),
                    'reorder_level': p_reorder,
                    'gst_rate': Decimal('5.00'),
                    'track_batches': False,
                    'shelf_life_days': 365,
                }
            )
            pkg_items[p_name] = (item, p_rate)

            exists = StockMovement.objects.filter(
                item=item,
                movement_type='OPENING',
                source_type='DEMO_CATALOG',
            ).exists()
            if not exists:
                post_movement(
                    item=item,
                    qty=p_stock,
                    movement_type='OPENING',
                    source=('DEMO_CATALOG', 'OPENING'),
                    rate=p_rate,
                    batch_no="DEMO-OPEN",
                    expiry_date=today + timedelta(days=365),
                    user=admin_user,
                    remarks="Demo catalog packaging opening stock",
                )

        self.stdout.write(self.style.SUCCESS("Raw and packaging materials verified."))

        # 7. Price List Header
        plist, _ = PriceList.objects.get_or_create(
            name="Standard Retail Price List",
            defaults={'is_active': True}
        )

        # 8. All Finished Products & BOM Recipes
        finished_products_data = [
            # Standard Savouries
            {
                'name': "Mixture 200 g", 'code': "FG-MIXTURE-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('150.00'), 'price': Decimal('45.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Fry sev from besan and rice flour dough, mix with fried groundnuts, roasted gram, poha, curry leaves, salt, chilli.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('8.00'), u_kg), ("Rice flour", Decimal('4.00'), u_kg),
                    ("Groundnuts", Decimal('3.00'), u_kg), ("Roasted gram (pottukadalai)", Decimal('2.50'), u_kg),
                    ("Poha (aval)", Decimal('3.00'), u_kg), ("Curry leaves", Decimal('0.30'), u_kg),
                    ("Salt", Decimal('0.60'), u_kg), ("Red chilli powder", Decimal('0.50'), u_kg),
                    ("Sunflower oil", Decimal('10.00'), u_l), ("Pouch 200 g printed (snacks)", Decimal('150.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('8.00'), u_pc),
                ]
            },
            {
                'name': "Banana Chips 200 g", 'code': "FG-BANANA-CHIPS-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('70.00'), 'shelf_life': 45,
                'hsn': "2008", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Slice raw nendran banana thin, fry in pure coconut oil, sprinkle salt and turmeric water.",
                'bom_lines': [
                    ("Raw banana (nendran)", Decimal('70.00'), u_kg), ("Coconut oil", Decimal('10.00'), u_l),
                    ("Salt", Decimal('0.50'), u_kg), ("Turmeric powder", Decimal('0.10'), u_kg),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc), ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Tapioca Chips 200 g", 'code': "FG-TAPIOCA-CHIPS-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 45,
                'hsn': "2008", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Slice tapioca thin, fry crisp in sunflower oil, toss with salt and chilli.",
                'bom_lines': [
                    ("Tapioca (cassava)", Decimal('55.00'), u_kg), ("Sunflower oil", Decimal('9.00'), u_l),
                    ("Salt", Decimal('0.40'), u_kg), ("Red chilli powder", Decimal('0.30'), u_kg),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc), ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Thattai 200 g", 'code': "FG-THATTAI-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('40.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Dough of rice flour, urad dal, roasted gram, curry leaves and chilli, pressed into thin discs and deep fried.",
                'bom_lines': [
                    ("Rice flour", Decimal('12.00'), u_kg), ("Urad dal flour", Decimal('1.50'), u_kg),
                    ("Roasted gram (pottukadalai)", Decimal('1.00'), u_kg), ("Curry leaves", Decimal('0.20'), u_kg),
                    ("Red chilli powder", Decimal('0.40'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Sunflower oil", Decimal('7.00'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Ribbon Pakoda 200 g", 'code': "FG-RIBBON-PAKODA-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Extrude besan and rice flour dough through flat slotted mould directly into hot sunflower oil.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('10.00'), u_kg), ("Rice flour", Decimal('5.00'), u_kg),
                    ("Red chilli powder", Decimal('0.40'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Ghee", Decimal('0.50'), u_kg), ("Sunflower oil", Decimal('7.00'), u_l),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc), ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Kara Sev 200 g", 'code': "FG-KARA-SEV-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Crispy thick strands seasoned with black pepper, crushed chilli, garlic and cumin.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('12.00'), u_kg), ("Rice flour", Decimal('3.00'), u_kg),
                    ("Red chilli powder", Decimal('0.60'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Sunflower oil", Decimal('7.00'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Omapodi 200 g", 'code': "FG-OMAPODI-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('40.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Fine crispy golden strands with ajwain/omam aroma, light and crisp tea-time snack.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('10.00'), u_kg), ("Rice flour", Decimal('4.00'), u_kg),
                    ("Turmeric powder", Decimal('0.15'), u_kg), ("Salt", Decimal('0.35'), u_kg),
                    ("Sunflower oil", Decimal('6.50'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Butter Murukku 200 g", 'code': "FG-BUTTER-MURUKKU-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('50.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Melt-in-mouth murukku made with generous pure ghee, roasted gram flour, and cumin.",
                'bom_lines': [
                    ("Rice flour", Decimal('12.00'), u_kg), ("Roasted gram (pottukadalai)", Decimal('3.00'), u_kg),
                    ("Ghee", Decimal('1.20'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Sunflower oil", Decimal('6.50'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Kai Murukku 200 g", 'code': "FG-KAI-MURUKKU-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('80.00'), 'price': Decimal('60.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Artisanal hand-twisted spiral murukku with rich urad dal flavour and crispy coils.",
                'bom_lines': [
                    ("Rice flour", Decimal('10.00'), u_kg), ("Urad dal flour", Decimal('2.00'), u_kg),
                    ("Ghee", Decimal('1.00'), u_kg), ("Salt", Decimal('0.35'), u_kg),
                    ("Sunflower oil", Decimal('6.00'), u_l), ("Pouch 200 g printed (snacks)", Decimal('80.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Cashew Pakoda 200 g", 'code': "FG-CASHEW-PAKODA-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('90.00'), 'shelf_life': 45,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Premium savoury bite made with split cashews coated in spiced besan batter, fried crisp in ghee and oil.",
                'bom_lines': [
                    ("Cashew nuts", Decimal('4.50'), u_kg), ("Besan (gram flour)", Decimal('4.00'), u_kg),
                    ("Rice flour", Decimal('1.50'), u_kg), ("Ghee", Decimal('0.60'), u_kg),
                    ("Red chilli powder", Decimal('0.25'), u_kg), ("Salt", Decimal('0.25'), u_kg),
                    ("Sunflower oil", Decimal('4.50'), u_l), ("Pouch 200 g printed (snacks)", Decimal('60.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Kara Boondi 200 g", 'code': "FG-KARA-BOONDI-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Crispy round pearl droplets of spiced gram flour tossed with roasted peanuts, curry leaves, and chilli.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('10.00'), u_kg), ("Rice flour", Decimal('2.00'), u_kg),
                    ("Groundnuts", Decimal('2.00'), u_kg), ("Curry leaves", Decimal('0.20'), u_kg),
                    ("Salt", Decimal('0.40'), u_kg), ("Red chilli powder", Decimal('0.35'), u_kg),
                    ("Sunflower oil", Decimal('6.50'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Bikaneri Bhujia 200 g", 'code': "FG-BIKANERI-BHUJIA-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('50.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Traditional Rajasthan style crispy besan and moth bhujia with distinct warming spice blend.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('12.00'), u_kg), ("Maida", Decimal('2.00'), u_kg),
                    ("Red chilli powder", Decimal('0.50'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Sunflower oil", Decimal('7.00'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Samosa Crisps 200 g", 'code': "FG-SAMOSA-CRISPS-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('80.00'), 'price': Decimal('55.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Mini crunchy samosa bites filled with spiced gram, roasted cashews and aromatic dry spices.",
                'bom_lines': [
                    ("Maida", Decimal('7.00'), u_kg), ("Besan (gram flour)", Decimal('3.00'), u_kg),
                    ("Cashew nuts", Decimal('0.80'), u_kg), ("Red chilli powder", Decimal('0.30'), u_kg),
                    ("Salt", Decimal('0.30'), u_kg), ("Sunflower oil", Decimal('5.50'), u_l),
                    ("Pouch 200 g printed (snacks)", Decimal('80.00'), u_pc), ("Master carton (20 pouches)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Masala Kaju 200 g", 'code': "FG-MASALA-KAJU-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('50.00'), 'price': Decimal('160.00'), 'shelf_life': 60,
                'hsn': "2008", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Jumbo cashews roasted in pure butter/ghee, seasoned with spicy chat masala and black salt.",
                'bom_lines': [
                    ("Cashew nuts", Decimal('8.00'), u_kg), ("Ghee", Decimal('1.00'), u_kg),
                    ("Salt", Decimal('0.20'), u_kg), ("Red chilli powder", Decimal('0.20'), u_kg),
                    ("Pouch 200 g printed (snacks)", Decimal('50.00'), u_pc), ("Master carton (20 pouches)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Methi Mathri 200 g", 'code': "FG-METHI-MATHRI-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('80.00'), 'price': Decimal('45.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Flaky, crispy North Indian teatime crackers flavoured with kasuri methi, ajwain and black pepper.",
                'bom_lines': [
                    ("Maida", Decimal('8.00'), u_kg), ("Besan (gram flour)", Decimal('2.00'), u_kg),
                    ("Ghee", Decimal('0.80'), u_kg), ("Salt", Decimal('0.30'), u_kg),
                    ("Sunflower oil", Decimal('5.50'), u_l), ("Pouch 200 g printed (snacks)", Decimal('80.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Aloo Bhujia 200 g", 'code': "FG-ALOO-BHUJIA-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('50.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Melt-in-mouth tangy potato bhujia seasoned with mint, garam masala and amchur.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('10.00'), u_kg), ("Tapioca (cassava)", Decimal('4.00'), u_kg),
                    ("Turmeric powder", Decimal('0.15'), u_kg), ("Salt", Decimal('0.35'), u_kg),
                    ("Red chilli powder", Decimal('0.30'), u_kg), ("Sunflower oil", Decimal('6.50'), u_l),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc), ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Navratan Mixture 200 g", 'code': "FG-NAVRATAN-MIXTURE-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('120.00'), 'price': Decimal('60.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Nine-jewel royal namkeen with fried cashews, roasted peanuts, poha, potato shreds, boondi, sev.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('6.00'), u_kg), ("Groundnuts", Decimal('3.00'), u_kg),
                    ("Poha (aval)", Decimal('3.00'), u_kg), ("Cashew nuts", Decimal('1.50'), u_kg),
                    ("Salt", Decimal('0.40'), u_kg), ("Red chilli powder", Decimal('0.35'), u_kg),
                    ("Sunflower oil", Decimal('7.00'), u_l), ("Pouch 200 g printed (snacks)", Decimal('120.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('6.00'), u_pc),
                ]
            },
            {
                'name': "Pepper Thattai 200 g", 'code': "FG-PEPPER-THATTAI-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Crispy rice thattai flavoured with coarse black pepper, cumin seeds and fresh curry leaves.",
                'bom_lines': [
                    ("Rice flour", Decimal('12.00'), u_kg), ("Urad dal flour", Decimal('1.50'), u_kg),
                    ("Curry leaves", Decimal('0.20'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Sunflower oil", Decimal('7.00'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Seeval 200 g", 'code': "FG-SEEVAL-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('40.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Traditional Madurai broad crispy ribbon sev made of besan and rice flour with red chilli and asafoetida.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('10.00'), u_kg), ("Rice flour", Decimal('4.00'), u_kg),
                    ("Red chilli powder", Decimal('0.40'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Sunflower oil", Decimal('6.50'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Roasted Salt Peanuts 200 g", 'code': "FG-ROASTED-PEANUTS-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 90,
                'hsn': "2008", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Crisp oven-roasted groundnuts dusted with fine iodised sea salt and light turmeric.",
                'bom_lines': [
                    ("Groundnuts", Decimal('18.00'), u_kg), ("Salt", Decimal('0.50'), u_kg),
                    ("Turmeric powder", Decimal('0.10'), u_kg), ("Sunflower oil", Decimal('1.00'), u_l),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc), ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Curry Leaf Mixture 200 g", 'code': "FG-CURRY-LEAF-MIXTURE-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('50.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Healthier village-style mixture with abundant crispy fried curry leaves, poha, and roasted peanuts.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('6.00'), u_kg), ("Rice flour", Decimal('3.00'), u_kg),
                    ("Curry leaves", Decimal('0.80'), u_kg), ("Groundnuts", Decimal('2.50'), u_kg),
                    ("Poha (aval)", Decimal('2.50'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Sunflower oil", Decimal('6.00'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Pepper Banana Chips 200 g", 'code': "FG-PEPPER-BANANA-CHIPS-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('75.00'), 'shelf_life': 45,
                'hsn': "2008", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Crispy Kerala raw banana chips dusted with freshly milled black pepper and rock salt.",
                'bom_lines': [
                    ("Raw banana (nendran)", Decimal('70.00'), u_kg), ("Coconut oil", Decimal('10.00'), u_l),
                    ("Salt", Decimal('0.50'), u_kg), ("Red chilli powder", Decimal('0.20'), u_kg),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc), ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Bittergourd Crisps 200 g", 'code': "FG-BITTERGOURD-CHIPS-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('80.00'), 'price': Decimal('60.00'), 'shelf_life': 45,
                'hsn': "2008", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Crunchy vegetable crisps made with tapioca and spiced gram coating, perfectly savory.",
                'bom_lines': [
                    ("Tapioca (cassava)", Decimal('40.00'), u_kg), ("Besan (gram flour)", Decimal('4.00'), u_kg),
                    ("Rice flour", Decimal('2.00'), u_kg), ("Red chilli powder", Decimal('0.30'), u_kg),
                    ("Salt", Decimal('0.30'), u_kg), ("Sunflower oil", Decimal('6.00'), u_l),
                    ("Pouch 200 g printed (snacks)", Decimal('80.00'), u_pc), ("Master carton (20 pouches)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Onion Murukku 200 g", 'code': "FG-ONION-MURUKKU-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 45,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Crispy tea-time murukku infused with caramelized onion paste, cumin, and chilli.",
                'bom_lines': [
                    ("Rice flour", Decimal('11.00'), u_kg), ("Besan (gram flour)", Decimal('3.00'), u_kg),
                    ("Curry leaves", Decimal('0.20'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Sunflower oil", Decimal('6.50'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Salt Thattai 200 g", 'code': "FG-SALT-THATTAI-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('40.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Mildly seasoned traditional rice crackers for family tea times.",
                'bom_lines': [
                    ("Rice flour", Decimal('12.00'), u_kg), ("Urad dal flour", Decimal('1.50'), u_kg),
                    ("Roasted gram (pottukadalai)", Decimal('1.00'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Sunflower oil", Decimal('6.50'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Kodubale 200 g", 'code': "FG-KODUBALE-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('50.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Traditional Karnataka ring shaped crunchy savoury with dry coconut, roasted gram and red chilli.",
                'bom_lines': [
                    ("Rice flour", Decimal('10.00'), u_kg), ("Maida", Decimal('3.00'), u_kg),
                    ("Roasted gram (pottukadalai)", Decimal('1.50'), u_kg), ("Red chilli powder", Decimal('0.40'), u_kg),
                    ("Salt", Decimal('0.35'), u_kg), ("Sunflower oil", Decimal('6.50'), u_l),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc), ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Nippattu 200 g", 'code': "FG-NIPPATTU-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Bangalore bakery style crisp rice disc studded with peanuts, sesame and curry leaves.",
                'bom_lines': [
                    ("Rice flour", Decimal('10.00'), u_kg), ("Maida", Decimal('2.00'), u_kg),
                    ("Groundnuts", Decimal('2.00'), u_kg), ("Curry leaves", Decimal('0.20'), u_kg),
                    ("Salt", Decimal('0.35'), u_kg), ("Sunflower oil", Decimal('6.50'), u_l),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc), ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Benne Murukku 200 g", 'code': "FG-BENNE-MURUKKU-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('55.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Karnataka butter murukku with fresh butter and ghee, exquisitely crisp.",
                'bom_lines': [
                    ("Rice flour", Decimal('12.00'), u_kg), ("Urad dal flour", Decimal('1.50'), u_kg),
                    ("Ghee", Decimal('1.50'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Sunflower oil", Decimal('6.50'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Congress Peanuts 200 g", 'code': "FG-CONGRESS-PEANUTS-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 90,
                'hsn': "2008", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Bangalore iconic split spicy peanuts roasted with pepper, hing, curry leaves, and turmeric.",
                'bom_lines': [
                    ("Groundnuts", Decimal('18.00'), u_kg), ("Curry leaves", Decimal('0.30'), u_kg),
                    ("Red chilli powder", Decimal('0.40'), u_kg), ("Turmeric powder", Decimal('0.15'), u_kg),
                    ("Salt", Decimal('0.40'), u_kg), ("Sunflower oil", Decimal('1.50'), u_l),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc), ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Chekkalu 200 g", 'code': "FG-CHEKKALU-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Andhra style crunchy rice crackers embedded with chana dal, ginger, green chilli and curry leaves.",
                'bom_lines': [
                    ("Rice flour", Decimal('12.00'), u_kg), ("Roasted gram (pottukadalai)", Decimal('1.50'), u_kg),
                    ("Curry leaves", Decimal('0.20'), u_kg), ("Red chilli powder", Decimal('0.40'), u_kg),
                    ("Salt", Decimal('0.40'), u_kg), ("Sunflower oil", Decimal('6.50'), u_l),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc), ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Janthikalu 200 g", 'code': "FG-JANTHIKALU-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Crisp Telugu festive savoury extruded into coils, seasoned with carom seeds and sesame.",
                'bom_lines': [
                    ("Rice flour", Decimal('11.00'), u_kg), ("Besan (gram flour)", Decimal('3.00'), u_kg),
                    ("Salt", Decimal('0.40'), u_kg), ("Red chilli powder", Decimal('0.30'), u_kg),
                    ("Sunflower oil", Decimal('6.50'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Palli Pakoda 200 g", 'code': "FG-PALLI-PAKODA-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('50.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Spicy Andhra groundnut pakoda coated with crunchy seasoned gram batter.",
                'bom_lines': [
                    ("Groundnuts", Decimal('10.00'), u_kg), ("Besan (gram flour)", Decimal('4.00'), u_kg),
                    ("Rice flour", Decimal('1.50'), u_kg), ("Red chilli powder", Decimal('0.40'), u_kg),
                    ("Salt", Decimal('0.35'), u_kg), ("Sunflower oil", Decimal('5.50'), u_l),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc), ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Spicy Andhra Mixture 200 g", 'code': "FG-SPICY-ANDHRA-MIXTURE-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'), 'price': Decimal('45.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SAVOURY", 'stock_pkts': Decimal('100.00'),
                'notes': "Fiery Andhra mixture tossed with fried garlic, peanuts, curry leaves, and Guntur red chilli.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('7.00'), u_kg), ("Groundnuts", Decimal('2.50'), u_kg),
                    ("Poha (aval)", Decimal('2.50'), u_kg), ("Curry leaves", Decimal('0.30'), u_kg),
                    ("Red chilli powder", Decimal('0.60'), u_kg), ("Salt", Decimal('0.40'), u_kg),
                    ("Sunflower oil", Decimal('6.50'), u_l), ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },

            # Standard & Specialty Sweets
            {
                'name': "Ghee Mysore Pak 250 g", 'code': "FG-MYSORE-PAK-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('140.00'), 'shelf_life': 30,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Cook besan in hot ghee with sugar syrup, set in trays and cut into golden porous cubes.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('6.00'), u_kg), ("Sugar", Decimal('8.00'), u_kg),
                    ("Ghee", Decimal('5.50'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Besan Laddu 250 g", 'code': "FG-BESAN-LADDU-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('120.00'), 'shelf_life': 20,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Roast besan in ghee, mix with fine powdered sugar, toasted cashews and cardamom, roll into spheres.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('6.00'), u_kg), ("Sugar", Decimal('5.00'), u_kg),
                    ("Ghee", Decimal('3.00'), u_kg), ("Cashew nuts", Decimal('0.50'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.05'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Adhirasam 300 g", 'code': "FG-ADHIRASAM-300", 'pack_size': Decimal('300.00'),
                'yield_pkts': Decimal('50.00'), 'price': Decimal('90.00'), 'shelf_life': 15,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Aged dough of raw rice flour and soft jaggery syrup, hand-flattened and fried in sunflower oil.",
                'bom_lines': [
                    ("Rice flour", Decimal('6.00'), u_kg), ("Jaggery", Decimal('6.00'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.04'), u_kg), ("Sunflower oil", Decimal('4.00'), u_l),
                    ("Adhirasam box 300 g", Decimal('50.00'), u_pc), ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Tirunelveli-style Halwa 250 g", 'code': "FG-HALWA-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('80.00'), 'price': Decimal('110.00'), 'shelf_life': 20,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Extract fermented wheat milk from samba wheat, slow cook with caramelized sugar syrup and pure ghee.",
                'bom_lines': [
                    ("Samba wheat", Decimal('7.00'), u_kg), ("Sugar", Decimal('9.00'), u_kg),
                    ("Ghee", Decimal('4.50'), u_kg), ("Cashew nuts", Decimal('0.60'), u_kg),
                    ("Sweet box 250 g", Decimal('80.00'), u_pc), ("Master carton (20 boxes)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Gulab Jamun 500 g", 'code': "FG-GULAB-JAMUN-500", 'pack_size': Decimal('500.00'),
                'yield_pkts': Decimal('40.00'), 'price': Decimal('150.00'), 'shelf_life': 45,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Soft milk mawa dumplings deep-fried golden in pure ghee, steeped in rose and cardamom sugar syrup.",
                'bom_lines': [
                    ("Milk powder", Decimal('4.00'), u_kg), ("Maida", Decimal('1.50'), u_kg),
                    ("Sugar", Decimal('12.00'), u_kg), ("Ghee", Decimal('2.00'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg), ("Sweet tin 500 g", Decimal('40.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('2.00'), u_pc),
                ]
            },
            {
                'name': "Palkova (Milk Sweet) 250 g", 'code': "FG-PALKOVA-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('40.00'), 'price': Decimal('130.00'), 'shelf_life': 15,
                'hsn': "0404", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Simmer full cream milk with sugar until reduced to a rich creamy caramelized fudge.",
                'bom_lines': [
                    ("Milk (full cream)", Decimal('50.00'), u_l), ("Sugar", Decimal('3.50'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.02'), u_kg), ("Sweet box 250 g", Decimal('40.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('2.00'), u_pc),
                ]
            },
            {
                'name': "Boondi Laddu 250 g", 'code': "FG-BOONDI-LADDU-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('110.00'), 'shelf_life': 20,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Soft sweet pearls of gram flour soaked in cardamom sugar syrup with fried cashews, rolled into laddus.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('6.00'), u_kg), ("Sugar", Decimal('7.00'), u_kg),
                    ("Ghee", Decimal('2.50'), u_kg), ("Cashew nuts", Decimal('0.50'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.04'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Kaju Katli 250 g", 'code': "FG-KAJU-KATLI-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('220.00'), 'shelf_life': 30,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Royal diamond cut fudge made of premium powdered cashews cooked in sugar syrup with cardamom and ghee.",
                'bom_lines': [
                    ("Cashew nuts", Decimal('8.00'), u_kg), ("Sugar", Decimal('5.50'), u_kg),
                    ("Ghee", Decimal('0.80'), u_kg), ("Cardamom (elaichi)", Decimal('0.03'), u_kg),
                    ("Sweet box 250 g", Decimal('60.00'), u_pc), ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Rasgulla 500 g", 'code': "FG-RASGULLA-500", 'pack_size': Decimal('500.00'),
                'yield_pkts': Decimal('40.00'), 'price': Decimal('140.00'), 'shelf_life': 45,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Spongy cottage cheese dumplings cooked in boiling clarified sugar syrup, preserved in sweet tins.",
                'bom_lines': [
                    ("Milk (full cream)", Decimal('45.00'), u_l), ("Sugar", Decimal('11.00'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg), ("Sweet tin 500 g", Decimal('40.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('2.00'), u_pc),
                ]
            },
            {
                'name': "Soan Papdi 250 g", 'code': "FG-SOAN-PAPDI-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('100.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Crisp flaky candy with fine cotton-like threads of besan, maida, and pure ghee garnished with cashews.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('4.00'), u_kg), ("Maida", Decimal('3.00'), u_kg),
                    ("Sugar", Decimal('6.00'), u_kg), ("Ghee", Decimal('2.50'), u_kg),
                    ("Cashew nuts", Decimal('0.40'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Motichoor Laddu 250 g", 'code': "FG-MOTICHOOR-LADDU-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('130.00'), 'shelf_life': 15,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Delicate tiny gram pearls fried in pure ghee, saturated in fragrant saffron-tinted syrup and rolled.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('6.00'), u_kg), ("Sugar", Decimal('6.50'), u_kg),
                    ("Ghee", Decimal('3.00'), u_kg), ("Cardamom (elaichi)", Decimal('0.04'), u_kg),
                    ("Sweet box 250 g", Decimal('60.00'), u_pc), ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Badusha 250 g", 'code': "FG-BADUSHA-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('110.00'), 'shelf_life': 20,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Flaky layered golden sweet discs with crispy crust and juicy syrup interior, classic South celebration sweet.",
                'bom_lines': [
                    ("Maida", Decimal('6.00'), u_kg), ("Sugar", Decimal('6.50'), u_kg),
                    ("Ghee", Decimal('2.00'), u_kg), ("Sunflower oil", Decimal('3.50'), u_l),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Nei Urundai 250 g", 'code': "FG-NEI-URUNDAI-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('120.00'), 'shelf_life': 30,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Traditional Chettinad sweet globes of roasted green gram, fine powdered sugar, and warm fragrant ghee.",
                'bom_lines': [
                    ("Roasted gram (pottukadalai)", Decimal('6.00'), u_kg), ("Sugar", Decimal('5.00'), u_kg),
                    ("Ghee", Decimal('3.00'), u_kg), ("Cardamom (elaichi)", Decimal('0.04'), u_kg),
                    ("Sweet box 250 g", Decimal('60.00'), u_pc), ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Maa Laddu 250 g", 'code': "FG-MAA-LADDU-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('115.00'), 'shelf_life': 30,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Authentic roasted gram laddu bound with warm pure ghee and studded with golden cashews.",
                'bom_lines': [
                    ("Roasted gram (pottukadalai)", Decimal('6.00'), u_kg), ("Sugar", Decimal('5.00'), u_kg),
                    ("Ghee", Decimal('2.80'), u_kg), ("Cashew nuts", Decimal('0.50'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Inji Marappa 200 g", 'code': "FG-INJI-MARAPPA-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('80.00'), 'price': Decimal('40.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Traditional ginger candy made with crushed fresh ginger extract, boiled jaggery and sugar.",
                'bom_lines': [
                    ("Sugar", Decimal('10.00'), u_kg), ("Jaggery", Decimal('4.00'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.05'), u_kg), ("Pouch 200 g printed (snacks)", Decimal('80.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Kadalai Mittai 250 g", 'code': "FG-KADALAI-MITTAI-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('80.00'), 'price': Decimal('60.00'), 'shelf_life': 60,
                'hsn': "2008", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Crunchy Kovilpatti style peanut brittle bound with hard ball consistency jaggery syrup.",
                'bom_lines': [
                    ("Groundnuts", Decimal('10.00'), u_kg), ("Jaggery", Decimal('8.00'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.04'), u_kg), ("Sweet box 250 g", Decimal('80.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Kamarkat 200 g", 'code': "FG-KAMARKAT-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('80.00'), 'price': Decimal('50.00'), 'shelf_life': 60,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Traditional dark coconut toffee balls with dark jaggery and roasted cardamom.",
                'bom_lines': [
                    ("Jaggery", Decimal('10.00'), u_kg), ("Ghee", Decimal('0.50'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.05'), u_kg), ("Pouch 200 g printed (snacks)", Decimal('80.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Karupatti Halwa 250 g", 'code': "FG-KARUPATTI-HALWA-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('160.00'), 'shelf_life': 20,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Healthful traditional halwa made of fermented samba wheat milk, palm jaggery, pure cow ghee and cashews.",
                'bom_lines': [
                    ("Samba wheat", Decimal('6.00'), u_kg), ("Jaggery", Decimal('8.00'), u_kg),
                    ("Ghee", Decimal('3.50'), u_kg), ("Cashew nuts", Decimal('0.60'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.04'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Ragi Laddu 250 g", 'code': "FG-RAGI-LADDU-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('90.00'), 'shelf_life': 25,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Nutritious finger millet laddu sweetened with mineral rich jaggery and bound with cow ghee.",
                'bom_lines': [
                    ("Roasted gram (pottukadalai)", Decimal('5.00'), u_kg), ("Besan (gram flour)", Decimal('2.00'), u_kg),
                    ("Jaggery", Decimal('5.50'), u_kg), ("Ghee", Decimal('2.00'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Thinai Laddu 250 g", 'code': "FG-THINAI-LADDU-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('100.00'), 'shelf_life': 25,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Foxtail millet and roasted gram spheres with pure honey, jaggery and roasted cashews.",
                'bom_lines': [
                    ("Roasted gram (pottukadalai)", Decimal('6.00'), u_kg), ("Jaggery", Decimal('5.00'), u_kg),
                    ("Ghee", Decimal('2.20'), u_kg), ("Cashew nuts", Decimal('0.50'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Ellu Urundai 200 g", 'code': "FG-ELLU-URUNDAI-200", 'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('80.00'), 'price': Decimal('55.00'), 'shelf_life': 45,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Roasted sesame seed balls sweetened with dark jaggery and fragrant dry ginger.",
                'bom_lines': [
                    ("Roasted gram (pottukadalai)", Decimal('4.00'), u_kg), ("Jaggery", Decimal('8.00'), u_kg),
                    ("Ghee", Decimal('0.50'), u_kg), ("Cardamom (elaichi)", Decimal('0.04'), u_kg),
                    ("Pouch 200 g printed (snacks)", Decimal('80.00'), u_pc), ("Master carton (20 pouches)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Groundnut Chikki 250 g", 'code': "FG-GROUNDNUT-CHIKKI-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('80.00'), 'price': Decimal('70.00'), 'shelf_life': 60,
                'hsn': "2008", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Golden split roasted peanut brittle candy with glossy cooked jaggery syrup.",
                'bom_lines': [
                    ("Groundnuts", Decimal('11.00'), u_kg), ("Jaggery", Decimal('7.00'), u_kg),
                    ("Ghee", Decimal('0.40'), u_kg), ("Cardamom (elaichi)", Decimal('0.03'), u_kg),
                    ("Sweet box 250 g", Decimal('80.00'), u_pc), ("Master carton (20 boxes)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Karupatti Mysore Pak 250 g", 'code': "FG-KARUPATTI-MYSORE-PAK-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('160.00'), 'shelf_life': 20,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Porous melt-in-mouth gram flour sweet prepared with natural palm jaggery and rich cow ghee.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('6.00'), u_kg), ("Jaggery", Decimal('7.50'), u_kg),
                    ("Ghee", Decimal('5.00'), u_kg), ("Cardamom (elaichi)", Decimal('0.03'), u_kg),
                    ("Sweet box 250 g", Decimal('60.00'), u_pc), ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Banana Halwa 250 g", 'code': "FG-BANANA-HALWA-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('130.00'), 'shelf_life': 30,
                'hsn': "2008", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Traditional Kerala dark glossy halwa made with ripe nendran banana pulp, sugar, and ghee.",
                'bom_lines': [
                    ("Raw banana (nendran)", Decimal('25.00'), u_kg), ("Sugar", Decimal('7.00'), u_kg),
                    ("Ghee", Decimal('3.00'), u_kg), ("Cashew nuts", Decimal('0.50'), u_kg),
                    ("Sweet box 250 g", Decimal('60.00'), u_pc), ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Coconut Burfi 250 g", 'code': "FG-COCONUT-BURFI-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('90.00'), 'shelf_life': 20,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Fresh grated coconut fudge cooked with whole milk, sugar, cardamom and ghee.",
                'bom_lines': [
                    ("Sugar", Decimal('7.00'), u_kg), ("Milk (full cream)", Decimal('8.00'), u_l),
                    ("Ghee", Decimal('1.50'), u_kg), ("Cardamom (elaichi)", Decimal('0.04'), u_kg),
                    ("Sweet box 250 g", Decimal('60.00'), u_pc), ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Milk Peda 250 g", 'code': "FG-MILK-PEDA-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('120.00'), 'shelf_life': 15,
                'hsn': "0404", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Soft round milk fudge discs flavoured with fragrant cardamom and pistachios.",
                'bom_lines': [
                    ("Milk powder", Decimal('4.50'), u_kg), ("Milk (full cream)", Decimal('6.00'), u_l),
                    ("Sugar", Decimal('4.00'), u_kg), ("Ghee", Decimal('1.20'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Ghee Laddu 250 g", 'code': "FG-GHEE-LADDU-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('130.00'), 'shelf_life': 20,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Rich pure ghee laddus with roasted cashews and aromatic elaichi.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('6.00'), u_kg), ("Sugar", Decimal('5.50'), u_kg),
                    ("Ghee", Decimal('3.50'), u_kg), ("Cashew nuts", Decimal('0.60'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.04'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Milk Cake 250 g", 'code': "FG-MILK-CAKE-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('140.00'), 'shelf_life': 20,
                'hsn': "0404", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Dual-toned grainy milk fudge squares made by slowly cooking whole milk and sugar.",
                'bom_lines': [
                    ("Milk (full cream)", Decimal('40.00'), u_l), ("Sugar", Decimal('4.00'), u_kg),
                    ("Ghee", Decimal('1.00'), u_kg), ("Cardamom (elaichi)", Decimal('0.03'), u_kg),
                    ("Sweet box 250 g", Decimal('60.00'), u_pc), ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Rava Laddu 250 g", 'code': "FG-RAVA-LADDU-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('90.00'), 'shelf_life': 15,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Crispy semolina laddu roasted in pure ghee with cashews, raisins, and warm milk.",
                'bom_lines': [
                    ("Maida", Decimal('5.00'), u_kg), ("Sugar", Decimal('5.00'), u_kg),
                    ("Ghee", Decimal('2.00'), u_kg), ("Cashew nuts", Decimal('0.50'), u_kg),
                    ("Milk (full cream)", Decimal('2.00'), u_l), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Chocolate Peda 250 g", 'code': "FG-CHOCOLATE-PEDA-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('130.00'), 'shelf_life': 15,
                'hsn': "0404", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Rich cocoa infused milk mawa peda, a favorite among kids and modern bakeries.",
                'bom_lines': [
                    ("Milk powder", Decimal('4.50'), u_kg), ("Milk (full cream)", Decimal('5.00'), u_l),
                    ("Sugar", Decimal('4.50'), u_kg), ("Ghee", Decimal('1.20'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.02'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Dry Fruit Barfi 250 g", 'code': "FG-DRY-FRUIT-BARFI-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('200.00'), 'shelf_life': 30,
                'hsn': "2008", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Sugar-free nut cake of toasted cashews, roasted peanuts, and soft dates bound in ghee.",
                'bom_lines': [
                    ("Cashew nuts", Decimal('6.00'), u_kg), ("Groundnuts", Decimal('3.00'), u_kg),
                    ("Jaggery", Decimal('4.00'), u_kg), ("Ghee", Decimal('1.00'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Dharwad Peda 250 g", 'code': "FG-DHARWAD-PEDA-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('140.00'), 'shelf_life': 20,
                'hsn': "0404", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Legendary Karnataka caramelized milk sweet rolled in caster sugar with a deep rich taste.",
                'bom_lines': [
                    ("Milk (full cream)", Decimal('45.00'), u_l), ("Sugar", Decimal('4.50'), u_kg),
                    ("Ghee", Decimal('1.50'), u_kg), ("Cardamom (elaichi)", Decimal('0.03'), u_kg),
                    ("Sweet box 250 g", Decimal('60.00'), u_pc), ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Holige Sweet Box 250 g", 'code': "FG-HOLIGE-BOX-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('100.00'), 'shelf_life': 10,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Traditional Karnataka Obbattu flatbreads stuffed with sweetened chana dal, jaggery and cardamom.",
                'bom_lines': [
                    ("Maida", Decimal('5.00'), u_kg), ("Jaggery", Decimal('6.00'), u_kg),
                    ("Roasted gram (pottukadalai)", Decimal('2.00'), u_kg), ("Ghee", Decimal('1.50'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Bandar Laddu 250 g", 'code': "FG-BANDAR-LADDU-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('120.00'), 'shelf_life': 20,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Machilipatnam famous smooth laddu made from besan crisps ground with warm sugar syrup and ghee.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('6.00'), u_kg), ("Sugar", Decimal('6.00'), u_kg),
                    ("Ghee", Decimal('3.00'), u_kg), ("Cardamom (elaichi)", Decimal('0.04'), u_kg),
                    ("Sweet box 250 g", Decimal('60.00'), u_pc), ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Kakinada Kaja 250 g", 'code': "FG-KAKINADA-KAJA-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('110.00'), 'shelf_life': 15,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Famous Andhra layered pastry tube fried crisp and steeped in hot cardamom sugar syrup.",
                'bom_lines': [
                    ("Maida", Decimal('6.50'), u_kg), ("Sugar", Decimal('7.00'), u_kg),
                    ("Ghee", Decimal('1.50'), u_kg), ("Sunflower oil", Decimal('4.00'), u_l),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Bobbattu Box 250 g", 'code': "FG-BOBBATTU-BOX-250", 'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'), 'price': Decimal('100.00'), 'shelf_life': 10,
                'hsn': "2106", 'category': "SWEET", 'stock_pkts': Decimal('40.00'),
                'notes': "Authentic Andhra sweet rotis stuffed with fragrant puram (jaggery, chana dal, cardamom) and ghee.",
                'bom_lines': [
                    ("Maida", Decimal('5.00'), u_kg), ("Jaggery", Decimal('6.00'), u_kg),
                    ("Roasted gram (pottukadalai)", Decimal('2.00'), u_kg), ("Ghee", Decimal('1.50'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg), ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
        ]

        created_items = {}
        for prod in finished_products_data:
            item, _ = Item.objects.update_or_create(
                code=prod['code'],
                defaults={
                    'name': prod['name'],
                    'type': 'FINISHED',
                    'product_category': prod['category'],
                    'base_unit': u_pkt,
                    'display_unit': u_pkt,
                    'hsn_code': prod['hsn'],
                    'gst_rate': Decimal('5.00'),
                    'track_batches': True,
                    'shelf_life_days': prod['shelf_life'],
                    'pack_size_value': prod['pack_size'],
                    'pack_size_unit': u_g,
                }
            )
            created_items[prod['code']] = (item, prod['price'])

            # Create or update BOM
            bom, _ = BOM.objects.get_or_create(
                finished_product=item,
                name=f"{prod['name']} Standard Recipe",
                defaults={
                    'expected_yield_packets': prod['yield_pkts'],
                    'variance_tolerance_percent': Decimal('3.00'),
                    'is_active': True,
                    'process_notes': prod['notes'],
                }
            )
            bom.process_notes = prod['notes']
            bom.expected_yield_packets = prod['yield_pkts']
            bom.variance_tolerance_percent = Decimal('3.00')
            bom.is_active = True
            bom.save()

            # Create/update BOM lines
            for mat_name, qty, unit in prod['bom_lines']:
                if mat_name in raw_items:
                    mat_item = raw_items[mat_name][0]
                elif mat_name in pkg_items:
                    mat_item = pkg_items[mat_name][0]
                else:
                    raise ValueError(f"Unknown ingredient item: {mat_name}")

                BOMLine.objects.update_or_create(
                    bom=bom,
                    item=mat_item,
                    defaults={
                        'qty_per_batch': qty,
                        'unit': unit,
                    }
                )

            # Price list line
            PriceListLine.objects.update_or_create(
                price_list=plist,
                item=item,
                defaults={
                    'price': prod['price'],
                    'effective_from': today,
                }
            )

            # Opening stock
            exists = StockMovement.objects.filter(
                item=item,
                movement_type='OPENING',
                source_type='DEMO_CATALOG',
            ).exists()
            if not exists:
                half_shelf = max(1, prod['shelf_life'] // 2)
                post_movement(
                    item=item,
                    qty=prod['stock_pkts'],
                    movement_type='OPENING',
                    source=('DEMO_CATALOG', 'OPENING'),
                    rate=None,
                    batch_no="DEMO-OPEN",
                    expiry_date=today + timedelta(days=half_shelf),
                    user=admin_user,
                    remarks="Demo catalog finished goods opening stock",
                )

        if murukku:
            created_items["FG-MURUKKU-200"] = (murukku, Decimal('50.00'))

        self.stdout.write(self.style.SUCCESS(f"Verified {len(created_items)} finished goods products, BOMs, and prices."))

        # 9. 24 Unique Retailers with Custom Assortments (6 Savoury + 6 Sweets Each) & 8 Distributors
        # Exactly 4 Retailers for each Salesman: A, B, C, D, E, F
        retailer_assortments = {
            # --- Salesman A (Madurai & Dindigul Region) ---
            "Ayyanar Snacks Corner": {
                'city': "Dindigul", 'state': "Tamil Nadu", 'gstin': "33DEMOC0001A1Z1", 'salesman': "salesmanA",
                'theme': "South Indian Traditional",
                'products': [
                    "FG-MURUKKU-200", "FG-KARA-SEV-200", "FG-RIBBON-PAKODA-200", "FG-THATTAI-200", "FG-MIXTURE-200", "FG-OMAPODI-200",
                    "FG-MYSORE-PAK-250", "FG-HALWA-250", "FG-BESAN-LADDU-250", "FG-PALKOVA-250", "FG-ADHIRASAM-300", "FG-BOONDI-LADDU-250",
                ]
            },
            "Pandian Bakery and Sweets": {
                'city': "Thanjavur", 'state': "Tamil Nadu", 'gstin': "33DEMOC0003A1Z3", 'salesman': "salesmanA",
                'theme': "Tea-time Bakery & Crispy Bakes",
                'products': [
                    "FG-CASHEW-PAKODA-200", "FG-ONION-MURUKKU-200", "FG-KARA-BOONDI-200", "FG-RIBBON-PAKODA-200", "FG-SALT-THATTAI-200", "FG-MIXTURE-200",
                    "FG-MILK-CAKE-250", "FG-RAVA-LADDU-250", "FG-CHOCOLATE-PEDA-250", "FG-DRY-FRUIT-BARFI-250", "FG-GULAB-JAMUN-500", "FG-COCONUT-BURFI-250",
                ]
            },
            "Meenakshi Sweets & Savouries": {
                'city': "Madurai", 'state': "Tamil Nadu", 'gstin': "33DEMOC0004A1Z4", 'salesman': "salesmanA",
                'theme': "Temple City Heritage",
                'products': [
                    "FG-SEEVAL-200", "FG-KARA-SEV-200", "FG-BUTTER-MURUKKU-200", "FG-PEPPER-THATTAI-200", "FG-MIXTURE-200", "FG-ROASTED-PEANUTS-200",
                    "FG-PALKOVA-250", "FG-HALWA-250", "FG-MYSORE-PAK-250", "FG-NEI-URUNDAI-250", "FG-MAA-LADDU-250", "FG-BADUSHA-250",
                ]
            },
            "Dindigul Thalappakatti Snacks": {
                'city': "Dindigul", 'state': "Tamil Nadu", 'gstin': "33DEMOC0002A1Z2", 'salesman': "salesmanA",
                'theme': "Spicy Chettinad Crunch",
                'products': [
                    "FG-KAI-MURUKKU-200", "FG-KARA-BOONDI-200", "FG-CURRY-LEAF-MIXTURE-200", "FG-RIBBON-PAKODA-200", "FG-THATTAI-200", "FG-MURUKKU-200",
                    "FG-GHEE-LADDU-250", "FG-ADHIRASAM-300", "FG-KADALAI-MITTAI-250", "FG-INJI-MARAPPA-200", "FG-BESAN-LADDU-250", "FG-BOONDI-LADDU-250",
                ]
            },

            # --- Salesman B (Inter-State: KA, KL, AP) ---
            "Bengaluru Anand Sweets Corner": {
                'city': "Bengaluru", 'state': "Karnataka", 'gstin': "29DEMOC0016B1Z7", 'salesman': "salesmanB",
                'theme': "Karnataka Traditional & Fusion",
                'products': [
                    "FG-KODUBALE-200", "FG-NIPPATTU-200", "FG-BENNE-MURUKKU-200", "FG-CONGRESS-PEANUTS-200", "FG-KARA-SEV-200", "FG-MIXTURE-200",
                    "FG-DHARWAD-PEDA-250", "FG-MYSORE-PAK-250", "FG-KAJU-KATLI-250", "FG-HOLIGE-BOX-250", "FG-BESAN-LADDU-250", "FG-RASGULLA-500",
                ]
            },
            "Malabar Fresh Mart": {
                'city': "Kozhikode", 'state': "Kerala", 'gstin': "32DEMOC0012C1Z3", 'salesman': "salesmanB",
                'theme': "Kerala Hot Chips & Sweets",
                'products': [
                    "FG-BANANA-CHIPS-200", "FG-TAPIOCA-CHIPS-200", "FG-PEPPER-BANANA-CHIPS-200", "FG-BITTERGOURD-CHIPS-200", "FG-MIXTURE-200", "FG-ROASTED-PEANUTS-200",
                    "FG-BANANA-HALWA-250", "FG-COCONUT-BURFI-250", "FG-MILK-PEDA-250", "FG-GHEE-LADDU-250", "FG-MYSORE-PAK-250", "FG-PALKOVA-250",
                ]
            },
            "Andhra Ruchulu Sweets and Hots": {
                'city': "Vijayawada", 'state': "Andhra Pradesh", 'gstin': "37DEMOC0017D1Z8", 'salesman': "salesmanB",
                'theme': "Andhra Spicy Hots & Pure Ghee",
                'products': [
                    "FG-CHEKKALU-200", "FG-JANTHIKALU-200", "FG-PALLI-PAKODA-200", "FG-RIBBON-PAKODA-200", "FG-SPICY-ANDHRA-MIXTURE-200", "FG-KARA-BOONDI-200",
                    "FG-BANDAR-LADDU-250", "FG-KAKINADA-KAJA-250", "FG-BOBBATTU-BOX-250", "FG-PALKOVA-250", "FG-MYSORE-PAK-250", "FG-BADUSHA-250",
                ]
            },
            "Mysuru Royal Sweets & Hots": {
                'city': "Mysuru", 'state': "Karnataka", 'gstin': "29DEMOC0018B1Z9", 'salesman': "salesmanB",
                'theme': "Royal Mysore Mithai & Savouries",
                'products': [
                    "FG-BENNE-MURUKKU-200", "FG-KODUBALE-200", "FG-CONGRESS-PEANUTS-200", "FG-ALOO-BHUJIA-200", "FG-THATTAI-200", "FG-RIBBON-PAKODA-200",
                    "FG-MYSORE-PAK-250", "FG-DHARWAD-PEDA-250", "FG-DRY-FRUIT-BARFI-250", "FG-MILK-CAKE-250", "FG-MOTICHOOR-LADDU-250", "FG-GHEE-LADDU-250",
                ]
            },

            # --- Salesman C (Kongu Region: Coimbatore, Erode, Salem, Tiruppur) ---
            "Vinayaga Departmental Store": {
                'city': "Salem", 'state': "Tamil Nadu", 'gstin': "33DEMOC0019A1Z0", 'salesman': "salesmanC",
                'theme': "Millet & Palm Jaggery Healthy",
                'products': [
                    "FG-ROASTED-PEANUTS-200", "FG-CURRY-LEAF-MIXTURE-200", "FG-RIBBON-PAKODA-200", "FG-MURUKKU-200", "FG-THATTAI-200", "FG-KARA-SEV-200",
                    "FG-KARUPATTI-HALWA-250", "FG-RAGI-LADDU-250", "FG-THINAI-LADDU-250", "FG-ELLU-URUNDAI-200", "FG-GROUNDNUT-CHIKKI-250", "FG-KARUPATTI-MYSORE-PAK-250",
                ]
            },
            "Annapoorna Provision Mart": {
                'city': "Coimbatore", 'state': "Tamil Nadu", 'gstin': "33DEMOC0006A1Z6", 'salesman': "salesmanC",
                'theme': "Kongu Region Traditional",
                'products': [
                    "FG-MURUKKU-200", "FG-THATTAI-200", "FG-OMAPODI-200", "FG-KARA-SEV-200", "FG-RIBBON-PAKODA-200", "FG-MIXTURE-200",
                    "FG-MYSORE-PAK-250", "FG-MAA-LADDU-250", "FG-KARUPATTI-HALWA-250", "FG-BESAN-LADDU-250", "FG-PALKOVA-250", "FG-RAVA-LADDU-250",
                ]
            },
            "Erode Sastha Sweets & Namkeen": {
                'city': "Erode", 'state': "Tamil Nadu", 'gstin': "33DEMOC0020A1Z1", 'salesman': "salesmanC",
                'theme': "Turmeric City Spiced Savouries",
                'products': [
                    "FG-KARA-BOONDI-200", "FG-SEEVAL-200", "FG-PEPPER-THATTAI-200", "FG-BUTTER-MURUKKU-200", "FG-MIXTURE-200", "FG-CASHEW-PAKODA-200",
                    "FG-BADUSHA-250", "FG-BOONDI-LADDU-250", "FG-COCONUT-BURFI-250", "FG-GULAB-JAMUN-500", "FG-MYSORE-PAK-250", "FG-HALWA-250",
                ]
            },
            "Tiruppur Kumaran Snacks": {
                'city': "Tiruppur", 'state': "Tamil Nadu", 'gstin': "33DEMOC0021A1Z2", 'salesman': "salesmanC",
                'theme': "Textile Hub Evening Crunch",
                'products': [
                    "FG-ONION-MURUKKU-200", "FG-SALT-THATTAI-200", "FG-RIBBON-PAKODA-200", "FG-KARA-SEV-200", "FG-TAPIOCA-CHIPS-200", "FG-ROASTED-PEANUTS-200",
                    "FG-KADALAI-MITTAI-250", "FG-ELLU-URUNDAI-200", "FG-NEI-URUNDAI-250", "FG-MOTICHOOR-LADDU-250", "FG-PALKOVA-250", "FG-BESAN-LADDU-250",
                ]
            },

            # --- Salesman D (Chennai Metro & Northern Coastal) ---
            "Mylapore Sweets Emporium": {
                'city': "Chennai", 'state': "Tamil Nadu", 'gstin': "33DEMOC0009A1Z9", 'salesman': "salesmanD",
                'theme': "Temple Heritage & Traditional",
                'products': [
                    "FG-KAI-MURUKKU-200", "FG-BUTTER-MURUKKU-200", "FG-PEPPER-THATTAI-200", "FG-SEEVAL-200", "FG-KARA-SEV-200", "FG-THATTAI-200",
                    "FG-NEI-URUNDAI-250", "FG-MAA-LADDU-250", "FG-INJI-MARAPPA-200", "FG-KADALAI-MITTAI-250", "FG-KAMARKAT-200", "FG-ADHIRASAM-300",
                ]
            },
            "Marina Fresh Mart": {
                'city': "Chennai", 'state': "Tamil Nadu", 'gstin': "33DEMOC0008A1Z8", 'salesman': "salesmanD",
                'theme': "Coastal Evening Crunch",
                'products': [
                    "FG-TAPIOCA-CHIPS-200", "FG-BANANA-CHIPS-200", "FG-KARA-BOONDI-200", "FG-RIBBON-PAKODA-200", "FG-MIXTURE-200", "FG-ROASTED-PEANUTS-200",
                    "FG-ADHIRASAM-300", "FG-KADALAI-MITTAI-250", "FG-GULAB-JAMUN-500", "FG-MYSORE-PAK-250", "FG-MOTICHOOR-LADDU-250", "FG-COCONUT-BURFI-250",
                ]
            },
            "Kanchipuram Heritage Sweets": {
                'city': "Kanchipuram", 'state': "Tamil Nadu", 'gstin': "33DEMOC0022A1Z3", 'salesman': "salesmanD",
                'theme': "Silk City Festive Mithai",
                'products': [
                    "FG-MURUKKU-200", "FG-KAI-MURUKKU-200", "FG-PEPPER-THATTAI-200", "FG-CASHEW-PAKODA-200", "FG-OMAPODI-200", "FG-RIBBON-PAKODA-200",
                    "FG-KAJU-KATLI-250", "FG-GHEE-LADDU-250", "FG-BADUSHA-250", "FG-MYSORE-PAK-250", "FG-PALKOVA-250", "FG-RAVA-LADDU-250",
                ]
            },
            "Tambaram Murukku Center": {
                'city': "Chengalpattu", 'state': "Tamil Nadu", 'gstin': "33DEMOC0023A1Z4", 'salesman': "salesmanD",
                'theme': "Suburban Crispy Bakes",
                'products': [
                    "FG-BUTTER-MURUKKU-200", "FG-SALT-THATTAI-200", "FG-ONION-MURUKKU-200", "FG-KARA-BOONDI-200", "FG-MIXTURE-200", "FG-KARA-SEV-200",
                    "FG-MILK-CAKE-250", "FG-CHOCOLATE-PEDA-250", "FG-DRY-FRUIT-BARFI-250", "FG-BESAN-LADDU-250", "FG-BOONDI-LADDU-250", "FG-HALWA-250",
                ]
            },

            # --- Salesman E (Central Tamil Nadu & Cauvery Delta) ---
            "Delhi Mithai House": {
                'city': "Tiruchirappalli", 'state': "Tamil Nadu", 'gstin': "33DEMOC0015A1Z6", 'salesman': "salesmanE",
                'theme': "North Indian Sweets & Namkeen",
                'products': [
                    "FG-BIKANERI-BHUJIA-200", "FG-SAMOSA-CRISPS-200", "FG-MASALA-KAJU-200", "FG-METHI-MATHRI-200", "FG-ALOO-BHUJIA-200", "FG-NAVRATAN-MIXTURE-200",
                    "FG-KAJU-KATLI-250", "FG-GULAB-JAMUN-500", "FG-RASGULLA-500", "FG-SOAN-PAPDI-250", "FG-MOTICHOOR-LADDU-250", "FG-BADUSHA-250",
                ]
            },
            "Kaveri Sweets and Snacks": {
                'city': "Tiruchirappalli", 'state': "Tamil Nadu", 'gstin': "33DEMOC0005A1Z5", 'salesman': "salesmanE",
                'theme': "Festival & Premium Gifting",
                'products': [
                    "FG-CASHEW-PAKODA-200", "FG-KAI-MURUKKU-200", "FG-MIXTURE-200", "FG-BUTTER-MURUKKU-200", "FG-KARA-SEV-200", "FG-THATTAI-200",
                    "FG-KAJU-KATLI-250", "FG-MYSORE-PAK-250", "FG-BADUSHA-250", "FG-HALWA-250", "FG-MOTICHOOR-LADDU-250", "FG-PALKOVA-250",
                ]
            },
            "Kumbakonam Degree Coffee & Sweets": {
                'city': "Kumbakonam", 'state': "Tamil Nadu", 'gstin': "33DEMOC0024A1Z5", 'salesman': "salesmanE",
                'theme': "Cauvery Delta Ghee Sweets",
                'products': [
                    "FG-MURUKKU-200", "FG-RIBBON-PAKODA-200", "FG-SEEVAL-200", "FG-OMAPODI-200", "FG-CURRY-LEAF-MIXTURE-200", "FG-ROASTED-PEANUTS-200",
                    "FG-PALKOVA-250", "FG-HALWA-250", "FG-ADHIRASAM-300", "FG-MAA-LADDU-250", "FG-NEI-URUNDAI-250", "FG-MYSORE-PAK-250",
                ]
            },
            "Karur Amaravathi Snacks & Sweets": {
                'city': "Karur", 'state': "Tamil Nadu", 'gstin': "33DEMOC0025A1Z6", 'salesman': "salesmanE",
                'theme': "Riverside Tea & Bakes",
                'products': [
                    "FG-THATTAI-200", "FG-SALT-THATTAI-200", "FG-KARA-BOONDI-200", "FG-ONION-MURUKKU-200", "FG-MIXTURE-200", "FG-KARA-SEV-200",
                    "FG-BOONDI-LADDU-250", "FG-BESAN-LADDU-250", "FG-COCONUT-BURFI-250", "FG-RAVA-LADDU-250", "FG-MILK-PEDA-250", "FG-BADUSHA-250",
                ]
            },

            # --- Salesman F (Southern Coast & Heritage) ---
            "Thenral Super Market": {
                'city': "Tirunelveli", 'state': "Tamil Nadu", 'gstin': "33DEMOC0026A1Z7", 'salesman': "salesmanF",
                'theme': "Family Pack Daily Essentials",
                'products': [
                    "FG-MIXTURE-200", "FG-KARA-SEV-200", "FG-BANANA-CHIPS-200", "FG-THATTAI-200", "FG-MURUKKU-200", "FG-RIBBON-PAKODA-200",
                    "FG-HALWA-250", "FG-PALKOVA-250", "FG-MYSORE-PAK-250", "FG-BESAN-LADDU-250", "FG-BADUSHA-250", "FG-GULAB-JAMUN-500",
                ]
            },
            "Nellai Krishna Sweets & Snacks": {
                'city': "Tirunelveli", 'state': "Tamil Nadu", 'gstin': "33DEMOC0027A1Z8", 'salesman': "salesmanF",
                'theme': "Halwa & South Savouries Hub",
                'products': [
                    "FG-SEEVAL-200", "FG-KARA-SEV-200", "FG-KAI-MURUKKU-200", "FG-PEPPER-BANANA-CHIPS-200", "FG-CASHEW-PAKODA-200", "FG-MIXTURE-200",
                    "FG-HALWA-250", "FG-KARUPATTI-HALWA-250", "FG-GHEE-LADDU-250", "FG-PALKOVA-250", "FG-NEI-URUNDAI-250", "FG-MYSORE-PAK-250",
                ]
            },
            "Nagercoil Nendran Chips Corner": {
                'city': "Nagercoil", 'state': "Tamil Nadu", 'gstin': "33DEMOC0028A1Z9", 'salesman': "salesmanF",
                'theme': "Pure Coconut Oil Banana Chips",
                'products': [
                    "FG-BANANA-CHIPS-200", "FG-PEPPER-BANANA-CHIPS-200", "FG-TAPIOCA-CHIPS-200", "FG-BITTERGOURD-CHIPS-200", "FG-CURRY-LEAF-MIXTURE-200", "FG-ROASTED-PEANUTS-200",
                    "FG-BANANA-HALWA-250", "FG-KADALAI-MITTAI-250", "FG-GROUNDNUT-CHIKKI-250", "FG-KAMARKAT-200", "FG-COCONUT-BURFI-250", "FG-ADHIRASAM-300",
                ]
            },
            "Pearl City Sweets & Savouries": {
                'city': "Thoothukudi", 'state': "Tamil Nadu", 'gstin': "33DEMOC0029A1Z0", 'salesman': "salesmanF",
                'theme': "Coastal Salted & Crispy Treats",
                'products': [
                    "FG-SALT-THATTAI-200", "FG-PEPPER-THATTAI-200", "FG-ONION-MURUKKU-200", "FG-BUTTER-MURUKKU-200", "FG-KARA-BOONDI-200", "FG-SEEVAL-200",
                    "FG-KARUPATTI-MYSORE-PAK-250", "FG-INJI-MARAPPA-200", "FG-ELLU-URUNDAI-200", "FG-THINAI-LADDU-250", "FG-RAGI-LADDU-250", "FG-MILK-CAKE-250",
                ]
            },
        }

        # Create/Update 24 Retailers
        phone_counter = 10
        for r_name, r_info in retailer_assortments.items():
            phone_counter += 1
            cust, _ = Customer.objects.update_or_create(
                name=r_name,
                defaults={
                    'city': r_info['city'],
                    'state': r_info['state'],
                    'type': "RETAILER",
                    'store_theme': r_info['theme'],
                    'gstin': r_info['gstin'],
                    'phone': f"98765432{phone_counter:02d}",
                    'address': f"Main Bazaar, {r_info['city']}, {r_info['state']}",
                    'assigned_salesman': salesmen.get(r_info['salesman']),
                }
            )
            # Map the exact 12 products
            matched_items = [created_items[code][0] for code in r_info['products'] if code in created_items]
            cust.allowed_products.set(matched_items)

        # Set allowed_products for benchmark Retailer A if present (6 savouries + 6 sweets)
        retailer_a = Customer.objects.filter(name="Retailer A").first()
        if retailer_a:
            retailer_a_codes = [
                "FG-MURUKKU-200", "FG-KARA-SEV-200", "FG-RIBBON-PAKODA-200", "FG-THATTAI-200", "FG-MIXTURE-200", "FG-OMAPODI-200",
                "FG-MYSORE-PAK-250", "FG-HALWA-250", "FG-PALKOVA-250", "FG-BESAN-LADDU-250", "FG-ADHIRASAM-300", "FG-BADUSHA-250",
            ]
            retailer_a.allowed_products.set([created_items[code][0] for code in retailer_a_codes if code in created_items])
            if not retailer_a.store_theme:
                retailer_a.store_theme = "Madurai Traditional Snacks"
                retailer_a.save(update_fields=['store_theme'])

        # 10. Distributors (Strict 12-Product Assortment: 6 Savoury + 6 Sweet Each)
        distributor_data = [
            (
                "Southern Star Agencies", "Madurai", "Tamil Nadu", "33DEMOC0030A1Z1", "salesmanA",
                "Madurai Wholesale Express & Traditional Assortment",
                [
                    "FG-MURUKKU-200", "FG-BUTTER-MURUKKU-200", "FG-KARA-SEV-200", "FG-RIBBON-PAKODA-200", "FG-THATTAI-200", "FG-MIXTURE-200",
                    "FG-MYSORE-PAK-250", "FG-HALWA-250", "FG-PALKOVA-250", "FG-BESAN-LADDU-250", "FG-BADUSHA-250", "FG-BOONDI-LADDU-250",
                ]
            ),
            (
                "Namma Bazaar Distributors", "Bengaluru", "Karnataka", "29DEMOC0011B1Z2", "salesmanB",
                "Bengaluru Metro Distribution",
                [
                    "FG-BENNE-MURUKKU-200", "FG-KODUBALE-200", "FG-NIPPATTU-200", "FG-CONGRESS-PEANUTS-200", "FG-KARA-BOONDI-200", "FG-ALOO-BHUJIA-200",
                    "FG-DHARWAD-PEDA-250", "FG-MYSORE-PAK-250", "FG-HOLIGE-BOX-250", "FG-KAJU-KATLI-250", "FG-MILK-PEDA-250", "FG-DRY-FRUIT-BARFI-250",
                ]
            ),
            (
                "Backwater Foods Agency", "Kochi", "Kerala", "32DEMOC0013C1Z4", "salesmanB",
                "Kerala Coast Wholesale Snacks",
                [
                    "FG-BANANA-CHIPS-200", "FG-PEPPER-BANANA-CHIPS-200", "FG-TAPIOCA-CHIPS-200", "FG-BITTERGOURD-CHIPS-200", "FG-ROASTED-PEANUTS-200", "FG-MIXTURE-200",
                    "FG-BANANA-HALWA-250", "FG-HALWA-250", "FG-INJI-MARAPPA-200", "FG-KADALAI-MITTAI-250", "FG-ELLU-URUNDAI-200", "FG-NEI-URUNDAI-250",
                ]
            ),
            (
                "Sri Venkateswara Traders", "Vijayawada", "Andhra Pradesh", "37DEMOC0014D1Z5", "salesmanB",
                "Andhra Hot & Traditional Sweets",
                [
                    "FG-CHEKKALU-200", "FG-JANTHIKALU-200", "FG-SPICY-ANDHRA-MIXTURE-200", "FG-PALLI-PAKODA-200", "FG-KARA-BOONDI-200", "FG-MURUKKU-200",
                    "FG-BANDAR-LADDU-250", "FG-KAKINADA-KAJA-250", "FG-BOBBATTU-BOX-250", "FG-MYSORE-PAK-250", "FG-KAJU-KATLI-250", "FG-BESAN-LADDU-250",
                ]
            ),
            (
                "Kongu Foods Distributors", "Coimbatore", "Tamil Nadu", "33DEMOC0007A1Z7", "salesmanC",
                "Kongu Region Wholesale Distribution",
                [
                    "FG-MURUKKU-200", "FG-THATTAI-200", "FG-KARA-SEV-200", "FG-RIBBON-PAKODA-200", "FG-SEEVAL-200", "FG-CURRY-LEAF-MIXTURE-200",
                    "FG-MYSORE-PAK-250", "FG-KARUPATTI-HALWA-250", "FG-MAA-LADDU-250", "FG-PALKOVA-250", "FG-RAGI-LADDU-250", "FG-GROUNDNUT-CHIKKI-250",
                ]
            ),
            (
                "Sri Velan Traders", "Chennai", "Tamil Nadu", "33DEMOC0010A1Z1", "salesmanD",
                "Chennai Wholesale Snacks & Mithai",
                [
                    "FG-KAI-MURUKKU-200", "FG-BUTTER-MURUKKU-200", "FG-PEPPER-THATTAI-200", "FG-CASHEW-PAKODA-200", "FG-MIXTURE-200", "FG-OMAPODI-200",
                    "FG-KAJU-KATLI-250", "FG-GHEE-LADDU-250", "FG-ADHIRASAM-300", "FG-BADUSHA-250", "FG-MYSORE-PAK-250", "FG-MOTICHOOR-LADDU-250",
                ]
            ),
            (
                "Cauvery Wholesale Agencies", "Tiruchirappalli", "Tamil Nadu", "33DEMOC0031A1Z2", "salesmanE",
                "Cauvery Delta Wholesale Hub",
                [
                    "FG-MURUKKU-200", "FG-ONION-MURUKKU-200", "FG-SALT-THATTAI-200", "FG-KARA-BOONDI-200", "FG-RIBBON-PAKODA-200", "FG-SAMOSA-CRISPS-200",
                    "FG-KAJU-KATLI-250", "FG-SOAN-PAPDI-250", "FG-GULAB-JAMUN-500", "FG-RASGULLA-500", "FG-BOONDI-LADDU-250", "FG-MYSORE-PAK-250",
                ]
            ),
            (
                "Nellai Delta Distributors", "Tirunelveli", "Tamil Nadu", "33DEMOC0032A1Z3", "salesmanF",
                "Southern Heritage Wholesale",
                [
                    "FG-SEEVAL-200", "FG-PEPPER-THATTAI-200", "FG-KARA-SEV-200", "FG-BANANA-CHIPS-200", "FG-CURRY-LEAF-MIXTURE-200", "FG-MURUKKU-200",
                    "FG-HALWA-250", "FG-KARUPATTI-HALWA-250", "FG-KARUPATTI-MYSORE-PAK-250", "FG-THINAI-LADDU-250", "FG-INJI-MARAPPA-200", "FG-KADALAI-MITTAI-250",
                ]
            ),
        ]

        distributors = []
        for d_name, d_city, d_state, d_gstin, sm_code, d_theme, d_prods in distributor_data:
            phone_counter += 1
            cust, _ = Customer.objects.update_or_create(
                name=d_name,
                defaults={
                    'city': d_city,
                    'state': d_state,
                    'type': "DISTRIBUTOR",
                    'store_theme': d_theme,
                    'gstin': d_gstin,
                    'phone': f"98765432{phone_counter:02d}",
                    'address': f"Wholesale Market, {d_city}, {d_state}",
                    'assigned_salesman': salesmen.get(sm_code),
                }
            )
            matched_items = [created_items[code][0] for code in d_prods if code in created_items]
            cust.allowed_products.set(matched_items)
            distributors.append(cust)

        # Set allowed_products for benchmark Distributor B if present (6 savouries + 6 sweets)
        distributor_b = Customer.objects.filter(name="Distributor B").first()
        if distributor_b:
            dist_b_codes = [
                "FG-MURUKKU-200", "FG-KODUBALE-200", "FG-NIPPATTU-200", "FG-BENNE-MURUKKU-200", "FG-CONGRESS-PEANUTS-200", "FG-MIXTURE-200",
                "FG-MYSORE-PAK-250", "FG-DHARWAD-PEDA-250", "FG-KAJU-KATLI-250", "FG-HOLIGE-BOX-250", "FG-BESAN-LADDU-250", "FG-BOONDI-LADDU-250",
            ]
            distributor_b.allowed_products.set([created_items[code][0] for code in dist_b_codes if code in created_items])
            if not distributor_b.store_theme:
                distributor_b.store_theme = "Karnataka Wholesale Distribution"
                distributor_b.save(update_fields=['store_theme'])
            distributors.append(distributor_b)

        # 11. CustomerPrice discount matrix: 6% discount for all distributors on new finished items
        discount_factor = Decimal('0.94')
        new_items_to_discount = [tup[0] for code, tup in created_items.items() if code != "FG-MURUKKU-200"]

        for dist in distributors:
            for itm in new_items_to_discount:
                line = PriceListLine.objects.filter(price_list=plist, item=itm).first()
                if line:
                    disc_price = (line.price * discount_factor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                    CustomerPrice.objects.update_or_create(
                        customer=dist,
                        item=itm,
                        effective_from=today,
                        defaults={'price': disc_price}
                    )

        self.stdout.write(self.style.SUCCESS(f"Verified 24 Retailers with custom 6+6 assortments & 8 Distributors."))
        self.stdout.write(self.style.SUCCESS("Demo catalog seeding completed successfully."))
