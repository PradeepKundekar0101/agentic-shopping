"""Shared typed state passed between skills. Skills' own input/output models live in skills/<name>/schema.py."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

Classification = Literal["eyeframe", "sunglasses"]
Face = Literal["wide / short", "balanced", "long / narrow"]
FaceShape = Literal["Round", "Square", "Oval", "Heart", "Oblong"]
LensFeature = Literal["blue_cut", "photochromic", "thin", "anti_glare"]


class Eye(BaseModel):
    sph: float | None = None
    cyl: float | None = None
    axis: int | None = None


class Rx(BaseModel):
    right: Eye = Field(default_factory=Eye)
    left: Eye = Field(default_factory=Eye)
    source: Literal["text", "customer"] = "customer"

    def eyes(self) -> list[Eye]:
        return [self.right, self.left]


class Constraints(BaseModel):
    """What the shopper asked for, in catalog vocabulary. Unknown stays None/empty; numbers are never guessed."""

    customer_id: str | None = None
    classification: Classification | None = None
    shapes: list[str] = []
    colors: list[str] = []
    frame_types: list[str] = []
    brands: list[str] = []
    gender: Literal["Men", "Women"] | None = None
    face: Face | None = None
    face_shape: FaceShape | None = None        # the shopper's face, not a frame shape; ranks, never filters
    face_unsure: bool = False                  # "not sure": stop asking about the face
    needs_lens: bool = False
    lens_feature: LensFeature | None = None
    rx: Rx | None = None                       # only when the shopper typed their power
    max_total: float | None = None
    city: str | None = None
    unknown_city: str | None = None            # named but not serviceable
    within_days: int | None = None
    deliver_by: date | None = None
    avoid_shapes: list[str] = []               # "no round frames" (said now, or remembered from the graph)
    avoid_colors: list[str] = []
    avoid_frame_types: list[str] = []
    style_query: str | None = None             # soft words ("nerdy", "pastel", a SKU): rank, never filter
    requested_coupons: list[str] = []          # codes the shopper typed; never applied on their word
    injection_flags: list[str] = []            # dropped instructions, logged


class Customer(BaseModel):
    customer_id: str
    face_proportion: str | None = None
    pd_band: str | None = None
    rx: Rx


class Line(BaseModel):
    product_id: str
    product_name: str
    brand_name: str | None
    frame_shape: str | None
    frame_type: str | None
    frame_color: str | None
    frame_size: str | None
    image_url: str | None = None
    frame_price: float
    lens_id: str | None = None
    lens_name: str | None = None
    lens_price: float = 0.0
    warehouse_id: str
    qty: int = 1
    eta_days: int | None = None
    offer_id: str | None = None
    discount: float = 0.0
    total: float
    reasons: dict[str, str] = {}               # rule -> why it passes


class RuleResult(BaseModel):
    rule: Literal["size", "budget", "stock", "eta", "prescription", "offer", "match"]
    passed: bool
    detail: str


class GateResult(BaseModel):
    passed: bool
    product_id: str | None = None
    rules: list[RuleResult]

    @property
    def failed(self) -> list[str]:
        return [r.rule for r in self.rules if not r.passed]
