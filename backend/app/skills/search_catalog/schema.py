from pydantic import BaseModel

from app.models import Constraints


class Input(BaseModel):
    constraints: Constraints
    sizes: list[str] = []
    product_id: str | None = None  # the shopper picked this frame in the shop
    limit: int = 400


class Output(BaseModel):
    total: int
    candidates: list[dict]
