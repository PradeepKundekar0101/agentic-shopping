from app.context import Ctx
from app.rules import sizes_for

from .schema import Input, Output


def run(inp: Input, ctx: Ctx) -> Output:
    if inp.face_proportion:
        note = None
        if inp.face_text and inp.face_text != inp.face_proportion:
            note = f"request says {inp.face_text}, measured {inp.face_proportion}; using the measurement"
        return Output(sizes=sizes_for(inp.face_proportion, inp.pd_band), source="customer", note=note)
    if inp.face_text:
        # Words are not a measurement: keep the half of the window that leans the way the shopper said
        # (always a subset of fit_rules.json, so it never allows a size the rules forbid).
        sizes = sizes_for(inp.face_text)
        lean = {"wide / short": sizes[1:], "long / narrow": sizes[:-1]}.get(inp.face_text, sizes)
        return Output(sizes=lean, source="text", note="face from words, not measured: conservative window")
    return Output()
