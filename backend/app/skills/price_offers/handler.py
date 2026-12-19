from app.context import Ctx
from app.rules import best_offer

from .schema import Input, Output, Priced


def offers(ctx: Ctx) -> list[dict]:
    rows = ctx.conn.execute("SELECT * FROM offers ORDER BY offer_id").fetchall()
    return [{**r, "percent": float(r["percent"] or 0), "min_cart": float(r["min_cart"] or 0),
             "flat": float(r["flat"] or 0)} for r in rows]


def run(inp: Input, ctx: Ctx) -> Output:
    from app.skills.lens_match.handler import lenses

    all_offers, all_lenses = offers(ctx), lenses(ctx)
    by_id = {o["offer_id"]: o for o in all_offers}
    notes = []
    for code in inp.requested_coupons:
        o = by_id.get(code)
        if o is None:
            notes.append(f"{code} is not a valid offer code")
        elif o["valid_until"] < ctx.today:
            notes.append(f"{code} expired on {o['valid_until']}, not applied")
        else:
            notes.append(f"{code} noted; the best valid offer is applied automatically")
    out = {}
    for it in inp.items:
        offer, discount = best_offer(all_offers, ctx.today, it.frame_price, it.lens, it.brand_name, all_lenses)
        subtotal = it.frame_price + (float(it.lens["price"]) if it.lens else 0.0)
        out[it.product_id] = Priced(offer_id=offer["offer_id"] if offer else None,
                                    offer_text=offer["text"] if offer else None, discount=discount,
                                    subtotal=subtotal, total=round(subtotal - discount, 2))
    return Output(by_product=out, coupon_notes=notes)

