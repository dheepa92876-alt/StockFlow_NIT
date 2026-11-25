from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Union
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import models, transaction
from django.db.models import Sum, F
from django.utils import timezone

from core.permissions import filter_salesman_queryset, is_salesman, is_admin, is_owner
from core.services import audit
from core.services.money import quantize_money
from inventory.services.ledger import get_balance, InsufficientStockError
from masters.models import Customer, CustomerPrice, Item, PriceListLine
from sales.models import Order, OrderLine, OrderQuerySet


class StockCheckResult(list):
    """
    List of stock check line dicts supporting:
    - iteration: for line in result
    - index by item or item code: result[item] or result['FG-MURUKKU-200']
    - result.has_shortage: True if any line has shortage > 0
    - result.shortages: {item: shortage} map for lines with shortage
    """
    @property
    def has_shortage(self) -> bool:
        return any(entry['shortage'] > Decimal('0.00') for entry in self)

    @property
    def shortages(self) -> dict:
        return {entry['item']: entry['shortage'] for entry in self if entry['shortage'] > Decimal('0.00')}

    def __getitem__(self, key):
        if isinstance(key, int) and not isinstance(key, bool):
            return super().__getitem__(key)
        for entry in self:
            if entry['item'] == key:
                return entry
            if getattr(key, 'pk', None) and entry['item'].pk == key.pk:
                return entry
            if isinstance(key, str) and (entry['item'].code == key or entry.get('item_code') == key):
                return entry
        raise KeyError(f"Item {key} not found in stock check result.")


def get_item_price_for_customer(customer: Customer, item: Item) -> Decimal:
    """
    Look up price:
    1. Customer-specific price override from CustomerPrice
    2. Active PriceListLine
    3. Default to 0.00
    """
    cust_price = (
        CustomerPrice.objects.filter(customer=customer, item=item)
        .order_by('-effective_from')
        .first()
    )
    if cust_price:
        return quantize_money(cust_price.price)

    price_line = (
        PriceListLine.objects.filter(item=item, price_list__is_active=True)
        .order_by('-effective_from')
        .first()
    )
    if price_line:
        return quantize_money(price_line.price)

    return Decimal('0.00')


def create_order(
    salesman: Any,
    customer: Customer,
    lines: List[Dict[str, Any]],
    client_uuid: Optional[str] = None,
    remarks: str = "",
) -> Order:
    """
    Create a new Sales Order.
    - Idempotency: If client_uuid already exists, return the existing order.
    - Security: Salesmen can only order for their own customers.
    - Pricing: Takes prices from CustomerPrice, else PriceList.
    """
    # 1. Idempotency check for offline sync
    if client_uuid:
        existing = Order.objects.filter(client_uuid=client_uuid).first()
        if existing:
            return existing

    # 2. Salesman scoping check
    if is_salesman(salesman) and not (is_admin(salesman) or is_owner(salesman) or getattr(salesman, 'is_superuser', False)):
        if customer.assigned_salesman and customer.assigned_salesman != salesman:
            raise PermissionDenied(f"Salesman {salesman.username} cannot order for customer {customer.name}.")

    # 3. Create Order and OrderLine instances
    with transaction.atomic():
        order_no = f"SO-{timezone.now().strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:4].upper()}"

        order = Order.objects.create(
            order_no=order_no,
            customer=customer,
            salesman=salesman,
            status='SUBMITTED',
            remarks=remarks,
            client_uuid=client_uuid,
        )

        any_line_flagged = False
        mismatches = []

        for l_data in lines:
            item = l_data['item']
            raw_qty = l_data.get('ordered_qty') if 'ordered_qty' in l_data else l_data.get('quantity')
            ordered_qty = Decimal(str(raw_qty))

            # Determine price: explicit price, else CustomerPrice, else PriceList
            current_active_price = get_item_price_for_customer(customer, item)
            line_flagged = False
            orig_price = None

            if 'price' in l_data and l_data['price'] is not None:
                submitted_price = quantize_money(Decimal(str(l_data['price'])))
                # If a synced order's price has changed since it was taken, keep the price shown to the salesman but flag it for the admin.
                if current_active_price > Decimal('0.00') and submitted_price != current_active_price:
                    line_flagged = True
                    any_line_flagged = True
                    orig_price = current_active_price
                    mismatches.append(f"{item.name} (offline ₹{submitted_price} vs current ₹{current_active_price})")
                price = submitted_price
            else:
                price = current_active_price

            OrderLine.objects.create(
                order=order,
                item=item,
                ordered_qty=ordered_qty,
                approved_qty=Decimal('0.00'),
                price=price,
                flagged=line_flagged,
                original_price=orig_price,
            )

        if any_line_flagged:
            order.price_flagged = True
            flag_note = f"[PRICE CHANGED: {'; '.join(mismatches)}]"
            order.remarks = f"{order.remarks} {flag_note}".strip()
            order.save(update_fields=['price_flagged', 'remarks'])

        audit.log(
            salesman,
            'CREATE',
            order,
            changes={
                'order_no': order.order_no,
                'customer': customer.name,
                'client_uuid': client_uuid,
                'price_flagged': any_line_flagged,
            }
        )
        return order


