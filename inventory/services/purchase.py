from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple, Union
from django.db import transaction
from django.utils import timezone

from core.models import CompanySettings
from core.services import audit
from core.services.money import quantize_money
from core.services.units import convert
from masters.models import Supplier, Item, Unit
from inventory.models import Purchase, PurchaseLine, StockMovement
from inventory.services.ledger import post_movement


class PurchaseRegisterResult(dict):
    """
    Container for purchase_register results supporting:
    - dict access: result['rows'], result['totals']
    - attribute access: result.rows, result.totals
    - 2-tuple unpacking: rows, totals = purchase_register(...)
    """
    def __init__(self, rows: List[Purchase], totals: Dict[str, Any]):
        super().__init__(rows=rows, totals=totals)
        self.rows = rows
        self.totals = totals

    def __iter__(self):
        return iter((self.rows, self.totals))


def is_intra_state_supplier(supplier: Supplier) -> bool:
    """
    Determine if supplier is intra-state (same state as company) or inter-state.
    Company state defaults to 'Tamil Nadu' in CompanySettings.
    """
    settings = CompanySettings.load()
    company_state = (settings.state or "Tamil Nadu").strip().lower()
    supplier_state = (supplier.state or "").strip().lower()
    return bool(company_state and supplier_state and company_state == supplier_state)


def calculate_line_taxes(supplier: Supplier, taxable_value: Decimal, gst_rate: Decimal) -> Dict[str, Decimal]:
    """
    Calculate CGST/SGST (intra-state) or IGST (inter-state) for a line.
    Rule 1: Use Decimal for ALL money. Money is rounded to paise with ROUND_HALF_UP.
    """
    taxable_value = quantize_money(taxable_value)
    gst_rate = Decimal(str(gst_rate))

    if is_intra_state_supplier(supplier):
        half_rate = gst_rate / Decimal('2')
        cgst = quantize_money(taxable_value * (half_rate / Decimal('100')))
        sgst = quantize_money(taxable_value * (half_rate / Decimal('100')))
        igst = Decimal('0.00')
        tax = cgst + sgst
    else:
        cgst = Decimal('0.00')
        sgst = Decimal('0.00')
        igst = quantize_money(taxable_value * (gst_rate / Decimal('100')))
        tax = igst

    return {
        'cgst_amount': cgst,
        'sgst_amount': sgst,
        'igst_amount': igst,
        'tax_amount': tax,
        'line_total': taxable_value + tax,
    }


def calculate_and_save_purchase_totals(purchase: Purchase) -> None:
    """
    Recalculate tax amounts for all lines of a purchase, and update header totals.
    """
    lines = list(purchase.lines.all())
    tot_taxable = Decimal('0.00')
    tot_cgst = Decimal('0.00')
    tot_sgst = Decimal('0.00')
    tot_igst = Decimal('0.00')
    tot_tax = Decimal('0.00')
    tot_amount = Decimal('0.00')

    for line in lines:
        line.taxable_value = quantize_money(Decimal(str(line.quantity)) * Decimal(str(line.rate)))
        taxes = calculate_line_taxes(purchase.supplier, line.taxable_value, line.gst_rate)
        line.cgst_amount = taxes['cgst_amount']
        line.sgst_amount = taxes['sgst_amount']
        line.igst_amount = taxes['igst_amount']
        line.tax_amount = taxes['tax_amount']
        line.line_total = taxes['line_total']
        line.save()

        tot_taxable += line.taxable_value
        tot_cgst += line.cgst_amount
        tot_sgst += line.sgst_amount
        tot_igst += line.igst_amount
        tot_tax += line.tax_amount
        tot_amount += line.line_total

    purchase.taxable_amount = quantize_money(tot_taxable)
    purchase.cgst_amount = quantize_money(tot_cgst)
    purchase.sgst_amount = quantize_money(tot_sgst)
    purchase.igst_amount = quantize_money(tot_igst)
    purchase.total_tax = quantize_money(tot_tax)
    purchase.total_amount = quantize_money(tot_amount)
    purchase.save()


