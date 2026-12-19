from app.context import Ctx
from app.rules import lens_problem, pick_lens

from .schema import Input, Output


def lenses(ctx: Ctx) -> list[dict]:
    return ctx.conn.execute(
        """SELECT lens_id, name, price::float AS price, "index"::float AS index, sph_min::float AS sph_min,
                  sph_max::float AS sph_max, max_cyl::float AS max_cyl, features FROM lenses ORDER BY price""").fetchall()


def run(inp: Input, ctx: Ctx) -> Output:
    all_lenses = lenses(ctx)
    out, why = {}, {}
    for ft in sorted(set(inp.frame_types)):
        lens = pick_lens(all_lenses, inp.rx, inp.feature, ft)
        out[ft] = lens
        if lens is None:
            why[ft] = "; ".join(p for l in all_lenses if (p := lens_problem(l, inp.rx, inp.feature, ft)))
    return Output(lens_by_frame_type=out, reason_by_frame_type=why)
