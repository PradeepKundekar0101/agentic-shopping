from typing import Literal

from pydantic import BaseModel


class Input(BaseModel):
    face_proportion: str | None = None
    pd_band: str | None = None
    face_text: str | None = None


class Output(BaseModel):
    sizes: list[str] = []
    source: Literal["customer", "text", "none"] = "none"
    note: str | None = None
