"""Policy engine: code, no LLM. Sits in front of every write. Re-checks the six rules from fresh Postgres reads,
plus ownership, idempotency and tier limits. Every decision is written to audit_log.

Risk tiers:
  T0 read (search, availability, price)       auto
  T1 cart edit                                 auto if the gate passes
  T2 reserve stock + place a COD order         policy pass + shopper confirms once
  T3 off-policy (price override, expired or stacked offer, > N frames, > Rs limit, refund, rx override)
                                               blocked, sent to review_queue for a human
"""

from datetime import date
from typing import Literal

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from app.config import config
from app.models import Constraints, Line, Rx
from app.verifier import verify

# Rules whose failure means someone tried to change the deal: never auto-blocked, always a human.
OFF_POLICY_RULES = {"offer", "budget", "prescription", "match"}


class Check(BaseModel):
    check: str
    passed: bool
    detail: str


class Decision(BaseModel):
    decision: Literal["allow", "block", "escalate"]
    tier: Literal["T0", "T1", "T2", "T3"]
    reason: str
    checks: list[Check]
    out_of_stock: bool = False


def tier_for(action: str) -> str:
    return {"search": "T0", "availability": "T0", "price": "T0", "cart_edit": "T1",
            "reserve_and_order": "T2"}.get(action, "T3")  # anything unknown (refund, override) is T3


def check_order(conn: psycopg.Connection, cart_id: str, user_id: str, idempotency_key: str | None,
                today: date) -> Decision:
    checks: list[Check] = []
    add = lambda name, ok, detail: checks.append(Check(check=name, passed=ok, detail=detail))  # noqa: E731
    lim = config()["policy"]

    cart = conn.execute("SELECT * FROM carts WHERE cart_id = %s", (cart_id,)).fetchone()
    if cart is None:
        add("cart_exists", False, f"no cart {cart_id}")
        return Decision(decision="block", tier="T2", reason="unknown cart", checks=checks)
    add("owner", cart["user_id"] == user_id, f"cart belongs to {cart['user_id']}")
    add("cart_open", cart["status"] == "open", f"cart is {cart['status']}")
    add("idempotency_key", bool(idempotency_key and len(idempotency_key) >= 8), "present" if idempotency_key else "missing")

    items = conn.execute("SELECT * FROM cart_items WHERE cart_id = %s", (cart_id,)).fetchall()
    frames = sum(i["qty"] for i in items)
    add("qty_limit", 0 < frames <= lim["max_frames_per_order"], f"{frames} frame{'' if frames == 1 else 's'}, limit {lim['max_frames_per_order']}")
    total = float(cart["total"])
    add("order_value", total <= lim["max_order_value_inr"], f"Rs {total:g}, limit Rs {lim['max_order_value_inr']}")

    state = cart["constraints"]
    c = Constraints.model_validate(state["constraints"])
    rx = Rx.model_validate(state["rx"]) if state.get("rx") else None
    add("city", (cart["city"] or None) == (c.city or None), f"delivers to {cart['city']}, asked {c.city}")
    failed_rules: set[str] = set()
    for it in items:
        line = Line(product_id=it["product_id"], product_name="", brand_name=None, frame_shape=None,
                    frame_type=None, frame_color=None, frame_size=None, frame_price=float(it["frame_price"]),
                    lens_id=it["lens_id"], lens_price=float(it["lens_price"]), warehouse_id=it["warehouse_id"], qty=it["qty"],
                    eta_days=it["eta_days"], offer_id=cart["offer_id"], discount=float(cart["discount"]),
                    total=total)
        gate = verify(conn, c, state.get("sizes") or [], rx, line, today)
        for rr in gate.rules:
            add(f"rule:{rr.rule}", rr.passed, rr.detail)
        failed_rules |= set(gate.failed)

    failed = {k.check for k in checks if not k.passed}
    if failed & {"owner", "cart_open", "idempotency_key"}:
        return Decision(decision="block", tier="T2", reason="not allowed: " + ", ".join(sorted(failed)), checks=checks)
    if failed & {"qty_limit", "order_value", "city"} or failed_rules & OFF_POLICY_RULES:
        why = sorted(failed & {"qty_limit", "order_value", "city"} | {f"rule:{r}" for r in failed_rules & OFF_POLICY_RULES})
        return Decision(decision="escalate", tier="T3", reason="off-policy: " + ", ".join(why), checks=checks)
    if failed_rules:  # stock or ETA changed since the cart was built: honest "sold out", not a human
        return Decision(decision="block", tier="T2", reason="no longer available: " + ", ".join(sorted(failed_rules)),
                        checks=checks, out_of_stock=True)
    return Decision(decision="allow", tier="T2", reason="all checks passed", checks=checks)


def audit(conn: psycopg.Connection, *, session_id: str | None, user_id: str | None, request_id: str | None,
          actor: str, action: str, d: Decision, extra: dict | None = None) -> None:
    conn.execute(
        """INSERT INTO audit_log (session_id, user_id, request_id, actor, action, tier, decision, detail)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (session_id, user_id, request_id, actor, action, d.tier, d.decision,
         Jsonb({"reason": d.reason, "checks": [c.model_dump() for c in d.checks], **(extra or {})})))


def send_to_review(conn: psycopg.Connection, *, session_id: str | None, user_id: str | None,
                   request_id: str | None, action: dict, d: Decision) -> int:
    return conn.execute(
        """INSERT INTO review_queue (session_id, user_id, request_id, tier, action, reasons)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
        (session_id, user_id, request_id, d.tier, Jsonb(action),
         Jsonb([c.model_dump() for c in d.checks if not c.passed]))).fetchone()["id"]
