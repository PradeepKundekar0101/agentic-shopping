from app.context import Ctx
from app.models import Customer, Eye, Rx

from .schema import Input, Output


def run(inp: Input, ctx: Ctx) -> Output:
    r = ctx.conn.execute("SELECT * FROM customers WHERE customer_id = %s", (inp.customer_id,)).fetchone()
    if not r:
        return Output(found=False)
    f = lambda v: float(v) if v is not None else None  # noqa: E731
    rx = Rx(source="customer",
            right=Eye(sph=f(r["sph_right"]), cyl=f(r["cyl_right"]), axis=r["axis_right"]),
            left=Eye(sph=f(r["sph_left"]), cyl=f(r["cyl_left"]), axis=r["axis_left"]))
    brands = ctx.conn.execute(
        """SELECT c.brand_name, count(*) FROM purchases p JOIN catalog c USING (product_id)
            WHERE p.customer_id = %s GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 3""", (inp.customer_id,)).fetchall()
    return Output(found=True, top_brands=[b["brand_name"] for b in brands if b["brand_name"]],
                  customer=Customer(customer_id=r["customer_id"], face_proportion=r["face_proportion"],
                                    pd_band=r["pd_band"], rx=rx))
