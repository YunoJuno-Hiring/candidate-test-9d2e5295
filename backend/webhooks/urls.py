from django.urls import path
from . import views

urlpatterns = [
    path('webhook-endpoints/', views.WebhookEndpointListCreateView.as_view(), name='webhook-endpoint-list'),
    path('webhook-endpoints/<str:pk>/', views.WebhookEndpointDetailView.as_view(), name='webhook-endpoint-detail'),
]
