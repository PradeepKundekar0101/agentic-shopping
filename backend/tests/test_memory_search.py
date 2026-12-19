"""Neo4j memory and Qdrant ranking against the docker compose stack. Each test uses a throwaway user."""

import uuid
from datetime import date

import pytest

from app import graph, llm, search_index
from app.orchestrator import Turn
from app.rules import FACE_SHAPE_SUITS, sizes_for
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
                 "OPTIONAL MATCH (s)-[:HAS_CONSTRAINT]->(k:Constraint) OPTIONAL MATCH (f:FaceProfile {id: $k}) "
                 "DETACH DELETE k, s, c, f", k=f"user:{uid}")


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


def _likes_and_avoids(user: str) -> tuple[set, set]:
    rows = graph._read("MATCH (:Customer {id: $k})-[r:PREFERS|AVOIDS]->(n) RETURN type(r) AS t, n.name AS name",
                       k=f"user:{user}")
    return ({r["name"] for r in rows if r["t"] == "PREFERS"}, {r["name"] for r in rows if r["t"] == "AVOIDS"})


def test_a_new_dislike_replaces_an_old_like(monkeypatch, user):
    stub_parse(monkeypatch, classification="eyeframe", shapes=["round"], budget_inr=2000)
    run("round frames under 2000", user)
    assert "Round" in _likes_and_avoids(user)[0]

    stub_parse(monkeypatch, classification="eyeframe", avoid=["round"], budget_inr=2000)
    run("no round frames now, under 2000", user)  # a new session changes its mind
    likes, avoids = _likes_and_avoids(user)
    assert "Round" in avoids and "Round" not in likes
    assert "shape:Round" not in graph.read_preferences(f"user:{user}")["prefers"]


def test_ordering_a_frame_clears_dislikes_of_what_it_is(user):
    pid, shape = (graph._read("MATCH (p:Product)-[:HAS_SHAPE]->(s:Shape) RETURN p.id AS p, s.name AS s LIMIT 1")[0][k]
                  for k in ("p", "s"))
    sid = f"S-{uuid.uuid4().hex[:12]}"
    graph.record_turn(session_id=sid, customer_key=f"user:{user}", request_id="R-test", changed=[], shown=[],
                      outcome="cart", constraints={"avoid_shapes": [shape]})
    graph.record_choice(session_id=sid, customer_key=f"user:{user}", product_id=pid)
    likes, avoids = _likes_and_avoids(user)
    assert shape in likes and shape not in avoids


def test_face_photo_scan_is_in_the_graph(user):
    key = f"user:{user}"
    graph.record_face(customer_key=key, proportion="wide / short", shape="Oval")
    graph.record_face(customer_key=key, proportion=None, shape="Round")  # a rescan the photo was unsure of the width
    g = graph.user_graph([], key)
    face = next(n for n in g["nodes"] if n["kind"] == "FaceProfile")
    assert face["props"]["shape"] == "Round" and face["props"]["proportion"] == "wide / short"
    assert face["props"]["source"] == "photo"
    links = lambda t: {e["target"] for e in g["edges"] if e["type"] == t}  # noqa: E731
    assert links("SUITS") == {f"Shape:{s}" for s in FACE_SHAPE_SUITS["Round"]}  # replaced, not added to
    assert links("FITS") == {f"SizeBand:{s}" for s in sizes_for("wide / short")}  # kept from the first scan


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


def test_knowledge_graph_view_shows_only_this_shoppers_memory(monkeypatch, user):
    from fastapi.testclient import TestClient

    from app import auth
    from app.main import app

    stub_parse(monkeypatch, classification="eyeframe", colors=["black"], avoid=["round"], budget_inr=2000)
    first, _ = run("black frames under 2000, no round", user)
    stub_parse(monkeypatch, colors=["brown"])
    run("nahi, brown chahiye", user, first.session_id)

    mine = TestClient(app, headers={"Authorization": f"Bearer {auth.issue(user, 'x@example.com')}"})
    g = mine.get("/v1/graph").json()
    ids = {n["id"] for n in g["nodes"]}
    kinds = {e["type"] for e in g["edges"]}
    assert g["me"] == f"Customer:user:{user}" and g["me"] in ids and f"Session:{first.session_id}" in ids
    assert {"FOR", "HAS_CONSTRAINT", "SHOWN", "AVOIDS", "PREFERS", "SUPERSEDED_BY"} <= kinds
    assert all(e["source"] in ids and e["target"] in ids for e in g["edges"])
    assert mine.get(f"/v1/graph?session_id={first.session_id}").json()["nodes"]

    stranger = TestClient(app, headers={"Authorization": f"Bearer {auth.issue('someone-else', 'y@example.com')}"})
    assert f"Session:{first.session_id}" not in {n["id"] for n in stranger.get("/v1/graph").json()["nodes"]}
