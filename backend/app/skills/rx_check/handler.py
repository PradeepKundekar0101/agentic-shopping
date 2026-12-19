from app.config import config
from app.context import Ctx
from app.models import Eye, Rx

from .schema import Input, Output


def _eye_issues(name: str, e: Eye) -> list[str]:
    cfg, out = config()["rx"], []
    lo, hi = cfg["sph_range"]
    clo, chi = cfg["cyl_range"]
    for label, v, (a, b) in (("SPH", e.sph, (lo, hi)), ("CYL", e.cyl, (clo, chi))):
        if v is None:
            continue
        if not a <= v <= b:
            out.append(f"{name} {label} {v:+.2f} outside {a}..{b}")
        if abs(v / cfg["step"] - round(v / cfg["step"])) > 1e-6:
            out.append(f"{name} {label} {v:+.2f} is not on {cfg['step']} steps")
    if e.cyl not in (None, 0) and not (e.axis is not None and 1 <= e.axis <= 180):
        out.append(f"{name} CYL {e.cyl:+.2f} needs an AXIS between 1 and 180")
    return out


def _differs(a: Rx, b: Rx) -> list[str]:
    out = []
    for side in ("right", "left"):
        ea, eb = getattr(a, side), getattr(b, side)
        for f in ("sph", "cyl", "axis"):
            va, vb = getattr(ea, f), getattr(eb, f)
            if va is not None and vb is not None and float(va) != float(vb):
                out.append(f"{side} {f.upper()}: you said {va}, record says {vb}")
    return out


def run(inp: Input, ctx: Ctx) -> Output:
    if not inp.needs_lens:
        return Output(ok=True)
    if inp.text_rx and inp.customer_rx and (diff := _differs(inp.text_rx, inp.customer_rx)):
        return Output(ok=False, conflict=True, issues=diff, rx=None,
                      question="Your power doesn't match the one on file (" + "; ".join(diff)
                               + "). Which one should I use?")
    rx = inp.text_rx or inp.customer_rx
    if rx is None:
        return Output(ok=False, issues=["no prescription"],
                      question="What is your power (SPH/CYL/AXIS for each eye), or your customer id?")
    issues = _eye_issues("right", rx.right) + _eye_issues("left", rx.left)
    if issues:
        return Output(ok=False, rx=rx, issues=issues,
                      question="Please check your prescription: " + "; ".join(issues) + ".")
    return Output(ok=True, rx=rx)
