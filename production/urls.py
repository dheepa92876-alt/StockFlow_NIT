from django.urls import path
from production import views

urlpatterns = [
    path('runs/', views.ProductionRunListView.as_view(), name='production_runs'),
]
