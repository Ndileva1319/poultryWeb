"""Cart storage. Redis hash per cart (cart:<id> -> {productId: quantity}) with a
sliding TTL; an in-process store is used when REDIS_URL is unset (dev/tests)."""
import threading

from django.conf import settings

_store = None
_lock = threading.Lock()


class MemoryCartStore:
    def __init__(self):
        self._carts = {}
        self._lock = threading.Lock()

    def get(self, cart_id):
        with self._lock:
            return dict(self._carts.get(cart_id, {}))

    def set_quantity(self, cart_id, product_id, quantity):
        with self._lock:
            cart = self._carts.setdefault(cart_id, {})
            if quantity <= 0:
                cart.pop(str(product_id), None)
            else:
                cart[str(product_id)] = int(quantity)

    def clear(self, cart_id):
        with self._lock:
            self._carts.pop(cart_id, None)

    def ping(self):
        return True


class RedisCartStore:
    def __init__(self, url, ttl):
        import redis  # imported lazily so unit tests do not need the package

        self.ttl = ttl
        self.client = redis.Redis.from_url(url, socket_timeout=3, socket_connect_timeout=3,
                                           health_check_interval=30, decode_responses=True)

    @staticmethod
    def _key(cart_id):
        return f"cart:{cart_id}"

    def get(self, cart_id):
        raw = self.client.hgetall(self._key(cart_id))
        return {k: int(v) for k, v in raw.items()}

    def set_quantity(self, cart_id, product_id, quantity):
        key = self._key(cart_id)
        pipe = self.client.pipeline()
        if quantity <= 0:
            pipe.hdel(key, str(product_id))
        else:
            pipe.hset(key, str(product_id), int(quantity))
        pipe.expire(key, self.ttl)
        pipe.execute()

    def clear(self, cart_id):
        self.client.delete(self._key(cart_id))

    def ping(self):
        return self.client.ping()


def get_store():
    global _store
    if _store is None:
        with _lock:
            if _store is None:
                _store = (RedisCartStore(settings.REDIS_URL, settings.CART_TTL_SECONDS)
                          if settings.REDIS_URL else MemoryCartStore())
    return _store


def reset_store(store=None):
    """Test helper."""
    global _store
    _store = store


def check_store():
    """Readiness check: Redis must answer PING."""
    if not get_store().ping():
        raise RuntimeError("cart store did not answer PING")
