"""
URL configuration for config project.
StockFlow: Order-to-Audit system for a small food manufacturer.
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from django.views.generic import RedirectView
from sales import views as sales_views
import time


def health_check(request):
    """
    Lightweight health check endpoint for Render, UptimeRobot, and status probes.
    Returns HTTP 200 with service metadata in < 5ms without DB query overhead.
    """
    return JsonResponse({
        'status': 'ok',
        'app': 'StockFlow',
        'service': 'Order-to-Audit ERP',
        'uptime_ping': int(time.time()),
    })


# Django Admin branding
admin.site.site_header = "StockFlow"
admin.site.site_title = "StockFlow"
admin.site.index_title = "StockFlow"

handler403 = 'core.views.error_403'
handler404 = 'core.views.error_404'
handler500 = 'core.views.error_500'

urlpatterns = [
    path('healthz/', health_check, name='healthz'),
    path('health/', health_check, name='health'),
    path('favicon.ico', RedirectView.as_view(url='/static/img/logo/favicon.ico', permanent=True)),
    path('admin/', admin.site.urls),
    path('api/orders/sync/', sales_views.OrderSyncAPIView.as_view(), name='api_order_sync'),
    path('api/salesman/bootstrap/', sales_views.SalesmanBootstrapAPIView.as_view(), name='api_salesman_bootstrap'),
    path('sales/', include('sales.urls')),
    path('production/', include('production.urls')),
    path('reports/', include('reports.urls')),
    path('', include('core.urls')),
]

if settings.DEBUG and settings.STATICFILES_DIRS:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATICFILES_DIRS[0])
