import io
import json
import urllib.parse
from decimal import Decimal, InvalidOperation
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import models, transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.generic import View, TemplateView
from xhtml2pdf import pisa

from core.models import CompanySettings, AuditLog
from core.permissions import (
    RoleRequiredMixin,
    ROLE_ACCOUNTANT,
    ROLE_ADMIN,
    ROLE_OWNER,
    ROLE_PRODUCTION,
    ROLE_SALESMAN,
    is_salesman,
)
from core.services.money import quantize_money
from core.services.pdf import link_callback
from inventory.services.ledger import (
    InsufficientStockError,
    get_batch_balances,
    get_balance,
)
from masters.models import Customer, Item, PriceList, PriceListLine, CustomerPrice
from sales.models import (
    Order,
    OrderLine,
    Invoice,
    InvoiceLine,
    Dispatch,
    DispatchLine,
    Payment,
    CreditNote,
)
from sales.services import (
    create_order,
    salesman_orders,
    get_salesman_customers,
    get_salesman_order_detail,
    get_order_product_catalog,
    get_monthly_customer_sales,
    get_item_price_for_customer,
    sync_order,
    check_stock,
    approve_order,
    create_invoice,
    tax_preview,
    amount_in_words,
    dispatch_invoice,
    record_payment,
    get_invoice_outstanding,
    get_customer_outstanding,
    ageing,
    cancel_invoice,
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

    def get_context_data(self, customer_id=None, submitted_quantities=None):
        customers = get_salesman_customers(self.request.user)
        selected_customer = None
        if customer_id:
            try:
                selected_customer = customers.filter(pk=customer_id).first()
            except (ValueError, TypeError):
                selected_customer = None
        elif customers.count() == 1:
            selected_customer = customers.first()

        # Always fetch full catalog so Alpine.js client-side switching has all product templates
        catalog = get_order_product_catalog(None)

        # Build customer pricing & assortment map for instant client-side updates
        customer_prices = {}
        customer_assortments = {}
        for cust in customers.prefetch_related('allowed_products'):
            customer_prices[cust.id] = {
                item_data['id']: str(get_item_price_for_customer(cust, item_data['item']))
                for item_data in catalog
            }
            customer_assortments[cust.id] = list(cust.allowed_products.values_list('id', flat=True))

        sq = submitted_quantities or {}

        return {
            'page_title': "New Sales Order",
            'customers': customers,
            'selected_customer': selected_customer,
            'catalog': catalog,
            'customer_prices_json': json.dumps(customer_prices),
            'customer_assortments_json': json.dumps(customer_assortments),
            'submitted_quantities': sq,
            'submitted_quantities_json': json.dumps(sq),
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
        submitted_quantities = {}

        for item_data in catalog:
            item_id = item_data['id']
            qty_raw = request.POST.get(f'qty_{item_id}') or request.POST.get(f'item_{item_id}') or '0'
            try:
                qty_dec = Decimal(str(qty_raw))
            except (InvalidOperation, ValueError, TypeError):
                qty_dec = Decimal('0')

            if qty_dec > Decimal('0'):
                submitted_quantities[item_id] = int(qty_dec) if qty_dec == int(qty_dec) else float(qty_dec)
                lines.append({
                    'item': item_data['item'],
                    'ordered_qty': qty_dec,
                    'price': item_data['price'],
                })

        if not lines:
            errors.append("Please select at least one item with quantity greater than zero.")

        is_htmx = request.headers.get('HX-Request') == 'true'

        if errors:
            selected_id = customer.id if customer else customer_id
            context = self.get_context_data(customer_id=selected_id, submitted_quantities=submitted_quantities)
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

        total_val_quant = quantize_money(total_value)
        context.update({
            'page_title': "My Sales Orders",
            'orders': orders,
            'total_orders': total_orders,
            'pending_orders': pending_orders,
            'approved_orders': approved_orders,
            'total_value': total_val_quant,
            'total_value_display': f"₹{total_val_quant}",
        })
        return context


class OrderDetailView(RoleRequiredMixin, TemplateView):
    """
    Detailed view of a sales order with lines, quantities, prices, and lifecycle status.
    - Salesmen can only view their own orders (enforced by get_salesman_order_detail).
    - Admins and Owners can review stock availability, edit quantity/prices, preview GST,
      and approve (full, partial), put on hold, or reject through approve_order service.
    - Post-approval actions: link to invoice, PDF preview, WhatsApp/email links, FEFO dispatch preview.
    """
    allowed_roles = [ROLE_SALESMAN, ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]
    template_name = 'sales/order_detail.html'

    def get_order(self, order_id):
        is_salesman_only = is_salesman(self.request.user) and not (
            self.request.user.is_superuser or
            self.request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]).exists()
        )
        if is_salesman_only:
            return get_salesman_order_detail(self.request.user, order_id)
        return get_object_or_404(Order.objects.select_related('customer', 'salesman'), pk=order_id)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        order_id = self.kwargs.get('order_id')
        order = self.get_order(order_id)
        lines = order.lines.all().select_related('item__pack_size_unit', 'item__display_unit', 'item__base_unit')

        is_admin_or_owner = bool(
            self.request.user.is_superuser or
            self.request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER]).exists()
        )

        stock_check_data = []
        if is_admin_or_owner:
            try:
                stock_results = check_stock(order)
                stock_check_data = list(stock_results)
            except Exception:
                stock_check_data = []

        tax_prev = None
        try:
            tax_prev = tax_preview(order)
        except Exception:
            tax_prev = None

        invoice = order.invoices.filter(status='POSTED').first() or order.invoices.first()
        invoice_outstanding = None
        whatsapp_share_url = ""
        email_share_url = ""

        if invoice:
            invoice_outstanding = get_invoice_outstanding(invoice)
            phone = ''.join(c for c in (order.customer.phone or '') if c.isdigit())
            if phone and len(phone) == 10:
                phone = f"91{phone}"
            inv_url = self.request.build_absolute_uri(reverse('invoice_detail', kwargs={'invoice_id': invoice.id}))
            share_text = f"Tax Invoice {invoice.invoice_no} dated {invoice.invoice_date} from StockFlow for Rs. {invoice.grand_total}. View invoice: {inv_url}"
            whatsapp_share_url = f"https://wa.me/{phone}?text={urllib.parse.quote(share_text)}" if phone else f"https://wa.me/?text={urllib.parse.quote(share_text)}"
            email_share_url = f"mailto:?subject={urllib.parse.quote(f'Tax Invoice {invoice.invoice_no} - StockFlow')}&body={urllib.parse.quote(share_text)}"

        # Batch availability preview for FEFO dispatch
        batch_preview = []
        for line in lines:
            try:
                batches = get_batch_balances(line.item)
            except Exception:
                batches = []
            batch_preview.append({
                'line': line,
                'item': line.item,
                'batches': batches,
            })

        context.update({
            'page_title': f"Order {order.order_no}",
            'order': order,
            'lines': lines,
            'is_admin_or_owner': is_admin_or_owner,
            'stock_check_data': stock_check_data,
            'tax_preview': tax_prev,
            'invoice': invoice,
            'invoice_outstanding': invoice_outstanding,
            'whatsapp_share_url': whatsapp_share_url,
            'email_share_url': email_share_url,
            'batch_preview': batch_preview,
        })
        return context

    def post(self, request, *args, **kwargs):
        is_admin_or_owner = bool(
            request.user.is_superuser or
            request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER]).exists()
        )
        if not is_admin_or_owner:
            raise PermissionDenied("Only administrators can approve or review orders.")

        order_id = kwargs.get('order_id')
        order = get_object_or_404(Order, pk=order_id)
        mode = request.POST.get('action', '').strip().lower()

        if mode not in ('full', 'partial', 'hold', 'reject'):
            messages.error(request, f"Invalid approval action: '{mode}'.")
            return redirect('order_detail', order_id=order.id)

        # Parse line quantity and price overrides
        line_overrides = {}
        for line in order.lines.all():
            qty_val = request.POST.get(f'line_{line.id}_qty')
            price_val = request.POST.get(f'line_{line.id}_price')
            override = {}
            if qty_val is not None and qty_val.strip():
                try:
                    override['approved_qty'] = Decimal(qty_val.strip())
                except (InvalidOperation, ValueError):
                    pass
            if price_val is not None and price_val.strip():
                try:
                    override['price'] = Decimal(price_val.strip())
                except (InvalidOperation, ValueError):
                    pass
            if override:
                line_overrides[line.id] = override

        try:
            updated_order = approve_order(order, request.user, line_overrides=line_overrides if line_overrides else None, mode=mode)
            messages.success(request, f"Order {updated_order.order_no} status updated to {updated_order.get_status_display()}.")
        except InsufficientStockError as e:
            messages.error(request, f"Cannot approve order: {str(e)}")
        except Exception as e:
            messages.error(request, f"Approval failed: {str(e)}")

        return redirect('order_detail', order_id=order.id)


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
        total_sales_quant = quantize_money(summary['total_sales'])
        context.update({
            'page_title': f"Customer-wise Sales ({summary['month_name']})",
            'summary': summary,
            'rows': summary['rows'],
            'total_sales': total_sales_quant,
            'total_sales_display': f"₹{total_sales_quant}",
            'total_orders': summary['total_orders'],
            'active_customers_count': summary['active_customers_count'],
            'month_name': summary['month_name'],
        })
        return context


