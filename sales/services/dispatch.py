from datetime import date
from decimal import Decimal
from typing import Optional, List, Dict, Any

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.permissions import is_admin, is_owner
from core.services import audit
from masters.models import Item
from inventory.models import StockMovement
from inventory.services.ledger import (
    get_balance,
    get_batch_balances,
    post_movement,
    InsufficientStockError,
)
from sales.models import Order, Invoice, InvoiceLine, Dispatch, DispatchLine


def dispatch_invoice(
    invoice: Invoice,
    user: Any,
    lines: Optional[List[Dict[str, Any]]] = None,
    dispatch_date: Optional[date] = None,
    remarks: str = "",
    override_expired: bool = False,
    override_reason: str = "",
) -> Dispatch:
    """
    Dispatches goods against a GST Invoice.
    Rule 1: Use Decimal for ALL money and quantities. Never float.
    Rule 4: Stock is real-time: posted movement immediately reflects.
    Rule 5: Stock checks that lead to dispatch must lock rows (select_for_update inside transaction.atomic)
            so two users cannot use the same stock.
    Rule 7: Every edit is written to AuditLog with user and time.
    Rule 8: Every stock movement stores its source document (type and id).

    - Picks batches First-Expiry-First-Out (earliest expiry first, nulls last, using get_batch_balances).
    - Supports partial dispatch.
    - Sets order status to DISPATCHED when the invoice (and order) is fully dispatched.
    - Writes AuditLog.
    """
    with transaction.atomic():
        # Lock invoice row
        locked_invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)

        if locked_invoice.status == 'CANCELLED':
            raise ValueError(f"Cannot dispatch cancelled invoice {locked_invoice.invoice_no}.")

        invoice_lines = list(locked_invoice.lines.select_related('item').all())
        if not invoice_lines:
            raise ValueError(f"Invoice {locked_invoice.invoice_no} has no lines to dispatch.")

        # Calculate already dispatched quantities per item for this invoice
        dispatched_agg = (
            DispatchLine.objects.filter(dispatch__invoice=locked_invoice)
            .values('item_id')
            .annotate(total_dispatched=Sum('quantity'))
        )
        dispatched_map = {row['item_id']: row['total_dispatched'] for row in dispatched_agg}

        # Determine dispatch requirements per item
        items_to_dispatch = []
        if lines is None:
            # Dispatch all remaining undispatched quantities
            for inv_line in invoice_lines:
                already = dispatched_map.get(inv_line.item_id, Decimal('0.00'))
                remaining = inv_line.quantity - already
                if remaining > Decimal('0.00'):
                    items_to_dispatch.append({
                        'item': inv_line.item,
                        'quantity': remaining,
                    })
            if not items_to_dispatch:
                raise ValueError(f"Invoice {locked_invoice.invoice_no} is already fully dispatched.")
        else:
            # Custom / partial dispatch line specification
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
                    raise ValueError(f"Invalid dispatch line item: {entry}")

                qty = Decimal(str(entry['quantity']))
                if qty <= Decimal('0.00'):
                    raise ValueError(f"Dispatch quantity must be positive, got {qty} for {item.code}.")

                # Check against invoice total and previously dispatched
                inv_line = next((l for l in invoice_lines if l.item_id == item.pk), None)
                if not inv_line:
                    raise ValueError(f"Item {item.code} is not part of invoice {locked_invoice.invoice_no}.")

                already = dispatched_map.get(item.pk, Decimal('0.00'))
                remaining = inv_line.quantity - already
                if qty > remaining:
                    raise ValueError(
                        f"Attempting to dispatch {qty} of {item.code}, but only {remaining} remains on invoice."
                    )

                # Update dispatched_map for duplicate item entries in same request if any
                dispatched_map[item.pk] = already + qty
                items_to_dispatch.append({
                    'item': item,
                    'quantity': qty,
                })

        # Generate unique dispatch number
        prev_disp_count = Dispatch.objects.filter(invoice=locked_invoice).count() + 1
        dispatch_no = f"DSP-{locked_invoice.invoice_no}-{prev_disp_count}"

        actual_date = dispatch_date or timezone.now().date()
        dispatch = Dispatch.objects.create(
            dispatch_no=dispatch_no,
            invoice=locked_invoice,
            date=actual_date,
            created_by=user,
            remarks=remarks,
        )

        audit_lines = []

        # Process each item: lock item row and pick batches FEFO
        for entry in items_to_dispatch:
            item = entry['item']
            needed_qty = entry['quantity']

            # Row-lock the item to prevent race conditions (Rule 5)
            locked_item = Item.objects.select_for_update().get(pk=item.pk)

            # Check total ledger balance
            current_balance = get_balance(locked_item)
            if current_balance < needed_qty:
                raise InsufficientStockError(
                    f"Insufficient stock for {locked_item.name} ({locked_item.code}). "
                    f"Available: {current_balance}, required: {needed_qty}."
                )

            # Get batch balances (ordered earliest expiry first, nulls last)
            batches = get_batch_balances(locked_item)
            remaining_to_pick = needed_qty

            for b in batches:
                if remaining_to_pick <= Decimal('0.00'):
                    break
                batch_balance = b['balance']
                if batch_balance <= Decimal('0.00'):
                    continue

                batch_no = b['batch_no']
                expiry = b['expiry_date']

                # Block dispatch of expired batches unless Admin/Owner overrides with recorded reason
                if expiry and expiry < actual_date:
                    if not override_expired:
                        raise ValueError(
                            f"Batch {batch_no} of {locked_item.name} expired on {expiry}. Dispatch of expired batches is blocked."
                        )
                    if not (getattr(user, 'is_superuser', False) or is_admin(user) or is_owner(user)):
                        raise PermissionDenied("Only an Administrator or Owner can override expired batch dispatch.")
                    if not override_reason.strip():
                        raise ValueError("A recorded reason is strictly required to override expired batch dispatch.")

                    # Log override to AuditLog
                    audit.log(
                        user,
                        'OVERRIDE_EXPIRED_DISPATCH',
                        dispatch,
                        changes={
                            'item': locked_item.code,
                            'batch_no': batch_no,
                            'expiry_date': expiry.isoformat(),
                            'reason': override_reason.strip(),
                            'invoice_no': locked_invoice.invoice_no,
                        }
                    )

                take_qty = min(remaining_to_pick, batch_balance)

                # Post negative DISPATCH movement
                post_movement(
                    item=locked_item,
                    qty=take_qty,
                    movement_type='DISPATCH',
                    source=dispatch,
                    batch_no=batch_no,
                    expiry_date=expiry,
                    user=user,
                    remarks=f"Dispatched on {dispatch_no} for {locked_invoice.invoice_no}",
                )

                DispatchLine.objects.create(
                    dispatch=dispatch,
                    item=locked_item,
                    quantity=take_qty,
                    batch_no=batch_no,
                    expiry_date=expiry,
                )

                audit_lines.append({
                    'item': locked_item.code,
                    'qty': str(take_qty),
                    'batch_no': batch_no,
                    'expiry': expiry.isoformat() if expiry else None,
                })

                remaining_to_pick -= take_qty

            # If there is unbatched stock in the ledger
            if remaining_to_pick > Decimal('0.00'):
                post_movement(
                    item=locked_item,
                    qty=remaining_to_pick,
                    movement_type='DISPATCH',
                    source=dispatch,
                    batch_no=None,
                    expiry_date=None,
                    user=user,
                    remarks=f"Dispatched on {dispatch_no} for {locked_invoice.invoice_no} (unbatched)",
                )

                DispatchLine.objects.create(
                    dispatch=dispatch,
                    item=locked_item,
                    quantity=remaining_to_pick,
                    batch_no="",
                    expiry_date=None,
                )

                audit_lines.append({
                    'item': locked_item.code,
                    'qty': str(remaining_to_pick),
                    'batch_no': "",
                    'expiry': None,
                })

                remaining_to_pick = Decimal('0.00')

        # Check if invoice is fully dispatched
        total_invoiced_qty = sum((l.quantity for l in invoice_lines), Decimal('0.00'))
        total_dispatched_qty = (
            DispatchLine.objects.filter(dispatch__invoice=locked_invoice)
            .aggregate(total=Sum('quantity'))['total']
            or Decimal('0.00')
        )

        if total_dispatched_qty >= total_invoiced_qty:
            # Set order status to DISPATCHED
            if locked_invoice.order:
                order = locked_invoice.order
                order.status = 'DISPATCHED'
                order.save(update_fields=['status'])

        # Write AuditLog
        audit.log(
            user=user,
            action='DISPATCH_INVOICE',
            obj=dispatch,
            changes={
                'dispatch_no': dispatch.dispatch_no,
                'invoice_no': locked_invoice.invoice_no,
                'total_dispatched_qty': str(total_dispatched_qty),
                'total_invoiced_qty': str(total_invoiced_qty),
                'fully_dispatched': total_dispatched_qty >= total_invoiced_qty,
                'lines': audit_lines,
            },
        )

        return dispatch
