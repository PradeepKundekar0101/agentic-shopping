"""Pure business rules (no I/O). Skills use them to build carts; the verifier uses them to re-check carts
against fresh Postgres reads. Each rule lives here once, so the two cannot drift apart."""

from datetime import date

from app.config import fit_rules
from app.models import Constraints, Rx

SIZE_ORDER = ["Extra Narrow", "Narrow", "Medium", "Wide", "Extra Wide"]


def words(xs) -> str:
    """["Narrow", "Medium"] -> "Narrow, Medium" for text people read."""
    return ", ".join(map(str, xs))


def days(n) -> str:
    return f"{n} day" + ("" if n == 1 else "s")


def sizes_for(face_proportion: str | None, pd_band: str | None = None) -> list[str]:
    """Allowed frame sizes: the face window, widened one size toward the PD band (fit_rules.json)."""
    rules = fit_rules()
    base = rules["face_proportion_to_sizes"].get(face_proportion or "")
    if not base:
        return []
    shift = rules["pd_band_shift"].get(pd_band or "", 0)
    idx = {SIZE_ORDER.index(s) for s in base}
    idx |= {min(max(i + shift, 0), len(SIZE_ORDER) - 1) for i in idx}
    return [SIZE_ORDER[i] for i in sorted(idx)]


def rx_values(rx: Rx | None) -> tuple[list[float], list[float]]:
    if rx is None:
        return [], []
    sph = [e.sph if e.sph is not None else 0.0 for e in rx.eyes()]
    cyl = [e.cyl if e.cyl is not None else 0.0 for e in rx.eyes()]
    return sph, cyl


def is_high_power(rx: Rx | None) -> bool:
    sph, _ = rx_values(rx)
    return any(abs(s) > fit_rules()["high_power_rule"]["abs_sph_over"] for s in sph)


def lens_problem(lens: dict, rx: Rx | None, feature: str | None, frame_type: str | None) -> str | None:
    """Why this lens cannot be used for this rx + frame, or None when it can."""
    feats = (lens["features"] or "").split("|")
    if feature and feature not in feats:
        return f"{lens['lens_id']} has no {feature}"
    sph, cyl = rx_values(rx)
    if "zero_power" in feats and any(v != 0 for v in sph + cyl):
        return f"{lens['lens_id']} is zero-power only"
    for s in sph:
        if not float(lens["sph_min"]) <= s <= float(lens["sph_max"]):
            return f"{lens['lens_id']} covers SPH {lens['sph_min']}..{lens['sph_max']}, rx has {s:+.2f}"
    for c in cyl:
        if abs(c) > float(lens["max_cyl"]):
            return f"{lens['lens_id']} covers CYL up to {lens['max_cyl']}, rx has {c:+.2f}"
    hp = fit_rules()["high_power_rule"]
    if is_high_power(rx) and frame_type in hp["avoid_frame_types"] and float(lens["index"]) < hp["unless_lens_index_at_least"]:
        return f"|SPH| > {hp['abs_sph_over']} in {frame_type} needs index >= {hp['unless_lens_index_at_least']}"
    return None


def pick_lens(lenses: list[dict], rx: Rx | None, feature: str | None, frame_type: str | None) -> dict | None:
    ok = [l for l in lenses if lens_problem(l, rx, feature, frame_type) is None]
    return min(ok, key=lambda l: (float(l["price"]), l["lens_id"])) if ok else None


def offer_problem(offer: dict, today: date, frame_price: float, lens: dict | None, brand: str | None) -> str | None:
    """Why this offer does not apply, or None when it does."""
    if offer["valid_until"] < today:
        return f"{offer['offer_id']} expired on {offer['valid_until']}"
    subtotal = frame_price + (float(lens["price"]) if lens else 0.0)
    kind = offer["type"]
    if kind == "percent_off_min_cart" and subtotal < float(offer["min_cart"] or 0):
        return f"{offer['offer_id']} needs a cart of Rs {offer['min_cart']}"
    if kind == "flat_off_brand" and not (brand or "").lower().startswith((offer["brand"] or "").lower()):
        return f"{offer['offer_id']} is for {offer['brand']} only"
    if kind == "free_lens_upgrade":
        if frame_price < float(offer["min_cart"] or 0):
            return f"{offer['offer_id']} needs a frame of Rs {offer['min_cart']}"
        if not lens or "blue_cut" not in (lens["features"] or "").split("|"):
            return f"{offer['offer_id']} needs a blue-cut lens"
    if kind not in ("percent_off_min_cart", "flat_off_brand", "free_lens_upgrade"):
        return f"{offer['offer_id']} has unknown type {kind}"
    return None