class OrderInboxView(RoleRequiredMixin, TemplateView):
    """
    Admin Order Inbox for review, approval, and rejection.
    - Filters by status, customer, date_from, and date_to
    - Waiting count of orders (SUBMITTED, ON_HOLD)
    - Live refresh with HTMX polling every 5 seconds
    - Accessible only to Admin and Owner (salesman/accountant denied)
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER]
    template_name = 'sales/order_inbox.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        qs = Order.objects.select_related('customer', 'salesman').prefetch_related('lines__item').order_by('-created_at')

        # Extract filters
        status = self.request.GET.get('status', '').strip()
        customer_id = self.request.GET.get('customer', '').strip()
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()

        if status:
            qs = qs.filter(status=status)
        if customer_id:
            try:
                qs = qs.filter(customer_id=int(customer_id))
            except (ValueError, TypeError):
                pass
        if date_from:
            qs = qs.filter(created_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(created_at__date__lte=date_to)

        waiting_count = Order.objects.filter(status__in=['SUBMITTED', 'ON_HOLD']).count()
        customers = Customer.objects.all().order_by('name')

        context.update({
            'page_title': "Order Inbox",
            'orders': qs,
            'waiting_count': waiting_count,
            'customers': customers,
            'selected_status': status,
            'selected_customer': customer_id,
            'selected_date_from': date_from,
            'selected_date_to': date_to,
            'status_choices': Order.STATUS_CHOICES,
        })
        return context

    def get(self, request, *args, **kwargs):
        context = self.get_context_data(**kwargs)
        if request.headers.get('HX-Request') and not request.headers.get('HX-Target') == 'body':
            return render(request, 'sales/partials/order_inbox_table.html', context)
        return render(request, self.template_name, context)


class OrderCreateInvoiceView(RoleRequiredMixin, View):
    """
    POST /sales/orders/<order_id>/create-invoice/
    Creates a GST Invoice from an approved sales order.
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER]

    def post(self, request, *args, **kwargs):
        order_id = kwargs.get('order_id')
        order = get_object_or_404(Order, pk=order_id)

        if order.status not in ('APPROVED', 'PARTIALLY_APPROVED'):
            messages.error(request, f"Cannot invoice order {order.order_no} with status {order.get_status_display()}. Must be Approved first.")
            return redirect('order_detail', order_id=order.id)

        try:
            invoice = create_invoice(order, user=request.user)
            messages.success(request, f"Invoice {invoice.invoice_no} created successfully.")
            return redirect('invoice_detail', invoice_id=invoice.id)
        except Exception as e:
            messages.error(request, f"Failed to generate invoice: {str(e)}")
            return redirect('order_detail', order_id=order.id)


