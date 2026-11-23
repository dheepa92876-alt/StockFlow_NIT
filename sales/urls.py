from django.urls import path
from sales import views

urlpatterns = [
    path('orders/', views.OrderInboxView.as_view(), name='order_inbox'),
    path('orders/new/', views.OrderCreateView.as_view(), name='order_new'),
]
