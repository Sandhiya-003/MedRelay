from django.urls import path

from . import views

app_name = 'core'

urlpatterns = [
    path('', views.overview, name='overview'),
    path('health/', views.health_check, name='health'),
    path('assistant/', views.assistant, name='assistant'),
    path('reports/', views.reports, name='reports'),
]
