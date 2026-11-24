from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Union
from django.db.models import Sum

from core.services.money import quantize_money
from masters.models import Customer, Item
from reports.services.helpers import parse_date_filter
from sales.models import CreditNote, CreditNoteLine, Invoice, InvoiceLine


class GSTSummaryResult(dict):
    """
    Result container for GST outward supplies report, supporting dict key access
    and attribute access for B2B, B2C, HSN, Credit Notes, GSTR-3B, and totals.
    """
    def __init__(
        self,
        b2b_invoices: List[Dict[str, Any]],
        b2c_invoices: List[Dict[str, Any]],
        b2c_summary: Dict[str, Any],
        hsn_summary: List[Dict[str, Any]],
        credit_notes: List[Dict[str, Any]],
        gstr3b: Dict[str, Any],
        totals: Dict[str, Any],
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
    ):
        super().__init__(
            b2b_invoices=b2b_invoices,
            b2c_invoices=b2c_invoices,
            b2c_summary=b2c_summary,
            hsn_summary=hsn_summary,
            credit_notes=credit_notes,
            gstr3b=gstr3b,
            totals=totals,
            date_from=date_from,
            date_to=date_to,
        )
        self.b2b_invoices = b2b_invoices
        self.b2c_invoices = b2c_invoices
        self.b2c_summary = b2c_summary
        self.hsn_summary = hsn_summary
        self.credit_notes = credit_notes
        self.gstr3b = gstr3b
        self.totals = totals
        self.date_from = date_from
        self.date_to = date_to