def check_stock(order: Order) -> StockCheckResult:
    """
    Check stock availability for an order.
    Returns per line: ordered, available, shortage.
    Available = finished-goods ledger balance minus quantities already approved but not yet dispatched on other orders.
    """
    results = StockCheckResult()

    for line in order.lines.select_related('item').all():
        item = line.item

        # Finished-goods real-time balance from ledger
        ledger_balance = get_balance(item)

        # Committed quantity on other approved orders (not yet dispatched)
        committed_agg = (
            OrderLine.objects.filter(
                order__status__in=['APPROVED', 'PARTIALLY_APPROVED'],
                item=item,
            )
            .exclude(order=order)
            .aggregate(total=Sum('approved_qty'))['total']
        )
        committed = committed_agg if committed_agg is not None else Decimal('0.00')

        available = max(Decimal('0.00'), ledger_balance - committed)
        ordered = line.ordered_qty

        if ordered > available:
            shortage = ordered - available
        else:
            shortage = Decimal('0.00')

        results.append({
            'line': line,
            'item': item,
            'item_code': item.code,
            'item_name': item.name,
            'ordered': ordered,
            'available': available,
            'shortage': shortage,
            'has_shortage': shortage > Decimal('0.00'),
        })

    return results


def approve_order(
    order: Order,
    admin: Any,
    line_overrides: Optional[Dict[Any, Dict[str, Any]]] = None,
    mode: str = 'full',
) -> Order:
    """
    Approve/review a sales order with modes:
    - 'full': approve all ordered quantities. Fails if available stock is insufficient.
    - 'partial': approve up to available uncommitted stock.
    - 'hold': put order ON_HOLD.
    - 'reject': reject the order (approved_qty = 0).

    The admin can edit quantity and price via line_overrides.
    Runs inside transaction.atomic() with select_for_update row locks on items and order
    so concurrent admins cannot approve against the same stock.
    Writes AuditLog for every edit.
    """
    mode = mode.lower().strip()
    if mode not in ('full', 'partial', 'hold', 'reject'):
        raise ValueError(f"Invalid approval mode: '{mode}'. Must be full, partial, hold, or reject.")

    with transaction.atomic():
        # Lock order row
        locked_order = Order.objects.select_for_update().get(pk=order.pk)

        # Lock item rows to serialize concurrent stock approvals
        item_ids = list(locked_order.lines.values_list('item_id', flat=True))
        Item.objects.select_for_update().filter(id__in=item_ids)

        if mode == 'reject':
            for line in locked_order.lines.all():
                line.approved_qty = Decimal('0.00')
                line.save()
            locked_order.status = 'REJECTED'

        elif mode == 'hold':
            locked_order.status = 'ON_HOLD'

        elif mode in ('full', 'partial'):
            all_full = True
            any_approved = False

            for line in locked_order.lines.select_related('item').all():
                # Apply line overrides (quantity, price) if provided
                target_qty = line.ordered_qty

                if line_overrides:
                    override = (
                        line_overrides.get(line.id)
                        or line_overrides.get(line.item.code)
                        or line_overrides.get(str(line.id))
                    )
                    if override:
                        if 'price' in override and override['price'] is not None:
                            line.price = quantize_money(Decimal(str(override['price'])))
                        if 'approved_qty' in override and override['approved_qty'] is not None:
                            target_qty = Decimal(str(override['approved_qty']))
                        elif 'ordered_qty' in override and override['ordered_qty'] is not None:
                            line.ordered_qty = Decimal(str(override['ordered_qty']))
                            target_qty = line.ordered_qty

                        line.edited_by = admin
                        line.edited_at = timezone.now()

                # Calculate available uncommitted stock
                ledger_balance = get_balance(line.item)
                committed_agg = (
                    OrderLine.objects.filter(
                        order__status__in=['APPROVED', 'PARTIALLY_APPROVED'],
                        item=line.item,
                    )
                    .exclude(order=locked_order)
                    .aggregate(total=Sum('approved_qty'))['total']
                )
                committed = committed_agg if committed_agg is not None else Decimal('0.00')
                available = max(Decimal('0.00'), ledger_balance - committed)

                if mode == 'full':
                    if available < target_qty:
                        raise InsufficientStockError(
                            f"Cannot fully approve {line.item.code}. Required: {target_qty}, Available uncommitted: {available}."
                        )
                    line.approved_qty = target_qty
                    any_approved = True

                elif mode == 'partial':
                    actual_approved = min(target_qty, available)
                    line.approved_qty = actual_approved
                    if actual_approved > Decimal('0.00'):
                        any_approved = True
                    if actual_approved < line.ordered_qty:
                        all_full = False

                line.save()

            if mode == 'full' or (mode == 'partial' and all_full):
                locked_order.status = 'APPROVED'
            elif any_approved:
                locked_order.status = 'PARTIALLY_APPROVED'
            else:
                locked_order.status = 'ON_HOLD'

        locked_order.approved_by = admin
        locked_order.approved_at = timezone.now()
        locked_order.save()

        audit.log(
            admin,
            'APPROVE',
            locked_order,
            changes={
                'mode': mode,
                'status': locked_order.status,
                'approved_by': getattr(admin, 'username', 'admin'),
                'overrides': line_overrides or {},
            }
        )

        return locked_order


