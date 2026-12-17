import json
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import engine, get_db, init_db
from app.models import Order, Product
from app.schemas import HealthRead, OrderCreate, OrderRead, ProductCreate, ProductRead, StockAdjustment
from app.services import InventoryConflict, UnknownProduct, adjust_stock, create_order


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Distributed Order Management API",
    version="1.0.0",
    description="Order and inventory service with idempotency and transactional outbox.",
    lifespan=lifespan,
)


def _cache():
    url = get_settings().redis_url
    if not url:
        return None
    try:
        import redis
        client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=0.3)
        client.ping()
        return client
    except Exception:
        return None


@app.get("/health", response_model=HealthRead, tags=["operations"])
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception:
        db_status = "unavailable"
    cache_status = "ok" if _cache() else ("disabled" if not get_settings().redis_url else "unavailable")
    return HealthRead(
        status="ok" if db_status == "ok" else "degraded",
        database=db_status,
        cache=cache_status,
        broker="configured" if get_settings().rabbitmq_url else "disabled",
    )


@app.post("/api/v1/products", response_model=ProductRead, status_code=status.HTTP_201_CREATED, tags=["products"])
def create_product(payload: ProductCreate, db: Annotated[Session, Depends(get_db)]):
    product = Product(**payload.model_dump())
    db.add(product)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="SKU already exists")
    db.refresh(product)
    return product


@app.get("/api/v1/products", response_model=list[ProductRead], tags=["products"])
def list_products(
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return db.scalars(select(Product).order_by(Product.id).offset(offset).limit(limit)).all()


@app.get("/api/v1/products/{product_id}", response_model=ProductRead, tags=["products"])
def get_product(product_id: int, db: Annotated[Session, Depends(get_db)]):
    cache = _cache()
    key = f"product:{product_id}"
    if cache:
        cached = cache.get(key)
        if cached:
            return json.loads(cached)
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    result = ProductRead.model_validate(product)
    if cache:
        cache.setex(key, 60, result.model_dump_json())
    return result


@app.patch("/api/v1/products/{product_id}/stock", response_model=ProductRead, tags=["products"])
def increase_stock(product_id: int, payload: StockAdjustment, db: Annotated[Session, Depends(get_db)]):
    product = adjust_stock(db, product_id, payload.quantity)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    cache = _cache()
    if cache:
        cache.delete(f"product:{product_id}")
    return product


@app.post("/api/v1/orders", response_model=OrderRead, status_code=status.HTTP_201_CREATED, tags=["orders"])
def place_order(
    payload: OrderCreate,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=128),
):
    try:
        order, _created = create_order(
            db, [line.model_dump() for line in payload.items], idempotency_key
        )
    except UnknownProduct as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except InventoryConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    # A successful reservation changes product stock; evict every affected cached product.
    cache = _cache()
    if cache:
        for line in payload.items:
            cache.delete(f"product:{line.product_id}")
    return order


@app.get("/api/v1/orders", response_model=list[OrderRead], tags=["orders"])
def list_orders(
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return db.scalars(select(Order).order_by(Order.id.desc()).offset(offset).limit(limit)).all()


@app.get("/api/v1/orders/{order_id}", response_model=OrderRead, tags=["orders"])
def get_order(order_id: int, db: Annotated[Session, Depends(get_db)]):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return order
