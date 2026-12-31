"""Addresses of the shop."""

from django.urls import path

from . import views

urlpatterns = [
    path("orders/", views.orders, name="orders"),
    path("order/<int:pk>/", views.order, name="order"),
    path("prices/", views.prices, name="prices"),
    path("report/<str:kind>/", views.report, name="report"),
]
