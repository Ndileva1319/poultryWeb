from django.urls import path

from . import views

urlpatterns = [
    path("process-order/", views.process_order, name="process-order"),
    path("orders/", views.order_list, name="order-list"),
    path("orders/<str:transaction_id>/status/", views.order_status, name="order-status"),
    path("orders/<str:transaction_id>/", views.order_detail, name="order-detail"),
]
