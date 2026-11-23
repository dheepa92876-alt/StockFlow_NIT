from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple, Union

from django.db import transaction
from django.utils import timezone

from core.models import CompanySettings
from core.services import audit
from core.services.money import quantize_money
from masters.models import Customer
from sales.models import Order, OrderLine, Invoice, InvoiceLine, InvoiceSequence


# Number to words dictionary for Indian numbering system
_ONES = {
    0: "", 1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five",
    6: "Six", 7: "Seven", 8: "Eight", 9: "Nine", 10: "Ten",
    11: "Eleven", 12: "Twelve", 13: "Thirteen", 14: "Fourteen",
    15: "Fifteen", 16: "Sixteen", 17: "Seventeen", 18: "Eighteen", 19: "Nineteen"
}

_TENS = {
    2: "Twenty", 3: "Thirty", 4: "Forty", 5: "Fifty",
    6: "Sixty", 7: "Seventy", 8: "Eighty", 9: "Ninety"
}


def _two_digits_to_words(n: int) -> str:
    """Convert number 0-99 to words."""
    if n < 20:
        return _ONES[n]
    tens = _TENS[n // 10]
    ones = _ONES[n % 10]
    return f"{tens} {ones}".strip()


def _three_digits_to_words(n: int) -> str:
    """Convert number 0-999 to words."""
    hundreds = n // 100
    rest = n % 100
    res = []
    if hundreds > 0:
        res.append(f"{_ONES[hundreds]} Hundred")
    if rest > 0:
        res.append(_two_digits_to_words(rest))
    return " ".join(res).strip()


def amount_in_words(amount: Union[Decimal, int, float, str]) -> str:
    """
    Convert an amount in INR to words using Indian numbering:
    Lakhs (10^5) and Crores (10^7).
    e.g. 7875.00 -> "Seven Thousand Eight Hundred Seventy Five Rupees Only"
    """
    dec_val = quantize_money(amount)
    rupees = int(dec_val)
    paise = int((dec_val - rupees) * 100)

    if rupees == 0 and paise == 0:
        return "Zero Rupees Only"

    parts = []

    # 1. Crores (10,000,000)
    crores = rupees // 10000000
    rupees %= 10000000
    if crores > 0:
        parts.append(f"{_three_digits_to_words(crores)} Crore")

    # 2. Lakhs (100,000)
    lakhs = rupees // 100000
    rupees %= 100000
    if lakhs > 0:
        parts.append(f"{_two_digits_to_words(lakhs)} Lakh")

    # 3. Thousands (1,000)
    thousands = rupees // 1000
    rupees %= 1000
    if thousands > 0:
        parts.append(f"{_two_digits_to_words(thousands)} Thousand")

    # 4. Hundreds, Tens, Units
    if rupees > 0:
        parts.append(_three_digits_to_words(rupees))

    rupees_part = " ".join(parts).strip()
    result = f"{rupees_part} Rupees" if rupees_part else ""

    if paise > 0:
        paise_str = f"{_two_digits_to_words(paise)} Paise"
        if result:
            result = f"{result} and {paise_str}"
        else:
            result = paise_str

    return f"{result} Only".strip()


def get_financial_year(invoice_date: date) -> str:
    """
    Return financial year in format YY-YY (April to March).
    e.g.
    2026-11-23 -> '26-27'
    2027-03-31 -> '26-27'
    2027-04-01 -> '27-28' (rolls over on 1 April)
    """
    if invoice_date.month >= 4:
        start_yy = invoice_date.year % 100
        end_yy = (invoice_date.year + 1) % 100
    else:
        start_yy = (invoice_date.year - 1) % 100
        end_yy = invoice_date.year % 100
    return f"{start_yy:02d}-{end_yy:02d}"


def generate_next_invoice_no(invoice_date: date, prefix: Optional[str] = None) -> Tuple[str, str]:
    """
    Generate sequential, gapless invoice number per financial year:
    PREFIX/YY-YY/0001 (e.g. TN/26-27/0001).
    Uses row-level locking (select_for_update) on InvoiceSequence.
    """
    if prefix is None:
        settings = CompanySettings.load()
        prefix = settings.invoice_prefix or "TN"

    fy = get_financial_year(invoice_date)

    seq_obj, _ = InvoiceSequence.objects.select_for_update().get_or_create(
        financial_year=fy,
        defaults={'last_number': 0}
    )
    seq_obj.last_number += 1
    seq_obj.save()

    invoice_no = f"{prefix}/{fy}/{seq_obj.last_number:04d}"
    return invoice_no, fy


class TaxPreviewResult(dict):
    """
    Structured tax preview container supporting dictionary keys and object attributes.
    """
    def __init__(self, data: Dict[str, Any]):
        super().__init__(data)
        for k, v in data.items():
            setattr(self, k, v)


def tax_preview(order: Order) -> TaxPreviewResult:
    """
    Calculate GST tax preview for an order before creating the invoice.
    Uses approved quantities if approved; otherwise ordered quantities.
    - If customer state == company state ("Tamil Nadu"): CGST + SGST (half rate each).
    - Otherwise: IGST (full rate).
    All maths in Decimal with ROUND_HALF_UP per line.
    """
    company_settings = CompanySettings.load()
    company_state = (company_settings.state or "Tamil Nadu").strip().lower()
    customer = order.customer
    customer_state = (customer.state or "").strip().lower()
    is_intra_state = bool(company_state and customer_state and company_state == customer_state)

    lines_preview = []
    tot_taxable = Decimal('0.00')
    tot_cgst = Decimal('0.00')
    tot_sgst = Decimal('0.00')
    tot_igst = Decimal('0.00')
    tot_tax = Decimal('0.00')
    grand_total = Decimal('0.00')

    for line in order.lines.select_related('item', 'item__base_unit').all():
        qty = line.approved_qty if line.approved_qty > Decimal('0.00') else line.ordered_qty
        rate = line.price
        taxable_value = quantize_money(qty * rate)

        gst_rate = Decimal(str(getattr(line.item, 'gst_rate', '0.00')))

        if is_intra_state:
            half_rate = gst_rate / Decimal('2')
            cgst_rate = half_rate
            sgst_rate = half_rate
            igst_rate = Decimal('0.00')

            cgst_amount = quantize_money(taxable_value * (half_rate / Decimal('100')))
            sgst_amount = quantize_money(taxable_value * (half_rate / Decimal('100')))
            igst_amount = Decimal('0.00')
        else:
            cgst_rate = Decimal('0.00')
            sgst_rate = Decimal('0.00')
            igst_rate = gst_rate

            cgst_amount = Decimal('0.00')
            sgst_amount = Decimal('0.00')
            igst_amount = quantize_money(taxable_value * (gst_rate / Decimal('100')))

        line_tax = cgst_amount + sgst_amount + igst_amount
        line_total = taxable_value + line_tax

        lines_preview.append({
            'line': line,
            'item': line.item,
            'hsn_code': line.item.hsn_code,
            'quantity': qty,
            'unit': line.item.display_unit or line.item.base_unit,
            'rate': rate,
            'taxable_value': taxable_value,
            'gst_rate': gst_rate,
            'cgst_rate': cgst_rate,
            'cgst_amount': cgst_amount,
            'sgst_rate': sgst_rate,
            'sgst_amount': sgst_amount,
            'igst_rate': igst_rate,
            'igst_amount': igst_amount,
            'line_total': line_total,
        })

        tot_taxable += taxable_value
        tot_cgst += cgst_amount
        tot_sgst += sgst_amount
        tot_igst += igst_amount
        tot_tax += line_tax
        grand_total += line_total

    preview_data = {
        'customer': customer,
        'customer_name': customer.name,
        'customer_gstin': customer.gstin,
        'customer_state': customer.state,
        'is_intra_state': is_intra_state,
        'lines': lines_preview,
        'taxable_total': quantize_money(tot_taxable),
        'cgst_total': quantize_money(tot_cgst),
        'sgst_total': quantize_money(tot_sgst),
        'igst_total': quantize_money(tot_igst),
        'total_tax': quantize_money(tot_tax),
        'grand_total': quantize_money(grand_total),
        'round_off': Decimal('0.00'),
    }

    return TaxPreviewResult(preview_data)


def create_invoice(order: Order, user: Any = None, invoice_date: Optional[date] = None) -> Invoice:
    """
    Create and post a GST Tax Invoice from an approved Sales Order.
    - Inside transaction.atomic() with select_for_update row locking.
    - Uses approved quantities.
    - Applies CGST+SGST (Tamil Nadu intra-state) or IGST (inter-state).
    - Sequential gapless numbering per FY: PREFIX/YY-YY/0001.
    - Sets order status to INVOICED.
    - Writes AuditLog.
    - Posted invoices are immutable.
    """
    if invoice_date is None:
        invoice_date = timezone.now().date()

    with transaction.atomic():
        # Lock order row
        locked_order = Order.objects.select_for_update().get(pk=order.pk)

        approved_lines = [l for l in locked_order.lines.all() if l.approved_qty > Decimal('0.00')]
        if not approved_lines:
            raise ValueError(f"Cannot invoice order #{locked_order.order_no} without approved quantities.")

        # Generate sequence number with locked sequence row
        invoice_no, fy = generate_next_invoice_no(invoice_date)

        # Tax calculation
        preview = tax_preview(locked_order)
        customer = locked_order.customer

        invoice = Invoice.objects.create(
            invoice_no=invoice_no,
            financial_year=fy,
            order=locked_order,
            customer=customer,
            customer_name=customer.name,
            customer_gstin=customer.gstin,
            customer_state=customer.state,
            customer_address=customer.address,
            place_of_supply=customer.state,
            invoice_date=invoice_date,
            taxable_total=preview.taxable_total,
            cgst_total=preview.cgst_total,
            sgst_total=preview.sgst_total,
            igst_total=preview.igst_total,
            round_off=preview.round_off,
            grand_total=preview.grand_total,
            status='POSTED',
            created_by=user,
        )

        for l_prev in preview.lines:
            InvoiceLine.objects.create(
                invoice=invoice,
                item=l_prev['item'],
                hsn_code=l_prev['hsn_code'],
                quantity=l_prev['quantity'],
                unit=l_prev['unit'],
                rate=l_prev['rate'],
                taxable_value=l_prev['taxable_value'],
                cgst_rate=l_prev['cgst_rate'],
                cgst_amount=l_prev['cgst_amount'],
                sgst_rate=l_prev['sgst_rate'],
                sgst_amount=l_prev['sgst_amount'],
                igst_rate=l_prev['igst_rate'],
                igst_amount=l_prev['igst_amount'],
                line_total=l_prev['line_total'],
            )

        # Update order status
        locked_order.status = 'INVOICED'
        locked_order.save()

        audit.log(
            user,
            'INVOICE',
            invoice,
            changes={
                'invoice_no': invoice.invoice_no,
                'order_no': locked_order.order_no,
                'grand_total': str(invoice.grand_total),
                'amount_in_words': amount_in_words(invoice.grand_total),
            }
        )

        return invoice
