from typing import Literal

from pydantic import BaseModel

from app.models import Constraints, Line
from app.skills.availability.schema import Slot
from app.skills.price_offers.schema import Priced


class Input(BaseModel):
    constraints: Constraints
    sizes: list[str] = []
    candidates: list[dict]
    total_matches: int
    lens_by_frame_type: dict[str, dict | None] = {}
    lens_reasons: dict[str, str] = {}
    availability: dict[str, Slot]
    prices: dict[str, Priced]
    preferred_brands: list[str] = []
    exclude: list[str] = []          # products a previous verify pass rejected
    alternatives: int = 2


class Output(BaseModel):
    status: Literal["cart", "no_valid_cart"]
    lines: list[Line] = []
    diagnosis: dict = {}
