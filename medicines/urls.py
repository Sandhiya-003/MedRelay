from django.urls import path

from . import views

app_name = 'medicines'

urlpatterns = [
    path('', views.index, name='index'),
    path('add/', views.add_medicine, name='add'),
    path('<str:medicine_id>/', views.detail, name='detail'),
]
