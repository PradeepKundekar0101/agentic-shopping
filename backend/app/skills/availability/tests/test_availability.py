from datetime import date

from app.context import Ctx
from app.skills.availability.handler import run
from app.skills.availability.schema import Input


def test_fastest_warehouse_with_stock(conn):
    ctx = Ctx(conn=conn, today=date(2026, 12, 19), request_id="t", session_id="t", user_id="t")
    pid = conn.execute("SELECT product_id FROM stock WHERE qty > 0 LIMIT 1").fetchone()["product_id"]
    best = conn.execute(
        """SELECT min(d.days) AS d FROM stock s JOIN delivery d USING (warehouse_id)
            WHERE s.product_id = %s AND s.qty > 0 AND d.city = 'Pune'""", (pid,)).fetchone()["d"]
    out = run(Input(product_ids=[pid], city="Pune"), ctx)
    assert (out.by_product[pid].eta_days if pid in out.by_product else None) == best
    conn.execute("UPDATE stock SET qty = 0 WHERE product_id = %s", (pid,))  # rolled back by the fixture
    assert pid not in run(Input(product_ids=[pid], city="Pune"), ctx).by_product
