"""Kubernetes probes.

/healthz  - liveness: the process is up and serving (no dependency checks).
/readyz   - readiness: dependencies (database / Redis / config) are reachable.

Implemented as the first middleware so probes bypass ALLOWED_HOSTS checks
(kubelet sends the pod IP as Host) and never touch sessions or auth.
"""
import logging

from django.conf import settings
from django.http import JsonResponse
from django.utils.module_loading import import_string

logger = logging.getLogger(__name__)


def run_readiness_checks():
    results, ok = {}, True
    for dotted in getattr(settings, "READINESS_CHECKS", []):
        name = dotted.rsplit(".", 1)[-1]
        try:
            import_string(dotted)()
            results[name] = "ok"
        except Exception as exc:  # noqa: BLE001 - report any failure as not ready
            ok = False
            results[name] = f"error: {exc.__class__.__name__}"
            logger.warning("readiness check failed", extra={"check": name, "error": str(exc)})
    return ok, results


def check_database():
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()


class HealthCheckMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path.rstrip("/")
        if path == "/healthz":
            return JsonResponse({"status": "ok", "service": settings.SERVICE_NAME})
        if path == "/readyz":
            ok, checks = run_readiness_checks()
            return JsonResponse(
                {"status": "ready" if ok else "not ready", "service": settings.SERVICE_NAME, "checks": checks},
                status=200 if ok else 503,
            )
        return self.get_response(request)
