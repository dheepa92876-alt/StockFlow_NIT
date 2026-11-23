from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Union
from django.db.models import Sum

from core.services.money import quantize_money
from masters.models import Customer
from reports.services.helpers import parse_date_filter
from sales.models import CreditNote, Invoice, Payment
from sales.services.payment import ageing, get_customer_outstanding


def get_collections_report(
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
) -> Dict[str, Any]:
    """
    Collections Report: Cash/Bank/UPI payments received from customers within date range.
    """
    df = parse_date_filter(date_from)
    dt = parse_date_filter(date_to)

    payments_qs = Payment.objects.select_related('customer', 'invoice')
    if df:
        payments_qs = payments_qs.filter(date__gte=df)
    if dt:
        payments_qs = payments_qs.filter(date__lte=dt)

    payments = list(payments_qs.order_by('-date', '-id'))
    total_amount = sum((p.amount for p in payments), Decimal('0.00'))

    # Mode breakdown
    modes_agg: Dict[str, Decimal] = {}
    for p in payments:
        modes_agg[p.mode] = modes_agg.get(p.mode, Decimal('0.00')) + p.amount

    return {
        'payments': payments,
        'total_amount': quantize_money(total_amount),
        'payment_count': len(payments),
        'modes_summary': {m: quantize_money(amt) for m, amt in modes_agg.items()},
        'date_from': df,
        'date_to': dt,
    }


def get_outstanding_report(
    as_of: Optional[Union[date, str]] = None,
) -> Dict[str, Any]:
    """
    Customer Outstanding Report:
    Outstanding per customer = Total Invoices - Payments - Credit Notes.
    """
    as_of_date = parse_date_filter(as_of) or date.today()
    customers = Customer.objects.all().order_by('name')

    rows = []
    tot_billed = Decimal('0.00')
    tot_collected = Decimal('0.00')
    tot_credits = Decimal('0.00')
    tot_outstanding = Decimal('0.00')

    for cust in customers:
        # 1. Total Invoices billed
        inv_agg = Invoice.objects.filter(
            customer=cust,
            status='POSTED',
            invoice_date__lte=as_of_date
        ).aggregate(total=Sum('grand_total'))['total']
        billed = inv_agg if inv_agg is not None else Decimal('0.00')

        # 2. Total Payments
        pay_agg = Payment.objects.filter(
            customer=cust,
            date__lte=as_of_date
        ).aggregate(total=Sum('amount'))['total']
        collected = pay_agg if pay_agg is not None else Decimal('0.00')

        # 3. Total Credit Notes
        cn_agg = CreditNote.objects.filter(
            customer=cust,
            date__lte=as_of_date
        ).aggregate(total=Sum('amount'))['total']
        credits = cn_agg if cn_agg is not None else Decimal('0.00')

        outstanding = get_customer_outstanding(cust, as_of=as_of_date)

        tot_billed += billed
        tot_collected += collected
        tot_credits += credits
        tot_outstanding += outstanding

        rows.append({
            'customer': cust,
            'name': cust.name,
            'state': cust.state,
            'gstin': cust.gstin,
            'billed': quantize_money(billed),
            'collected': quantize_money(collected),
            'credits': quantize_money(credits),
            'outstanding': quantize_money(outstanding),
        })

    totals = {
        'total_billed': quantize_money(tot_billed),
        'total_collected': quantize_money(tot_collected),
        'total_credits': quantize_money(tot_credits),
        'total_outstanding': quantize_money(tot_outstanding),
        'customer_count': len(rows),
    }

    return {
        'rows': rows,
        'totals': totals,
        'as_of': as_of_date,
    }


def get_ageing_report(
    as_of: Optional[Union[date, str]] = None,
) -> Dict[str, Any]:
    """
    Customer Ageing Report:
    Buckets outstanding invoices by invoice date: 0-30, 31-60, 61-90, 90+ days.
    """
    as_of_date = parse_date_filter(as_of) or date.today()
    ageing_rows = ageing(as_of=as_of_date)

    tot_0_30 = Decimal('0.00')
    tot_31_60 = Decimal('0.00')
    tot_61_90 = Decimal('0.00')
    tot_90_plus = Decimal('0.00')
    tot_ageing = Decimal('0.00')

    for row in ageing_rows:
        tot_0_30 += row.bucket_0_30
        tot_31_60 += row.bucket_31_60
        tot_61_90 += row.bucket_61_90
        tot_90_plus += row.bucket_90_plus
        tot_ageing += row.total

    totals = {
        'bucket_0_30': quantize_money(tot_0_30),
        'bucket_31_60': quantize_money(tot_31_60),
        'bucket_61_90': quantize_money(tot_61_90),
        'bucket_90_plus': quantize_money(tot_90_plus),
        'total': quantize_money(tot_ageing),
    }

    return {
        'rows': ageing_rows,
        'totals': totals,
        'as_of': as_of_date,
    }
