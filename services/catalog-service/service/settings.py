"""Django settings for catalog-service (12-factor: configured entirely via env vars)."""
import os
import sys
from pathlib import Path

from service.envconf import database_from_url, env, env_bool, env_int, env_list
from service.observability import logging_config

BASE_DIR = Path(__file__).resolve().parent.parent
SERVICE_NAME = env("SERVICE_NAME", "catalog-service")
SERVICE_PORT = env_int("PORT", 8001)
os.environ.setdefault("SERVICE_NAME", SERVICE_NAME)  # used by the JSON log formatter
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"

SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-insecure-catalog-service-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "*")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "")

INSTALLED_APPS = [

    "rest_framework",
    "catalog",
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

DATABASES = {"default": database_from_url(env("DATABASE_URL"), BASE_DIR / "db.sqlite3")}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "COERCE_DECIMAL_TO_STRING": False,
}

READINESS_CHECKS = [
    "service.health.check_database",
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

# Product images are static assets served by web-frontend (/static/images/...).
PRODUCT_IMAGE_BASE_URL = env("PRODUCT_IMAGE_BASE_URL", "/static/images/")
# Token for admin-only writes (PATCH /api/products/<id>/). Empty disables them.
ADMIN_API_TOKEN = env("ADMIN_API_TOKEN", "")
