from django.urls import path

from . import views

app_name = 'redistribution'

urlpatterns = [
    path('', views.index, name='index'),
    path('<str:proposal_id>/', views.detail, name='detail'),
    path('<str:proposal_id>/action/<str:action>/', views.transition_action, name='action'),
]
