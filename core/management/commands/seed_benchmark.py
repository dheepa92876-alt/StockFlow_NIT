from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import CompanySettings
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
)
from inventory.models import StockMovement
from inventory.services.ledger import post_movement


class Command(BaseCommand):
    help = "Loads the exact Section 5 benchmark data idempotently."

    def handle(self, *args, **options):
        self.stdout.write("Seeding Section 5 benchmark data...")

        # 1. Company Settings
        company = CompanySettings.load()
        company.company_name = "StockFlow Foods Private Limited"
        company.gstin = "33AAAAA0000A1Z5"
        company.state = "Tamil Nadu"
        company.address = "123 South Masi Street, Madurai, Tamil Nadu - 625001"
        company.phone = "+91 98765 43210"
        company.bank_details = "State Bank of India, A/C: 12345678901, IFSC: SBIN0001234, Madurai Main Branch"
        company.invoice_prefix = "TN"
        company.save()
        self.stdout.write(self.style.SUCCESS("Company Settings verified."))

        # 2. Users (from create_demo_users)
        call_command('create_demo_users')
        User = get_user_model()
        salesman_a = User.objects.get(username='salesmanA')
        salesman_b = User.objects.get(username='salesmanB')
        admin_user = User.objects.get(username='admin')
        self.stdout.write(self.style.SUCCESS("Demo users verified."))

        # 3. Units and Unit Conversions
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

        # 4. Items (base units)
        # Flour (raw, kg)
        flour, _ = Item.objects.update_or_create(
            code="RM-FLOUR",
            defaults={
                'name': "Flour",
                'type': "RAW",
                'base_unit': u_g,
                'display_unit': u_kg,
            }
        )
        # Cooking oil (raw, L)
        oil, _ = Item.objects.update_or_create(
            code="RM-OIL",
            defaults={
                'name': "Cooking oil",
                'type': "RAW",
                'base_unit': u_ml,
                'display_unit': u_l,
            }
        )
        # Salt and spice mix (raw, kg)
        spice, _ = Item.objects.update_or_create(
            code="RM-SPICE",
            defaults={
                'name': "Salt and spice mix",
                'type': "RAW",
                'base_unit': u_g,
                'display_unit': u_kg,
            }
        )
        # 200 g pouch (packaging, piece)
        pouch, _ = Item.objects.update_or_create(
            code="PM-POUCH",
            defaults={
                'name': "200 g pouch",
                'type': "PACKAGING",
                'base_unit': u_pc,
                'display_unit': u_pc,
            }
        )
        # Carton holding 20 packets (packaging, piece)
        carton, _ = Item.objects.update_or_create(
            code="PM-CARTON",
            defaults={
                'name': "Carton holding 20 packets",
                'type': "PACKAGING",
                'base_unit': u_pc,
                'display_unit': u_pc,
                'packets_per_carton': 20,
            }
        )
        # Murukku 200 g (finished, packet, HSN 1905, GST 5%, track_batches true, shelf life 90 days)
        murukku, _ = Item.objects.update_or_create(
            code="FG-MURUKKU-200",
            defaults={
                'name': "Murukku 200 g",
                'type': "FINISHED",
                'base_unit': u_pkt,
                'display_unit': u_pkt,
                'hsn_code': "1905",
                'gst_rate': Decimal('5.00'),
                'track_batches': True,
                'shelf_life_days': 90,
                'pack_size_value': Decimal('200.0000'),
                'pack_size_unit': u_g,
            }
        )
        self.stdout.write(self.style.SUCCESS("Items verified."))

        # 5. BOM for Murukku 200 g (one batch = 200 packets)
        bom, _ = BOM.objects.get_or_create(
            finished_product=murukku,
            name="Murukku 200 g Standard BOM",
            defaults={
                'expected_yield_packets': Decimal('200.00'),
                'variance_tolerance_percent': Decimal('3.00'),
                'is_active': True,
            }
        )
        # Update/Create BOMLines: flour 40 kg, oil 10 L, spice mix 1.2 kg, pouch 200 piece, carton 10 piece
        BOMLine.objects.update_or_create(
            bom=bom, item=flour,
            defaults={'qty_per_batch': Decimal('40.0000'), 'unit': u_kg}
        )
        BOMLine.objects.update_or_create(
            bom=bom, item=oil,
            defaults={'qty_per_batch': Decimal('10.0000'), 'unit': u_l}
        )
        BOMLine.objects.update_or_create(
            bom=bom, item=spice,
            defaults={'qty_per_batch': Decimal('1.2000'), 'unit': u_kg}
        )
        BOMLine.objects.update_or_create(
            bom=bom, item=pouch,
            defaults={'qty_per_batch': Decimal('200.0000'), 'unit': u_pc}
        )
        BOMLine.objects.update_or_create(
            bom=bom, item=carton,
            defaults={'qty_per_batch': Decimal('10.0000'), 'unit': u_pc}
        )
        self.stdout.write(self.style.SUCCESS("BOM verified."))

        # 6. Customers and Suppliers
        cust_a, _ = Customer.objects.update_or_create(
            name="Retailer A",
            defaults={
                'type': 'RETAILER',
                'state': 'Tamil Nadu',
                'gstin': '33AAAAA1111A1Z1',
                'address': 'Madurai, Tamil Nadu',
                'phone': '9876543201',
                'assigned_salesman': salesman_a,
            }
        )
        cust_b, _ = Customer.objects.update_or_create(
            name="Distributor B",
            defaults={
                'type': 'DISTRIBUTOR',
                'state': 'Karnataka',
                'gstin': '29BBBBB2222B1Z2',
                'address': 'Bengaluru, Karnataka',
                'phone': '9876543202',
                'assigned_salesman': salesman_b,
            }
        )
        supplier, _ = Supplier.objects.update_or_create(
            name="Trichy Flour Mills",
            defaults={
                'gstin': '33AAAAA1234A1Z5',
                'state': 'Tamil Nadu',
                'phone': '9876543210',
                'address': '10 Rockfort Road, Trichy, Tamil Nadu',
            }
        )

        # 7. Price list: Murukku 200 g at 50
        plist, _ = PriceList.objects.get_or_create(
            name="Standard Retail Price List",
            defaults={'is_active': True}
        )
        PriceListLine.objects.update_or_create(
            price_list=plist,
            item=murukku,
            defaults={'price': Decimal('50.00'), 'effective_from': timezone.now().date()}
        )
        self.stdout.write(self.style.SUCCESS("Customers, Suppliers, and Price List verified."))

        # 8. OPENING movements (idempotent: check if BENCHMARK opening already exists)
        today = timezone.now().date()
        openings = [
            # flour 100 kg at 42 -> 100,000 g @ 0.042/g
            (flour, Decimal('100000.0000'), Decimal('0.042000'), None, None),
            # oil 30 L at 140 -> 30,000 ml @ 0.140/ml
            (oil, Decimal('30000.0000'), Decimal('0.140000'), None, None),
            # spice mix 5 kg at 200 -> 5,000 g @ 0.200/g
            (spice, Decimal('5000.0000'), Decimal('0.200000'), None, None),
            # pouches 500 at 2.50
            (pouch, Decimal('500.0000'), Decimal('2.500000'), None, None),
            # cartons 30 at 15
            (carton, Decimal('30.0000'), Decimal('15.000000'), None, None),
            # finished Murukku 50 packets
            (murukku, Decimal('50.0000'), None, 'BATCH-OPENING', today + timedelta(days=90)),
        ]

        for itm, qty, rate, batch, expiry in openings:
            exists = StockMovement.objects.filter(
                item=itm,
                movement_type='OPENING',
                source_type='BENCHMARK',
            ).exists()
            if not exists:
                post_movement(
                    item=itm,
                    qty=qty,
                    movement_type='OPENING',
                    source=('BENCHMARK', 'OPENING'),
                    rate=rate,
                    batch_no=batch,
                    expiry_date=expiry,
                    user=admin_user,
                    remarks="Benchmark opening stock",
                )
                self.stdout.write(f"Posted OPENING stock for {itm.name}: {qty} {itm.base_unit.code}")
            else:
                self.stdout.write(f"OPENING stock already exists for {itm.name}, skipping.")

        self.stdout.write(self.style.SUCCESS("Successfully seeded Section 5 benchmark data."))
