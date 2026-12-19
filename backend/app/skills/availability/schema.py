from pydantic import BaseModel


class Slot(BaseModel):
    warehouse_id: str
    qty: int
    eta_days: int | None = None
    cod_available: bool = True


class Input(BaseModel):
    product_ids: list[str]
    city: str | None = None


class Output(BaseModel):
    by_product: dict[str, Slot]
