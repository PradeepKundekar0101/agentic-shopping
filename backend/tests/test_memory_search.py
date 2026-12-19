"""Neo4j memory and Qdrant ranking against the docker compose stack. Each test uses a throwaway user."""

import uuid
from datetime import date

import pytest

from app import graph, llm, search_index
from app.orchestrator import Turn
from app.skills.parse_request.schema import Extraction

pytestmark = pytest.mark.real_graph


def _up() -> bool:
    try:
        graph._read("RETURN 1")
        search_index.client().get_collection("products")
        return True
    except Exception:
        return False


@pytest.fixture
def user(conn):
    if not _up():
        pytest.skip("neo4j/qdrant not running (make db)")
    uid = f"test-{uuid.uuid4().hex[:8]}"
    yield uid
    graph._write("MATCH (c:Customer {id: $k}) OPTIONAL MATCH (s:Session)-[:FOR]->(c) "
                 "OPTIONAL MATCH (s)-[:HAS_CONSTRAINT]->(k:Constraint) DETACH DELETE k, s, c", k=f"user:{uid}")


def stub_parse(monkeypatch, **fields):
    monkeypatch.setattr(llm, "parse", lambda ctx, *, output, **_: Extraction.empty(**fields) if output is Extraction else None)


def run(text, user, session=None):
    t = Turn(text, session, user, date(2026, 12, 19))
    events = list(t)
    return t, events


def test_second_session_remembers_no_round_frames(monkeypatch, user):
    stub_parse(monkeypatch, classification="eyeframe", colors=["black"], avoid=["round"], budget_inr=2000)
    first, _ = run("black frames under 2000, no round frames please", user)
    assert first.result["outcome"] == "cart"

    stub_parse(monkeypatch, classification="eyeframe", colors=["black"], budget_inr=2000)
    second, events = run("black frames under 2000", user)  # a new session; round is not mentioned
    memory = next(e for e in events if e["type"] == "step" and e["step"] == "MEMORY")
    assert memory["status"] == "ok" and "Round" in memory["summary"]
    assert "Round" in second.result["constraints"]["avoid_shapes"]
    assert all(o["line"]["frame_shape"] != "Round" for o in second.result["options"])
    assert "Remembering" in second.result["message"]


def test_asking_now_overrides_a_remembered_dislike(monkeypatch, user):
    stub_parse(monkeypatch, classification="eyeframe", avoid=["round"], budget_inr=2000)
    run("frames under 2000, no round", user)
    stub_parse(monkeypatch, classification="eyeframe", shapes=["round"], budget_inr=2000)
    t, _ = run("actually show me round frames under 2000", user)
    assert t.result["outcome"] == "cart" and t.result["options"][0]["line"]["frame_shape"] == "Round"


def test_mid_checkout_change_supersedes_and_rejects_in_the_graph(monkeypatch, user):
    stub_parse(monkeypatch, classification="eyeframe", shapes=["rectangle"], colors=["black"], budget_inr=2000)
    first, _ = run("black rectangle frames under 2000", user)
    stub_parse(monkeypatch, colors=["brown"])
    second, _ = run("nahi, brown chahiye", user, first.session_id)
    rows = graph._read("""MATCH (s:Session {id: $sid})-[:HAS_CONSTRAINT]->(k:Constraint {field: 'colors'})
                          RETURN k.value AS v, k.active AS active, k.superseded_by AS by ORDER BY k.at""",
                       sid=first.session_id)
    assert [r["active"] for r in rows] == [False, True] and rows[0]["by"] and "Brown" in rows[1]["v"]
    rejected = graph._read("MATCH (:Session {id: $sid})-[r:REJECTED]->(p) RETURN r.reason AS why", sid=first.session_id)
    assert rejected and all(r["why"] == "changed colors" for r in rejected)


def test_style_words_rank_with_hybrid_search(monkeypatch, user):
    stub_parse(monkeypatch, classification="eyeframe", budget_inr=3000, style_query="clear see-through transparent")
    t, events = run("see-through frames under 3000", user)
    retrieve = next(e for e in events if e["type"] == "step" and e["step"] == "RETRIEVE")
    assert "hybrid" in retrieve["summary"]
    assert "transparent" in t.result["options"][0]["line"]["frame_color"].lower()


def test_sku_finds_the_exact_model(conn):
    if not _up():
        pytest.skip("qdrant not running")
    model = conn.execute("SELECT product_id, model_name FROM catalog WHERE model_name IS NOT NULL LIMIT 1").fetchone()
    # Colour variants share a model number, so the exact product is guaranteed top-3 (measured 79/80), not top-1.
    assert model["product_id"] in search_index.rank(model["model_name"], limit=3)