def create_purchase(
    supplier: Supplier,
    supplier_invoice_no: str,
    date_val: Optional[Union[date, str]] = None,
    lines_data: Optional[List[Dict[str, Any]]] = None,
    user: Any = None,
    notes: str = "",
) -> Purchase:
    """
    Convenience service function to create a new Purchase in DRAFT status with lines.
    """
    if date_val is None:
        date_val = timezone.now().date()

    with transaction.atomic():
        purchase = Purchase.objects.create(
            supplier=supplier,
            supplier_invoice_no=supplier_invoice_no,
            date=date_val,
            status='DRAFT',
            created_by=user,
            notes=notes,
        )

        if lines_data:
            for l_data in lines_data:
                item = l_data['item']
                qty = Decimal(str(l_data['quantity']))
                unit = l_data['unit']
                rate = Decimal(str(l_data['rate']))
                gst_rate = Decimal(str(l_data.get('gst_rate', getattr(item, 'gst_rate', Decimal('0.00')))))
                batch_no = l_data.get('batch_no')
                expiry_date = l_data.get('expiry_date')

                PurchaseLine.objects.create(
                    purchase=purchase,
                    item=item,
                    quantity=qty,
                    unit=unit,
                    rate=rate,
                    gst_rate=gst_rate,
                    batch_no=batch_no,
                    expiry_date=expiry_date,
                )

        calculate_and_save_purchase_totals(purchase)
        audit.log(user, 'CREATE', purchase, changes={'status': 'DRAFT', 'supplier_invoice_no': supplier_invoice_no})
        return purchase


def post_purchase(purchase: Purchase, user: Any = None) -> Purchase:
    """
    Post a purchase invoice:
    - Locks the purchase row inside transaction.atomic.
    - Recalculates and verifies taxes and line totals.
    - Converts line quantity to base units (g, ml, piece).
    - Converts rate to per-base-unit rate keeping full Decimal precision (e.g. 45/kg = 0.045/g).
    - Posts PURCHASE ledger movements with batch and expiry.
    - Updates purchase status to POSTED.
    - Records entry in AuditLog.
    """
    with transaction.atomic():
        locked_purchase = Purchase.objects.select_for_update().get(pk=purchase.pk)

        if locked_purchase.status == 'POSTED':
            raise ValueError(f"Purchase #{locked_purchase.pk} is already posted.")

        calculate_and_save_purchase_totals(locked_purchase)

        lines = locked_purchase.lines.select_related('item', 'unit', 'item__base_unit').all()
        if not lines.exists():
            raise ValueError(f"Cannot post purchase #{locked_purchase.pk} without lines.")

        for line in lines:
            # Convert quantity to base unit
            base_qty = convert(line.quantity, line.unit, line.item.base_unit, item=line.item)

            # Convert rate to per-base-unit rate keeping full Decimal precision
            # (e.g. 45/kg = 0.045/g)
            if base_qty != Decimal('0'):
                rate_per_base_unit = (Decimal(str(line.quantity)) * Decimal(str(line.rate))) / base_qty
            else:
                rate_per_base_unit = Decimal('0.000000')

            post_movement(
                item=line.item,
                qty=base_qty,
                movement_type='PURCHASE',
                source=locked_purchase,
                rate=rate_per_base_unit,
                batch_no=line.batch_no,
                expiry_date=line.expiry_date,
                user=user,
                source_type='PURCHASE',
                source_id=str(locked_purchase.pk),
                remarks=f"Purchase from {locked_purchase.supplier.name} (Inv: {locked_purchase.supplier_invoice_no})",
            )

        locked_purchase.status = 'POSTED'
        locked_purchase.posted_at = timezone.now()
        locked_purchase.posted_by = user
        locked_purchase.save()

        audit.log(
            user,
            'POST',
            locked_purchase,
            changes={
                'status': 'POSTED',
                'total_amount': str(locked_purchase.total_amount),
                'lines_count': lines.count(),
                'supplier_invoice_no': locked_purchase.supplier_invoice_no,
            }
        )

        return locked_purchase


