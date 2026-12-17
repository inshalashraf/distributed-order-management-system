"""At-least-once transactional outbox publisher. Consumers should deduplicate by event_id."""
import json
import logging
import time
from datetime import datetime, timezone
import pika
from sqlalchemy import select
from app.config import get_settings
from app.database import SessionLocal, init_db
from app.models import OutboxEvent

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("outbox-worker")

def publish_batch():
    settings = get_settings()
    if not settings.rabbitmq_url:
        raise RuntimeError("RABBITMQ_URL must be configured")
    connection = pika.BlockingConnection(pika.URLParameters(settings.rabbitmq_url))
    channel = connection.channel()
    channel.exchange_declare(exchange="orders", exchange_type="topic", durable=True)
    channel.queue_declare(queue="order-events", durable=True)
    channel.queue_bind(exchange="orders", queue="order-events", routing_key="order.*")
    channel.confirm_delivery()
    count = 0
    try:
        with SessionLocal() as db:
            events = db.scalars(select(OutboxEvent).where(OutboxEvent.status == "pending")
                .order_by(OutboxEvent.id).limit(100).with_for_update(skip_locked=True)).all()
            for event in events:
                try:
                    body = json.loads(event.payload)
                    confirmed = channel.basic_publish(exchange="orders", routing_key=event.event_type,
                        body=json.dumps(body), properties=pika.BasicProperties(
                            content_type="application/json", delivery_mode=2, message_id=event.event_key),
                        mandatory=True)
                    if confirmed is False:
                        raise RuntimeError("Broker did not confirm event")
                    event.status = "published"
                    event.published_at = datetime.now(timezone.utc)
                    event.attempts += 1
                    event.last_error = None
                    count += 1
                except Exception as exc:
                    event.attempts += 1
                    event.last_error = str(exc)[:2000]
                    log.exception("Failed to publish outbox event %s", event.id)
            db.commit()
    finally:
        connection.close()
    return count

def main():
    init_db()
    while True:
        try:
            count = publish_batch()
            if count:
                log.info("Published %s event(s)", count)
        except Exception:
            log.exception("Outbox poll failed")
        time.sleep(get_settings().outbox_poll_seconds)

if __name__ == "__main__":
    main()