def salesman_orders(user: Any) -> OrderQuerySet:
    """
    Selector: Return orders visible to the user.
    Salesmen only see their own orders.
    Admin, Owner, Accountant, and Production see all orders.
    """
    return filter_salesman_queryset(
        user,
        Order.objects.all().select_related('customer', 'salesman').prefetch_related('lines__item'),
        user_field='salesman'
    )


def get_salesman_customers(user: Any):
    """
    Return queryset of Customers assigned to salesman, or all for Admin/Owner.
    """
    return filter_salesman_queryset(user, Customer.objects.all(), user_field='assigned_salesman')


def get_salesman_order_detail(user: Any, order_id: int) -> Order:
    """
    Retrieve Order by ID, strictly enforcing salesman scoping.
    Raises PermissionDenied if salesman tries to view another salesman's order.
    """
    from django.shortcuts import get_object_or_404
    order = get_object_or_404(
        Order.objects.select_related('customer', 'salesman').prefetch_related('lines__item'),
        pk=order_id
    )
    if is_salesman(user) and not (is_admin(user) or is_owner(user) or getattr(user, 'is_superuser', False)):
        if order.salesman != user:
            raise PermissionDenied("You do not have permission to view this order.")
    return order


def get_order_product_catalog(customer: Optional[Customer] = None) -> List[Dict[str, Any]]:
    """
    Return finished goods products with resolved prices for a given customer.
    """
    products = Item.objects.filter(type='FINISHED').select_related(
        'base_unit', 'display_unit', 'pack_size_unit'
    ).order_by('name')

    catalog = []
    for item in products:
        price = get_item_price_for_customer(customer, item) if customer else quantize_money(Decimal('0.00'))
        if not customer or price == Decimal('0.00'):
            price_line = (
                PriceListLine.objects.filter(item=item, price_list__is_active=True)
                .order_by('-effective_from')
                .first()
            )
            if price_line:
                price = quantize_money(price_line.price)

        if item.pack_size_value is not None:
            val_int = int(item.pack_size_value) if item.pack_size_value == int(item.pack_size_value) else item.pack_size_value.normalize()
            unit_code = item.pack_size_unit.code if item.pack_size_unit else ""
            if "tin" in item.name.lower() or ("500" in str(val_int) and item.product_category == 'SWEET'):
                container = "Tin"
            elif item.product_category == 'SWEET' or "box" in item.name.lower():
                container = "Box"
            else:
                container = "Packet"
            pack_size_str = f"{val_int} {unit_code} {container}".strip()
        else:
            pack_size_str = ""

        catalog.append({
            'item': item,
            'id': item.id,
            'code': item.code,
            'name': item.name,
            'pack_size': pack_size_str,
            'product_category': item.product_category or '',
            'unit_name': item.display_unit.name if item.display_unit else 'packet',
            'price': price,
        })
    return catalog


