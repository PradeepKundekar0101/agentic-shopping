from pydantic import BaseModel

from app.models import Customer


class Input(BaseModel):
    customer_id: str


class Output(BaseModel):
    found: bool
    customer: Customer | None = None
    top_brands: list[str] = []
