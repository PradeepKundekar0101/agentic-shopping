from datetime import date

from app.context import Ctx
from app.models import Constraints
from app.rules import match_problems
from app.skills.search_catalog.handler import run
from app.skills.search_catalog.schema import Input


def test_sql_filters_agree_with_rule_code(conn):
    ctx = Ctx(conn=conn, today=date(2026, 12, 19), request_id="t", session_id="t", user_id="t")
    c = Constraints(classification="eyeframe", shapes=["Rectangle"], colors=["Black"], gender="Men")
    out = run(Input(constraints=c, sizes=["Wide"]), ctx)
    assert out.total > 0
    assert all(match_problems(p, c, ["Wide"]) == [] for p in out.candidates)
    prices = [p["frame_price"] for p in out.candidates]
    assert prices == sorted(prices)
