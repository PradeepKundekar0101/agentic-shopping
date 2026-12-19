from typing import Literal

from pydantic import BaseModel, Field


class Input(BaseModel):
    text: str
    constraints: dict = {}      # only the fields that were set
    diagnosis: dict             # build_cart: matches, eliminated {rule: count}, relaxations


class Explanation(BaseModel):
    """What the model returns."""

    message: str = Field(description="one or two short sentences, in the shopper's language")


class Output(BaseModel):
    message: str
    reason: str                 # the code's one-line cause, kept for the API and evals
    source: Literal["model", "code"]