class InvoiceListView(RoleRequiredMixin, TemplateView):
    """
    Invoice list with filters by status, customer, date range,
    cancellation with reason, and document audit trail access.
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]
    template_name = 'sales/invoice_list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        qs = Invoice.objects.select_related('order', 'customer').prefetch_related('lines').order_by('-invoice_date', '-id')

        status = self.request.GET.get('status', '').strip()
        customer_id = self.request.GET.get('customer', '').strip()
        date_from = self.request.GET.get('date_from', '').strip()
        date_to = self.request.GET.get('date_to', '').strip()

        if status:
            qs = qs.filter(status=status)
        if customer_id:
            try:
                qs = qs.filter(customer_id=int(customer_id))
            except (ValueError, TypeError):
                pass
        if date_from:
            qs = qs.filter(invoice_date__gte=date_from)
        if date_to:
            qs = qs.filter(invoice_date__lte=date_to)

        customers = Customer.objects.all().order_by('name')

        # Compute outstanding balance for each invoice
        invoices_data = []
        for inv in qs:
            outstanding = get_invoice_outstanding(inv)
            invoices_data.append({
                'invoice': inv,
                'outstanding': outstanding,
                'is_paid': outstanding <= Decimal('0.00'),
            })

        context.update({
            'page_title': "Tax Invoices",
            'invoices_data': invoices_data,
            'customers': customers,
            'selected_status': status,
            'selected_customer': customer_id,
            'selected_date_from': date_from,
            'selected_date_to': date_to,
            'status_choices': [('POSTED', 'Posted'), ('CANCELLED', 'Cancelled')],
        })
        return context


class InvoiceDetailView(RoleRequiredMixin, TemplateView):
    """
    Detailed tax invoice display with legal layout, payment recording,
    dispatch status, cancellation with credit note, WhatsApp/email links, and audit trail.
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT, ROLE_SALESMAN]
    template_name = 'sales/invoice_detail.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        invoice_id = self.kwargs.get('invoice_id')
        invoice = get_object_or_404(
            Invoice.objects.select_related('order', 'customer', 'created_by').prefetch_related('lines__item', 'dispatches', 'credit_notes', 'payments'),
            pk=invoice_id
        )

        if is_salesman(self.request.user) and not (self.request.user.is_superuser or self.request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]).exists()):
            if invoice.order and invoice.order.salesman != self.request.user:
                raise PermissionDenied("You do not have permission to view invoices for other sales representatives.")

        company = CompanySettings.objects.first()
        outstanding = get_invoice_outstanding(invoice)
        in_words = amount_in_words(invoice.grand_total)

        # Batch availability for FEFO dispatch
        batch_preview = []
        for line in invoice.lines.all():
            try:
                batches = get_batch_balances(line.item)
            except Exception:
                batches = []
            batch_preview.append({
                'line': line,
                'item': line.item,
                'batches': batches,
            })

        # WhatsApp & Email share links
        phone = ''.join(c for c in (invoice.customer.phone or '') if c.isdigit())
        if phone and len(phone) == 10:
            phone = f"91{phone}"
        inv_url = self.request.build_absolute_uri(reverse('invoice_detail', kwargs={'invoice_id': invoice.id}))
        download_url = self.request.build_absolute_uri(reverse('invoice_pdf', kwargs={'invoice_id': invoice.id}) + '?download=1')
        share_text = f"Tax Invoice {invoice.invoice_no} dated {invoice.invoice_date} from {company.company_name if company else 'StockFlow'} for Rs. {invoice.grand_total}. Customer: {invoice.customer_name}. View: {inv_url} | Download PDF: {download_url}"
        whatsapp_share_url = f"https://wa.me/{phone}?text={urllib.parse.quote(share_text)}" if phone else f"https://wa.me/?text={urllib.parse.quote(share_text)}"
        email_share_url = f"mailto:?subject={urllib.parse.quote(f'Tax Invoice {invoice.invoice_no} - StockFlow')}&body={urllib.parse.quote(share_text)}"

        # Document Audit Trail
        dispatch_ids = [str(d.id) for d in invoice.dispatches.all()]
        cn_ids = [str(cn.id) for cn in invoice.credit_notes.all()]
        audit_filter = models.Q(model_name='Invoice', object_id=str(invoice.id))
        if invoice.order_id:
            audit_filter |= models.Q(model_name='Order', object_id=str(invoice.order_id))
        if dispatch_ids:
            audit_filter |= models.Q(model_name='Dispatch', object_id__in=dispatch_ids)
        if cn_ids:
            audit_filter |= models.Q(model_name='CreditNote', object_id__in=cn_ids)

        audit_logs = AuditLog.objects.filter(audit_filter).order_by('-timestamp')[:50]

        is_dispatched = invoice.order and invoice.order.status == 'DISPATCHED'

        context.update({
            'page_title': f"Tax Invoice {invoice.invoice_no}",
            'invoice': invoice,
            'lines': invoice.lines.all(),
            'company': company,
            'outstanding': outstanding,
            'amount_in_words': in_words,
            'whatsapp_share_url': whatsapp_share_url,
            'email_share_url': email_share_url,
            'batch_preview': batch_preview,
            'audit_logs': audit_logs,
            'is_dispatched': is_dispatched,
            'can_cancel': invoice.status == 'POSTED' and (self.request.user.is_superuser or self.request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER]).exists()),
            'can_dispatch': invoice.status == 'POSTED' and not is_dispatched and (self.request.user.is_superuser or self.request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER, ROLE_PRODUCTION]).exists()),
        })
        return context


