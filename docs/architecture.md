# Architecture and engineering decisions

## Request path
FastAPI validates input with Pydantic and delegates order creation to a service. SQLAlchemy persists products, orders, order lines, idempotency records, and outbox events.

## Inventory consistency
Stock is reserved with a conditional SQL update: decrement only when available stock is greater than or equal to the requested quantity. Reservations, order rows, idempotency record, and outbox event share one transaction. If any line fails, all changes roll back. Product IDs are processed in sorted order to reduce deadlock risk for overlapping multi-item orders.

## Idempotency
The Idempotency-Key header is mandatory. A unique database key maps each token to one order. A retry returns the original order. The unique constraint arbitrates concurrent requests using the same token; the losing transaction rolls back and reads the winning order.

## Transactional outbox
The order transaction inserts an order.created event into outbox_events. A separate worker publishes pending records to a durable RabbitMQ topic exchange with publisher confirms. The worker marks records published only after confirmation.

Delivery is at-least-once, not exactly-once: a worker can crash after broker confirmation but before committing the published status. Consumers must deduplicate using the stable event_id/message ID.

## Cache
Redis is optional and used for product detail reads with a short TTL. If Redis is unavailable, the API falls back to the database. Stock adjustment invalidates the cached product.

## Production hardening backlog
- Add Alembic migrations instead of create_all.
- Add authentication, authorization, rate limiting, and audit logging.
- Add consumer-side deduplication and a dead-letter/replay workflow.
- Add distributed tracing, metrics, structured logs, and alerting.
- Add payment-provider integration with saga/compensation semantics.
- Run concurrency/load tests against PostgreSQL and publish measured results.
