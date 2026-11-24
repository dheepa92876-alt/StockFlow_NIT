import io
from decimal import Decimal
import pypdf
import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.models import CompanySettings
from masters.models import Customer, Item, Unit
from sales.models import Order, OrderLine, Invoice, InvoiceLine, CreditNote
from sales.services import cancel_invoice


@pytest.fixture
def setup_benchmark_invoice(db, admin_user):
    """
    Sets up the benchmark scenario:
    - CompanySettings for Tamil Nadu
    - Customer: Retailer A (Tamil Nadu)
    - Item: Murukku 200 g
    - Invoice: 150 packets @ 50 = 7,500 + 5% GST (187.50 CGST + 187.50 SGST) = 7,875.00
    """
    company = CompanySettings.load()
    company.company_name = "StockFlow Foods"
    company.gstin = "33AABCS1429B1Z8"
    company.state = "Tamil Nadu"
    company.address = "12/4 Industrial Estate, Guindy, Chennai"
    company.phone = "+91 98765 43210"
    company.bank_details = "State Bank of India\nA/C: 1234567890\nIFSC: SBIN0001234\nBranch: Guindy"
    company.save()

    u_packet, _ = Unit.objects.get_or_create(code='packet', defaults={'name': 'Packet', 'unit_type': 'COUNT'})
    u_g, _ = Unit.objects.get_or_create(code='g', defaults={'name': 'Gram', 'unit_type': 'MASS', 'is_base_unit': True})

    item, _ = Item.objects.get_or_create(
        code='FG-MURUKKU-200G',
        defaults={
            'name': 'Murukku 200 g',
            'type': 'FINISHED',
            'base_unit': u_packet,
            'display_unit': u_packet,
            'pack_size_value': Decimal('200.00'),
            'pack_size_unit': u_g,
            'hsn_code': '1905',
            'gst_rate': Decimal('5.00'),
            'track_batches': True,
            'shelf_life_days': 90,
        }
    )

    customer, _ = Customer.objects.get_or_create(
        name='Retailer A',
        defaults={
            'type': 'RETAILER',
            'gstin': '33AAAAA0000A1Z5',
            'state': 'Tamil Nadu',
            'address': '10 Market Street, Madurai',
            'phone': '9876543210',
        }
    )

    order = Order.objects.create(
        order_no='SO-26-27-0001',
        customer=customer,
        salesman=admin_user,
        status='APPROVED',
    )
    OrderLine.objects.create(
        order=order,
        item=item,
        ordered_qty=Decimal('150.00'),
        approved_qty=Decimal('150.00'),
        price=Decimal('50.00'),
    )

    invoice = Invoice.objects.create(
        invoice_no='TN/26-27/0001',
        financial_year='26-27',
        order=order,
        customer=customer,
        customer_name=customer.name,
        customer_address=customer.address,
        customer_state=customer.state,
        customer_gstin=customer.gstin,
        place_of_supply=customer.state,
        invoice_date=timezone.now().date(),
        taxable_total=Decimal('7500.00'),
        cgst_total=Decimal('187.50'),
        sgst_total=Decimal('187.50'),
        igst_total=Decimal('0.00'),
        round_off=Decimal('0.00'),
        grand_total=Decimal('7875.00'),
        status='POSTED',
        created_by=admin_user,
    )
    InvoiceLine.objects.create(
        invoice=invoice,
        item=item,
        hsn_code='1905',
        quantity=Decimal('150.00'),
        unit=u_packet,
        rate=Decimal('50.00'),
        taxable_value=Decimal('7500.00'),
        cgst_rate=Decimal('2.50'),
        cgst_amount=Decimal('187.50'),
        sgst_rate=Decimal('2.50'),
        sgst_amount=Decimal('187.50'),
        igst_rate=Decimal('0.00'),
        igst_amount=Decimal('0.00'),
        line_total=Decimal('7875.00'),
    )

    return {
        'company': company,
        'customer': customer,
        'item': item,
        'order': order,
        'invoice': invoice,
    }


