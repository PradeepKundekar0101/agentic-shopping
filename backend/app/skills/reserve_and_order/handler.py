import uuid

import psycopg
from psycopg.types.json import Jsonb

from app.config import config
from app.context import Ctx

from .schema import Input, Output


class _OutOfStock(Exception):
    def __init__(self, product_id: str):
        self.product_id = product_id


def _existing(ctx: Ctx, key: str) -> str | None:
    r = ctx.conn.execute("SELECT order_id FROM orders WHERE idempotency_key = %s", (key,)).fetchone()
    return r["order_id"] if r else None


def run(inp: Input, ctx: Ctx) -> Output:
    if ("reserve_and_order", inp.cart_id) not in ctx.grants:
        raise PermissionError(f"reserve_and_order on {inp.cart_id} was not allowed by the policy engine")
    ctx.conn.commit()  # start from a clean transaction so the write is atomic on its own
    if order_id := _existing(ctx, inp.idempotency_key):
        return Output(status="already_placed", order_id=order_id)
    ttl = config()["policy"]["reservation_ttl_min"]
    order_id = f"ORD-{uuid.uuid4().hex[:12].upper()}"
    try:
        with ctx.conn.transaction():
            ctx.conn.execute("SELECT release_expired_reservations()")
            items = ctx.conn.execute(
                """SELECT ci.product_id, ci.warehouse_id, ci.qty, c.status, c.session_id
                     FROM cart_items ci JOIN carts c USING (cart_id) WHERE cart_id = %s FOR UPDATE OF c""",
                (inp.cart_id,)).fetchall()
            if not items or items[0]["status"] != "open":
                return Output(status="not_open")
            for it in items:
                rid = ctx.conn.execute(
                    "SELECT reserve_item(%s, %s, %s, %s, %s, %s, %s) AS rid",
                    (it["session_id"], inp.cart_id, it["product_id"], it["warehouse_id"], it["qty"],
                     inp.idempotency_key, ttl)).fetchone()["rid"]
                if rid is None:
                    raise _OutOfStock(it["product_id"])
            ctx.conn.execute("SELECT place_order(%s, %s, %s)", (order_id, inp.cart_id, inp.idempotency_key))
            if a := inp.delivery_address:  # same transaction: an order never exists without its address
                ctx.conn.execute("UPDATE orders SET delivery_address = %s, city = %s WHERE order_id = %s",
                                 (Jsonb(a), a["city"], order_id))
    except _OutOfStock as e:
        return Output(status="out_of_stock", product_id=e.product_id)
    except psycopg.errors.UniqueViolation:
        # A concurrent call with the same key (or for the same cart) won; ours rolled back entirely.
        ctx.conn.rollback()
        existing = _existing(ctx, inp.idempotency_key)
        return Output(status="already_placed", order_id=existing) if existing else Output(status="not_open")
    ctx.conn.commit()
    return Output(status="placed", order_id=order_id)
