from django.urls import path

from . import views

app_name = 'forecasting'

urlpatterns = [
    path('', views.index, name='index'),
    path('<str:facility_id>/<str:medicine_id>/', views.detail, name='detail'),
]
