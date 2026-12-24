from django.conf import settings
from django.template.loader import get_template

from service import http_client


def check_templates():
    get_template("storefront/main.html")


def check_upstreams():
    if not settings.READYZ_CHECK_UPSTREAMS:
        return
    for base in (settings.CATALOG_SERVICE_URL, settings.CART_SERVICE_URL, settings.ORDER_SERVICE_URL):
        status, _, _ = http_client.request("GET", f"{base}/healthz", timeout=2, retries=0)
        if status != 200:
            raise RuntimeError(f"{base} not healthy")