class InvoicePDFView(RoleRequiredMixin, View):
    """
    Renders/downloads a PDF of the GST Tax Invoice using xhtml2pdf.
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT, ROLE_SALESMAN]

    def get(self, request, invoice_id, *args, **kwargs):
        invoice = get_object_or_404(
            Invoice.objects.select_related('order', 'customer')
            .prefetch_related('lines__item', 'lines__unit', 'lines__item__pack_size_unit'),
            pk=invoice_id
        )
        if is_salesman(request.user) and not (request.user.is_superuser or request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]).exists()):
            if invoice.order and invoice.order.salesman != request.user:
                raise PermissionDenied("You do not have permission to download this invoice.")

        company = CompanySettings.objects.first()
        in_words = amount_in_words(invoice.grand_total)
        total_quantity = sum((line.quantity for line in invoice.lines.all()), Decimal('0.00'))

        tax_summary = []
        hsn_groups = {}
        for line in invoice.lines.all():
            hsn = line.hsn_code or getattr(line.item, 'hsn_code', '') or "1905"
            if hsn not in hsn_groups:
                hsn_groups[hsn] = {
                    'hsn': hsn,
                    'taxable': Decimal('0.00'),
                    'cgst_rate': line.cgst_rate,
                    'cgst_amt': Decimal('0.00'),
                    'sgst_rate': line.sgst_rate,
                    'sgst_amt': Decimal('0.00'),
                    'igst_rate': line.igst_rate,
                    'igst_amt': Decimal('0.00'),
                    'total_tax': Decimal('0.00'),
                }
            grp = hsn_groups[hsn]
            grp['taxable'] += line.taxable_value
            grp['cgst_amt'] += line.cgst_amount
            grp['sgst_amt'] += line.sgst_amount
            grp['igst_amt'] += line.igst_amount
            grp['total_tax'] += (line.cgst_amount + line.sgst_amount + line.igst_amount)
        tax_summary = list(hsn_groups.values())

        context = {
            'invoice': invoice,
            'lines': invoice.lines.all(),
            'company': company,
            'amount_in_words': in_words,
            'total_quantity': total_quantity,
            'tax_summary': tax_summary,
        }

        # If user requests HTML print preview
        if request.GET.get('html'):
            return render(request, 'sales/invoice_pdf.html', context)

        html_string = render_to_string('sales/invoice_pdf.html', context)
        pdf_buffer = io.BytesIO()
        pisa_status = pisa.CreatePDF(html_string, dest=pdf_buffer, link_callback=link_callback)

        if pisa_status.err:
            return HttpResponse("Error generating PDF invoice", status=500)

        response = HttpResponse(pdf_buffer.getvalue(), content_type='application/pdf')
        filename = f"{invoice.invoice_no.replace('/', '_')}.pdf"
        disposition = 'attachment' if request.GET.get('download') else 'inline'
        response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
        return response


class CreditNotePDFView(RoleRequiredMixin, View):
    """
    Renders/downloads a PDF of a Credit Note using xhtml2pdf.
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT, ROLE_SALESMAN]

    def get(self, request, credit_note_id, *args, **kwargs):
        credit_note = get_object_or_404(
            CreditNote.objects.select_related('invoice', 'customer', 'created_by')
            .prefetch_related('lines__item', 'lines__item__pack_size_unit'),
            pk=credit_note_id
        )
        if is_salesman(request.user) and not (request.user.is_superuser or request.user.groups.filter(name__in=[ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]).exists()):
            if credit_note.invoice.order and credit_note.invoice.order.salesman != request.user:
                raise PermissionDenied("You do not have permission to view this credit note.")

        company = CompanySettings.objects.first()
        in_words = amount_in_words(credit_note.amount)

        context = {
            'credit_note': credit_note,
            'lines': credit_note.lines.all(),
            'company': company,
            'amount_in_words': in_words,
        }

        if request.GET.get('html'):
            return render(request, 'sales/credit_note_pdf.html', context)

        html_string = render_to_string('sales/credit_note_pdf.html', context)
        pdf_buffer = io.BytesIO()
        pisa_status = pisa.CreatePDF(html_string, dest=pdf_buffer, link_callback=link_callback)

        if pisa_status.err:
            return HttpResponse("Error generating PDF credit note", status=500)

        response = HttpResponse(pdf_buffer.getvalue(), content_type='application/pdf')
        filename = f"{credit_note.credit_note_no.replace('/', '_')}.pdf"
        disposition = 'attachment' if request.GET.get('download') else 'inline'
        response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
        return response