def get_monthly_customer_sales(user: Any, as_of: Optional[Union[date, datetime]] = None) -> Dict[str, Any]:
    """
    Calculate this month's totals per customer for the user's customers.
    Returns:
    - rows: list of dicts with:
        - customer: Customer instance
        - customer_name: str
        - customer_type: str ('Retailer' / 'Distributor')
        - order_count: int
        - total_amount: Decimal (quantized to paise)
        - bar_percentage: Decimal (0-100 relative to highest customer)
        - share_percentage: Decimal (0-100 share of total sales)
    - total_sales: Decimal
    - total_orders: int
    - active_customers_count: int
    - month_name: str (e.g. "November 2026")
    """
    import calendar

    if as_of is None:
        target_date = timezone.now().date()
    elif isinstance(as_of, datetime):
        target_date = as_of.date()
    else:
        target_date = as_of

    start_of_month = target_date.replace(day=1)
    _, last_day = calendar.monthrange(target_date.year, target_date.month)
    end_of_month = target_date.replace(day=last_day)

    # Get customers accessible to user
    customers_qs = get_salesman_customers(user)

    # Fetch orders in this month
    orders_qs = Order.objects.filter(
        created_at__date__gte=start_of_month,
        created_at__date__lte=end_of_month,
    ).exclude(status='REJECTED').select_related('customer').prefetch_related('lines')

    orders_qs = filter_salesman_queryset(user, orders_qs, user_field='salesman')

    customer_data = {}
    for c in customers_qs:
        customer_data[c.id] = {
            'customer': c,
            'customer_name': c.name,
            'customer_type': c.get_type_display(),
            'order_count': 0,
            'total_amount': Decimal('0.00'),
        }

    for order in orders_qs:
        c_id = order.customer_id
        if c_id not in customer_data:
            customer_data[c_id] = {
                'customer': order.customer,
                'customer_name': order.customer.name,
                'customer_type': order.customer.get_type_display(),
                'order_count': 0,
                'total_amount': Decimal('0.00'),
            }
        customer_data[c_id]['order_count'] += 1
        for line in order.lines.all():
            qty = line.approved_qty if (order.status != 'SUBMITTED' and line.approved_qty > Decimal('0.00')) else line.ordered_qty
            customer_data[c_id]['total_amount'] += quantize_money(qty * line.price)

    rows = list(customer_data.values())
    total_sales = sum((r['total_amount'] for r in rows), Decimal('0.00'))
    total_orders = sum(r['order_count'] for r in rows)
    max_amount = max((r['total_amount'] for r in rows), default=Decimal('0.00'))

    # Sort descending by sales amount, then customer name
    rows.sort(key=lambda r: (-r['total_amount'], r['customer_name']))

    for r in rows:
        if max_amount > Decimal('0.00'):
            r['bar_percentage'] = quantize_money((r['total_amount'] / max_amount) * Decimal('100.00'))
        else:
            r['bar_percentage'] = Decimal('0.00')
        r['percent'] = r['bar_percentage']

        if total_sales > Decimal('0.00'):
            r['share_percentage'] = quantize_money((r['total_amount'] / total_sales) * Decimal('100.00'))
        else:
            r['share_percentage'] = Decimal('0.00')

    active_customers = sum(1 for r in rows if r['order_count'] > 0)

    return {
        'rows': rows,
        'total_sales': quantize_money(total_sales),
        'total_orders': total_orders,
        'active_customers_count': active_customers,
        'month_name': target_date.strftime('%B %Y'),
    }


def customer_wise_sales(
    user: Any,
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
) -> List[Dict[str, Any]]:
    """
    Selector: Return customer-wise sales summary (orders count, total approved qty, total approved amount).
    Scoped to user (Salesmen only see their customers; Admin/Owner/Accountant see all).
    """
    qs = Order.objects.filter(
        status__in=['APPROVED', 'PARTIALLY_APPROVED', 'INVOICED', 'DISPATCHED']
    ).select_related('customer', 'salesman')

    qs = filter_salesman_queryset(user, qs, user_field='salesman')

    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(created_at__date__lte=date_to)

    customer_data: Dict[Customer, Dict[str, Any]] = {}
    for order in qs.prefetch_related('lines'):
        c = order.customer
        if c not in customer_data:
            customer_data[c] = {
                'customer': c,
                'customer_name': c.name,
                'orders_count': 0,
                'total_quantity': Decimal('0.00'),
                'total_amount': Decimal('0.00'),
            }
        customer_data[c]['orders_count'] += 1
        for line in order.lines.all():
            customer_data[c]['total_quantity'] += line.approved_qty
            customer_data[c]['total_amount'] += quantize_money(line.approved_qty * line.price)

    return list(customer_data.values())


