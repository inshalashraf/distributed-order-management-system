from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

class ProductCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    price: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    stock: int = Field(ge=0)

class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    sku: str
    name: str
    description: str
    price: Decimal
    stock: int
    created_at: datetime

class StockAdjustment(BaseModel):
    quantity: int = Field(gt=0)

class OrderLineCreate(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=1000)

class OrderCreate(BaseModel):
    items: list[OrderLineCreate] = Field(min_length=1, max_length=50)

class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    product_id: int
    sku: str
    product_name: str
    quantity: int
    unit_price: Decimal

class OrderRead(BaseModel):
    id: int
    status: str
    total_amount: Decimal
    created_at: datetime
    items: list[OrderItemRead]

class HealthRead(BaseModel):
    status: str
    database: str
    cache: str
    broker: str
