#!/usr/bin/env bash
# Run the automated test suite of every microservice.
#   ./scripts/test-all.sh                 # uses ./.venv/bin/python
#   PYTHON=python3 ./scripts/test-all.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
status=0
for svc in catalog-service cart-service order-service notification-service web-frontend; do
  echo "=== $svc ==="
  if ! (cd "$ROOT/services/$svc" && env -u DATABASE_URL -u REDIS_URL -u EMAIL_HOST_PASSWORD -u INTERNAL_API_TOKEN \
        "$PYTHON" manage.py test --noinput -v 1); then
    status=1
  fi
done
[ $status -eq 0 ] && echo "ALL SERVICE TESTS PASSED" || echo "SOME TESTS FAILED"
exit $status
