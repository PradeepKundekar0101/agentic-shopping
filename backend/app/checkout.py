"""Placing a cash-on-delivery order: the one path every order takes, from the Place COD order button or from the
shopper saying "yes" in chat. Address and delivery time, then the policy engine (code), then the independent guard
model, then reserve-and-order in one transaction. Nothing here trusts the caller beyond the cart owner check."""

import logging
import uuid
from datetime import date

import psycopg

from app import graph, guard, policy, profile, tracing
from app.context import Ctx
from app.models import Constraints, Line, Rx
from app.rules import days
from app.skills import invoke
from app.verifier import verify

log = logging.getLogger(__name__)


def eta_to(conn, cart_id: str, city: str) -> int | None:
    """Days until every item of the cart reaches this city from its warehouse; None if one cannot."""
    r = conn.execute("""SELECT max(d.days) AS days, bool_and(d.days IS NOT NULL) AS all_ok
                          FROM cart_items ci LEFT JOIN delivery d ON d.warehouse_id = ci.warehouse_id AND d.city = %s
                         WHERE ci.cart_id = %s""", (city, cart_id)).fetchone()
    return r["days"] if r and r["all_ok"] else None


def cart_line(conn, cart_id: str) -> Line | None:
    r = conn.execute(
        """SELECT ci.*, c.offer_id, c.discount::float AS discount, c.total::float AS total, p.product_name, p.brand_name,
                  p.frame_shape, p.frame_type, p.frame_color, p.frame_size, p.image_url, l.name AS lens_name
             FROM cart_items ci JOIN carts c USING (cart_id) JOIN catalog p USING (product_id)
             LEFT JOIN lenses l USING (lens_id) WHERE ci.cart_id = %s""", (cart_id,)).fetchone()
    if not r:
        return None
    return Line(product_id=r["product_id"], product_name=r["product_name"], brand_name=r["brand_name"],
                frame_shape=r["frame_shape"], frame_type=r["frame_type"], frame_color=r["frame_color"],
                frame_size=r["frame_size"], image_url=r["image_url"], frame_price=float(r["frame_price"]),
                lens_id=r["lens_id"], lens_name=r["lens_name"], lens_price=float(r["lens_price"]),
                warehouse_id=r["warehouse_id"], eta_days=r["eta_days"], offer_id=r["offer_id"],
                discount=r["discount"], total=r["total"])


def next_best(conn, cart_id: str, today: date) -> dict | None:
    """The next option from the same request that still passes the gate on fresh data."""
    rows = conn.execute(
        """SELECT o.cart_id, o.constraints FROM carts o JOIN carts c ON c.request_id = o.request_id
            WHERE c.cart_id = %s AND o.cart_id <> c.cart_id AND o.status = 'open' ORDER BY o.created_at""",
        (cart_id,)).fetchall()
    for r in rows:
        line = cart_line(conn, r["cart_id"])
        state = r["constraints"]
        rx = Rx.model_validate(state["rx"]) if state.get("rx") else None
        if line and verify(conn, Constraints.model_validate(state["constraints"]), state.get("sizes") or [], rx,
                           line, today).passed:
            return {"cart_id": r["cart_id"], "line": line.model_dump(mode="json")}
    return None


def remember_choice(conn, cart_id: str, session_id: str, user: str) -> None:
    """Best-effort: the order is already placed in Postgres; the graph only learns the preference."""
    try:
        row = conn.execute("""SELECT ci.product_id, c.constraints->'constraints'->>'customer_id' AS customer_id
                                FROM cart_items ci JOIN carts c USING (cart_id) WHERE cart_id = %s""",
                           (cart_id,)).fetchone()
        graph.record_choice(session_id=session_id, customer_key=graph.customer_key(row["customer_id"], user),
                            product_id=row["product_id"])
    except Exception:
        log.warning("could not record the choice in the graph", exc_info=True)


