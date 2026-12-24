"""Twelve-factor helpers: read typed settings from environment variables."""
import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

_TRUE = {"1", "true", "yes", "on"}


def env(name, default=None):
    value = os.environ.get(name)
    return default if value in (None, "") else value


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value in (None, ""):
        return default
    return value.strip().lower() in _TRUE


def env_int(name, default):
    value = os.environ.get(name)
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        return default


def env_list(name, default=""):
    raw = env(name, default) or ""
    return [item.strip() for item in raw.split(",") if item.strip()]


def database_from_url(url, sqlite_path):
    """Parse DATABASE_URL (postgres://user:pass@host:port/name) into a Django
    DATABASES entry. Falls back to SQLite for local development and tests."""
    if not url or url.startswith("sqlite"):
        name = sqlite_path
        if url and url.startswith("sqlite:///"):
            name = url[len("sqlite:///"):] or sqlite_path
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": str(Path(name))}
    parsed = urlparse(url)
    if parsed.scheme not in ("postgres", "postgresql", "pgsql"):
        raise ValueError(f"Unsupported DATABASE_URL scheme: {parsed.scheme}")
    options = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/")),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "",
        "PORT": str(parsed.port or 5432),
        "CONN_MAX_AGE": env_int("DB_CONN_MAX_AGE", 60),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {"connect_timeout": env_int("DB_CONNECT_TIMEOUT", 5), **options},
    }
