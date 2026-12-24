# Dolly & Sabby Poultry: Microservice Architecture

## How the Site is Designed

The e-commerce site for Dolly & Sabby Poultry (farm-fresh eggs, chicks, hens) is built as a **microservices architecture** to ensure scalability, independent deployment, fault isolation, and clear ownership of data/domains. The original Django monolith (`ecommercial/` + `store/`) has been decomposed into five services:

- **web-frontend** (port 8000): Handles all UI/SSR (Django templates, static CSS/JS, WhiteNoise). No DB. Uses API clients to call backend services. Recently enhanced with interactive JavaScript for live product search, filters, smooth animations, cart toasts, and modern UX on the products page.
- **catalog-service** (8001): Owns `Product` catalog and stock reservations (`catalog-db` — PostgreSQL). Provides product listings, stock checks, and reserve/release endpoints for the checkout saga.
- **cart-service** (8002): Manages transient carts in Redis (30-day TTL, fallback to in-memory). Handles add/update/delete via `/api/update-item/` and `/api/cart/`. Integrated with `cart.js` for live badge and AJAX updates.
- **order-service** (8003): Manages `Order`, `OrderItem`, `ShippingAddress` (`order-db` — PostgreSQL). Implements the distributed **checkout saga** (read cart → reserve stock → save order → clear cart → notify). Supports order tracking and status updates.
- **notification-service** (8004): Sends order confirmation emails via Proton Mail SMTP. Called at the end of the saga.

**Key Design Principles**:
- **Saga Pattern**: Orchestrates checkout across services with compensation (release stock on failure) for eventual consistency.
- **Databases**: PostgreSQL for persistent data (catalog + orders — aligns with preference for relational integrity, concurrency, and JSONB). Redis for carts.
- **API Gateway / Ingress**: NGINX routes browser traffic; internal calls use tokens.
- **Observability**: Healthz/readyz probes, structured JSON logs, request IDs.
- **K8s Production**: HPA, PDB, NetworkPolicies (zero-trust), non-root pods, resource quotas, rolling updates.
- **Frontend Polish**: Vanilla JS + CSS for dynamic product browsing, cart interactions (no heavy SPA). Templates in `storefront/templates/storefront/`.

Local run: `./scripts/run-local.sh` or `docker compose up`. Full details below.

(The monolith in root is legacy and no longer active.)

## Architecture Diagram
(The full detailed README continues below with Mermaid, tables, run instructions, K8s deployment, testing, etc.)

Storefront features are unchanged: product catalogue with the 9 poultry products, stock and
out-of-stock handling, cart with a live badge, checkout, an order confirmation email from
**sandileva@protonmail.com**, and order tracking.

## Architecture

```mermaid
flowchart LR
  B[Browser] -->|HTTPS| I[Ingress / nginx gateway]
  I -->|/| FE[web-frontend :8000]
  I -->|/api/products| CAT[catalog-service :8001]
  I -->|/api/cart, /api/update-item| CART[cart-service :8002]
  I -->|/api/process-order, /api/orders| ORD[order-service :8003]
  FE --> CAT & CART & ORD
  CART -->|price + stock| CAT
  ORD -->|1 read cart / 4 clear| CART
  ORD -->|2 reserve / compensate: release| CAT
  ORD -->|5 confirmation| NOTIF[notification-service :8004]
  CAT --- CDB[(catalog-db\nPostgreSQL 16)]
  ORD --- ODB[(order-db\nPostgreSQL 16)]
  CART --- R[(cart-redis\nRedis 7)]
  NOTIF -->|SMTP 587| PM[(Proton Mail)]
```

```
Browser ──► Ingress (TLS, rate limits) ──┬─ /                    ► web-frontend  (SSR pages, static/WhiteNoise)
                                          ├─ /api/products        ► catalog-service ─► catalog-db (Postgres)
                                          ├─ /api/cart|update-item► cart-service    ─► cart-redis (Redis)
                                          └─ /api/process-order|orders ► order-service ─► order-db (Postgres)
                                                                        └─► notification-service ─► Proton Mail SMTP
```

| Service | Port | Owns | Endpoints |
|---|---|---|---|
| **web-frontend** | 8000 | UI only (no DB) | `/`, `/products/`, `/cart/`, `/checkout/`, `/orders/`, `/aboutus/`, `/static/...` |
| **catalog-service** | 8001 | `Product` and `StockReservation` (catalog-db) | `GET /api/products/[?ids=]`, `GET|PATCH* /api/products/<id>/`, `POST /api/products/reserve/`†, `POST /api/products/release/`† |
| **cart-service** | 8002 | Carts in Redis (`cart:<cart_id>`, 30-day TTL) | `GET /api/cart/`, `POST /api/update-item/`, `DELETE /api/cart/` |
| **order-service** | 8003 | `Order`, `OrderItem`, `ShippingAddress` (order-db) | `POST /api/process-order/`, `GET /api/orders/`, `GET /api/orders/<txn>/`, `PATCH /api/orders/<txn>/status/`* |
| **notification-service** | 8004 | none (sends email) | `POST /api/notifications/order-confirmation/`† |

