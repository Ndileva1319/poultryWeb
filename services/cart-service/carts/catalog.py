"""Client for catalog-service (products, live prices and stock)."""
from django.conf import settings

from service import http_client


class ProductNotFound(Exception):
    pass


def get_product(product_id):
    status, data, _ = http_client.request("GET", f"{settings.CATALOG_SERVICE_URL}/api/products/{int(product_id)}/")
    if status == 404:
        raise ProductNotFound(product_id)
    if status != 200:
        raise http_client.ServiceUnavailable(f"catalog returned {status}")
    return data


def get_products(product_ids):
    ids = sorted({int(i) for i in product_ids})
    if not ids:
        return {}
    status, data, _ = http_client.request(
        "GET", f"{settings.CATALOG_SERVICE_URL}/api/products/?ids={','.join(map(str, ids))}")
    if status != 200:
        raise http_client.ServiceUnavailable(f"catalog returned {status}")
    return {p["id"]: p for p in data}
