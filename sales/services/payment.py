from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, Union, List, Dict, Any

from django.db import transaction, models
from django.db.models import Sum
from django.utils import timezone

from core.services import audit
from masters.models import Customer
from sales.models import Invoice, Payment, CreditNote


class PaymentList(list):
    """
    List of Payment instances created during an allocated receipt,
    supporting list indexing/iteration, as well as .amount and .customer helpers.
    """
    @property
    def amount(self) -> Decimal:
        return sum((p.amount for p in self), Decimal('0.00'))

    @property
    def customer(self):
        return self[0].customer if self else None

    @property
    def pk(self):
        return self[0].pk if self else None

    @property
    def id(self):
        return self[0].id if self else None


class AgeingRow(dict):
    """
    Data row for customer ageing report supporting both dict keys
    ['0-30', '31-60', '61-90', '90+', 'total'] and attributes.
    """
    def __init__(self, customer, b_0_30, b_31_60, b_61_90, b_90_plus, total, on_account=Decimal('0.00')):
        super().__init__(
            customer=customer,
            bucket_0_30=b_0_30,
            bucket_31_60=b_31_60,
            bucket_61_90=b_61_90,
            bucket_90_plus=b_90_plus,
            total=total,
            on_account=on_account,
        )
        self['0-30'] = b_0_30
        self['31-60'] = b_31_60
        self['61-90'] = b_61_90
        self['90+'] = b_90_plus
        self['total'] = total

        self.customer = customer
        self.bucket_0_30 = b_0_30
        self.bucket_31_60 = b_31_60
        self.bucket_61_90 = b_61_90
        self.bucket_90_plus = b_90_plus
        self.total = total
        self.on_account = on_account


class AgeingReport(list):
    """
    Container for ageing report supporting list iteration and customer subscripting:
    report[customer] -> AgeingRow
    """
    def __getitem__(self, key):
        if isinstance(key, int) and not isinstance(key, bool):
            return super().__getitem__(key)
        for row in self:
            if row['customer'] == key:
                return row
            if getattr(key, 'pk', None) and row['customer'].pk == key.pk:
                return row
            if isinstance(key, str) and (row['customer'].name == key or str(row['customer'].pk) == key):
                return row
        raise KeyError(f"Customer {key} not found in ageing report.")