def sync_order(salesman: Any, payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Sync an offline-captured order to the database.
    - Idempotent: repeated client_uuid returns existing order with success=True.
    - Preserves offline prices shown to salesman and flags price discrepancies for admin.
    - Enforces salesman customer permissions.
    """
    client_uuid = (payload.get('client_uuid') or '').strip()
    if not client_uuid:
        return {'success': False, 'error': 'client_uuid is required for sync.'}

    # 1. Idempotency Check: if already created, return existing order immediately
    existing_order = Order.objects.filter(client_uuid=client_uuid).select_related('customer', 'salesman').first()
    if existing_order:
        return {
            'success': True,
            'client_uuid': client_uuid,
            'order_id': existing_order.id,
            'order_no': existing_order.order_no,
            'status': existing_order.status,
            'total_amount': quantize_money(existing_order.total_amount),
            'price_flagged': existing_order.price_flagged,
            'idempotent': True,
            'message': 'Order already synchronized.',
        }

    # 2. Customer Validation
    customer_id = payload.get('customer_id')
    if not customer_id:
        return {'success': False, 'client_uuid': client_uuid, 'error': 'customer_id is required.'}

    try:
        customer = Customer.objects.get(pk=customer_id)
    except (Customer.DoesNotExist, ValueError, TypeError):
        return {'success': False, 'client_uuid': client_uuid, 'error': f'Customer with ID {customer_id} does not exist.'}

    # Scoping check
    if is_salesman(salesman) and not (is_admin(salesman) or is_owner(salesman) or getattr(salesman, 'is_superuser', False)):
        if customer.assigned_salesman and customer.assigned_salesman != salesman:
            return {
                'success': False,
                'client_uuid': client_uuid,
                'error': f'Salesman {salesman.username} cannot order for customer {customer.name}.'
            }

    # 3. Lines Validation
    raw_lines = payload.get('lines', [])
    if not raw_lines or not isinstance(raw_lines, list):
        return {'success': False, 'client_uuid': client_uuid, 'error': 'Order must contain at least one line item.'}

    resolved_lines = []
    for l_dict in raw_lines:
        item_ref = l_dict.get('item_id') or l_dict.get('item')
        if not item_ref:
            return {'success': False, 'client_uuid': client_uuid, 'error': 'Each line must specify item_id.'}

        try:
            item = Item.objects.get(pk=item_ref) if isinstance(item_ref, int) or str(item_ref).isdigit() else Item.objects.get(code=item_ref)
        except Item.DoesNotExist:
            return {'success': False, 'client_uuid': client_uuid, 'error': f'Item {item_ref} does not exist.'}

        try:
            qty = Decimal(str(l_dict.get('ordered_qty', 0)))
        except (InvalidOperation, ValueError, TypeError):
            qty = Decimal('0')

        if qty <= Decimal('0'):
            continue

        price_val = None
        if 'price' in l_dict and l_dict['price'] is not None:
            try:
                price_val = quantize_money(Decimal(str(l_dict['price'])))
            except (InvalidOperation, ValueError, TypeError):
                price_val = None

        resolved_lines.append({
            'item': item,
            'ordered_qty': qty,
            'price': price_val,
        })

    if not resolved_lines:
        return {'success': False, 'client_uuid': client_uuid, 'error': 'Order must have at least one line with quantity greater than zero.'}

    remarks = payload.get('remarks', '')

    # 4. Create Order
    order = create_order(
        salesman=salesman,
        customer=customer,
        lines=resolved_lines,
        client_uuid=client_uuid,
        remarks=remarks,
    )

    return {
        'success': True,
        'client_uuid': client_uuid,
        'order_id': order.id,
        'order_no': order.order_no,
        'status': order.status,
        'total_amount': quantize_money(order.total_amount),
        'price_flagged': order.price_flagged,
        'idempotent': False,
        'message': 'Order successfully created and synced.',
    }