Every service also exposes `/healthz` (liveness) and `/readyz` (readiness: DB, Redis or email config).
† internal: requires `X-Internal-Token`. * staff: requires `Authorization: Bearer $ADMIN_API_TOKEN`.

### Checkout saga (`POST /api/process-order/`)
1. order-service reads the cart from cart-service, using the browser's `cart_id` cookie.
2. catalog-service **reserves** stock in a single transaction (`select_for_update`, all-or-nothing, idempotent per order number).
3. order-service saves the Order, OrderItems (with a product snapshot) and ShippingAddress. If saving fails, it calls
   **`/api/products/release/`** to undo the reservation and return the stock.
4. The cart is cleared.
5. notification-service emails the confirmation. If that fails, the order still succeeds and the response has `emailSent: false`.

Cancelling an order (`PATCH .../status/ {"status":"cancelled"}`) also returns its stock to the catalogue.
Guests can track orders placed in their own browser (signed `recent_orders` cookie), or look up any order with its order number plus the email used at checkout.

## Repository layout
```
services/
  catalog-service/       Django+DRF, products, stock reservations, seed_products command
  cart-service/          Django+DRF, Redis cart store (in-memory fallback for tests)
  order-service/         Django+DRF, checkout saga, tracking
  notification-service/  Django+DRF, order confirmation email
  web-frontend/          Django templates + static (CSS/JS/images/video), WhiteNoise
    each: Dockerfile, requirements.txt, gunicorn.conf.py, manage.py, service/ (settings, health, JSON logs), <app>/tests.py
gateway/nginx.conf       local API gateway that mirrors the Ingress routes
docker-compose.yml       full local stack (5 services + 2x Postgres 16 + Redis 7 + gateway)
k8s/base/                Kustomize base (namespace, quota, config, DBs, services, HPA, PDB, NetworkPolicies, Ingress)
k8s/overlays/dev|prod    environment overlays
scripts/                 run-local.sh, test-all.sh, smoke_test.py, validate_k8s.py
ecommercial/, store/     the original monolith (legacy; no longer used by the services)
```

## Run locally

### Option A: plain Python, no Docker (SQLite + in-memory cart)
```bash
python3 -m venv .venv && .venv/bin/pip install Django==6.1.4 djangorestframework==3.18.3
./scripts/test-all.sh                     # unit tests for all 5 services
./scripts/run-local.sh                    # http://127.0.0.1:8000
python3 scripts/smoke_test.py http://127.0.0.1:8000   # end-to-end check (in a 2nd terminal)
```
Order emails are printed to `.local-run/notification-service.log`.

### Option B: Docker Compose (Postgres, Redis, gateway)
```bash
cp .env.example .env        # set passwords/tokens; optional EMAIL_HOST_PASSWORD
docker compose up --build   # http://localhost:8080
python3 scripts/smoke_test.py http://localhost:8080
```

## Deploy to Kubernetes

Prerequisites: a cluster with an NGINX Ingress Controller (namespace `ingress-nginx`), a CNI that
enforces NetworkPolicy (Calico, Cilium, ...), metrics-server (for HPA), a default StorageClass, and
cert-manager if you use the prod TLS issuer.

1. **Build and push the images** (prod tags are pinned in `k8s/overlays/prod/kustomization.yaml`):
   ```bash
   REG=ghcr.io/ndileva1319 TAG=1.0.0
   for s in web-frontend catalog-service cart-service order-service notification-service; do
     docker build -t $REG/poultry-sand-$s:$TAG services/$s && docker push $REG/poultry-sand-$s:$TAG
   done
   ```
   For a local kind/minikube dev cluster, tag the images `poultry-sand/<service>:dev` and load them
   (for example `kind load docker-image poultry-sand/web-frontend:dev`).
