from datetime import date

from app.context import Ctx
from app.skills.resolve_customer.handler import run
from app.skills.resolve_customer.schema import Input


def test_known_and_unknown_customer(conn):
    ctx = Ctx(conn=conn, today=date(2026, 12, 19), request_id="t", session_id="t", user_id="t")
    cid = conn.execute("SELECT customer_id FROM customers LIMIT 1").fetchone()["customer_id"]
    out = run(Input(customer_id=cid), ctx)
    assert out.found and out.customer.rx.source == "customer" and out.customer.face_proportion
    assert run(Input(customer_id="NOPE-C0"), ctx).found is False
