from app.context import Ctx

from .schema import Input, Output, Slot


def run(inp: Input, ctx: Ctx) -> Output:
    if inp.city:
        rows = ctx.conn.execute(
            """SELECT DISTINCT ON (s.product_id) s.product_id, s.warehouse_id, s.qty, d.days AS eta_days, d.cod_available
                 FROM stock s JOIN delivery d ON d.warehouse_id = s.warehouse_id AND d.city = %s
                WHERE s.qty > 0 AND s.product_id = ANY(%s)
                ORDER BY s.product_id, d.days, s.qty DESC, s.warehouse_id""", (inp.city, inp.product_ids)).fetchall()
    else:
        rows = ctx.conn.execute(
            """SELECT DISTINCT ON (product_id) product_id, warehouse_id, qty, NULL::int AS eta_days, true AS cod_available
                 FROM stock WHERE qty > 0 AND product_id = ANY(%s)
                ORDER BY product_id, qty DESC, warehouse_id""", (inp.product_ids,)).fetchall()
    return Output(by_product={r.pop("product_id"): Slot(**r) for r in rows})
