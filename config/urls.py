"""
URL configuration for config project.
StockFlow: Order-to-Audit system for a small food manufacturer.
"""
from django.contrib import admin
from django.urls import include, path

# Django Admin branding
admin.site.site_header = "StockFlow"
admin.site.site_title = "StockFlow"
admin.site.index_title = "StockFlow"

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('core.urls')),
]
