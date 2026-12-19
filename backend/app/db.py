import os
from functools import cache

import psycopg
from psycopg.rows import dict_row


def connect() -> psycopg.Connection:
    """Use as `with connect() as conn:`; rows come back as dicts."""
    # shortcut: one connection per call, move to psycopg_pool when request volume makes connects costly
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=5)


@cache
def vocab() -> dict[str, list[str]]:
    """Catalog vocabulary the parser snaps words onto. Restart the API after loading new data."""
    with connect() as c:
        col = lambda sql: [r["v"] for r in c.execute(sql).fetchall() if r["v"]]  # noqa: E731
        colors = col("SELECT DISTINCT frame_color AS v FROM catalog")
        return {
            "shapes": col("SELECT DISTINCT frame_shape AS v FROM catalog ORDER BY 1"),
            "frame_types": col("SELECT DISTINCT frame_type AS v FROM catalog ORDER BY 1"),
            "brands": col("SELECT DISTINCT brand_name AS v FROM catalog ORDER BY 1"),
            "colors": sorted({w for c_ in colors for w in c_.split()}),
            "cities": col("SELECT DISTINCT city AS v FROM delivery ORDER BY 1"),
            "offer_ids": col("SELECT offer_id AS v FROM offers ORDER BY 1"),
        }