class CancelInvoiceView(RoleRequiredMixin, View):
    """
    POST /sales/invoices/<invoice_id>/cancel/
    Cancels an invoice by creating a Credit Note and restoring stock if dispatched.
    Rule 7: Posted invoices are never deleted. Corrections use credit notes or reversing movements.
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER]

    def post(self, request, invoice_id, *args, **kwargs):
        invoice = get_object_or_404(Invoice, pk=invoice_id)
        reason = request.POST.get('reason', '').strip()
        if not reason:
            messages.error(request, "A cancellation reason is strictly required to issue a Credit Note.")
            return redirect('invoice_detail', invoice_id=invoice.id)

        try:
            credit_note = cancel_invoice(invoice, reason=reason, user=request.user)
            messages.success(request, f"Invoice {invoice.invoice_no} cancelled successfully. Credit Note {credit_note.credit_note_no} created for ₹{credit_note.amount}.")
        except Exception as e:
            messages.error(request, f"Invoice cancellation failed: {str(e)}")

        return redirect('invoice_detail', invoice_id=invoice.id)


class DispatchInvoiceView(RoleRequiredMixin, View):
    """
    POST /sales/invoices/<invoice_id>/dispatch/
    Dispatches goods against an invoice using First-Expiry-First-Out (FEFO).
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER, ROLE_PRODUCTION]

    def post(self, request, invoice_id, *args, **kwargs):
        invoice = get_object_or_404(Invoice, pk=invoice_id)
        override_expired = request.POST.get('override_expired') in ('1', 'true', 'True') or 'override_expired' in request.POST
        override_reason = request.POST.get('override_reason', '').strip()
        try:
            dispatch = dispatch_invoice(
                invoice,
                user=request.user,
                override_expired=override_expired,
                override_reason=override_reason,
            )
            messages.success(request, f"Dispatch {dispatch.dispatch_no} successfully recorded. Stock allocated via FEFO.")
        except Exception as e:
            messages.error(request, f"Dispatch failed: {str(e)}")

        return redirect('invoice_detail', invoice_id=invoice.id)


