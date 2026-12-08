from django.urls import path

from . import views

app_name = 'procurement'

urlpatterns = [
    path('', views.index, name='index'),
    path('reports/', views.reports, name='reports'),
    path('export/', views.export_csv, name='export'),
    path('<str:recommendation_id>/', views.detail, name='detail'),
    path('<str:recommendation_id>/action/<str:action>/', views.transition_action, name='action'),
]
