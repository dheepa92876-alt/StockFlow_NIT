import json
from decimal import Decimal, InvalidOperation
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.generic import View, TemplateView

from core.permissions import (
    RoleRequiredMixin,
    ROLE_ACCOUNTANT,
    ROLE_ADMIN,
    ROLE_OWNER,
    ROLE_SALESMAN,
)
from core.services.money import quantize_money
from sales.services import (
    create_order,
    salesman_orders,
    get_salesman_customers,
    get_salesman_order_detail,
    get_order_product_catalog,
    get_monthly_customer_sales,
    get_item_price_for_customer,
    sync_order,
)


class OrderCreateView(RoleRequiredMixin, View):
    """
    New Sales Order creation view. Accessible to Salesman, Admin, Owner.
    Accountants cannot view or POST (strictly read-only).
    Supports fast 1-minute order creation:
    - Searchable customer picker (scoped strictly to salesman's customers)
    - Finished product cards with pack sizes and prices in JetBrains Mono
    - Real-time quantity steppers and running total
    - Sticky bottom bar with 48px Submit button
    - HTMX submission with instant success and error states
    """
    allowed_roles = [ROLE_SALESMAN, ROLE_ADMIN, ROLE_OWNER]
    template_name = 'sales/order_form.html'

    def get_context_data(self, customer_id=None):
        customers = get_salesman_customers(self.request.user)
        selected_customer = None
        if customer_id:
            try:
                selected_customer = customers.filter(pk=customer_id).first()
            except (ValueError, TypeError):
                selected_customer = None

        catalog = get_order_product_catalog(selected_customer)

        # Build customer pricing map for instant client-side updates
        customer_prices = {}
        for cust in customers:
            customer_prices[cust.id] = {
                item_data['id']: str(get_item_price_for_customer(cust, item_data['item']))
                for item_data in catalog
            }

        return {
            'page_title': "New Sales Order",
            'customers': customers,
            'selected_customer': selected_customer,
            'catalog': catalog,
            'customer_prices_json': json.dumps(customer_prices),
        }

    def get(self, request, *args, **kwargs):
        customer_id = request.GET.get('customer_id')
        context = self.get_context_data(customer_id=customer_id)
        return render(request, self.template_name, context)

    def post(self, request, *args, **kwargs):
        customers = get_salesman_customers(request.user)
        customer_id = request.POST.get('customer_id')
        remarks = request.POST.get('remarks', '').strip()
        client_uuid = request.POST.get('client_uuid', '').strip() or None

        errors = []
        customer = None
        if not customer_id:
            errors.append("Please select a customer.")
        else:
            try:
                customer = customers.filter(pk=customer_id).first()
            except (ValueError, TypeError):
                customer = None
            if not customer:
                errors.append("Invalid customer selected or you do not have permission for this customer.")

        catalog = get_order_product_catalog(customer)
        lines = []
        for item_data in catalog:
            item_id = item_data['id']
            qty_raw = request.POST.get(f'qty_{item_id}') or request.POST.get(f'item_{item_id}') or '0'
            try:
                qty_dec = Decimal(str(qty_raw))
            except (InvalidOperation, ValueError, TypeError):
                qty_dec = Decimal('0')

            if qty_dec > Decimal('0'):
                lines.append({
                    'item': item_data['item'],
                    'ordered_qty': qty_dec,
                    'price': item_data['price'],
                })

        if not lines:
            errors.append("Please select at least one item with quantity greater than zero.")

        is_htmx = request.headers.get('HX-Request') == 'true'

        if errors:
            context = self.get_context_data(customer_id=customer_id)
            context['errors'] = errors
            context['submitted_remarks'] = remarks
            if is_htmx:
                return render(request, 'sales/partials/order_form_content.html', context, status=422)
            for err in errors:
                messages.error(request, err)
            return render(request, self.template_name, context)

        # Call service function (Rule 6: Views contain no business logic)
        order = create_order(
            salesman=request.user,
            customer=customer,
            lines=lines,
            client_uuid=client_uuid,
            remarks=remarks,
        )

        if is_htmx:
            context = {
                'order': order,
                'customer': customer,
                'lines': order.lines.all().select_related('item'),
            }
            return render(request, 'sales/partials/order_success.html', context)

        messages.success(request, f"Order {order.order_no} placed successfully!")
        return redirect('order_detail', order_id=order.id)


class CustomerPricesView(RoleRequiredMixin, View):
    """
    HTMX helper: return product cards with customer prices updated.
    """
    allowed_roles = [ROLE_SALESMAN, ROLE_ADMIN, ROLE_OWNER]

    def get(self, request, customer_id, *args, **kwargs):
        customers = get_salesman_customers(request.user)
        customer = customers.filter(pk=customer_id).first()
        catalog = get_order_product_catalog(customer)
        return render(request, 'sales/partials/product_cards.html', {
            'catalog': catalog,
            'customer': customer,
        })


