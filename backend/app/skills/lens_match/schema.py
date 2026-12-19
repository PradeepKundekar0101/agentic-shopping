from pydantic import BaseModel

from app.models import LensFeature, Rx


class Input(BaseModel):
    rx: Rx | None = None
    feature: LensFeature | None = None
    frame_types: list[str]


class Output(BaseModel):
    lens_by_frame_type: dict[str, dict | None]
    reason_by_frame_type: dict[str, str] = {}
