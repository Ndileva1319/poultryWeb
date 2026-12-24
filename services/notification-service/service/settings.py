"""Django settings for notification-service (12-factor: configured entirely via env vars)."""
import os
import sys
from pathlib import Path

from service.envconf import database_from_url, env, env_bool, env_int, env_list
from service.observability import logging_config

BASE_DIR = Path(__file__).resolve().parent.parent
SERVICE_NAME = env("SERVICE_NAME", "notification-service")
SERVICE_PORT = env_int("PORT", 8004)
os.environ.setdefault("SERVICE_NAME", SERVICE_NAME)  # used by the JSON log formatter
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"

SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-insecure-notification-service-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "*")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "")

INSTALLED_APPS = [

    "rest_framework",
    "notifications",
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

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "COERCE_DECIMAL_TO_STRING": False,
}

READINESS_CHECKS = [
    "notifications.checks.check_email_config",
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

# ---------------------------------------------------------------------------
# Email. SMTP is used when EMAIL_HOST_PASSWORD (or EMAIL_BACKEND) is set,
# otherwise emails are written to stdout so local development never fails.
#   Proton Mail SMTP submission: EMAIL_HOST=smtp.protonmail.ch EMAIL_PORT=587 EMAIL_USE_TLS=true
#   Proton Mail Bridge:          EMAIL_HOST=127.0.0.1 EMAIL_PORT=1025 EMAIL_USE_TLS=true
# ---------------------------------------------------------------------------
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "sandileva@protonmail.com")
SERVER_EMAIL = DEFAULT_FROM_EMAIL
EMAIL_HOST = env("EMAIL_HOST", "smtp.protonmail.ch")
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", DEFAULT_FROM_EMAIL)
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = env_int("EMAIL_TIMEOUT", 15)
if env("EMAIL_BACKEND"):
    EMAIL_BACKEND = env("EMAIL_BACKEND")
elif EMAIL_HOST_PASSWORD:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
STORE_NAME = env("STORE_NAME", "Dolly & Sabby Poultry")
