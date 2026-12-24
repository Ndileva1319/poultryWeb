from django.conf import settings
from django.urls import path, re_path

from . import views

urlpatterns = [
    path("", views.store, name="store"),
    path("products/", views.products, name="products"),
    path("cart/", views.cart, name="cart"),
    path("checkout/", views.checkout, name="checkout"),
    path("orders/", views.orders, name="orders"),
    path("aboutus/", views.aboutus, name="aboutus"),
]

if settings.ENABLE_API_PROXY:
    # Local development only; in Docker Compose / Kubernetes the gateway / Ingress routes /api/*.
    urlpatterns += [re_path(r"^api/(?P<path>.*)$", views.api_proxy, name="api-proxy")]
