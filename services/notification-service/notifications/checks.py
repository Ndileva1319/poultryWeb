from django.conf import settings


def check_email_config():
    """Readiness: a sender is configured, and SMTP mode has a host + user."""
    if not settings.DEFAULT_FROM_EMAIL:
        raise RuntimeError("DEFAULT_FROM_EMAIL is not set")
    if settings.EMAIL_BACKEND.endswith("smtp.EmailBackend") and not (settings.EMAIL_HOST and settings.EMAIL_HOST_USER):
        raise RuntimeError("SMTP backend requires EMAIL_HOST and EMAIL_HOST_USER")
