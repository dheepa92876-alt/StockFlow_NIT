from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Union
from django.db.models import Sum

from core.services.money import quantize_money
from masters.models import Customer, Item
from reports.services.helpers import parse_date_filter
from sales.models import CreditNote, Invoice, InvoiceLine


class SalesRegisterResult(dict):
    """Container for sales register rows and totals."""
    def __init__(self, invoices: List[Invoice], credit_notes: List[CreditNote], totals: Dict[str, Any]):
        super().__init__(invoices=invoices, credit_notes=credit_notes, totals=totals)
        self.invoices = invoices
        self.credit_notes = credit_notes
        self.totals = totals


def get_sales_register(
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
) -> SalesRegisterResult:
    """
    Sales Register derived strictly from posted Invoices and Credit Notes.
    Reconciliation requirement:
    sales register total equals the sum of posted invoices minus credit notes.
    """
    df = parse_date_filter(date_from)
    dt = parse_date_filter(date_to)

    inv_qs = Invoice.objects.filter(status='POSTED').select_related('customer', 'order').prefetch_related('lines__item')
    cn_qs = CreditNote.objects.all().select_related('customer', 'invoice')

    if df:
        inv_qs = inv_qs.filter(invoice_date__gte=df)
        cn_qs = cn_qs.filter(date__gte=df)
    if dt:
        inv_qs = inv_qs.filter(invoice_date__lte=dt)
        cn_qs = cn_qs.filter(date__lte=dt)

    invoices = list(inv_qs.order_by('invoice_date', 'id'))
    credit_notes = list(cn_qs.order_by('date', 'id'))

    tot_taxable = Decimal('0.00')
    tot_cgst = Decimal('0.00')
    tot_sgst = Decimal('0.00')
    tot_igst = Decimal('0.00')
    tot_round_off = Decimal('0.00')
    gross_total = Decimal('0.00')

    for inv in invoices:
        tot_taxable += inv.taxable_total
        tot_cgst += inv.cgst_total
        tot_sgst += inv.sgst_total
        tot_igst += inv.igst_total
        tot_round_off += inv.round_off
        gross_total += inv.grand_total

    tot_credits = sum((cn.amount for cn in credit_notes), Decimal('0.00'))
    net_total = gross_total - tot_credits

    totals = {
        'gross_taxable': quantize_money(tot_taxable),
        'gross_cgst': quantize_money(tot_cgst),
        'gross_sgst': quantize_money(tot_sgst),
        'gross_igst': quantize_money(tot_igst),
        'gross_tax': quantize_money(tot_cgst + tot_sgst + tot_igst),
        'gross_round_off': quantize_money(tot_round_off),
        'gross_total': quantize_money(gross_total),
        'total_credits': quantize_money(tot_credits),
        'net_total': quantize_money(net_total),
        'invoices_count': len(invoices),
        'credit_notes_count': len(credit_notes),
    }

    return SalesRegisterResult(invoices=invoices, credit_notes=credit_notes, totals=totals)


def get_customer_wise_sales(
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
) -> Dict[str, Any]:
    """
    Aggregates sales by customer from posted invoices and credit notes.
    """
    df = parse_date_filter(date_from)
    dt = parse_date_filter(date_to)

    inv_qs = Invoice.objects.filter(status='POSTED').select_related('customer')
    cn_qs = CreditNote.objects.all().select_related('customer')

    if df:
        inv_qs = inv_qs.filter(invoice_date__gte=df)
        cn_qs = cn_qs.filter(date__gte=df)
    if dt:
        inv_qs = inv_qs.filter(invoice_date__lte=dt)
        cn_qs = cn_qs.filter(date__lte=dt)

    customers_map: Dict[int, Dict[str, Any]] = {}

    for inv in inv_qs:
        cust = inv.customer
        if cust.id not in customers_map:
            customers_map[cust.id] = {
                'id': cust.id,
                'customer_id': cust.id,
                'customer': cust,
                'name': cust.name,
                'state': cust.state,
                'gstin': cust.gstin,
                'invoice_count': 0,
                'invoices_count': 0,
                'taxable_total': Decimal('0.00'),
                'cgst_total': Decimal('0.00'),
                'sgst_total': Decimal('0.00'),
                'igst_total': Decimal('0.00'),
                'gross_total': Decimal('0.00'),
                'credits_total': Decimal('0.00'),
                'net_sales': Decimal('0.00'),
            }
        c_entry = customers_map[cust.id]
        c_entry['invoice_count'] += 1
        c_entry['invoices_count'] += 1
        c_entry['taxable_total'] += inv.taxable_total
        c_entry['cgst_total'] += inv.cgst_total
        c_entry['sgst_total'] += inv.sgst_total
        c_entry['igst_total'] += inv.igst_total
        c_entry['gross_total'] += inv.grand_total

    for cn in cn_qs:
        cust = cn.customer
        if cust.id not in customers_map:
            customers_map[cust.id] = {
                'id': cust.id,
                'customer_id': cust.id,
                'customer': cust,
                'name': cust.name,
                'state': cust.state,
                'gstin': cust.gstin,
                'invoice_count': 0,
                'invoices_count': 0,
                'taxable_total': Decimal('0.00'),
                'cgst_total': Decimal('0.00'),
                'sgst_total': Decimal('0.00'),
                'igst_total': Decimal('0.00'),
                'gross_total': Decimal('0.00'),
                'credits_total': Decimal('0.00'),
                'net_sales': Decimal('0.00'),
            }
        customers_map[cust.id]['credits_total'] += cn.amount

    rows = []
    tot_taxable = Decimal('0.00')
    tot_gross = Decimal('0.00')
    tot_credits = Decimal('0.00')
    tot_net = Decimal('0.00')

    for entry in sorted(customers_map.values(), key=lambda x: x['name']):
        entry['taxable_total'] = quantize_money(entry['taxable_total'])
        entry['cgst_total'] = quantize_money(entry['cgst_total'])
        entry['sgst_total'] = quantize_money(entry['sgst_total'])
        entry['igst_total'] = quantize_money(entry['igst_total'])
        entry['total_tax'] = quantize_money(entry['cgst_total'] + entry['sgst_total'] + entry['igst_total'])
        entry['gross_total'] = quantize_money(entry['gross_total'])
        entry['credits_total'] = quantize_money(entry['credits_total'])
        entry['net_sales'] = quantize_money(entry['gross_total'] - entry['credits_total'])

        tot_taxable += entry['taxable_total']
        tot_gross += entry['gross_total']
        tot_credits += entry['credits_total']
        tot_net += entry['net_sales']
        rows.append(entry)

    totals = {
        'total_taxable': quantize_money(tot_taxable),
        'total_gross': quantize_money(tot_gross),
        'total_credits': quantize_money(tot_credits),
        'total_net_sales': quantize_money(tot_net),
        'customer_count': len(rows),
    }

    return {'rows': rows, 'totals': totals}


