from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, List, Dict, Any

from django.db import transaction
from django.utils import timezone

from core.services import audit
from masters.models import Item
from inventory.services.ledger import post_movement
from sales.models import (
    Invoice,
    CreditNoteSequence,
    CreditNote,
    CreditNoteLine,
    DispatchLine,
)


def generate_next_credit_note_no(financial_year: str, prefix: str = "CN") -> str:
    """
    Generates the next sequential Credit Note number for a financial year (April to March).
    Format: CN/yy-yy/0001 e.g. CN/26-27/0001
    Row-locked with select_for_update inside transaction.atomic so there are no gaps or duplicates.
    """
    with transaction.atomic():
        seq, _ = CreditNoteSequence.objects.select_for_update().get_or_create(
            financial_year=financial_year,
            defaults={'last_number': 0},
        )
        seq.last_number += 1
        seq.save(update_fields=['last_number'])

        return f"{prefix}/{financial_year}/{seq.last_number:04d}"


def cancel_invoice(
    invoice: Invoice,
    reason: str,
    user: Any = None,
) -> CreditNote:
    """
    Cancels an invoice by creating a full credit note, marking the invoice CANCELLED,
    and if dispatched, posting RETURN movements restoring stock.
    Rule 7: Posted invoices are never deleted. Corrections use credit notes or reversing movements.
    Rule 8: Every stock movement stores its source document.
    """
    with transaction.atomic():
        locked_invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
        if locked_invoice.status == 'CANCELLED':
            raise ValueError(f"Invoice {locked_invoice.invoice_no} is already cancelled.")

        # Generate Credit Note sequence number
        cn_no = generate_next_credit_note_no(locked_invoice.financial_year)

        # Create full CreditNote
        credit_note = CreditNote.objects.create(
            credit_note_no=cn_no,
            financial_year=locked_invoice.financial_year,
            invoice=locked_invoice,
            customer=locked_invoice.customer,
            date=timezone.now().date(),
            reason=reason,
            amount=locked_invoice.grand_total,
            note_type='FULL',
            created_by=user,
        )

        # Create credit note lines from invoice lines
        for inv_line in locked_invoice.lines.all():
            CreditNoteLine.objects.create(
                credit_note=credit_note,
                item=inv_line.item,
                quantity=inv_line.quantity,
                rate=inv_line.rate,
                amount=inv_line.line_total,
            )

        # Mark invoice as CANCELLED
        locked_invoice.status = 'CANCELLED'
        locked_invoice.save()

        # If dispatched, post RETURN movements restoring stock
        disp_lines = list(DispatchLine.objects.filter(dispatch__invoice=locked_invoice).select_related('item'))
        restored_qty = Decimal('0.00')

        for dl in disp_lines:
            post_movement(
                item=dl.item,
                qty=dl.quantity,  # positive RETURN movement restores stock
                movement_type='RETURN',
                source=credit_note,
                batch_no=dl.batch_no or None,
                expiry_date=dl.expiry_date or None,
                user=user,
                remarks=f"Stock restored on cancellation of invoice {locked_invoice.invoice_no}",
            )
            restored_qty += dl.quantity

        # Write AuditLog
        audit.log(
            user=user,
            action='CANCEL_INVOICE',
            obj=locked_invoice,
            changes={
                'credit_note_no': credit_note.credit_note_no,
                'amount': str(credit_note.amount),
                'reason': reason,
                'restored_stock_qty': str(restored_qty),
                'restored_lines_count': len(disp_lines),
            },
        )

        return credit_note


def return_goods(
    invoice: Invoice,
    lines: List[Dict[str, Any]],
    user: Any = None,
    reason: str = "Goods return",
) -> CreditNote:
    """
    Posts RETURN stock movements and issues a partial credit note for returned items.
    Rule 7: Corrections use credit notes or reversing movements.
    Rule 8: Source document is stored with every stock movement.
    """
    if not lines:
        raise ValueError("At least one return line is required to process goods return.")

    with transaction.atomic():
        locked_invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
        if locked_invoice.status == 'CANCELLED':
            raise ValueError(f"Cannot process goods return for cancelled invoice {locked_invoice.invoice_no}.")

        invoice_lines = list(locked_invoice.lines.select_related('item').all())

        # Validate and prepare lines
        prepared_lines = []
        total_credit_amount = Decimal('0.00')

        for entry in lines:
            item = entry.get('item')
            if item is None and 'invoice_line' in entry:
                item = entry['invoice_line'].item
            elif item is None and 'item_id' in entry:
                item = Item.objects.get(pk=entry['item_id'])
            elif isinstance(item, int):
                item = Item.objects.get(pk=item)
            elif isinstance(item, str):
                item = Item.objects.get(code=item)

            if item is None:
                raise ValueError(f"Invalid return item: {entry}")

            qty = Decimal(str(entry['quantity'])).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            if qty <= Decimal('0.00'):
                raise ValueError(f"Return quantity must be positive, got {qty} for {item.code}.")

            # Find matching invoice line to inherit rate and taxes
            inv_line = next((l for l in invoice_lines if l.item_id == item.pk), None)
            if not inv_line:
                raise ValueError(f"Item {item.code} is not part of invoice {locked_invoice.invoice_no}.")

            rate = Decimal(str(entry.get('rate', inv_line.rate)))
            taxable = (qty * rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

            # Calculate proportionate tax
            combined_tax_rate = inv_line.cgst_rate + inv_line.sgst_rate + inv_line.igst_rate
            tax_amount = (taxable * (combined_tax_rate / Decimal('100'))).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            line_amount = taxable + tax_amount

            batch_no = entry.get('batch_no', "")
            prepared_lines.append({
                'item': item,
                'quantity': qty,
                'rate': rate,
                'amount': line_amount,
                'batch_no': batch_no,
            })
            total_credit_amount += line_amount

        # Generate sequence number
        cn_no = generate_next_credit_note_no(locked_invoice.financial_year)

        credit_note = CreditNote.objects.create(
            credit_note_no=cn_no,
            financial_year=locked_invoice.financial_year,
            invoice=locked_invoice,
            customer=locked_invoice.customer,
            date=timezone.now().date(),
            reason=reason,
            amount=total_credit_amount,
            note_type='PARTIAL',
            created_by=user,
        )

        for pl in prepared_lines:
            CreditNoteLine.objects.create(
                credit_note=credit_note,
                item=pl['item'],
                quantity=pl['quantity'],
                rate=pl['rate'],
                amount=pl['amount'],
                batch_no=pl['batch_no'],
            )

            # Post RETURN movement
            post_movement(
                item=pl['item'],
                qty=pl['quantity'],
                movement_type='RETURN',
                source=credit_note,
                batch_no=pl['batch_no'] or None,
                user=user,
                remarks=f"Goods return against invoice {locked_invoice.invoice_no}",
            )

        # Write AuditLog
        audit.log(
            user=user,
            action='RETURN_GOODS',
            obj=credit_note,
            changes={
                'credit_note_no': credit_note.credit_note_no,
                'invoice_no': locked_invoice.invoice_no,
                'total_amount': str(credit_note.amount),
                'lines_count': len(prepared_lines),
            },
        )

        return credit_note
