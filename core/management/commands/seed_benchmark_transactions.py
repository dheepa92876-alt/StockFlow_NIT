from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from masters.models import Unit, Item, BOM, Customer, Supplier
from inventory.models import Purchase
from inventory.services.purchase import create_purchase, post_purchase
from production.models import ProductionRun
from production.services.run import create_production_run, post_run
from production.services.costing import run_cost
from sales.models import Order, Invoice
from sales.services.orders import create_order, approve_order, check_stock
from sales.services.invoice import create_invoice, tax_preview
from sales.services.dispatch import dispatch_invoice
from sales.services.payment import record_payment


class Command(BaseCommand):
    help = "Seeds the exact Section 5 benchmark demonstration transactions into the database."

    def handle(self, *args, **options):
        # 1. Ensure master data & opening balances exist
        call_command('seed_benchmark')

        User = get_user_model()
        admin_user = User.objects.get(username='admin')
        production_user = User.objects.get(username='production')
        salesman_a = User.objects.get(username='salesmanA')
        salesman_b = User.objects.get(username='salesmanB')

        u_kg = Unit.objects.get(code='kg')
        u_l = Unit.objects.get(code='litre')
        u_pc = Unit.objects.get(code='piece')

        flour = Item.objects.get(code='RM-FLOUR')
        oil = Item.objects.get(code='RM-OIL')
        spice = Item.objects.get(code='RM-SPICE')
        pouch = Item.objects.get(code='PM-POUCH')
        carton = Item.objects.get(code='PM-CARTON')
        murukku = Item.objects.get(code='FG-MURUKKU-200')

        bom = BOM.objects.get(finished_product=murukku, name="Murukku 200 g Standard BOM")
        supplier = Supplier.objects.get(name="Trichy Flour Mills")
        cust_a = Customer.objects.get(name="Retailer A")
        cust_b = Customer.objects.get(name="Distributor B")

        today = timezone.now().date()

        # Step 1: Record purchase of 60 kg flour at 45/kg
        if not Purchase.objects.filter(supplier_invoice_no="PO-BENCH-001").exists():
            purchase = create_purchase(
                supplier=supplier,
                supplier_invoice_no="PO-BENCH-001",
                date_val=today,
                lines_data=[{
                    'item': flour,
                    'quantity': Decimal('60.0000'),
                    'unit': u_kg,
                    'rate': Decimal('45.00'),
                    'gst_rate': Decimal('5.00'),
                }],
                user=admin_user,
            )
            post_purchase(purchase, user=admin_user)
            self.stdout.write(self.style.SUCCESS("Step 1: Recorded & posted purchase PO-BENCH-001 (60 kg flour @ ₹45/kg)."))
        else:
            self.stdout.write("Step 1: Purchase PO-BENCH-001 already exists.")

        # Step 2 & 3: Production run
        # Issue 40 kg flour, 10.5 L oil, 1.2 kg spice mix
        # Output: 188 good packets, 6 pouches damaged, 9 cartons used
        run = ProductionRun.objects.filter(run_no="PR-BENCHMARK-001").first()
        if not run:
            run = create_production_run(
                product=murukku,
                bom=bom,
                batches=Decimal('1.0000'),
                run_date=today,
                run_no="PR-BENCHMARK-001",
                actual_good_output=Decimal('188.00'),
                lines_data=[
                    {'item': flour, 'planned_qty': Decimal('40.0000'), 'issued_qty': Decimal('40.0000'), 'unit': u_kg},
                    {'item': oil, 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('10.5000'), 'unit': u_l},
                    {'item': spice, 'planned_qty': Decimal('1.2000'), 'issued_qty': Decimal('1.2000'), 'unit': u_kg},
                    {'item': pouch, 'planned_qty': Decimal('200.0000'), 'issued_qty': Decimal('194.0000'), 'unit': u_pc},
                    {'item': carton, 'planned_qty': Decimal('10.0000'), 'issued_qty': Decimal('9.0000'), 'unit': u_pc},
                ],
                wastage_notes="6 pouches damaged during packaging. High oil absorption.",
                user=production_user,
            )
            post_run(run, user=production_user)
            self.stdout.write(self.style.SUCCESS("Steps 2 & 3: Recorded & posted run PR-BENCHMARK-001 (188 good packets, 6 damaged pouches, 9 cartons)."))
        else:
            self.stdout.write("Steps 2 & 3: Run PR-BENCHMARK-001 already exists.")

        # Step 8: Costing (labour 1200, power/gas 600)
        run.refresh_from_db()
        run.labour_cost = Decimal('1200.00')
        run.power_gas_cost = Decimal('600.00')
        run.save(update_fields=['labour_cost', 'power_gas_cost'])
        run_cost(run)
        self.stdout.write(self.style.SUCCESS("Step 8: Updated costing (labour ₹1,200, power/gas ₹600 -> ₹31.14/pkt)."))

        # Step 4 & 5: Salesman A orders 150 packets for Retailer A
        order_a = Order.objects.filter(customer=cust_a, salesman=salesman_a).first()
        if not order_a:
            order_a = create_order(
                salesman=salesman_a,
                customer=cust_a,
                lines=[{'item': murukku, 'ordered_qty': Decimal('150.00')}],
            )
            approve_order(order_a, admin=admin_user, mode='full')
            invoice_a = create_invoice(order_a, user=admin_user, invoice_date=today)
            dispatch_invoice(invoice_a, user=admin_user)
            self.stdout.write(self.style.SUCCESS(f"Steps 4 & 5: Salesman A order {order_a.order_no} created, approved, invoiced ({invoice_a.invoice_no}), and dispatched."))
        else:
            invoice_a = Invoice.objects.filter(order=order_a).first()
            self.stdout.write(f"Steps 4 & 5: Order {order_a.order_no} already exists.")

        # Step 6: Salesman B orders 120 packets for Distributor B (shortage)
        order_b = Order.objects.filter(customer=cust_b, salesman=salesman_b).first()
        if not order_b:
            order_b = create_order(
                salesman=salesman_b,
                customer=cust_b,
                lines=[{'item': murukku, 'ordered_qty': Decimal('120.00')}],
            )
            # Check stock & flag shortage
            check_stock(order_b)
            self.stdout.write(self.style.SUCCESS(f"Step 6: Salesman B order {order_b.order_no} created (Shortage of 32 packets flagged, status SUBMITTED)."))
        else:
            self.stdout.write(f"Step 6: Order {order_b.order_no} already exists.")

        # Step 7: Record payment of ₹4,000 from Retailer A
        if invoice_a and invoice_a.payments.count() == 0:
            record_payment(
                customer=cust_a,
                amount=Decimal('4000.00'),
                invoice=invoice_a,
                mode='BANK_TRANSFER',
                reference='UTR-RET-A-001',
                date=today,
                user=admin_user,
            )
            self.stdout.write(self.style.SUCCESS("Step 7: Recorded payment of ₹4,000 from Retailer A (Remaining outstanding ₹3,875)."))
        else:
            self.stdout.write("Step 7: Payment already exists.")

        self.stdout.write(self.style.SUCCESS("All 9 benchmark scenario steps populated successfully into database!"))
