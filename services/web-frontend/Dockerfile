# syntax=docker/dockerfile:1.7
# ---------- build stage: resolve dependencies into an isolated virtualenv ----------
FROM python:3.13-slim AS builder
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
COPY requirements.txt /tmp/requirements.txt
RUN /opt/venv/bin/pip install --upgrade pip && /opt/venv/bin/pip install -r /tmp/requirements.txt
COPY . /app
WORKDIR /app
RUN DJANGO_SECRET_KEY=collectstatic-only /opt/venv/bin/python manage.py collectstatic --noinput

# ---------- runtime stage: slim, non-root, read-only friendly ----------
FROM python:3.13-slim AS runtime
LABEL org.opencontainers.image.title="web-frontend" \
      org.opencontainers.image.source="https://github.com/Ndileva1319/poultryWeb" \
      org.opencontainers.image.description="Dolly & Sabby Poultry - web-frontend"
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    SERVICE_NAME=web-frontend \
    PORT=8000
RUN groupadd --gid 1000 app && useradd --uid 1000 --gid 1000 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --chown=1000:1000 . /app
COPY --from=builder --chown=1000:1000 /app/staticfiles /app/staticfiles
USER 1000:1000
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/healthz', timeout=2)"]
CMD ["gunicorn", "--config", "gunicorn.conf.py", "service.wsgi:application"]