def get_product_wise_sales(
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
) -> Dict[str, Any]:
    """
    Aggregates sales by finished product variant from posted invoice lines.
    """
    df = parse_date_filter(date_from)
    dt = parse_date_filter(date_to)

    lines_qs = InvoiceLine.objects.filter(
        invoice__status='POSTED'
    ).select_related('item', 'unit', 'invoice')

    if df:
        lines_qs = lines_qs.filter(invoice__invoice_date__gte=df)
    if dt:
        lines_qs = lines_qs.filter(invoice__invoice_date__lte=dt)

    products_map: Dict[int, Dict[str, Any]] = {}

    for line in lines_qs:
        item = line.item
        if item.id not in products_map:
            products_map[item.id] = {
                'id': item.id,
                'item_id': item.id,
                'product_id': item.id,
                'item': item,
                'product': item,
                'code': item.code,
                'name': item.name,
                'unit': line.unit.code,
                'quantity_sold': Decimal('0.00'),
                'quantity': Decimal('0.00'),
                'taxable_value': Decimal('0.00'),
                'cgst_amount': Decimal('0.00'),
                'sgst_amount': Decimal('0.00'),
                'igst_amount': Decimal('0.00'),
                'line_total': Decimal('0.00'),
            }
        p_entry = products_map[item.id]
        p_entry['quantity_sold'] += line.quantity
        p_entry['quantity'] += line.quantity
        p_entry['taxable_value'] += line.taxable_value
        p_entry['cgst_amount'] += line.cgst_amount
        p_entry['sgst_amount'] += line.sgst_amount
        p_entry['igst_amount'] += line.igst_amount
        p_entry['line_total'] += line.line_total

    rows = []
    tot_qty = Decimal('0.00')
    tot_taxable = Decimal('0.00')
    tot_tax = Decimal('0.00')
    tot_sales = Decimal('0.00')

    for entry in sorted(products_map.values(), key=lambda x: x['code']):
        entry['taxable_value'] = quantize_money(entry['taxable_value'])
        entry['cgst_amount'] = quantize_money(entry['cgst_amount'])
        entry['sgst_amount'] = quantize_money(entry['sgst_amount'])
        entry['igst_amount'] = quantize_money(entry['igst_amount'])
        tax_sum = entry['cgst_amount'] + entry['sgst_amount'] + entry['igst_amount']
        entry['tax_amount'] = quantize_money(tax_sum)
        entry['line_total'] = quantize_money(entry['line_total'])

        if entry['quantity_sold'] > Decimal('0'):
            entry['avg_rate'] = quantize_money(entry['taxable_value'] / entry['quantity_sold'])
        else:
            entry['avg_rate'] = Decimal('0.00')

        tot_qty += entry['quantity_sold']
        tot_taxable += entry['taxable_value']
        tot_tax += entry['tax_amount']
        tot_sales += entry['line_total']
        rows.append(entry)

    totals = {
        'total_quantity': tot_qty,
        'total_taxable': quantize_money(tot_taxable),
        'total_tax': quantize_money(tot_tax),
        'total_sales': quantize_money(tot_sales),
        'product_count': len(rows),
    }

    return {'rows': rows, 'totals': totals}
