import json
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import IdempotencyRecord, Order, OrderItem, OutboxEvent, Product

class InventoryConflict(Exception):
    pass

class UnknownProduct(Exception):
    pass

def create_order(db: Session, lines: list[dict], idempotency_key: str):
    try:
        with db.begin():
            existing = db.scalar(
                select(Order).join(IdempotencyRecord, IdempotencyRecord.order_id == Order.id)
                .where(IdempotencyRecord.key == idempotency_key)
            )
            if existing:
                return existing, False

            quantities = {}
            for line in lines:
                pid = line["product_id"]
                quantities[pid] = quantities.get(pid, 0) + line["quantity"]

            products = {}
            for pid in sorted(quantities):
                product = db.get(Product, pid)
                if product is None:
                    raise UnknownProduct(f"Product {pid} does not exist")
                products[pid] = product

            items = []
            total = Decimal("0.00")
            for pid, quantity in quantities.items():
                product = products[pid]
                result = db.execute(
                    update(Product).where(Product.id == pid, Product.stock >= quantity)
                    .values(stock=Product.stock - quantity)
                )
                if result.rowcount != 1:
                    raise InventoryConflict(f"Insufficient stock for SKU {product.sku}")
                items.append(OrderItem(product_id=pid, sku=product.sku,
                    product_name=product.name, quantity=quantity, unit_price=product.price))
                total += product.price * quantity

            order = Order(status="accepted", total_amount=total, items=items)
            db.add(order)
            db.flush()
            db.add(IdempotencyRecord(key=idempotency_key, order_id=order.id))
            event = {"event_id": f"order.created:{order.id}", "event_type": "order.created",
                "order_id": order.id, "total_amount": str(total),
                "items": [{"product_id": x.product_id, "sku": x.sku, "quantity": x.quantity} for x in items]}
            db.add(OutboxEvent(event_key=f"order.created:{order.id}",
                event_type="order.created", payload=json.dumps(event, separators=(",", ":"))))
        db.refresh(order)
        return order, True
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(Order).join(IdempotencyRecord, IdempotencyRecord.order_id == Order.id)
            .where(IdempotencyRecord.key == idempotency_key)
        )
        if existing:
            return existing, False
        raise

def adjust_stock(db: Session, product_id: int, quantity: int):
    product = db.get(Product, product_id)
    if product is None:
        return None
    db.execute(update(Product).where(Product.id == product_id).values(stock=Product.stock + quantity))
    db.commit()
    db.refresh(product)
    return product
