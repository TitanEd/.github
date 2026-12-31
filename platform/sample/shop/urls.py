"""Addresses of the shop."""

from django.urls import path

from . import views

urlpatterns = [
    path("about/", views.about, name="about"),
    path("orders/", views.orders, name="orders"),
    path("order/<int:pk>/", views.order, name="order"),
    path("order/<int:pk>/rename/", views.rename, name="rename"),
    path("prices/", views.prices, name="prices"),
    path("report/<str:kind>/", views.report, name="report"),
]