def get_gst_summary_report(
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
) -> GSTSummaryResult:
    """
    GST Summary of outward supplies structured for GSTR-1 and GSTR-3B.
    Derived strictly from posted Invoices and Credit Notes.
    Reconciliation requirement:
    GST summary net total equals posted invoice grand totals minus credit note amounts.
    """
    df = parse_date_filter(date_from)
    dt = parse_date_filter(date_to)

    inv_qs = Invoice.objects.filter(status='POSTED').select_related('customer', 'order').prefetch_related('lines__item', 'lines__unit')
    cn_qs = CreditNote.objects.all().select_related('customer', 'invoice').prefetch_related('lines__item')

    if df:
        inv_qs = inv_qs.filter(invoice_date__gte=df)
        cn_qs = cn_qs.filter(date__gte=df)
    if dt:
        inv_qs = inv_qs.filter(invoice_date__lte=dt)
        cn_qs = cn_qs.filter(date__lte=dt)

    invoices = list(inv_qs.order_by('invoice_date', 'id'))
    credit_notes_list = list(cn_qs.order_by('date', 'id'))

    b2b_invoices = []
    b2c_invoices = []

    # GSTR-1 Outward Invoices Segregation
    for inv in invoices:
        # Check customer GSTIN
        gstin = (inv.customer_gstin or (inv.customer.gstin if inv.customer else "")).strip()
        pos = inv.place_of_supply or inv.customer_state or (inv.customer.state if inv.customer else "")
        tot_tax = inv.cgst_total + inv.sgst_total + inv.igst_total

        row = {
            'invoice': inv,
            'invoice_no': inv.invoice_no,
            'invoice_date': inv.invoice_date,
            'customer_name': inv.customer_name,
            'customer_gstin': gstin,
            'customer_state': inv.customer_state or pos,
            'place_of_supply': pos,
            'reverse_charge': 'N',
            'taxable_value': quantize_money(inv.taxable_total),
            'cgst_amount': quantize_money(inv.cgst_total),
            'sgst_amount': quantize_money(inv.sgst_total),
            'igst_amount': quantize_money(inv.igst_total),
            'total_tax': quantize_money(tot_tax),
            'round_off': quantize_money(inv.round_off),
            'grand_total': quantize_money(inv.grand_total),
        }

        if gstin:
            row['invoice_type'] = 'Regular B2B'
            b2b_invoices.append(row)
        else:
            row['invoice_type'] = 'B2C'
            b2c_invoices.append(row)

    # B2C Aggregation
    b2c_taxable = sum((r['taxable_value'] for r in b2c_invoices), Decimal('0.00'))
    b2c_cgst = sum((r['cgst_amount'] for r in b2c_invoices), Decimal('0.00'))
    b2c_sgst = sum((r['sgst_amount'] for r in b2c_invoices), Decimal('0.00'))
    b2c_igst = sum((r['igst_amount'] for r in b2c_invoices), Decimal('0.00'))
    b2c_total = sum((r['grand_total'] for r in b2c_invoices), Decimal('0.00'))

    b2c_summary = {
        'count': len(b2c_invoices),
        'taxable_value': quantize_money(b2c_taxable),
        'cgst_amount': quantize_money(b2c_cgst),
        'sgst_amount': quantize_money(b2c_sgst),
        'igst_amount': quantize_money(b2c_igst),
        'total_tax': quantize_money(b2c_cgst + b2c_sgst + b2c_igst),
        'total_value': quantize_money(b2c_total),
    }

    # HSN Summary from Invoice Lines
    hsn_map: Dict[str, Dict[str, Any]] = {}
    for inv in invoices:
        for line in inv.lines.all():
            hsn = (line.hsn_code or (line.item.hsn_code if line.item else "") or "1905").strip()
            uqc = line.unit.code if line.unit else (line.item.base_unit.code if line.item else "piece")
            desc = line.item.name if line.item else f"HSN {hsn}"

            key = f"{hsn}_{uqc}"
            if key not in hsn_map:
                hsn_map[key] = {
                    'hsn_code': hsn,
                    'description': desc,
                    'uqc': uqc,
                    'total_quantity': Decimal('0.0000'),
                    'taxable_value': Decimal('0.00'),
                    'cgst_amount': Decimal('0.00'),
                    'sgst_amount': Decimal('0.00'),
                    'igst_amount': Decimal('0.00'),
                    'total_tax': Decimal('0.00'),
                    'total_value': Decimal('0.00'),
                }
            h_entry = hsn_map[key]
            h_entry['total_quantity'] += line.quantity
            h_entry['taxable_value'] += line.taxable_value
            h_entry['cgst_amount'] += line.cgst_amount
            h_entry['sgst_amount'] += line.sgst_amount
            h_entry['igst_amount'] += line.igst_amount
            h_entry['total_tax'] += (line.cgst_amount + line.sgst_amount + line.igst_amount)
            h_entry['total_value'] += line.line_total

    hsn_summary = []
    for h in sorted(hsn_map.values(), key=lambda x: x['hsn_code']):
        h['taxable_value'] = quantize_money(h['taxable_value'])
        h['cgst_amount'] = quantize_money(h['cgst_amount'])
        h['sgst_amount'] = quantize_money(h['sgst_amount'])
        h['igst_amount'] = quantize_money(h['igst_amount'])
        h['total_tax'] = quantize_money(h['total_tax'])
        h['total_value'] = quantize_money(h['total_value'])
        hsn_summary.append(h)

    # Credit Notes List
    credit_notes = []
    tot_credits = Decimal('0.00')
    cn_taxable_est = Decimal('0.00')
    cn_cgst_est = Decimal('0.00')
    cn_sgst_est = Decimal('0.00')
    cn_igst_est = Decimal('0.00')

    for cn in credit_notes_list:
        cust_gstin = cn.customer.gstin if cn.customer else ""
        tot_credits += cn.amount

        # Calculate credit note tax breakdown proportional to original invoice or lines
        inv = cn.invoice
        if inv and inv.grand_total > Decimal('0.00'):
            ratio = cn.amount / inv.grand_total
            c_taxable = (inv.taxable_total * ratio).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            c_cgst = (inv.cgst_total * ratio).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            c_sgst = (inv.sgst_total * ratio).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            c_igst = (inv.igst_total * ratio).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        else:
            c_taxable = cn.amount
            c_cgst = Decimal('0.00')
            c_sgst = Decimal('0.00')
            c_igst = Decimal('0.00')

        cn_taxable_est += c_taxable
        cn_cgst_est += c_cgst
        cn_sgst_est += c_sgst
        cn_igst_est += c_igst

        credit_notes.append({
            'credit_note': cn,
            'credit_note_no': cn.credit_note_no,
            'date': cn.date,
            'invoice_no': inv.invoice_no if inv else "N/A",
            'customer_name': cn.customer.name if cn.customer else "",
            'customer_gstin': cust_gstin,
            'note_type': cn.note_type,
            'reason': cn.reason,
            'taxable_value': quantize_money(c_taxable),
            'cgst_amount': quantize_money(c_cgst),
            'sgst_amount': quantize_money(c_sgst),
            'igst_amount': quantize_money(c_igst),
            'amount': quantize_money(cn.amount),
        })

    # Overall Gross Invoice Totals
    gross_taxable = sum((inv.taxable_total for inv in invoices), Decimal('0.00'))
    gross_cgst = sum((inv.cgst_total for inv in invoices), Decimal('0.00'))
    gross_sgst = sum((inv.sgst_total for inv in invoices), Decimal('0.00'))
    gross_igst = sum((inv.igst_total for inv in invoices), Decimal('0.00'))
    gross_total = sum((inv.grand_total for inv in invoices), Decimal('0.00'))

    # Net Totals (Invoices - Credit Notes)
    net_taxable = gross_taxable - cn_taxable_est
    net_cgst = gross_cgst - cn_cgst_est
    net_sgst = gross_sgst - cn_sgst_est
    net_igst = gross_igst - cn_igst_est
    net_total = gross_total - tot_credits

    # GSTR-3B Section 3.1 Mapping
    gstr3b = {
        'table_3_1_a': {
            'nature_of_supplies': '3.1(a) Outward taxable supplies (other than zero rated, nil rated and exempted)',
            'gross_taxable': quantize_money(gross_taxable),
            'igst': quantize_money(net_igst),
            'cgst': quantize_money(net_cgst),
            'sgst': quantize_money(net_sgst),
            'cess': Decimal('0.00'),
            'total_taxable_value': quantize_money(net_taxable),
            'total_tax': quantize_money(net_cgst + net_sgst + net_igst),
        },
        'gross_invoices': {
            'taxable_value': quantize_money(gross_taxable),
            'cgst': quantize_money(gross_cgst),
            'sgst': quantize_money(gross_sgst),
            'igst': quantize_money(gross_igst),
            'total_tax': quantize_money(gross_cgst + gross_sgst + gross_igst),
            'grand_total': quantize_money(gross_total),
        },
        'credit_notes_deduction': {
            'taxable_value': quantize_money(cn_taxable_est),
            'cgst': quantize_money(cn_cgst_est),
            'sgst': quantize_money(cn_sgst_est),
            'igst': quantize_money(cn_igst_est),
            'total_tax': quantize_money(cn_cgst_est + cn_sgst_est + cn_igst_est),
            'total_credits': quantize_money(tot_credits),
        },
        'net_supplies': {
            'taxable_value': quantize_money(net_taxable),
            'cgst': quantize_money(net_cgst),
            'sgst': quantize_money(net_sgst),
            'igst': quantize_money(net_igst),
            'total_tax': quantize_money(net_cgst + net_sgst + net_igst),
            'net_total': quantize_money(net_total),
        }
    }

    # B2B Totals
    b2b_taxable = sum((r['taxable_value'] for r in b2b_invoices), Decimal('0.00'))
    b2b_cgst = sum((r['cgst_amount'] for r in b2b_invoices), Decimal('0.00'))
    b2b_sgst = sum((r['sgst_amount'] for r in b2b_invoices), Decimal('0.00'))
    b2b_igst = sum((r['igst_amount'] for r in b2b_invoices), Decimal('0.00'))
    b2b_total = sum((r['grand_total'] for r in b2b_invoices), Decimal('0.00'))

    totals = {
        'gross_taxable': quantize_money(gross_taxable),
        'gross_cgst': quantize_money(gross_cgst),
        'gross_sgst': quantize_money(gross_sgst),
        'gross_igst': quantize_money(gross_igst),
        'gross_tax': quantize_money(gross_cgst + gross_sgst + gross_igst),
        'gross_total': quantize_money(gross_total),
        'total_credits': quantize_money(tot_credits),
        'net_taxable': quantize_money(net_taxable),
        'net_cgst': quantize_money(net_cgst),
        'net_sgst': quantize_money(net_sgst),
        'net_igst': quantize_money(net_igst),
        'net_tax': quantize_money(net_cgst + net_sgst + net_igst),
        'net_total': quantize_money(net_total),
        'b2b_count': len(b2b_invoices),
        'b2b_taxable': quantize_money(b2b_taxable),
        'b2b_cgst': quantize_money(b2b_cgst),
        'b2b_sgst': quantize_money(b2b_sgst),
        'b2b_igst': quantize_money(b2b_igst),
        'b2b_total': quantize_money(b2b_total),
        'b2c_count': len(b2c_invoices),
        'b2c_taxable': quantize_money(b2c_taxable),
        'b2c_cgst': quantize_money(b2c_cgst),
        'b2c_sgst': quantize_money(b2c_sgst),
        'b2c_igst': quantize_money(b2c_igst),
        'b2c_total': quantize_money(b2c_total),
        'hsn_count': len(hsn_summary),
        'credit_notes_count': len(credit_notes),
        'invoices_count': len(invoices),
    }

    return GSTSummaryResult(
        b2b_invoices=b2b_invoices,
        b2c_invoices=b2c_invoices,
        b2c_summary=b2c_summary,
        hsn_summary=hsn_summary,
        credit_notes=credit_notes,
        gstr3b=gstr3b,
        totals=totals,
        date_from=df,
        date_to=dt,
    )