def get_invoice_outstanding(invoice: Invoice, as_of: Optional[date] = None) -> Decimal:
    """
    Calculates outstanding amount on an invoice:
    invoice total - payments - credit notes.
    Cancelled invoices return 0.00.
    """
    if invoice.status == 'CANCELLED':
        return Decimal('0.00')

    payments_qs = Payment.objects.filter(invoice=invoice)
    credits_qs = CreditNote.objects.filter(invoice=invoice)

    if as_of:
        payments_qs = payments_qs.filter(date__lte=as_of)
        credits_qs = credits_qs.filter(date__lte=as_of)

    paid = payments_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    credited = credits_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    outstanding = invoice.grand_total - paid - credited
    return max(Decimal('0.00'), outstanding.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def get_customer_outstanding(customer: Customer, as_of: Optional[date] = None) -> Decimal:
    """
    Calculates total outstanding for a customer:
    all invoices - all payments (including on-account) - all credit notes.
    """
    inv_qs = Invoice.objects.filter(customer=customer).exclude(status='CANCELLED')
    pay_qs = Payment.objects.filter(customer=customer)
    cn_qs = CreditNote.objects.filter(customer=customer)

    if as_of:
        inv_qs = inv_qs.filter(invoice_date__lte=as_of)
        pay_qs = pay_qs.filter(date__lte=as_of)
        cn_qs = cn_qs.filter(date__lte=as_of)

    total_invoiced = inv_qs.aggregate(total=Sum('grand_total'))['total'] or Decimal('0.00')
    total_paid = pay_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    total_credited = cn_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    outstanding = total_invoiced - total_paid - total_credited
    return outstanding.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def record_payment(
    customer: Customer,
    amount: Union[Decimal, str, int, float],
    mode: str = 'BANK_TRANSFER',
    reference: str = "",
    date: Optional[date] = None,
    invoice: Optional[Invoice] = None,
    allocate_oldest_first: bool = False,
    user: Any = None,
    remarks: str = "",
) -> Union[Payment, PaymentList]:
    """
    Records customer payment receipt.
    Rule 1: Use Decimal for ALL money.
    - Validates amount > 0.
    - Supports specific invoice payment or on-account payment (invoice=None).
    - Supports allocating one payment across invoices oldest first.
    - Writes AuditLog.
    """
    decimal_amount = Decimal(str(amount)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if decimal_amount <= Decimal('0.00'):
        raise ValueError(f"Payment amount must be greater than zero, got {decimal_amount}.")

    actual_date = date or timezone.now().date()

    with transaction.atomic():
        if invoice is not None:
            # Specific invoice payment
            locked_invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
            if locked_invoice.status == 'CANCELLED':
                raise ValueError(f"Cannot record payment for cancelled invoice {locked_invoice.invoice_no}.")
            if locked_invoice.customer_id != customer.pk:
                raise ValueError("Invoice customer does not match the payment customer.")

            payment = Payment.objects.create(
                customer=customer,
                invoice=locked_invoice,
                amount=decimal_amount,
                mode=mode,
                reference=reference,
                date=actual_date,
                created_by=user,
                remarks=remarks,
            )

            audit.log(
                user=user,
                action='RECORD_PAYMENT',
                obj=payment,
                changes={
                    'payment_id': payment.pk,
                    'customer': customer.name,
                    'invoice_no': locked_invoice.invoice_no,
                    'amount': str(decimal_amount),
                    'mode': mode,
                    'reference': reference,
                },
            )
            return payment

        elif allocate_oldest_first:
            # Allocate payment across open invoices oldest first
            open_invoices = (
                Invoice.objects.filter(customer=customer, status='POSTED')
                .order_by('invoice_date', 'id')
                .select_for_update()
            )

            remaining_amt = decimal_amount
            created_payments = []

            for inv in open_invoices:
                if remaining_amt <= Decimal('0.00'):
                    break
                inv_outstanding = get_invoice_outstanding(inv, as_of=actual_date)
                if inv_outstanding > Decimal('0.00'):
                    alloc_amt = min(remaining_amt, inv_outstanding)
                    p = Payment.objects.create(
                        customer=customer,
                        invoice=inv,
                        amount=alloc_amt,
                        mode=mode,
                        reference=reference,
                        date=actual_date,
                        created_by=user,
                        remarks=remarks,
                    )
                    created_payments.append(p)
                    remaining_amt -= alloc_amt

            # Any unallocated balance becomes an on-account payment
            if remaining_amt > Decimal('0.00'):
                p_rem = Payment.objects.create(
                    customer=customer,
                    invoice=None,
                    amount=remaining_amt,
                    mode=mode,
                    reference=reference,
                    date=actual_date,
                    created_by=user,
                    remarks=remarks or "On-account advance balance",
                )
                created_payments.append(p_rem)

            result = PaymentList(created_payments)
            audit.log(
                user=user,
                action='RECORD_PAYMENT_ALLOCATED',
                obj=customer,
                changes={
                    'total_amount': str(decimal_amount),
                    'allocated_payments_count': len(created_payments),
                    'customer': customer.name,
                },
            )
            return result

        else:
            # On-account payment without auto-allocation
            payment = Payment.objects.create(
                customer=customer,
                invoice=None,
                amount=decimal_amount,
                mode=mode,
                reference=reference,
                date=actual_date,
                created_by=user,
                remarks=remarks or "On-account payment",
            )

            audit.log(
                user=user,
                action='RECORD_PAYMENT_ON_ACCOUNT',
                obj=payment,
                changes={
                    'payment_id': payment.pk,
                    'customer': customer.name,
                    'amount': str(decimal_amount),
                    'mode': mode,
                    'reference': reference,
                },
            )
            return payment


def ageing(as_of: Optional[date] = None, customer: Optional[Customer] = None) -> AgeingReport:
    """
    Ageing report by invoice date: 0-30, 31-60, 61-90, 90+ days, per customer.
    Outstanding per invoice = invoice total - payments - credit notes.
    """
    report_date = as_of or timezone.now().date()

    if customer is not None:
        customers = [customer]
    else:
        # Customers with invoices or payments
        cust_ids = set(
            Invoice.objects.exclude(status='CANCELLED').values_list('customer_id', flat=True)
        ) | set(Payment.objects.values_list('customer_id', flat=True))
        customers = list(Customer.objects.filter(id__in=cust_ids).order_by('name'))

    rows = []
    for cust in customers:
        b_0_30 = Decimal('0.00')
        b_31_60 = Decimal('0.00')
        b_61_90 = Decimal('0.00')
        b_90_plus = Decimal('0.00')

        invoices = (
            Invoice.objects.filter(customer=cust, invoice_date__lte=report_date)
            .exclude(status='CANCELLED')
            .order_by('invoice_date', 'id')
        )

        for inv in invoices:
            inv_out = get_invoice_outstanding(inv, as_of=report_date)
            if inv_out <= Decimal('0.00'):
                continue

            age_days = (report_date - inv.invoice_date).days
            if age_days <= 30:
                b_0_30 += inv_out
            elif age_days <= 60:
                b_31_60 += inv_out
            elif age_days <= 90:
                b_61_90 += inv_out
            else:
                b_90_plus += inv_out

        # On-account unallocated payments
        on_account_qs = Payment.objects.filter(customer=cust, invoice__isnull=True, date__lte=report_date)
        on_account_sum = on_account_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

        total_outstanding = (b_0_30 + b_31_60 + b_61_90 + b_90_plus) - on_account_sum
        total_outstanding = total_outstanding.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        rows.append(
            AgeingRow(
                customer=cust,
                b_0_30=b_0_30.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
                b_31_60=b_31_60.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
                b_61_90=b_61_90.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
                b_90_plus=b_90_plus.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
                total=total_outstanding,
                on_account=on_account_sum.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
            )
        )

    return AgeingReport(rows)