2. **Create the namespace and secrets** (secrets are never committed; `k8s/**/secrets.yaml` is git-ignored):
   ```bash
   kubectl apply -f k8s/base/namespace.yaml
   kubectl -n poultry-sand create secret generic poultry-sand-secrets \
     --from-literal=DJANGO_SECRET_KEY="$(openssl rand -base64 48)" \
     --from-literal=INTERNAL_API_TOKEN="$(openssl rand -hex 32)" \
     --from-literal=ADMIN_API_TOKEN="$(openssl rand -hex 32)" \
     --from-literal=CATALOG_DB_PASSWORD="$(openssl rand -hex 24)" \
     --from-literal=ORDER_DB_PASSWORD="$(openssl rand -hex 24)" \
     --from-literal=REDIS_PASSWORD="$(openssl rand -hex 24)" \
     --from-literal=EMAIL_HOST_PASSWORD='<Proton Mail SMTP token>'
   ```
   (Or copy `k8s/base/secrets.example.yaml` to `secrets.yaml`, fill it in, and `kubectl apply -f` it. For GitOps, use Sealed Secrets or External Secrets.)
3. **Apply an overlay**:
   ```bash
   kubectl apply -k k8s/overlays/dev     # 1 replica each, host poultry.dev.local, plain HTTP
   kubectl apply -k k8s/overlays/prod    # 3 replicas (2 for notifications), pinned tags, cert-manager TLS
   kubectl -n poultry-sand get pods,svc,ingress,hpa,pdb
   ```
   Before using prod, replace `poultry.example.com` (Ingress + ConfigMap `PUBLIC_BASE_URL`/`DJANGO_ALLOWED_HOSTS`) and the registry with your own.
   catalog-service's init container runs migrations and the idempotent `seed_products` command (the 9 poultry products; live stock is never overwritten). order-service's init container runs its migrations.
4. **Staff operations**:
   ```bash
   curl -X PATCH https://<host>/api/orders/<order-no>/status/ -H "Authorization: Bearer $ADMIN_API_TOKEN" \
        -H 'Content-Type: application/json' -d '{"status":"shipped"}'
   curl -X PATCH https://<host>/api/products/10/ -H "Authorization: Bearer $ADMIN_API_TOKEN" \
        -H 'Content-Type: application/json' -d '{"stock":50}'
   ```

### Proton Mail SMTP
`DEFAULT_FROM_EMAIL=sandileva@protonmail.com`, `EMAIL_HOST=smtp.protonmail.ch`, `EMAIL_PORT=587`, `EMAIL_USE_TLS=true`,
and `EMAIL_HOST_USER=sandileva@protonmail.com` are set in the ConfigMap. Put the SMTP token (Proton paid plan →
Settings → IMAP/SMTP → SMTP tokens) in the `EMAIL_HOST_PASSWORD` secret. Without it, emails are written to the
notification-service log instead of being sent.

## Kubernetes best practices included
- **Pod Security Admission `restricted`** on the namespace. Every pod (databases too) runs non-root with `allowPrivilegeEscalation: false`,
  `readOnlyRootFilesystem: true`, `capabilities.drop: [ALL]`, `seccompProfile: RuntimeDefault`, and an `emptyDir` for `/tmp`.
- One dedicated **ServiceAccount** per workload with `automountServiceAccountToken: false`.
- **Zero-trust NetworkPolicies**: default-deny ingress and egress, DNS-only egress, and only the exact service-to-service connections (for example,
  only catalog-service can reach catalog-db, and only order-service can reach notification-service, which can reach only SMTP).
- **Probes**: `startupProbe`, `readinessProbe` on `/readyz` (checks dependencies), `livenessProbe` on `/healthz`. Probes bypass the `ALLOWED_HOSTS` check.
- Explicit **CPU and memory requests and limits**, plus a namespace **ResourceQuota** and **LimitRange**.
- **Zero-downtime rollouts**: `maxUnavailable: 0`, `maxSurge: 1`, a preStop delay, gunicorn graceful timeout (25s) shorter than `terminationGracePeriodSeconds` (30s).
- **HA**: replicas ≥ 2, **HPA** (`autoscaling/v2`, CPU and memory), **PDB** (`minAvailable: 1`), topology spread across zones and nodes, and pod anti-affinity.
- **Stateful data** in StatefulSets with PVCs (`volumeClaimTemplates`); each database belongs to exactly one service.
- Config in a ConfigMap and secrets in a Secret (template only). Env-based 12-factor settings.
- Multi-stage slim images, non-root UID 1000, `PYTHONUNBUFFERED=1`, gunicorn, and an image `HEALTHCHECK`.
- **Observability**: JSON structured logs with an `X-Request-ID` that is passed between services.
- **Resilience**: timeouts and retries on calls between services, a saga with idempotent reserve/release, and pages that still load when a backend is down.
- Pinned, immutable image tags in prod. The Ingress has TLS, HSTS, rate and connection limits, and a body-size limit.

## Testing and validation
```bash
./scripts/test-all.sh                          # Django test suites for all 5 services
python3 scripts/validate_k8s.py                # parse every manifest + best-practice rules (needs pyyaml)
kubectl kustomize k8s/overlays/prod | python3 scripts/validate_k8s.py -
```
