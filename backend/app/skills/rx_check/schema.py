from pydantic import BaseModel

from app.models import Rx


class Input(BaseModel):
    text_rx: Rx | None = None
    customer_rx: Rx | None = None
    needs_lens: bool


class Output(BaseModel):
    ok: bool
    rx: Rx | None = None
    issues: list[str] = []
    conflict: bool = False
    question: str | None = None
