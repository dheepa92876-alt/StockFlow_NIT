from django.urls import path
from core import views

urlpatterns = [
    path('', views.DashboardView.as_view(), name='home'),
    path('dashboard/', views.DashboardView.as_view(), name='dashboard'),
    path('dashboard/fragment/', views.DashboardFragmentView.as_view(), name='dashboard_fragment'),
    path('audit/', views.AuditViewerView.as_view(), name='audit_viewer'),
    path('login/', views.StockFlowLoginView.as_view(), name='login'),
    path('logout/', views.StockFlowLogoutView.as_view(), name='logout'),
    path('sw.js', views.service_worker, name='service_worker'),
    path('manifest.json', views.web_manifest, name='web_manifest'),
    path('styleguide/', views.StyleguideView.as_view(), name='styleguide'),
]