@pytest.mark.django_db
def test_invoice_pdf_endpoint_and_content(setup_benchmark_invoice, admin_user):
    """
    Part B requirement:
    - PDF endpoint returns application/pdf.
    - PDF contains invoice number and 7,875.00 for the benchmark invoice.
    """
    client = Client()
    client.force_login(admin_user)

    invoice = setup_benchmark_invoice['invoice']
    url = reverse('invoice_pdf', args=[invoice.id])

    response = client.get(url)
    assert response.status_code == 200
    assert response['Content-Type'] == 'application/pdf'
    assert 'TN_26-27_0001.pdf' in response['Content-Disposition']

    reader = pypdf.PdfReader(io.BytesIO(response.content))
    assert len(reader.pages) >= 1

    extracted_text = "".join(page.extract_text() for page in reader.pages)
    assert 'TN/26-27/0001' in extracted_text
    assert '7,875.00' in extracted_text or '7875.00' in extracted_text
    assert 'TAX INVOICE' in extracted_text
    assert 'Retailer A' in extracted_text
    assert 'Murukku 200 g' in extracted_text


@pytest.mark.django_db
def test_cancelled_invoice_pdf_contains_cancelled(setup_benchmark_invoice, admin_user):
    """
    Part B requirement:
    - Cancelled invoice PDF contains "CANCELLED" watermark across page.
    """
    client = Client()
    client.force_login(admin_user)

    invoice = setup_benchmark_invoice['invoice']
    # Cancel invoice
    credit_note = cancel_invoice(invoice, reason="Defective packaging reported", user=admin_user)
    invoice.refresh_from_db()
    assert invoice.status == 'CANCELLED'

    url = reverse('invoice_pdf', args=[invoice.id])
    response = client.get(url)
    assert response.status_code == 200
    assert response['Content-Type'] == 'application/pdf'

    reader = pypdf.PdfReader(io.BytesIO(response.content))
    extracted_text = "".join(page.extract_text() for page in reader.pages)
    assert 'CANCELLED' in extracted_text


@pytest.mark.django_db
def test_credit_note_pdf_endpoint_and_content(setup_benchmark_invoice, admin_user):
    """
    Part B requirement:
    - GET /sales/credit-notes/<id>/pdf/ returns the credit note PDF in identical styling.
    """
    client = Client()
    client.force_login(admin_user)

    invoice = setup_benchmark_invoice['invoice']
    credit_note = cancel_invoice(invoice, reason="Customer requested return", user=admin_user)

    url = reverse('credit_note_pdf', args=[credit_note.id])
    response = client.get(url)
    assert response.status_code == 200
    assert response['Content-Type'] == 'application/pdf'
    assert credit_note.credit_note_no.replace('/', '_') in response['Content-Disposition']

    reader = pypdf.PdfReader(io.BytesIO(response.content))
    extracted_text = "".join(page.extract_text() for page in reader.pages)
    assert 'CREDIT NOTE' in extracted_text
    assert credit_note.credit_note_no in extracted_text
    assert invoice.invoice_no in extracted_text
    assert '7,875.00' in extracted_text or '7875.00' in extracted_text


@pytest.mark.django_db
def test_invoice_detail_page_has_download_whatsapp_email_links(setup_benchmark_invoice, admin_user):
    """
    Part B requirement:
    - Prominent "Download PDF" button.
    - WhatsApp share link (wa.me) with prefilled message.
    - Email share link (mailto:) with prefilled subject and body.
    """
    client = Client()
    client.force_login(admin_user)

    invoice = setup_benchmark_invoice['invoice']
    url = reverse('invoice_detail', args=[invoice.id])

    response = client.get(url)
    assert response.status_code == 200
    content = response.content.decode('utf-8')

    # 1. Download PDF button
    assert reverse('invoice_pdf', args=[invoice.id]) in content
    assert 'Download PDF' in content

    # 2. WhatsApp share link
    assert 'https://wa.me/' in content or 'wa.me' in content
    assert '7875' in content or '7,875' in content

    # 3. Email share link
    assert 'mailto:' in content
