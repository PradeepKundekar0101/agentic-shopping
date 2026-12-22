from typing import Literal

from pydantic import BaseModel, Field


class Input(BaseModel):
    cart_id: str
    idempotency_key: str = Field(min_length=8, max_length=200)
    delivery_address: dict | None = None  # saved with the order as it is now, with its city and delivery days


class Output(BaseModel):
    status: Literal["placed", "already_placed", "out_of_stock", "not_open"]
    order_id: str | None = None
    product_id: str | None = None      # the item that ran out
