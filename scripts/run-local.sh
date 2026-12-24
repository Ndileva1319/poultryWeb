#!/usr/bin/env bash
# Run all five microservices locally WITHOUT Docker (SQLite + in-memory cart store).
# The web-frontend proxies browser /api/* calls (ENABLE_API_PROXY=true) the same way
# the Kubernetes Ingress / docker-compose gateway does.
#
#   ./scripts/run-local.sh            # uses ./.venv/bin/python
#   PYTHON=/path/to/python ./scripts/run-local.sh
#
# Open http://127.0.0.1:8000  (Ctrl-C stops everything)
# Ports are overridable, e.g. FRONTEND_PORT=8010 ./scripts/run-local.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
RUN_DIR="${RUN_DIR:-$ROOT/.local-run}"
mkdir -p "$RUN_DIR"

export INTERNAL_API_TOKEN="${INTERNAL_API_TOKEN:-local-dev-internal-token}"
export ADMIN_API_TOKEN="${ADMIN_API_TOKEN:-local-dev-admin-token}"
FRONTEND_PORT="${FRONTEND_PORT:-8000}"; CATALOG_PORT="${CATALOG_PORT:-8001}"; CART_PORT="${CART_PORT:-8002}"
ORDER_PORT="${ORDER_PORT:-8003}"; NOTIFICATION_PORT="${NOTIFICATION_PORT:-8004}"
export CATALOG_SERVICE_URL="http://127.0.0.1:$CATALOG_PORT"
export CART_SERVICE_URL="http://127.0.0.1:$CART_PORT"
export ORDER_SERVICE_URL="http://127.0.0.1:$ORDER_PORT"
export NOTIFICATION_SERVICE_URL="http://127.0.0.1:$NOTIFICATION_PORT"
export DJANGO_DEBUG="${DJANGO_DEBUG:-false}"

pids=()
cleanup() { for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT INT TERM

start() { # name port [extra env...]
  local name=$1 port=$2; shift 2
  ( cd "$ROOT/services/$name" && exec env SERVICE_NAME="$name" PORT="$port" "$@" \
      "$PYTHON" manage.py runserver "127.0.0.1:$port" --noreload >"$RUN_DIR/$name.log" 2>&1 ) &
  pids+=($!)
  echo "started $name on :$port (log: $RUN_DIR/$name.log)"
}

CATALOG_DB="sqlite:///$RUN_DIR/catalog.sqlite3"
ORDER_DB="sqlite:///$RUN_DIR/orders.sqlite3"
( cd "$ROOT/services/catalog-service" && DATABASE_URL="$CATALOG_DB" "$PYTHON" manage.py migrate --noinput -v0 \
    && DATABASE_URL="$CATALOG_DB" "$PYTHON" manage.py seed_products )
( cd "$ROOT/services/order-service" && DATABASE_URL="$ORDER_DB" "$PYTHON" manage.py migrate --noinput -v0 )

start catalog-service "$CATALOG_PORT" DATABASE_URL="$CATALOG_DB"
start cart-service "$CART_PORT"
start order-service "$ORDER_PORT" DATABASE_URL="$ORDER_DB"
start notification-service "$NOTIFICATION_PORT"
start web-frontend "$FRONTEND_PORT" ENABLE_API_PROXY=true

echo "Storefront: http://127.0.0.1:$FRONTEND_PORT   (order emails print to $RUN_DIR/notification-service.log)"
wait
