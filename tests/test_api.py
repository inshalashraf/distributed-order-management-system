from sqlalchemy import select

from app.models import IdempotencyRecord, Order, OutboxEvent, Product


def make_product(client, sku="SKU-1", stock=5, price="12.50"):
    response = client.post(
        "/api/v1/products",
        json={
            "sku": sku,
            "name": "Test item",
            "description": "demo",
            "price": price,
            "stock": stock,
        },
    )
    assert response.status_code == 201
    return response.json()


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"


def test_create_and_list_product(client):
    product = make_product(client)
    assert product["sku"] == "SKU-1"
    assert len(client.get("/api/v1/products").json()) == 1


def test_product_pagination(client):
    make_product(client, sku="SKU-1")
    make_product(client, sku="SKU-2")
    page = client.get("/api/v1/products", params={"limit": 1, "offset": 1})
    assert page.status_code == 200
    assert [item["sku"] for item in page.json()] == ["SKU-2"]


def test_product_not_found(client):
    response = client.get("/api/v1/products/999")
    assert response.status_code == 404


def test_duplicate_sku_is_conflict(client):
    make_product(client)
    response = client.post(
        "/api/v1/products",
        json={"sku": "SKU-1", "name": "Duplicate", "price": "1.00", "stock": 1},
    )
    assert response.status_code == 409


def test_order_reserves_inventory(client):
    product = make_product(client, stock=5)
    response = client.post(
        "/api/v1/orders",
        headers={"Idempotency-Key": "order-key-0001"},
        json={"items": [{"product_id": product["id"], "quantity": 2}]},
    )
    assert response.status_code == 201
    assert response.json()["total_amount"] == "25.00"
    assert client.get(f"/api/v1/products/{product['id']}").json()["stock"] == 3


def test_repeated_lines_are_aggregated(client):
    product = make_product(client, stock=5)
    response = client.post(
        "/api/v1/orders",
        headers={"Idempotency-Key": "aggregate-lines-001"},
        json={
            "items": [
                {"product_id": product["id"], "quantity": 1},
                {"product_id": product["id"], "quantity": 2},
            ]
        },
    )
    assert response.status_code == 201
    assert len(response.json()["items"]) == 1
    assert response.json()["items"][0]["quantity"] == 3
    assert client.get(f"/api/v1/products/{product['id']}").json()["stock"] == 2


def test_idempotent_retry_does_not_reserve_twice(client):
    product = make_product(client, stock=4)
    body = {"items": [{"product_id": product["id"], "quantity": 2}]}
    headers = {"Idempotency-Key": "same-key-00001"}
    first = client.post("/api/v1/orders", headers=headers, json=body)
    second = client.post("/api/v1/orders", headers=headers, json=body)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert client.get(f"/api/v1/products/{product['id']}").json()["stock"] == 2


def test_order_and_outbox_commit_together(client, session_factory):
    product = make_product(client)
    response = client.post(
        "/api/v1/orders",
        headers={"Idempotency-Key": "outbox-atomic-key"},
        json={"items": [{"product_id": product["id"], "quantity": 1}]},
    )
    assert response.status_code == 201
    order_id = response.json()["id"]

    with session_factory() as db:
        order = db.scalar(select(Order).where(Order.id == order_id))
        idempotency = db.scalar(
            select(IdempotencyRecord).where(IdempotencyRecord.key == "outbox-atomic-key")
        )
        event = db.scalar(
            select(OutboxEvent).where(OutboxEvent.event_key == f"order.created:{order_id}")
        )

    assert order is not None
    assert idempotency is not None
    assert idempotency.order_id == order_id
    assert event is not None
    assert event.status == "pending"
    assert '"event_type":"order.created"' in event.payload


def test_insufficient_stock_rolls_back_order(client):
    product = make_product(client, stock=1)
    response = client.post(
        "/api/v1/orders",
        headers={"Idempotency-Key": "not-enough-stock"},
        json={"items": [{"product_id": product["id"], "quantity": 2}]},
    )
    assert response.status_code == 409
    assert client.get(f"/api/v1/products/{product['id']}").json()["stock"] == 1
    assert client.get("/api/v1/orders").json() == []


def test_missing_product_returns_404(client):
    response = client.post(
        "/api/v1/orders",
        headers={"Idempotency-Key": "missing-product"},
        json={"items": [{"product_id": 999, "quantity": 1}]},
    )
    assert response.status_code == 404


def test_stock_adjustment_and_order_lookup(client):
    product = make_product(client, stock=2)
    updated = client.patch(
        f"/api/v1/products/{product['id']}/stock",
        json={"quantity": 3},
    )
    assert updated.status_code == 200
    assert updated.json()["stock"] == 5
    order = client.post(
        "/api/v1/orders",
        headers={"Idempotency-Key": "lookup-order-0001"},
        json={"items": [{"product_id": product["id"], "quantity": 1}]},
    ).json()
    assert client.get(f"/api/v1/orders/{order['id']}").json()["id"] == order["id"]


def test_order_list_returns_newest_first(client):
    product = make_product(client, stock=3)
    first = client.post(
        "/api/v1/orders",
        headers={"Idempotency-Key": "first-order-key"},
        json={"items": [{"product_id": product["id"], "quantity": 1}]},
    ).json()
    second = client.post(
        "/api/v1/orders",
        headers={"Idempotency-Key": "second-order-key"},
        json={"items": [{"product_id": product["id"], "quantity": 1}]},
    ).json()
    orders = client.get("/api/v1/orders").json()
    assert [order["id"] for order in orders] == [second["id"], first["id"]]


def test_order_requires_idempotency_key(client):
    product = make_product(client)
    response = client.post(
        "/api/v1/orders",
        json={"items": [{"product_id": product["id"], "quantity": 1}]},
    )
    assert response.status_code == 422


def test_invalid_stock_adjustment_is_rejected(client):
    product = make_product(client)
    response = client.patch(
        f"/api/v1/products/{product['id']}/stock",
        json={"quantity": 0},
    )
    assert response.status_code == 422
