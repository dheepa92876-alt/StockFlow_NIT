from django.urls import path
from production import views

urlpatterns = [
    # Production Runs
    path('runs/', views.ProductionRunListView.as_view(), name='production_runs'),
    path('runs/new/', views.ProductionRunCreateView.as_view(), name='production_run_new'),
    path('runs/<int:pk>/', views.ProductionRunDetailView.as_view(), name='production_run_detail'),
    path('runs/<int:pk>/edit/', views.ProductionRunEditView.as_view(), name='production_run_edit'),

    # Raw & Packaging Stock (Live + 5s HTMX Polling)
    path('stock/', views.RawPackagingStockView.as_view(), name='production_stock'),
    path('stock/table/', views.RawPackagingStockTableView.as_view(), name='production_stock_table'),

    # Receipts (Raw Material & Packaging Purchases)
    path('receipts/', views.PurchaseReceiptListView.as_view(), name='production_receipts'),
    path('receipts/new/', views.PurchaseReceiptCreateView.as_view(), name='purchase_receipt_new'),
    path('receipts/<int:pk>/', views.PurchaseReceiptDetailView.as_view(), name='purchase_receipt_detail'),

    # Production Planning & Alerts
    path('planning/', views.ProductionPlanningView.as_view(), name='production_planning'),
    path('low-stock/', views.LowStockView.as_view(), name='low_stock_list'),
    path('batches/', views.BatchExpiryView.as_view(), name='batch_expiry_list'),

    # Suppliers Master
    path('suppliers/', views.SupplierListView.as_view(), name='production_suppliers'),
    path('suppliers/new/', views.SupplierCreateView.as_view(), name='supplier_new'),
]