class PaymentsView(RoleRequiredMixin, TemplateView):
    """
    Record payment against an invoice or on-account, and display
    customer's total outstanding and ageing buckets on the same screen.
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]
    template_name = 'sales/payments.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        customers = Customer.objects.all().order_by('name')

        customer_id = self.request.GET.get('customer_id') or self.request.GET.get('customer')
        invoice_id = self.request.GET.get('invoice_id')

        selected_customer = None
        selected_invoice = None

        if invoice_id:
            try:
                selected_invoice = Invoice.objects.filter(pk=int(invoice_id)).first()
                if selected_invoice:
                    selected_customer = selected_invoice.customer
            except (ValueError, TypeError):
                pass

        if not selected_customer and customer_id:
            try:
                selected_customer = Customer.objects.filter(pk=int(customer_id)).first()
            except (ValueError, TypeError):
                pass

        if not selected_customer and customers.exists():
            selected_customer = customers.first()

        customer_outstanding = Decimal('0.00')
        customer_ageing = None
        unpaid_invoices = []
        recent_payments = []

        if selected_customer:
            customer_outstanding = get_customer_outstanding(selected_customer)
            ageing_report = ageing(customer=selected_customer)
            customer_ageing = ageing_report[0] if ageing_report else None
            unpaid_invoices = [
                inv for inv in Invoice.objects.filter(customer=selected_customer, status='POSTED').order_by('invoice_date')
                if get_invoice_outstanding(inv) > Decimal('0.00')
            ]
            recent_payments = Payment.objects.filter(customer=selected_customer).select_related('invoice').order_by('-date', '-id')[:20]

        context.update({
            'page_title': "Payments & Customer Ageing",
            'customers': customers,
            'selected_customer': selected_customer,
            'selected_invoice': selected_invoice,
            'customer_outstanding': customer_outstanding,
            'customer_ageing': customer_ageing,
            'unpaid_invoices': unpaid_invoices,
            'recent_payments': recent_payments,
            'today': timezone.now().date(),
        })
        return context

    def post(self, request, *args, **kwargs):
        customer_id = request.POST.get('customer_id')
        invoice_id = request.POST.get('invoice_id', '').strip()
        amount_str = request.POST.get('amount', '').strip()
        mode = request.POST.get('mode', 'BANK_TRANSFER').strip()
        reference = request.POST.get('reference', '').strip()
        date_str = request.POST.get('date', '').strip()
        remarks = request.POST.get('remarks', '').strip()
        allocate_oldest = request.POST.get('allocate_oldest_first') == 'on'

        customer = get_object_or_404(Customer, pk=customer_id)

        try:
            amount = quantize_money(Decimal(amount_str))
            if amount <= Decimal('0.00'):
                raise ValueError("Payment amount must be greater than zero.")
        except (InvalidOperation, ValueError) as e:
            messages.error(request, f"Invalid amount: {str(e)}")
            return redirect(f"{reverse('payments_view')}?customer_id={customer.id}")

        inv = None
        if invoice_id:
            try:
                inv = Invoice.objects.filter(pk=int(invoice_id)).first()
            except (ValueError, TypeError):
                inv = None

        pay_date = None
        if date_str:
            try:
                pay_date = timezone.datetime.strptime(date_str, '%Y-%m-%d').date()
            except ValueError:
                pass

        try:
            record_payment(
                customer=customer,
                amount=amount,
                mode=mode,
                reference=reference,
                date=pay_date,
                invoice=inv,
                allocate_oldest_first=allocate_oldest or (inv is None),
                user=request.user,
                remarks=remarks,
            )
            messages.success(request, f"Payment of ₹{amount} successfully recorded for {customer.name}.")
        except Exception as e:
            messages.error(request, f"Failed to record payment: {str(e)}")

        return redirect(f"{reverse('payments_view')}?customer_id={customer.id}")


class CustomerListView(RoleRequiredMixin, TemplateView):
    """
    Customer Directory:
    List all customers with contact details, state, GSTIN, assigned salesman,
    and live outstanding balances from the ledger.
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]
    template_name = 'sales/customers_list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        customers = Customer.objects.select_related('assigned_salesman').all().order_by('name')
        customers_data = []
        total_outstanding = Decimal('0.00')

        for c in customers:
            bal = get_customer_outstanding(c)
            total_outstanding += bal
            customers_data.append({
                'customer': c,
                'outstanding': bal,
            })

        context.update({
            'page_title': "Customer Directory",
            'customers_data': customers_data,
            'total_customers': len(customers_data),
            'total_outstanding': total_outstanding,
        })
        return context


class PriceListView(RoleRequiredMixin, TemplateView):
    """
    Price List Directory:
    View active price lists, standard item rates, and customer-specific price overrides.
    Features styled link to Django Admin for other master records.
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT]
    template_name = 'sales/price_lists.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        price_lists = PriceList.objects.prefetch_related('lines__item').all().order_by('name')
        customer_prices = CustomerPrice.objects.select_related('customer', 'item').all().order_by('customer__name', 'item__name')
        finished_items = Item.objects.filter(type='FINISHED').select_related('pack_size_unit', 'display_unit').all().order_by('name')

        context.update({
            'page_title': "Price Lists & Rates",
            'price_lists': price_lists,
            'customer_prices': customer_prices,
            'finished_items': finished_items,
        })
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
