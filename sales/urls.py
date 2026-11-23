from django.urls import path
from sales import views

urlpatterns = [
    path('orders/', views.OrderInboxView.as_view(), name='order_inbox'),
    path('orders/new/', views.OrderCreateView.as_view(), name='order_new'),
    path('orders/my/', views.MyOrdersView.as_view(), name='my_orders'),
    path('orders/<int:order_id>/', views.OrderDetailView.as_view(), name='order_detail'),
    path('orders/customer-prices/<int:customer_id>/', views.CustomerPricesView.as_view(), name='customer_prices'),
    path('customers/sales/', views.CustomerSalesView.as_view(), name='salesman_customer_sales'),
    path('api/sync/', views.OrderSyncAPIView.as_view(), name='sales_order_sync'),
    path('api/bootstrap/', views.SalesmanBootstrapAPIView.as_view(), name='salesman_bootstrap'),
]
