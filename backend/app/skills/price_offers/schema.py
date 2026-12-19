from pydantic import BaseModel


class Item(BaseModel):
    product_id: str
    frame_price: float
    brand_name: str | None = None
    lens: dict | None = None


class Priced(BaseModel):
    offer_id: str | None = None
    offer_text: str | None = None
    discount: float = 0.0
    subtotal: float
    total: float


class Input(BaseModel):
    items: list[Item]
    requested_coupons: list[str] = []


class Output(BaseModel):
    by_product: dict[str, Priced]
    coupon_notes: list[str] = []
