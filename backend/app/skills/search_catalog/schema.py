from pydantic import BaseModel

from app.models import Constraints


class Input(BaseModel):
    constraints: Constraints
    sizes: list[str] = []
    limit: int = 400


class Output(BaseModel):
    total: int
    candidates: list[dict]
