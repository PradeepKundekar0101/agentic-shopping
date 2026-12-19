from collections import Counter

from app.context import Ctx
from app.models import Line
from app.rules import days, words
from app.skills.search_catalog.handler import where

from .schema import Input, Output


def _relax_attributes(inp: Input, ctx: Ctx) -> list[tuple[str, dict]]:
    """How many products come back if one attribute filter is dropped, with the constraint change that does it."""
    c, out = inp.constraints, []
    for field, label in (("colors", "colour"), ("shapes", "shape"), ("frame_types", "frame type"),
                         ("brands", "brand"), ("gender", "gender"), ("sizes", "size")):
        if field == "sizes":
            if not inp.sizes:
                continue
            w, args = where(c, [])
        else:
            if not getattr(c, field):
                continue
            w, args = where(c.model_copy(update={field: [] if field != "gender" else None}), inp.sizes)
        n = ctx.conn.execute(f"SELECT count(*) AS n FROM catalog WHERE {w}", args).fetchone()["n"]
        if n > inp.total_matches:
            was = getattr(c, field) if field != "sizes" else inp.sizes
            was = ", ".join(was) if isinstance(was, list) else was
            drop = {"face": None, "face_unsure": True} if field == "sizes" else {field: None if field == "gender" else []}
            out.append((f"any {label} instead of {was} ({n} product{'' if n == 1 else 's'})", drop))
    return out


def run(inp: Input, ctx: Ctx) -> Output:
    c = inp.constraints
    lines, failed = [], Counter()
    near_budget, near_eta = [], []
    for p in inp.candidates:
        pid = p["product_id"]
        if pid in inp.exclude:
            failed["verify"] += 1
            continue
        lens = inp.lens_by_frame_type.get(p["frame_type"]) if c.needs_lens else None
        if c.needs_lens and lens is None:
            failed["prescription"] += 1
            continue
        slot = inp.availability.get(pid)
        if slot is None:
            failed["stock"] += 1  # no unit in any warehouse that ships to the city
            continue
        price = inp.prices[pid]
        late = c.within_days is not None and (slot.eta_days is None or slot.eta_days > c.within_days)
        over = c.max_total is not None and price.total > c.max_total
        if late and not over:
            near_eta.append(slot.eta_days)
        if over and not late:
            near_budget.append(price.total)
        if late or over:
            failed["eta" if late else "budget"] += 1
            continue
        reasons = {
            "size": f"{p['frame_size']} fits {words(inp.sizes)}" if inp.sizes else "no face info, size not restricted",
            "prescription": f"{lens['lens_id']} covers the power" if lens else "no prescription lens needed",
            "stock": f"{slot.qty} at {slot.warehouse_id}",
            "eta": f"{days(slot.eta_days)} to {c.city}" + (f" (limit {c.within_days})" if c.within_days else "")
                   if c.city else "no city given",
            "budget": f"Rs {price.total:g}" + (f" <= Rs {c.max_total:g}" if c.max_total else " (no budget given)"),
            "offer": f"{price.offer_id}: -Rs {price.discount:g}" if price.offer_id else "no offer applies",
        }
        lines.append(Line(
            product_id=pid, product_name=p["product_name"], brand_name=p["brand_name"],
            frame_shape=p["frame_shape"], frame_type=p["frame_type"], frame_color=p["frame_color"],
            frame_size=p["frame_size"], image_url=p.get("image_url"), frame_price=p["frame_price"],
            lens_id=lens["lens_id"] if lens else None, lens_name=lens["name"] if lens else None,
            lens_price=float(lens["price"]) if lens else 0.0, warehouse_id=slot.warehouse_id,
            eta_days=slot.eta_days, offer_id=price.offer_id, discount=price.discount, total=price.total,
            reasons=reasons))
    def liking(l: Line) -> float:
        score = 0.0
        for key, w in inp.preferences.items():
            kind, name = key.split(":", 1)
            name = name.lower()
            if (kind == "brand" and (l.brand_name or "").lower().startswith(name)
                    or kind == "shape" and (l.frame_shape or "").lower() == name
                    or kind == "color" and name in (l.frame_color or "").lower().split()):
                score += w
        return score

    # Style words the shopper typed now come first, then remembered likes, then price and speed.
    lines.sort(key=lambda l: (inp.relevance.get(l.product_id, len(inp.relevance)), -liking(l), l.total,
                              l.eta_days if l.eta_days is not None else 99, l.product_id))
    if lines:
        return Output(status="cart", lines=lines[: 1 + inp.alternatives],
                      diagnosis={"valid": len(lines), "eliminated": dict(failed)})

    relax = []
    if near_budget:
        best = min(near_budget)
        relax.append((f"raise the budget to Rs {best:g} (+Rs {best - (c.max_total or 0):g})", {"max_total": best}))
    if near_eta:
        relax.append((f"allow {days(min(near_eta))} for delivery (+{days(min(near_eta) - (c.within_days or 0))})",
                      {"within_days": min(near_eta), "deliver_by": None}))
    if inp.total_matches == 0 or not relax:
        relax += _relax_attributes(inp, ctx)
    if failed["prescription"] and c.needs_lens:
        relax.append(("no lens covers this power for these frames: " + "; ".join(inp.lens_reasons.values()), None))
    # relax_updates: the exact constraint change behind each suggestion, applied in code when the shopper picks it
    return Output(status="no_valid_cart", diagnosis={
        "matches": inp.total_matches, "eliminated": dict(failed), "relaxations": [t for t, _ in relax],
        "relax_updates": {t: u for t, u in relax if u}})