def place(conn: psycopg.Connection, cart_id: str, user: str, idempotency_key: str, accept_warning: bool = False,
          today: date | None = None) -> dict | None:
    """Try to place the order. Returns the outcome for the shopper; None when this is not the user's cart."""
    today = today or date.today()
    request_id = f"R-{uuid.uuid4().hex[:12]}"
    cart = conn.execute("SELECT session_id, user_id, constraints FROM carts WHERE cart_id = %s", (cart_id,)).fetchone()
    if not cart or cart["user_id"] != user:
        return None
    # A retry, a double click, or the same cart ordered from the chat: same answer, nothing placed twice.
    done = conn.execute("SELECT order_id FROM orders WHERE cart_id = %s", (cart_id,)).fetchone()
    if done:
        return {"status": "already_placed", "order_id": done["order_id"], "message": "Order already placed.",
                "policy": None}
    # Cash on delivery needs somewhere to deliver: the shopper's address, and a delivery time to its city.
    address = profile.delivery_address(conn, user)
    if address is None:
        return {"status": "need_address", "policy": None,
                "message": "Add your delivery address to place this order."}
    eta = eta_to(conn, cart_id, address["city"])
    within = ((cart["constraints"] or {}).get("constraints") or {}).get("within_days")
    if eta is None:
        return {"status": "need_address", "policy": None,
                "message": f"We can't deliver this to {address['city']} yet. Please use another address."}
    if within and eta > within:
        return {"status": "late", "policy": None,
                "message": f"To {address['city']} this arrives in {days(eta)}, after the date you asked for. "
                           "Change the address, or ask the assistant for a later date."}
    delivery = address | {"eta_days": eta}
    ctx = Ctx(conn=conn, today=today, request_id=request_id, session_id=cart["session_id"], user_id=user)
    with tracing.trace("confirm_order", session_id=cart["session_id"], user_id=user, request_id=request_id,
                       tags=["confirm"], input={"cart_id": cart_id}) as root:
        with tracing.span("policy_engine", as_type="guardrail", input={"cart_id": cart_id}) as s:
            d = policy.check_order(conn, cart_id, user, idempotency_key, today)
            s.update(output=d.model_dump())
        policy.audit(conn, session_id=cart["session_id"], user_id=user, request_id=request_id,
                     actor="policy_engine", action="reserve_and_order", d=d, extra={"cart_id": cart_id})
        root.score_trace(name="guard_decision", value=d.decision, data_type="CATEGORICAL")
        pol = d.model_dump()
        if d.decision == "escalate":
            rid = policy.send_to_review(conn, session_id=cart["session_id"], user_id=user, request_id=request_id,
                                        action={"action": "reserve_and_order", "cart_id": cart_id}, d=d)
            conn.execute("UPDATE carts SET status = 'review' WHERE cart_id = %s", (cart_id,))
            conn.commit()
            return {"status": "review", "message": f"Sent to a human for review (#{rid}): {d.reason}.",
                    "policy": pol}
        if d.decision == "block" and not d.out_of_stock:
            conn.commit()
            return {"status": "blocked", "message": f"Not placed: {d.reason}.", "policy": pol}
        if d.decision == "allow":
            # Layer 2: the independent guard model. Policy and guard must both allow.
            verdict, seen = guard.review(ctx, cart_id)
            d = d.model_copy(update={"checks": [*d.checks, policy.Check(
                check="guard_model", passed=verdict.decision == "allow", detail=verdict.reason)]})
            pol = d.model_dump()
            if verdict.decision != "allow":
                d = d.model_copy(update={"decision": verdict.decision,
                                         "tier": "T3" if verdict.decision == "escalate" else "T2",
                                         "reason": f"guard model: {verdict.reason}"})
                pol = d.model_dump()
            policy.audit(conn, session_id=cart["session_id"], user_id=user, request_id=request_id,
                         actor="guard_model", action="reserve_and_order", d=d,
                         extra={"cart_id": cart_id, "verdict": verdict.model_dump(), "saw": seen})
            root.score_trace(name="guard_model", value=verdict.decision, data_type="CATEGORICAL")
            if verdict.decision == "escalate":
                rid = policy.send_to_review(conn, session_id=cart["session_id"], user_id=user,
                                            request_id=request_id,
                                            action={"action": "reserve_and_order", "cart_id": cart_id}, d=d)
                conn.execute("UPDATE carts SET status = 'review' WHERE cart_id = %s", (cart_id,))
                conn.commit()
                return {"status": "review", "policy": pol,
                        "message": f"Sent to a human for review (#{rid}): {verdict.reason}"}
            if verdict.decision == "block":
                if not accept_warning:  # a judgment call, not a rule: the shopper decides, once warned
                    conn.commit()
                    return {"status": "warning", "policy": pol,
                            "message": verdict.shopper_note or "This may not match what you asked for."}
                policy.audit(conn, session_id=cart["session_id"], user_id=user, request_id=request_id,
                             actor="shopper", action="reserve_and_order",
                             d=d.model_copy(update={"decision": "allow", "reason": "shopper ordered despite the "
                                                    f"guard model's warning: {verdict.reason}"}),
                             extra={"cart_id": cart_id, "accepted_warning": verdict.model_dump()})
            ctx.grants.add(("reserve_and_order", cart_id))
            out = invoke("reserve_and_order", ctx, cart_id=cart_id, idempotency_key=idempotency_key,
                         delivery_address=delivery)
            root.update(output=out.model_dump())
            if out.status == "placed":
                remember_choice(conn, cart_id, cart["session_id"], user)
            if out.status in ("placed", "already_placed"):
                return {"status": out.status, "order_id": out.order_id, "policy": pol, "delivery": delivery,
                        "message": f"Order {out.order_id} placed. It goes to {address['full_name']} in "
                                   f"{address['city']} and arrives in {days(eta)}, cash on delivery."}
            if out.status == "not_open":
                return {"status": "blocked", "message": "This cart is no longer open.", "policy": pol}
        conn.commit()
        nxt = next_best(conn, cart_id, today)
        return {"status": "out_of_stock", "policy": pol, "next_best": nxt,
                "message": "Just sold out." + (" Here is the next best option that still passes every rule."
                                               if nxt else " No other option from this search is still available.")}
