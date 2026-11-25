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
    help = "Seeds the rich demo catalog (12 products, recipes, 17 customers, suppliers, opening stock) without touching benchmark data."

    def handle(self, *args, **options):
        self.stdout.write("Seeding StockFlow Demo Catalog...")

        # 1. Ensure demo users and groups exist
        call_command('create_demo_users')
        User = get_user_model()
        salesman_grp, _ = Group.objects.get_or_create(name='Salesman')

        salesmen = {}
        for sm_code in ['salesmanA', 'salesmanB', 'salesmanC', 'salesmanD', 'salesmanE']:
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
                    'address': f"Industrial Estate, {s_city}, {s_state} - Dummy demo data",
                }
            )
            suppliers[s_name] = supp
        self.stdout.write(self.style.SUCCESS(f"Verified {len(suppliers)} suppliers."))

        # 5. Raw Materials (Step 2)
        raw_materials_data = [
            # name, unit, rate, opening_qty, reorder_level, preferred_supplier_name, code
            ("Besan (gram flour)", u_kg, Decimal('85.00'), Decimal('150.00'), Decimal('40.00'), "Sri Lakshmi Flour Mills", "RM-BESAN"),
            ("Rice flour", u_kg, Decimal('55.00'), Decimal('200.00'), Decimal('60.00'), "Sri Lakshmi Flour Mills", "RM-RICE-FLOUR"),
            ("Maida", u_kg, Decimal('46.00'), Decimal('40.00'), Decimal('15.00'), "Sri Lakshmi Flour Mills", "RM-MAIDA"),
            ("Urad dal flour", u_kg, Decimal('120.00'), Decimal('30.00'), Decimal('10.00'), "Sri Lakshmi Flour Mills", "RM-URAD-FLOUR"),
            ("Roasted gram (pottukadalai)", u_kg, Decimal('110.00'), Decimal('40.00'), Decimal('12.00'), "Villupuram Groundnut Traders", "RM-ROASTED-GRAM"),
            ("Groundnuts", u_kg, Decimal('140.00'), Decimal('40.00'), Decimal('12.00'), "Villupuram Groundnut Traders", "RM-GROUNDNUTS"),
            ("Poha (aval)", u_kg, Decimal('60.00'), Decimal('30.00'), Decimal('10.00'), "Sri Lakshmi Flour Mills", "RM-POHA"),
            ("Curry leaves", u_kg, Decimal('80.00'), Decimal('5.00'), Decimal('2.00'), "Spice Garden Traders", "RM-CURRY-LEAVES"),
            ("Raw banana (nendran)", u_kg, Decimal('35.00'), Decimal('400.00'), Decimal('120.00'), "Nendran Farms Collective", "RM-RAW-BANANA"),
            ("Tapioca (cassava)", u_kg, Decimal('28.00'), Decimal('350.00'), Decimal('100.00'), "Salem Tapioca Growers", "RM-TAPIOCA"),
            ("Sunflower oil", u_l, Decimal('130.00'), Decimal('200.00'), Decimal('60.00'), "Kongu Oil Traders", "RM-SUNFLOWER-OIL"),
            ("Coconut oil", u_l, Decimal('210.00'), Decimal('120.00'), Decimal('40.00'), "Coastal Coconut Oils", "RM-COCONUT-OIL"),
            ("Sugar", u_kg, Decimal('44.00'), Decimal('300.00'), Decimal('80.00'), "Thanjavur Sugar Depot", "RM-SUGAR"),
            ("Jaggery", u_kg, Decimal('70.00'), Decimal('80.00'), Decimal('25.00'), "Thanjavur Sugar Depot", "RM-JAGGERY"),
            ("Ghee", u_kg, Decimal('560.00'), Decimal('120.00'), Decimal('35.00'), "Cauvery Dairy Supplies", "RM-GHEE"),
            ("Milk (full cream)", u_l, Decimal('56.00'), Decimal('400.00'), Decimal('120.00'), "Cauvery Dairy Supplies", "RM-MILK"),
            ("Milk powder", u_kg, Decimal('380.00'), Decimal('40.00'), Decimal('12.00'), "Cauvery Dairy Supplies", "RM-MILK-POWDER"),
            ("Samba wheat", u_kg, Decimal('48.00'), Decimal('60.00'), Decimal('20.00'), "Sri Lakshmi Flour Mills", "RM-SAMBA-WHEAT"),
            ("Cashew nuts", u_kg, Decimal('800.00'), Decimal('15.00'), Decimal('5.00'), "Mangalore Cashew House", "RM-CASHEW-NUTS"),
            ("Cardamom (elaichi)", u_kg, Decimal('2200.00'), Decimal('2.00'), Decimal('0.50'), "Spice Garden Traders", "RM-CARDAMOM"),
            ("Salt", u_kg, Decimal('22.00'), Decimal('60.00'), Decimal('15.00'), "Spice Garden Traders", "RM-SALT"),
            ("Red chilli powder", u_kg, Decimal('260.00'), Decimal('15.00'), Decimal('5.00'), "Spice Garden Traders", "RM-CHILLI-POWDER"),
            ("Turmeric powder", u_kg, Decimal('180.00'), Decimal('5.00'), Decimal('1.50'), "Spice Garden Traders", "RM-TURMERIC-POWDER"),
            ("Baking soda", u_kg, Decimal('60.00'), Decimal('3.00'), Decimal('1.00'), "Spice Garden Traders", "RM-BAKING-SODA"),
        ]

        raw_items = {}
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
                    'reorder_level': base_reorder,
                    'preferred_supplier': suppliers.get(supp_name),
                    'track_batches': True,
                }
            )
            raw_items[r_name] = (item, r_stock * multiplier, r_rate / multiplier)

        # 6. Packaging Materials (Step 2)
        packaging_data = [
            ("Pouch 200 g printed (snacks)", Decimal('2.80'), Decimal('1500.00'), Decimal('400.00'), "Pack-Right Packaging", "PM-POUCH-200-PRINTED"),
            ("Sweet box 250 g", Decimal('9.00'), Decimal('600.00'), Decimal('150.00'), "Pack-Right Packaging", "PM-SWEET-BOX-250"),
            ("Sweet tin 500 g", Decimal('14.00'), Decimal('200.00'), Decimal('60.00'), "Pack-Right Packaging", "PM-SWEET-TIN-500"),
            ("Adhirasam box 300 g", Decimal('10.00'), Decimal('150.00'), Decimal('50.00'), "Pack-Right Packaging", "PM-ADHIRASAM-BOX-300"),
            ("Master carton (20 pouches)", Decimal('16.00'), Decimal('150.00'), Decimal('40.00'), "Sivakasi Cartons and Labels", "PM-MASTER-CARTON-20-POUCHES"),
            ("Master carton (20 boxes)", Decimal('22.00'), Decimal('100.00'), Decimal('30.00'), "Sivakasi Cartons and Labels", "PM-MASTER-CARTON-20-BOXES"),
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
                    'reorder_level': p_reorder,
                    'preferred_supplier': suppliers.get(supp_name),
                    'track_batches': True,
                }
            )
            pkg_items[p_name] = (item, p_stock, p_rate)

        # Post opening movements for raw and packaging materials
        all_materials = list(raw_items.values()) + list(pkg_items.values())
        for itm, base_qty, unit_rate in all_materials:
            exists = StockMovement.objects.filter(
                item=itm,
                movement_type='OPENING',
                source_type='DEMO_CATALOG',
            ).exists()
            if not exists:
                post_movement(
                    item=itm,
                    qty=base_qty,
                    movement_type='OPENING',
                    source=('DEMO_CATALOG', 'OPENING'),
                    rate=unit_rate,
                    user=admin_user,
                    remarks="Demo catalog opening stock",
                )

        self.stdout.write(self.style.SUCCESS("Raw and packaging materials & opening stock verified."))

        # 7. Price List Header
        plist, _ = PriceList.objects.get_or_create(
            name="Standard Retail Price List",
            defaults={'is_active': True}
        )

        # 8. Finished Products & BOMs (Step 3)
        today = timezone.now().date()
        finished_products_data = [
            # Savoury
            {
                'name': "Mixture 200 g",
                'code': "FG-MIXTURE-200",
                'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('150.00'),
                'price': Decimal('45.00'),
                'shelf_life': 60,
                'hsn': "2106",
                'category': "SAVOURY",
                'stock_pkts': Decimal('100.00'),
                'notes': "Fry sev from besan and rice flour dough, fry groundnuts, roasted gram, poha and curry leaves, mix with salt and chilli powder.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('8.00'), u_kg),
                    ("Rice flour", Decimal('4.00'), u_kg),
                    ("Groundnuts", Decimal('3.00'), u_kg),
                    ("Roasted gram (pottukadalai)", Decimal('2.50'), u_kg),
                    ("Poha (aval)", Decimal('3.00'), u_kg),
                    ("Curry leaves", Decimal('0.30'), u_kg),
                    ("Salt", Decimal('0.60'), u_kg),
                    ("Red chilli powder", Decimal('0.50'), u_kg),
                    ("Sunflower oil", Decimal('10.00'), u_l),
                    ("Pouch 200 g printed (snacks)", Decimal('150.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('8.00'), u_pc),
                ]
            },
            {
                'name': "Banana Chips 200 g",
                'code': "FG-BANANA-CHIPS-200",
                'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'),
                'price': Decimal('70.00'),
                'shelf_life': 45,
                'hsn': "2008",
                'category': "SAVOURY",
                'stock_pkts': Decimal('100.00'),
                'notes': "Slice raw banana thin, fry in coconut oil, sprinkle salt and turmeric water.",
                'bom_lines': [
                    ("Raw banana (nendran)", Decimal('70.00'), u_kg),
                    ("Coconut oil", Decimal('10.00'), u_l),
                    ("Salt", Decimal('0.60'), u_kg),
                    ("Turmeric powder", Decimal('0.10'), u_kg),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Tapioca Chips 200 g",
                'code': "FG-TAPIOCA-CHIPS-200",
                'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'),
                'price': Decimal('45.00'),
                'shelf_life': 45,
                'hsn': "2008",
                'category': "SAVOURY",
                'stock_pkts': Decimal('100.00'),
                'notes': "Slice tapioca, fry crisp, toss with salt and chilli.",
                'bom_lines': [
                    ("Tapioca (cassava)", Decimal('55.00'), u_kg),
                    ("Sunflower oil", Decimal('9.00'), u_l),
                    ("Salt", Decimal('0.50'), u_kg),
                    ("Red chilli powder", Decimal('0.30'), u_kg),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Thattai 200 g",
                'code': "FG-THATTAI-200",
                'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'),
                'price': Decimal('40.00'),
                'shelf_life': 60,
                'hsn': "2106",
                'category': "SAVOURY",
                'stock_pkts': Decimal('100.00'),
                'notes': "Make a dough, flatten into discs, deep fry until crisp.",
                'bom_lines': [
                    ("Rice flour", Decimal('12.00'), u_kg),
                    ("Urad dal flour", Decimal('1.50'), u_kg),
                    ("Roasted gram (pottukadalai)", Decimal('1.00'), u_kg),
                    ("Sunflower oil", Decimal('7.00'), u_l),
                    ("Salt", Decimal('0.40'), u_kg),
                    ("Red chilli powder", Decimal('0.20'), u_kg),
                    ("Curry leaves", Decimal('0.20'), u_kg),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            {
                'name': "Ribbon Pakoda 200 g",
                'code': "FG-RIBBON-PAKODA-200",
                'pack_size': Decimal('200.00'),
                'yield_pkts': Decimal('100.00'),
                'price': Decimal('45.00'),
                'shelf_life': 60,
                'hsn': "2106",
                'category': "SAVOURY",
                'stock_pkts': Decimal('100.00'),
                'notes': "Press dough through a ribbon plate into hot oil and fry until golden.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('8.00'), u_kg),
                    ("Rice flour", Decimal('6.00'), u_kg),
                    ("Sunflower oil", Decimal('8.00'), u_l),
                    ("Salt", Decimal('0.40'), u_kg),
                    ("Red chilli powder", Decimal('0.40'), u_kg),
                    ("Pouch 200 g printed (snacks)", Decimal('100.00'), u_pc),
                    ("Master carton (20 pouches)", Decimal('5.00'), u_pc),
                ]
            },
            # Sweets
            {
                'name': "Gulab Jamun 500 g",
                'code': "FG-GULAB-JAMUN-500",
                'pack_size': Decimal('500.00'),
                'yield_pkts': Decimal('60.00'),
                'price': Decimal('150.00'),
                'shelf_life': 15,
                'hsn': "2106",
                'category': "SWEET",
                'stock_pkts': Decimal('40.00'),
                'notes': "Make a dough, shape small balls, fry in ghee, soak in cardamom sugar syrup.",
                'bom_lines': [
                    ("Milk powder", Decimal('5.00'), u_kg),
                    ("Maida", Decimal('1.00'), u_kg),
                    ("Ghee", Decimal('2.00'), u_kg),
                    ("Sugar", Decimal('12.00'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.05'), u_kg),
                    ("Baking soda", Decimal('0.03'), u_kg),
                    ("Sweet tin 500 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Palkova (Milk Sweet) 250 g",
                'code': "FG-PALKOVA-250",
                'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('80.00'),
                'price': Decimal('130.00'),
                'shelf_life': 7,
                'hsn': "2106",
                'category': "SWEET",
                'stock_pkts': Decimal('40.00'),
                'notes': "Reduce milk slowly with sugar until thick, finish with ghee and cardamom.",
                'bom_lines': [
                    ("Milk (full cream)", Decimal('90.00'), u_l),
                    ("Sugar", Decimal('8.00'), u_kg),
                    ("Ghee", Decimal('0.80'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.04'), u_kg),
                    ("Sweet box 250 g", Decimal('80.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Ghee Mysore Pak 250 g",
                'code': "FG-MYSORE-PAK-250",
                'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('80.00'),
                'price': Decimal('140.00'),
                'shelf_life': 20,
                'hsn': "2106",
                'category': "SWEET",
                'stock_pkts': Decimal('40.00'),
                'notes': "Cook besan in hot ghee with sugar syrup, set in trays and cut.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('6.00'), u_kg),
                    ("Sugar", Decimal('8.00'), u_kg),
                    ("Ghee", Decimal('7.00'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg),
                    ("Sweet box 250 g", Decimal('80.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('4.00'), u_pc),
                ]
            },
            {
                'name': "Besan Laddu 250 g",
                'code': "FG-BESAN-LADDU-250",
                'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('60.00'),
                'price': Decimal('120.00'),
                'shelf_life': 20,
                'hsn': "2106",
                'category': "SWEET",
                'stock_pkts': Decimal('40.00'),
                'notes': "Roast besan in ghee, mix powdered sugar, cashew and cardamom, shape laddus.",
                'bom_lines': [
                    ("Besan (gram flour)", Decimal('6.00'), u_kg),
                    ("Sugar", Decimal('5.00'), u_kg),
                    ("Ghee", Decimal('4.00'), u_kg),
                    ("Cashew nuts", Decimal('0.50'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg),
                    ("Sweet box 250 g", Decimal('60.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Adhirasam 300 g",
                'code': "FG-ADHIRASAM-300",
                'pack_size': Decimal('300.00'),
                'yield_pkts': Decimal('50.00'),
                'price': Decimal('90.00'),
                'shelf_life': 15,
                'hsn': "2106",
                'category': "SWEET",
                'stock_pkts': Decimal('40.00'),
                'notes': "Mix rice flour with jaggery syrup, rest the dough, shape discs and deep fry.",
                'bom_lines': [
                    ("Rice flour", Decimal('6.00'), u_kg),
                    ("Jaggery", Decimal('6.00'), u_kg),
                    ("Sunflower oil", Decimal('6.00'), u_l),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg),
                    ("Adhirasam box 300 g", Decimal('50.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('3.00'), u_pc),
                ]
            },
            {
                'name': "Tirunelveli-style Halwa 250 g",
                'code': "FG-HALWA-250",
                'pack_size': Decimal('250.00'),
                'yield_pkts': Decimal('80.00'),
                'price': Decimal('110.00'),
                'shelf_life': 20,
                'hsn': "2106",
                'category': "SWEET",
                'stock_pkts': Decimal('40.00'),
                'notes': "Extract wheat milk, cook with sugar and ghee until glossy, add cashew and cardamom.",
                'bom_lines': [
                    ("Samba wheat", Decimal('7.00'), u_kg),
                    ("Sugar", Decimal('9.00'), u_kg),
                    ("Ghee", Decimal('6.00'), u_kg),
                    ("Cashew nuts", Decimal('0.40'), u_kg),
                    ("Cardamom (elaichi)", Decimal('0.03'), u_kg),
                    ("Sweet box 250 g", Decimal('80.00'), u_pc),
                    ("Master carton (20 boxes)", Decimal('4.00'), u_pc),
                ]
            },
        ]

        new_finished_items = []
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
            new_finished_items.append((item, prod['price']))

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

        self.stdout.write(self.style.SUCCESS(f"Verified {len(finished_products_data)} new finished products, BOMs, and price list lines."))

        # 9. Customers (Step 5)
        customer_data = [
            ("Kaveri Sweets and Snacks", "Tiruchirappalli", "Tamil Nadu", "RETAILER", "33DEMOC0001A1Z1", "salesmanA"),
            ("Thenral Super Market", "Tirunelveli", "Tamil Nadu", "RETAILER", "33DEMOC0002A1Z2", "salesmanA"),
            ("Pandian Bakery and Sweets", "Thanjavur", "Tamil Nadu", "RETAILER", "33DEMOC0003A1Z3", "salesmanA"),
            ("Ayyanar Snacks Corner", "Dindigul", "Tamil Nadu", "RETAILER", "", "salesmanA"),
            ("Meenakshi Mini Mart", "Madurai", "Tamil Nadu", "RETAILER", "33DEMOC0004A1Z4", "salesmanA"),
            ("Southern Star Agencies", "Madurai", "Tamil Nadu", "DISTRIBUTOR", "33DEMOC0005A1Z5", "salesmanA"),
            ("Annapoorna Provision Mart", "Coimbatore", "Tamil Nadu", "RETAILER", "33DEMOC0006A1Z6", "salesmanC"),
            ("Vinayaga Departmental Store", "Salem", "Tamil Nadu", "RETAILER", "", "salesmanC"),
            ("Lakshmi Narayana Stores", "Erode", "Tamil Nadu", "RETAILER", "", "salesmanC"),
            ("Kongu Foods Distributors", "Coimbatore", "Tamil Nadu", "DISTRIBUTOR", "33DEMOC0007A1Z7", "salesmanC"),
            ("Marina Fresh Mart", "Chennai", "Tamil Nadu", "RETAILER", "33DEMOC0008A1Z8", "salesmanD"),
            ("Mylapore Sweets Emporium", "Chennai", "Tamil Nadu", "RETAILER", "33DEMOC0009A1Z9", "salesmanD"),
            ("Sri Velan Traders", "Chennai", "Tamil Nadu", "DISTRIBUTOR", "33DEMOC0010A1Z1", "salesmanD"),
            ("Namma Bazaar Distributors", "Bengaluru", "Karnataka", "DISTRIBUTOR", "29DEMOC0011B1Z2", "salesmanB"),
            ("Malabar Fresh Mart", "Kozhikode", "Kerala", "RETAILER", "32DEMOC0012C1Z3", "salesmanB"),
            ("Backwater Foods Agency", "Kochi", "Kerala", "DISTRIBUTOR", "32DEMOC0013C1Z4", "salesmanB"),
            ("Sri Venkateswara Traders", "Vijayawada", "Andhra Pradesh", "DISTRIBUTOR", "37DEMOC0014D1Z5", "salesmanB"),
        ]

        phone_counter = 10
        distributor_customers = []
        for c_name, c_city, c_state, c_type, c_gstin, sm_code in customer_data:
            phone_counter += 1
            cust, _ = Customer.objects.update_or_create(
                name=c_name,
                defaults={
                    'city': c_city,
                    'state': c_state,
                    'type': c_type,
                    'gstin': c_gstin,
                    'phone': f"98765432{phone_counter:02d}",
                    'address': f"Commercial Road, {c_city}, {c_state} - Dummy demo data",
                    'assigned_salesman': salesmen.get(sm_code),
                }
            )
            if c_type == 'DISTRIBUTOR':
                distributor_customers.append(cust)

        self.stdout.write(self.style.SUCCESS(f"Verified {len(customer_data)} customers ({len(distributor_customers)} distributors)."))

        # 10. CustomerPrice for 6 new distributors: 6% discount on all 11 new products
        # Formula: round to paise (ROUND_HALF_UP)
        discount_factor = Decimal('0.94')
        for dist in distributor_customers:
            for item, list_price in new_finished_items:
                disc_price = (list_price * discount_factor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                CustomerPrice.objects.update_or_create(
                    customer=dist,
                    item=item,
                    defaults={
                        'price': disc_price,
                        'effective_from': today,
                    }
                )

        self.stdout.write(self.style.SUCCESS("CustomerPrice discount matrix created for new distributors."))
        self.stdout.write(self.style.SUCCESS("Demo catalog seeding completed successfully."))
