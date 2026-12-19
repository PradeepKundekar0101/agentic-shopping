"""Deterministic gate: the pass/fail truth for a cart line. Re-reads every price, lens, stock, ETA and offer
from Postgres (never from the line it is checking), then re-applies the rules in app/rules.py."""

from datetime import date

import psycopg

from app.models import Constraints, GateResult, Line, Rx, RuleResult
from app.rules import days, lens_problem, match_problems, offer_discount, offer_problem, words


def _one(conn: psycopg.Connection, sql: str, args) -> dict | None:
    return conn.execute(sql, args).fetchone()


def verify(conn: psycopg.Connection, c: Constraints, sizes: list[str], rx: Rx | None, line: Line,
           today: date) -> GateResult:
    r: list[RuleResult] = []
    add = lambda rule, ok, detail: r.append(RuleResult(rule=rule, passed=ok, detail=detail))  # noqa: E731

    p = _one(conn, "SELECT *, lenskart_price::float AS frame_price FROM catalog WHERE product_id = %s",
             (line.product_id,))
    if p is None:
        add("match", False, f"{line.product_id} is not in the catalog")
        return GateResult(passed=False, product_id=line.product_id, rules=r)

    attr = [m for m in match_problems(p, c, []) if not m.startswith("size")]
    add("match", not attr, "; ".join(attr) or "matches the requested attributes")

    if sizes:
        ok = p["frame_size"] in sizes
        add("size", ok, f"size {p['frame_size']} {'in' if ok else 'not in'} {words(sizes)}")
    else:
        add("size", True, "face unknown, no size rule")

    lens = None
    if line.lens_id:
        lens = _one(conn, """SELECT lens_id, name, price::float AS price, "index"::float AS index,
                                    sph_min::float AS sph_min, sph_max::float AS sph_max,
                                    max_cyl::float AS max_cyl, features FROM lenses WHERE lens_id = %s""",
                    (line.lens_id,))
    if c.needs_lens:
        if lens is None:
            add("prescription", False, "lenses needed but no lens in the cart")
        else:
            problem = lens_problem(lens, rx, c.lens_feature, p["frame_type"])
            add("prescription", problem is None, problem or f"{lens['lens_id']} covers the power on {p['frame_type']}")
    else:
        add("prescription", True, "no prescription lens needed")

    stock = _one(conn, "SELECT qty FROM stock WHERE product_id = %s AND warehouse_id = %s",
                 (line.product_id, line.warehouse_id))
    qty = stock["qty"] if stock else 0
    add("stock", qty > 0, f"{qty} left at {line.warehouse_id}")

    if c.city:
        d = _one(conn, "SELECT days FROM delivery WHERE warehouse_id = %s AND city = %s", (line.warehouse_id, c.city))
        if d is None:
            add("eta", False, f"{line.warehouse_id} does not deliver to {c.city}")
        else:
            ok = c.within_days is None or d["days"] <= c.within_days
            add("eta", ok, f"{days(d['days'])} to {c.city}" + (f", limit {c.within_days}" if c.within_days else ""))
    else:
        add("eta", True, "no city or deadline given")

    frame_price = p["frame_price"]
    lens_price = lens["price"] if lens else 0.0
    discount = 0.0
    if line.offer_id:
        o = _one(conn, "SELECT * FROM offers WHERE offer_id = %s", (line.offer_id,))
        if o is None:
            add("offer", False, f"{line.offer_id} does not exist")
        else:
            o = {**o, "percent": float(o["percent"] or 0), "min_cart": float(o["min_cart"] or 0), "flat": float(o["flat"] or 0)}
            all_lenses = conn.execute("""SELECT lens_id, price::float AS price, features FROM lenses""").fetchall()
            problem = offer_problem(o, today, frame_price, lens, p["brand_name"])
            discount = 0.0 if problem else offer_discount(o, frame_price, lens, all_lenses)
            claimed_ok = abs(discount - line.discount) < 0.01
            add("offer", problem is None and claimed_ok,
                problem or (f"{o['offer_id']} valid, -Rs {discount:g}" if claimed_ok
                            else f"cart claims -Rs {line.discount:g}, offer gives -Rs {discount:g}"))
    elif line.discount:
        add("offer", False, f"discount Rs {line.discount:g} with no offer")
    else:
        add("offer", True, "no offer applied")

    total = round(line.qty * (frame_price + lens_price) - discount, 2)  # qty counts, or 2 frames cost 1
    price_ok = abs(total - line.total) < 0.01
    within = c.max_total is None or total <= c.max_total
    add("budget", price_ok and within,
        (f"total Rs {total:g}" + (f" <= Rs {c.max_total:g}" if c.max_total else ", no budget given")) if price_ok and within
        else (f"cart says Rs {line.total:g}, prices say Rs {total:g}" if not price_ok
              else f"total Rs {total:g} over budget Rs {c.max_total:g}"))
    return GateResult(passed=all(x.passed for x in r), product_id=line.product_id, rules=r)