def edit_posted_purchase(
    purchase: Purchase,
    new_lines: List[Union[Dict[str, Any], PurchaseLine]],
    user: Any = None,
) -> Purchase:
    """
    Edit a posted purchase:
    - Reverses previously posted stock movements for this purchase with ADJUSTMENT movements.
    - Updates purchase lines with new_lines data.
    - Recalculates taxes and invoice totals.
    - Reposts new PURCHASE movements to the ledger.
    - Writes an entry to AuditLog.
    Rule 7: Purchases are never deleted. Corrections use reversing movements.
    """
    with transaction.atomic():
        locked_purchase = Purchase.objects.select_for_update().get(pk=purchase.pk)

        if locked_purchase.status != 'POSTED':
            raise ValueError(f"Purchase #{locked_purchase.pk} is not posted. Only posted purchases can be edited.")

        # 1. Reverse all previous stock movements for this purchase
        old_movements = StockMovement.objects.filter(
            source_type='PURCHASE',
            source_id=str(locked_purchase.pk),
        )

        for old_m in old_movements:
            reversal_qty = -old_m.quantity
            post_movement(
                item=old_m.item,
                qty=reversal_qty,
                movement_type='ADJUSTMENT',
                source=locked_purchase,
                rate=old_m.rate,
                batch_no=old_m.batch_no,
                expiry_date=old_m.expiry_date,
                user=user,
                source_type='PURCHASE_REVERSAL',
                source_id=str(locked_purchase.pk),
                remarks=f"Reversal of movement #{old_m.pk} for purchase #{locked_purchase.pk} edit",
                allow_negative=False,
            )

        # 2. Replace lines with new_lines
        locked_purchase.lines.all().delete()

        for l_data in new_lines:
            if isinstance(l_data, PurchaseLine):
                l_data.purchase = locked_purchase
                l_data.save()
            elif isinstance(l_data, dict):
                item = l_data['item']
                qty = Decimal(str(l_data['quantity']))
                unit = l_data['unit']
                rate = Decimal(str(l_data['rate']))
                gst_rate = Decimal(str(l_data.get('gst_rate', getattr(item, 'gst_rate', Decimal('0.00')))))
                batch_no = l_data.get('batch_no')
                expiry_date = l_data.get('expiry_date')

                PurchaseLine.objects.create(
                    purchase=locked_purchase,
                    item=item,
                    quantity=qty,
                    unit=unit,
                    rate=rate,
                    gst_rate=gst_rate,
                    batch_no=batch_no,
                    expiry_date=expiry_date,
                )

        calculate_and_save_purchase_totals(locked_purchase)

        # 3. Repost stock movements for the new lines
        fresh_lines = locked_purchase.lines.select_related('item', 'unit', 'item__base_unit').all()
        for line in fresh_lines:
            base_qty = convert(line.quantity, line.unit, line.item.base_unit, item=line.item)
            if base_qty != Decimal('0'):
                rate_per_base_unit = (Decimal(str(line.quantity)) * Decimal(str(line.rate))) / base_qty
            else:
                rate_per_base_unit = Decimal('0.000000')

            post_movement(
                item=line.item,
                qty=base_qty,
                movement_type='PURCHASE',
                source=locked_purchase,
                rate=rate_per_base_unit,
                batch_no=line.batch_no,
                expiry_date=line.expiry_date,
                user=user,
                source_type='PURCHASE',
                source_id=str(locked_purchase.pk),
                remarks=f"Purchase repost for edited purchase #{locked_purchase.pk}",
            )

        audit.log(
            user,
            'EDIT_POSTED',
            locked_purchase,
            changes={
                'action': 'reversal_and_repost',
                'new_total_amount': str(locked_purchase.total_amount),
                'new_lines_count': fresh_lines.count(),
            }
        )

        return locked_purchase


def purchase_register(date_from: Optional[Union[date, str]] = None, date_to: Optional[Union[date, str]] = None) -> PurchaseRegisterResult:
    """
    Generate the purchase register for a specified date range.
    Returns rows (purchases with lines) and aggregate totals:
    - total_taxable
    - total_cgst
    - total_sgst
    - total_igst
    - total_tax
    - total_amount
    - count
    """
    qs = Purchase.objects.filter(status='POSTED').select_related('supplier').prefetch_related('lines__item', 'lines__unit')

    if date_from:
        qs = qs.filter(date__gte=date_from)
    if date_to:
        qs = qs.filter(date__lte=date_to)

    rows = list(qs.order_by('date', 'id'))

    tot_taxable = Decimal('0.00')
    tot_cgst = Decimal('0.00')
    tot_sgst = Decimal('0.00')
    tot_igst = Decimal('0.00')
    tot_tax = Decimal('0.00')
    tot_amount = Decimal('0.00')

    for p in rows:
        tot_taxable += p.taxable_amount
        tot_cgst += p.cgst_amount
        tot_sgst += p.sgst_amount
        tot_igst += p.igst_amount
        tot_tax += p.total_tax
        tot_amount += p.total_amount

    totals = {
        'total_taxable': quantize_money(tot_taxable),
        'total_cgst': quantize_money(tot_cgst),
        'total_sgst': quantize_money(tot_sgst),
        'total_igst': quantize_money(tot_igst),
        'total_tax': quantize_money(tot_tax),
        'total_amount': quantize_money(tot_amount),
        'count': len(rows),
    }

    return PurchaseRegisterResult(rows=rows, totals=totals)
