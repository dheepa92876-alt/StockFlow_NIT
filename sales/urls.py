from django.urls import path
from sales import views

urlpatterns = [
    # Orders
    path('orders/', views.OrderInboxView.as_view(), name='order_inbox'),
    path('orders/new/', views.OrderCreateView.as_view(), name='order_new'),
    path('orders/my/', views.MyOrdersView.as_view(), name='my_orders'),
    path('orders/<int:order_id>/', views.OrderDetailView.as_view(), name='order_detail'),
    path('orders/<int:order_id>/create-invoice/', views.OrderCreateInvoiceView.as_view(), name='order_create_invoice'),
    path('orders/customer-prices/<int:customer_id>/', views.CustomerPricesView.as_view(), name='customer_prices'),
    
    # Invoices & Dispatches
    path('invoices/', views.InvoiceListView.as_view(), name='invoice_list'),
    path('invoices/<int:invoice_id>/', views.InvoiceDetailView.as_view(), name='invoice_detail'),
    path('invoices/<int:invoice_id>/pdf/', views.InvoicePDFView.as_view(), name='invoice_pdf'),
    path('credit-notes/<int:credit_note_id>/pdf/', views.CreditNotePDFView.as_view(), name='credit_note_pdf'),
    path('invoices/<int:invoice_id>/dispatch/', views.DispatchInvoiceView.as_view(), name='invoice_dispatch'),
    path('invoices/<int:invoice_id>/cancel/', views.CancelInvoiceView.as_view(), name='invoice_cancel'),

    # Payments & Ageing
    path('payments/', views.PaymentsView.as_view(), name='payments_view'),

    # Customers & Price Lists
    path('customers/', views.CustomerListView.as_view(), name='customers_list'),
    path('customers/sales/', views.CustomerSalesView.as_view(), name='salesman_customer_sales'),
    path('price-lists/', views.PriceListView.as_view(), name='pricelist_view'),

    # APIs
    path('api/sync/', views.OrderSyncAPIView.as_view(), name='sales_order_sync'),
    path('api/bootstrap/', views.SalesmanBootstrapAPIView.as_view(), name='salesman_bootstrap'),
]
