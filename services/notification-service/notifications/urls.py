from django.urls import path

from . import views

urlpatterns = [path("notifications/order-confirmation/", views.order_confirmation, name="order-confirmation")]
