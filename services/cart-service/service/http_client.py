"""Tiny resilient JSON HTTP client for service-to-service calls (stdlib only).

- Per-call timeouts, bounded retries with backoff for idempotent requests.
- Propagates X-Request-ID and the internal service token.
"""
import json
import logging
import time
import urllib.error
import urllib.request

from django.conf import settings

from .observability import REQUEST_ID_HEADER, request_id_var

logger = logging.getLogger(__name__)


class ServiceUnavailable(Exception):
    """The upstream service could not be reached (network error / timeout / 5xx)."""


def request(method, url, payload=None, headers=None, timeout=None, retries=None):
    """Return (status_code, parsed_json_or_text, response_headers)."""
    method = method.upper()
    timeout = timeout or getattr(settings, "UPSTREAM_TIMEOUT", 5)
    if retries is None:
        retries = getattr(settings, "UPSTREAM_RETRIES", 2) if method in ("GET", "HEAD", "DELETE") else 0
    body = None
    hdrs = {"Accept": "application/json", REQUEST_ID_HEADER: request_id_var.get()}
    token = getattr(settings, "INTERNAL_API_TOKEN", "")
    if token:
        hdrs["X-Internal-Token"] = token
    if payload is not None:
        body = json.dumps(payload).encode()
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})

    attempt = 0
    while True:
        attempt += 1
        req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, _decode(resp.read()), dict(resp.headers.items())
        except urllib.error.HTTPError as exc:
            data = _decode(exc.read())
            if exc.code >= 500 and attempt <= retries:
                _backoff(attempt, url, exc.code)
                continue
            if exc.code >= 500:
                raise ServiceUnavailable(f"{url} returned {exc.code}") from exc
            return exc.code, data, dict(exc.headers.items()) if exc.headers else {}
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            if attempt <= retries:
                _backoff(attempt, url, exc)
                continue
            raise ServiceUnavailable(f"{url} unreachable: {exc}") from exc


def _decode(raw):
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {"raw": raw.decode("utf-8", "replace")}


def _backoff(attempt, url, why):
    logger.warning("upstream retry", extra={"url": url, "attempt": attempt, "reason": str(why)})
    time.sleep(min(0.2 * (2 ** (attempt - 1)), 1.0))