def offer_discount(offer: dict, frame_price: float, lens: dict | None, lenses: list[dict]) -> float:
    lens_price = float(lens["price"]) if lens else 0.0
    kind = offer["type"]
    if kind == "percent_off_min_cart":
        return round((frame_price + lens_price) * float(offer["percent"]) / 100, 2)
    if kind == "flat_off_brand":
        return min(float(offer["flat"]), frame_price)
    # free_lens_upgrade: the blue-cut upgrade is free, so waive up to the standard blue-cut lens price.
    standard = min((float(l["price"]) for l in lenses
                    if "blue_cut" in l["features"].split("|") and "zero_power" not in l["features"].split("|")),
                   default=0.0)
    return min(lens_price, standard)


def best_offer(offers: list[dict], today: date, frame_price: float, lens: dict | None, brand: str | None,
               lenses: list[dict]) -> tuple[dict | None, float]:
    """One non-stackable offer at most (the biggest saving); stackable offers add on top."""
    valid = [o for o in offers if offer_problem(o, today, frame_price, lens, brand) is None]
    single = max((o for o in valid if not o["stackable"]),
                 key=lambda o: offer_discount(o, frame_price, lens, lenses), default=None)
    chosen = [single] if single else []
    chosen += [o for o in valid if o["stackable"]]
    discount = sum(offer_discount(o, frame_price, lens, lenses) for o in chosen)
    return (single or (chosen[0] if chosen else None)), round(discount, 2)


def match_problems(p: dict, c: Constraints, sizes: list[str]) -> list[str]:
    """Hard attribute filters (the SQL filter repeated in code, for the verifier)."""
    out = []
    if c.classification and p["classification"] != c.classification:
        out.append(f"is {p['classification']}, asked {c.classification}")
    if c.shapes and (p["frame_shape"] or "").lower() not in {s.lower() for s in c.shapes}:
        out.append(f"shape {p['frame_shape']} not in {words(c.shapes)}")
    if c.colors and not any(col.lower() in (p["frame_color"] or "").lower() for col in c.colors):
        out.append(f"colour {p['frame_color']} not in {words(c.colors)}")
    if c.frame_types and p["frame_type"] not in c.frame_types:
        out.append(f"type {p['frame_type']} not in {words(c.frame_types)}")
    if c.brands and not any((p["brand_name"] or "").lower().startswith(b.lower()) for b in c.brands):
        out.append(f"brand {p['brand_name']} not in {words(c.brands)}")
    if c.gender and p["product_gender"] not in (c.gender, "Unisex"):
        out.append(f"for {p['product_gender']}, asked {c.gender}")
    if c.avoid_shapes and (p["frame_shape"] or "").lower() in {s.lower() for s in c.avoid_shapes}:
        out.append(f"shape {p['frame_shape']} is one the shopper avoids")
    if c.avoid_colors and any(x.lower() in (p["frame_color"] or "").lower() for x in c.avoid_colors):
        out.append(f"colour {p['frame_color']} is one the shopper avoids")
    if c.avoid_frame_types and p["frame_type"] in c.avoid_frame_types:
        out.append(f"type {p['frame_type']} is one the shopper avoids")
    if sizes and p["frame_size"] not in sizes:
        out.append(f"size {p['frame_size']} not in {words(sizes)}")
    return out


# Frame shapes that flatter each face shape (common optician guidance). Used to rank, never to filter.
FACE_SHAPE_SUITS: dict[str, list[str]] = {
    "Round": ["Rectangle", "Square", "Geometric", "Wayfarer"],
    "Square": ["Round", "Oval", "Aviator", "Cat Eye"],
    "Oval": ["Rectangle", "Square", "Aviator", "Wayfarer", "Geometric"],
    "Heart": ["Aviator", "Round", "Oval", "Clubmaster"],
    "Oblong": ["Square", "Round", "Aviator", "Wayfarer"],
}
