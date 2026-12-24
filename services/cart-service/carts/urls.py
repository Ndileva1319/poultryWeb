from django.urls import path

from . import views

urlpatterns = [
    path("cart/", views.cart, name="cart"),
    path("update-item/", views.update_item, name="update-item"),
]
