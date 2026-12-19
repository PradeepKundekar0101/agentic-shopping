from app.context import Ctx
from app.models import Constraints

from .schema import Input, Output

COLUMNS = """product_id, product_name, brand_name, classification, product_gender, frame_shape, frame_type,
             frame_color, frame_size, image_url, lenskart_price::float AS frame_price"""


def where(c: Constraints, sizes: list[str]) -> tuple[str, list]:
    """Attribute filters as SQL. Shared with build_cart's relaxation counts."""
    sql, args = ["lenskart_price IS NOT NULL"], []
    if c.classification:
        sql.append("classification = %s"); args.append(c.classification)  # noqa: E702
    if c.shapes:
        sql.append("lower(frame_shape) = ANY(%s)"); args.append([s.lower() for s in c.shapes])  # noqa: E702
    if c.colors:
        sql.append("frame_color ILIKE ANY(%s)"); args.append([f"%{x}%" for x in c.colors])  # noqa: E702
    if c.frame_types:
        sql.append("frame_type = ANY(%s)"); args.append(c.frame_types)  # noqa: E702
    if c.brands:
        sql.append("brand_name ILIKE ANY(%s)"); args.append([f"{b}%" for b in c.brands])  # noqa: E702
    if c.gender:
        sql.append("product_gender = ANY(%s)"); args.append([c.gender, "Unisex"])  # noqa: E702
    if sizes:
        sql.append("frame_size = ANY(%s)"); args.append(sizes)  # noqa: E702
    if c.avoid_shapes:
        sql.append("NOT (lower(coalesce(frame_shape, '')) = ANY(%s))"); args.append([s.lower() for s in c.avoid_shapes])  # noqa: E702
    if c.avoid_colors:
        sql.append("NOT (coalesce(frame_color, '') ILIKE ANY(%s))"); args.append([f"%{x}%" for x in c.avoid_colors])  # noqa: E702
    if c.avoid_frame_types:
        sql.append("NOT (coalesce(frame_type, '') = ANY(%s))"); args.append(c.avoid_frame_types)  # noqa: E702
    return " AND ".join(sql), args


def run(inp: Input, ctx: Ctx) -> Output:
    w, args = where(inp.constraints, inp.sizes)
    if inp.product_id:
        w, args = w + " AND product_id = %s", [*args, inp.product_id]
    total = ctx.conn.execute(f"SELECT count(*) AS n FROM catalog WHERE {w}", args).fetchone()["n"]
    rows = ctx.conn.execute(f"SELECT {COLUMNS} FROM catalog WHERE {w} ORDER BY lenskart_price, product_id LIMIT %s",
                            [*args, inp.limit]).fetchall()
    return Output(total=total, candidates=rows)