class MyOrdersView(RoleRequiredMixin, TemplateView):
    """
    Salesman's orders list.
    Refreshes status automatically via HTMX polling every 10 seconds.
    """
    allowed_roles = [ROLE_SALESMAN, ROLE_ADMIN, ROLE_OWNER]
    template_name = 'sales/my_orders.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        orders = salesman_orders(self.request.user)
        total_orders = orders.count()
        pending_orders = orders.filter(status__in=['SUBMITTED', 'ON_HOLD']).count()
        approved_orders = orders.filter(status__in=['APPROVED', 'PARTIALLY_APPROVED', 'INVOICED', 'DISPATCHED']).count()
        total_value = sum((o.total_amount for o in orders), Decimal('0.00'))

        context.update({
            'page_title': "My Sales Orders",
            'orders': orders,
            'total_orders': total_orders,
            'pending_orders': pending_orders,
            'approved_orders': approved_orders,
            'total_value': quantize_money(total_value),
        })
        return context


class OrderDetailView(RoleRequiredMixin, TemplateView):
    """
    Detailed view of a sales order with lines, quantities, prices, and lifecycle status.
    Salesmen can only view their own orders (enforced by get_salesman_order_detail).
    """
    allowed_roles = [ROLE_SALESMAN, ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]
    template_name = 'sales/order_detail.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        order_id = self.kwargs.get('order_id')
        order = get_salesman_order_detail(self.request.user, order_id)
        lines = order.lines.all().select_related('item__pack_size_unit', 'item__display_unit')

        context.update({
            'page_title': f"Order {order.order_no}",
            'order': order,
            'lines': lines,
        })
        return context


class CustomerSalesView(RoleRequiredMixin, TemplateView):
    """
    Customer-wise sales screen:
    Shows this month's totals per customer with a visual progress bar for each.
    """
    allowed_roles = [ROLE_SALESMAN, ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]
    template_name = 'sales/customer_sales.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        summary = get_monthly_customer_sales(self.request.user)
        context.update({
            'page_title': f"Customer-wise Sales ({summary['month_name']})",
            'summary': summary,
            'rows': summary['rows'],
            'total_sales': summary['total_sales'],
            'total_orders': summary['total_orders'],
            'active_customers_count': summary['active_customers_count'],
            'month_name': summary['month_name'],
        })
        return context


class OrderInboxView(RoleRequiredMixin, TemplateView):
    """
    Admin Order Inbox for review, approval, and rejection.
    Salesmen get 403 Forbidden on this admin URL.
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER]
    template_name = 'sales/order_inbox.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = "Order Inbox"
        return context


class OrderSyncAPIView(RoleRequiredMixin, View):
    """
    JSON endpoint for syncing offline orders: /api/orders/sync/
    Accessible to Salesman, Admin, Owner.
    Accountants are forbidden (read-only).
    - Idempotent: repeated client_uuid returns existing order without creating duplicates.
    - Supports single order or list of orders in 'orders'.
    - Returns per-order results.
    """
    allowed_roles = [ROLE_SALESMAN, ROLE_ADMIN, ROLE_OWNER]

    def post(self, request, *args, **kwargs):
        try:
            payload = json.loads(request.body.decode('utf-8'))
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            return JsonResponse({'success': False, 'error': 'Invalid JSON body.'}, status=400)

        # Batch sync support
        if isinstance(payload, dict) and 'orders' in payload and isinstance(payload['orders'], list):
            results = []
            for order_payload in payload['orders']:
                res = sync_order(request.user, order_payload)
                results.append(res)
            all_success = all(r.get('success', False) for r in results)
            status_code = 200 if any(r.get('success') for r in results) else 422
            return JsonResponse({
                'success': all_success,
                'results': results,
            }, status=status_code)

        # Single order sync support
        result = sync_order(request.user, payload)
        if result.get('success'):
            return JsonResponse(result, status=200)

        error_msg = result.get('error', '').lower()
        if 'cannot order for customer' in error_msg or 'permission' in error_msg:
            status_code = 403
        else:
            status_code = 422
        return JsonResponse(result, status=status_code)


class SalesmanBootstrapAPIView(RoleRequiredMixin, View):
    """
    JSON endpoint to retrieve customer list, product catalog, and active prices: /api/salesman/bootstrap/
    Cached in IndexedDB by the client to allow building new orders fully offline.
    """
    allowed_roles = [ROLE_SALESMAN, ROLE_ADMIN, ROLE_OWNER]

    def get(self, request, *args, **kwargs):
        customers_qs = get_salesman_customers(request.user)
        customers_data = [
            {
                'id': c.id,
                'name': c.name,
                'city': getattr(c, 'city', '') or c.state,
                'state': c.state,
                'gstin': c.gstin,
                'phone': c.phone,
                'type': c.get_type_display(),
            }
            for c in customers_qs
        ]

        catalog = get_order_product_catalog(None)
        catalog_data = [
            {
                'id': item['id'],
                'code': item['code'],
                'name': item['name'],
                'pack_size': item['pack_size'],
                'unit_name': item['unit_name'],
                'price': str(item['price']),
            }
            for item in catalog
        ]

        customer_prices = {}
        for c in customers_qs:
            customer_prices[c.id] = {
                item['id']: str(get_item_price_for_customer(c, item['item']))
                for item in catalog
            }

        return JsonResponse({
            'customers': customers_data,
            'catalog': catalog_data,
            'customer_prices': customer_prices,
        })
