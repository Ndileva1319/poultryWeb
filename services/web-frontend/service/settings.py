"""Django settings for web-frontend (12-factor: configured entirely via env vars)."""
import os
import sys
from pathlib import Path

from service.envconf import database_from_url, env, env_bool, env_int, env_list
from service.observability import logging_config

BASE_DIR = Path(__file__).resolve().parent.parent
SERVICE_NAME = env("SERVICE_NAME", "web-frontend")
SERVICE_PORT = env_int("PORT", 8000)
os.environ.setdefault("SERVICE_NAME", SERVICE_NAME)  # used by the JSON log formatter
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"

SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-insecure-web-frontend-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "*")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "")

INSTALLED_APPS = [
    "django.contrib.staticfiles",
    "storefront",
]

MIDDLEWARE = [
    "service.health.HealthCheckMiddleware",
    "service.observability.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",

    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "service.urls"
WSGI_APPLICATION = "service.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    }
]

DATABASES = {}  # stateless service: no database
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


READINESS_CHECKS = [
    "storefront.checks.check_templates",
    "storefront.checks.check_upstreams",
]

# Shared secret for internal service-to-service endpoints (reserve/release stock,
# notifications). Required in Kubernetes; empty disables the check for local dev.
INTERNAL_API_TOKEN = env("INTERNAL_API_TOKEN", "")
UPSTREAM_TIMEOUT = float(env("UPSTREAM_TIMEOUT", "5"))
UPSTREAM_RETRIES = env_int("UPSTREAM_RETRIES", 2)

# Security (behind the Ingress / gateway which terminates TLS)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = env_bool("USE_X_FORWARDED_HOST", True)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
COOKIE_SECURE = env_bool("COOKIE_SECURE", False)

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE", "Africa/Johannesburg")
USE_I18N = False
USE_TZ = True

LOGGING = logging_config("CRITICAL" if TESTING else env("LOG_LEVEL", "INFO").upper())

CATALOG_SERVICE_URL = env("CATALOG_SERVICE_URL", "http://localhost:8001").rstrip("/")
CART_SERVICE_URL = env("CART_SERVICE_URL", "http://localhost:8002").rstrip("/")
ORDER_SERVICE_URL = env("ORDER_SERVICE_URL", "http://localhost:8003").rstrip("/")
CART_COOKIE_NAME = env("CART_COOKIE_NAME", "cart_id")
# Readiness normally ignores upstreams (avoids cascading failures); opt in if wanted.
READYZ_CHECK_UPSTREAMS = env_bool("READYZ_CHECK_UPSTREAMS", False)
# Local development without the Ingress/gateway: proxy browser /api/* calls to the services.
ENABLE_API_PROXY = env_bool("ENABLE_API_PROXY", False)
UPSTREAM_RETRIES = env_int("UPSTREAM_RETRIES", 1)

# Static files (CSS/JS/images/video) served by WhiteNoise in containers (DEBUG=False).
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
try:
    import whitenoise  # noqa: F401

    WHITENOISE_INSTALLED = True
    MIDDLEWARE.insert(MIDDLEWARE.index("django.middleware.security.SecurityMiddleware") + 1,
                      "whitenoise.middleware.WhiteNoiseMiddleware")
    WHITENOISE_USE_FINDERS = not STATIC_ROOT.exists()  # dev: serve straight from ./static
    WHITENOISE_MAX_AGE = env_int("STATIC_MAX_AGE", 60 * 60 * 24)
except ImportError:  # unit tests / minimal venv: Django serves static itself (see urls.py)
    WHITENOISE_INSTALLED = False
