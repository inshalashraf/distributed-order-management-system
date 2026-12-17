# Distributed Order Management System

A backend engineering project demonstrating reliable order processing, inventory consistency, idempotent APIs, and asynchronous event delivery.

## Current implementation

- FastAPI REST API for products, inventory, orders, and order status.
- SQLAlchemy persistence with SQLite for local development and PostgreSQL configuration for deployment.
- Atomic conditional inventory updates to prevent overselling under concurrent order requests.
- Idempotency keys to make order creation safe to retry.
- Transactional outbox records written in the same database transaction as an order.
- A worker command that publishes pending outbox events to RabbitMQ and marks successful deliveries.
- Optional Redis caching for product reads.
- Pytest coverage for core flows and failure cases.
- Docker Compose for PostgreSQL, Redis, RabbitMQ, and the API.
- GitHub Actions CI for tests and lint checks.

## Quick start

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs.

The default local database is SQLite at `./data/orders.db`. Set `DATABASE_URL` to use PostgreSQL.

## Run tests

```bash
pytest -q
```

## Run the full local infrastructure

```bash
docker compose up --build
```

The API is exposed on port 8000. RabbitMQ management is exposed on port 15672.

## Design notes

### Preventing overselling

Order creation reserves each line item using a conditional SQL update:

`UPDATE products SET stock = stock - :quantity WHERE id = :id AND stock >= :quantity`

The affected-row count is checked inside the order transaction. If any item cannot be reserved, the transaction is rolled back, so partial reservations are not committed.

### Idempotency

Clients send an `Idempotency-Key` header when creating an order. The key and resulting order are stored together. A retry with the same key returns the original order instead of creating a duplicate.

### Transactional outbox

Order creation and its `order.created` outbox event are committed together. The worker publishes pending events to RabbitMQ and marks them as delivered only after broker confirmation. This avoids the classic dual-write gap between a database commit and message publication.

## API overview

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Liveness check |
| POST | `/api/v1/products` | Create product |
| GET | `/api/v1/products` | List products |
| GET | `/api/v1/products/{id}` | Product details |
| PATCH | `/api/v1/products/{id}/stock` | Adjust stock |
| POST | `/api/v1/orders` | Create order (requires Idempotency-Key) |
| GET | `/api/v1/orders/{id}` | Order details |
| GET | `/api/v1/orders` | List orders |

## Environment variables

See `.env.example`. Never commit production credentials.

## Limitations

This repository is an educational production-style backend, not a payment processor or a deployed commerce platform. Payment is intentionally out of scope; orders are accepted only after inventory reservation. For production use, add authentication/authorization, payment-provider integration, migrations, secrets management, observability, and a managed broker/database.

## License

MIT
