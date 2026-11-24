from django.urls import path
from reports import views

urlpatterns = [
    # Dashboard
    path('', views.ReportsDashboardView.as_view(), name='reports_dashboard'),

    # Sales & GST Reports
    path('sales-register/', views.SalesRegisterView.as_view(), name='report_sales_register'),
    path('gst-summary/', views.GSTSummaryView.as_view(), name='report_gst_summary'),
    path('customer-sales/', views.CustomerSalesView.as_view(), name='report_customer_sales'),
    path('product-sales/', views.ProductSalesView.as_view(), name='report_product_sales'),

    # Purchase Register
    path('purchase-register/', views.PurchaseRegisterView.as_view(), name='report_purchase_register'),

    # Stock Reports
    path('stock-summary/', views.StockSummaryView.as_view(), name='report_stock_summary'),
    path('stock-ledger/', views.StockLedgerView.as_view(), name='report_stock_ledger'),

    # Production Report
    path('production/', views.ProductionReportView.as_view(), name='report_production'),

    # Collections, Outstanding & Ageing
    path('collections/', views.CollectionsReportView.as_view(), name='report_collections'),
    path('outstanding/', views.OutstandingReportView.as_view(), name='report_outstanding'),
    path('ageing/', views.AgeingReportView.as_view(), name='report_ageing'),

    # Product Costing & Margins
    path('product-costing/', views.ProductCostingReportView.as_view(), name='report_product_costing'),
]
