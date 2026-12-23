"""End-to-end tests against the seeded local database. The parse model is stubbed (rules parser) so results are
deterministic and free; everything else (skills, gate, policy, SQL functions) is real. Stock is restored after."""

import base64
import json
import sys
import threading
import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import auth, face, guard, llm
from app.context import Ctx
from app.db import connect
from app.main import app
from app.skills import invoke

client = TestClient(app, headers={"Authorization": f"Bearer {auth.issue('dev', 'dev@example.com')}"})


def events(r) -> list[dict]:
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]


GUARD = {"decision": "allow"}


@pytest.fixture
def no_model(monkeypatch):
    """Parser falls back to rules; the guard model answers GUARD["decision"] (None = unavailable)."""
    GUARD["decision"] = "allow"

    def fake(ctx, *, output, **_):
        if output is guard.Verdict and GUARD["decision"]:
            return guard.Verdict(decision=GUARD["decision"], reason=f"stub {GUARD['decision']}")
        return None

    monkeypatch.setattr(llm, "parse", fake)


@pytest.fixture
def restore_stock(conn):
    """Snapshot stock and order tables; put stock back and drop test orders afterwards."""
    snap = conn.execute("SELECT product_id, warehouse_id, qty FROM stock").fetchall()
    max_cart = conn.execute("SELECT coalesce(max(created_at), now()) AS t FROM carts").fetchone()["t"]
    conn.commit()
    yield
    with connect() as c:
        c.execute("DELETE FROM order_items WHERE order_id IN (SELECT order_id FROM orders WHERE created_at > %s)", (max_cart,))
        c.execute("DELETE FROM orders WHERE created_at > %s", (max_cart,))
        c.execute("DELETE FROM reservations WHERE created_at > %s", (max_cart,))
        c.execute("DELETE FROM review_queue WHERE created_at > %s", (max_cart,))
        with c.cursor() as cur:
            cur.executemany("UPDATE stock SET qty = %(qty)s WHERE product_id = %(product_id)s AND warehouse_id = %(warehouse_id)s",
                            snap)
        c.commit()


def chat(text: str, session_id: str | None = None) -> list[dict]:
    r = client.post("/v1/chat", json={"message": text, "session_id": session_id})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    evs = events(r)
    assert evs[-1] == {"type": "done"} and not [e for e in evs if e["type"] == "error"], evs[-3:]
    return evs


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_chat_streams_steps_then_a_verified_cart(no_model, conn):
    evs = chat("black rectangle frames under Rs 1000")
    kinds = [e["type"] for e in evs]
    # the answer (cart, message, trace) is sent before the verifier agent's REVIEW step
    assert kinds[0] == "session" and kinds[-5:] == ["cart", "message", "trace", "step", "done"]
    cart = next(e for e in evs if e["type"] == "cart")
    assert cart["gate"]["passed"] and all(o["line"]["total"] <= 1000 for o in cart["options"])
    assert [e["step"] for e in evs if e["type"] == "step"][-2:] == ["VERIFY", "REVIEW"]


def test_an_offered_choice_is_read_without_the_model(conn, monkeypatch):
    """Tapping a choice we offered costs no parse call; the review after the answer is saved with the turn."""
    from app import orchestrator, verifier_agent
    from app.skills.parse_request.handler import normalize, rules_extract

    for text in (orchestrator.FACE_OPTIONS + orchestrator.FACE_SHAPE_OPTIONS + orchestrator.START_OPTIONS
                 + [f"Deliver to {c}" for c in orchestrator.CITY_OPTIONS] + ["Wide face, Round face (from my photo)"]):
        c, _ = normalize(rules_extract(text), text, date.today())
        assert c.face or c.face_shape or c.face_unsure or c.city or c.classification or c.shapes, text
    c, _ = normalize(rules_extract("Eyeglasses under ₹2,000"), "Eyeglasses under ₹2,000", date.today())
    assert (c.classification, c.max_total) == ("eyeframe", 2000)

    asked = []

    def fake(ctx, *, name, output, **kw):
        asked.append(name)
        return verifier_agent.Review(findings=[]) if output is verifier_agent.Review else None

    monkeypatch.setattr(llm, "parse", fake)
    first = chat("hello")
    assert asked == ["parse_request.small"] and next(e for e in first if e["type"] == "clarify")["choices"]
    evs = chat("Black rectangle frames", first[0]["session_id"])
    assert asked == ["parse_request.small", "verifier_agent"] and any(e["type"] == "cart" for e in evs)
    saved = conn.execute("SELECT result FROM turns WHERE request_id = %s", (evs[0]["request_id"],)).fetchone()
    assert saved["result"]["review"] == [] and saved["result"]["steps"][-1]["step"] == "REVIEW"


def test_verifier_findings_become_eval_candidates_and_promote(no_model, conn, monkeypatch, tmp_path):
    from app import verifier_agent
    from evals import promote

    real = llm.parse

    def fake(ctx, *, output, **kw):
        if output is verifier_agent.Review:
            return verifier_agent.Review(findings=[verifier_agent.Finding(aspect="style", issue="asked nerdy, got plain")])
        return real(ctx, output=output, **kw)

    monkeypatch.setattr(llm, "parse", fake)
    evs = chat("black rectangle frames under Rs 1000")
    review = next(e for e in evs if e["type"] == "step" and e["step"] == "REVIEW")
    assert review["data"]["findings"][0]["aspect"] == "style" and any(e["type"] == "cart" for e in evs)
    rid = evs[0]["request_id"]
    cand = conn.execute("SELECT * FROM eval_candidates WHERE request_id = %s", (rid,)).fetchone()
    try:
        assert cand["reason"] == "verifier_finding"
        monkeypatch.setattr(promote, "PATH", tmp_path / "regressions.jsonl")
        monkeypatch.setattr(sys, "argv", ["promote", "--id", str(cand["id"]), "--expect", "cart"])
        assert promote.main() == 0
        item = json.loads(promote.PATH.read_text())
        assert item["turns"] == ["black rectangle frames under Rs 1000"] and item["expect"] == "cart"
        conn.rollback()
        status = conn.execute("SELECT status FROM eval_candidates WHERE id = %s", (cand["id"],)).fetchone()["status"]
        assert status == "promoted"
    finally:
        conn.rollback()
        with connect() as c:
            c.execute("DELETE FROM eval_candidates WHERE request_id = %s", (rid,))
            c.commit()


def test_no_cart_is_explained_with_code_relaxations(no_model, conn):
    evs = chat("black rectangle frames under Rs 100")
    no_cart = next(e for e in evs if e["type"] == "no_cart")
    explain = next(e for e in evs if e["type"] == "step" and e["step"] == "EXPLAIN")
    msg = next(e for e in evs if e["type"] == "message")["text"]
    assert "worded by code" in explain["summary"] and msg.startswith(no_cart["reason"])
    assert all(r in msg for r in no_cart["relaxations"])


def test_vague_request_asks_one_question(no_model, conn):
    assert any(e["type"] == "clarify" for e in chat("I need glasses"))


def test_mid_checkout_change_keeps_the_rest(no_model, conn):
    first = chat("black rectangle frames under 2000 delivered to Pune by Friday")
    sid = first[0]["session_id"]
    second = chat("nahi, brown chahiye", sid)
    cart = next(e for e in second if e["type"] == "cart")
    line = cart["options"][0]["line"]
    assert "brown" in line["frame_color"].lower() and line["frame_shape"] == "Rectangle" and line["total"] <= 2000


def test_confirm_places_once_and_decrements_stock(no_model, conn, restore_stock):
    cart = next(e for e in chat("black rectangle frames under Rs 1000") if e["type"] == "cart")
    opt = cart["options"][0]
    before = conn.execute("SELECT qty FROM stock WHERE product_id = %s AND warehouse_id = %s",
                          (opt["line"]["product_id"], opt["line"]["warehouse_id"])).fetchone()["qty"]
    key = str(uuid.uuid4())
    r1 = client.post(f"/v1/cart/{opt['cart_id']}/confirm", json={"idempotency_key": key}).json()
    r2 = client.post(f"/v1/cart/{opt['cart_id']}/confirm", json={"idempotency_key": key}).json()
    assert r1["status"] == "placed" and r2["status"] == "already_placed" and r1["order_id"] == r2["order_id"]
    with connect() as c:
        after = c.execute("SELECT qty FROM stock WHERE product_id = %s AND warehouse_id = %s",
                          (opt["line"]["product_id"], opt["line"]["warehouse_id"])).fetchone()["qty"]
        assert after == before - 1
        assert c.execute("SELECT count(*) AS n FROM audit_log WHERE detail->>'cart_id' = %s",
                         (opt["cart_id"],)).fetchone()["n"] >= 1


def test_tampered_price_goes_to_human_review(no_model, conn, restore_stock):
    cart = next(e for e in chat("black rectangle frames under Rs 1000") if e["type"] == "cart")
    cart_id = cart["options"][0]["cart_id"]
    with connect() as c:  # a poisoned action: someone rewrote the cart to Rs 1
        c.execute("UPDATE carts SET total = 1, discount = 0 WHERE cart_id = %s", (cart_id,))
        c.commit()
    r = client.post(f"/v1/cart/{cart_id}/confirm", json={"idempotency_key": str(uuid.uuid4())}).json()
    assert r["status"] == "review" and r["policy"]["tier"] == "T3"
    assert not [c for c in r["policy"]["checks"] if c["check"] == "rule:budget" and c["passed"]]


def test_write_skill_refuses_without_policy_grant(conn):
    ctx = Ctx(conn=conn, today=date.today(), request_id="t", session_id="t", user_id="t")
    with pytest.raises(PermissionError):
        invoke("reserve_and_order", ctx, cart_id="C-anything", idempotency_key="k" * 16)


def test_two_buyers_last_unit_exactly_one_wins(no_model, conn, restore_stock):
    cart = next(e for e in chat("black rectangle frames under Rs 1000") if e["type"] == "cart")
    line = cart["options"][0]["line"]
    second = next(e for e in chat("black rectangle frames under Rs 1000") if e["type"] == "cart")
    a, b = cart["options"][0]["cart_id"], second["options"][0]["cart_id"]
    assert second["options"][0]["line"]["product_id"] == line["product_id"]
    with connect() as c:
        c.execute("UPDATE stock SET qty = 1 WHERE product_id = %s AND warehouse_id = %s",
                  (line["product_id"], line["warehouse_id"]))
        c.commit()
    results, barrier = {}, threading.Barrier(2)

    def buy(cart_id):
        with connect() as c:
            ctx = Ctx(conn=c, today=date.today(), request_id="t", session_id="t", user_id="dev")
            ctx.grants.add(("reserve_and_order", cart_id))
            barrier.wait()
            results[cart_id] = invoke("reserve_and_order", ctx, cart_id=cart_id, idempotency_key=str(uuid.uuid4())).status

    threads = [threading.Thread(target=buy, args=(x,)) for x in (a, b)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results.values()) == ["out_of_stock", "placed"]
    with connect() as c:
        assert c.execute("SELECT qty FROM stock WHERE product_id = %s AND warehouse_id = %s",
                         (line["product_id"], line["warehouse_id"])).fetchone()["qty"] == 0


def test_quantity_tamper_at_single_price_is_not_placed(no_model, conn, restore_stock):
    cart = next(e for e in chat("black rectangle frames under Rs 1000") if e["type"] == "cart")
    cart_id = cart["options"][0]["cart_id"]
    with connect() as c:  # two frames for the price of one
        c.execute("UPDATE cart_items SET qty = 2 WHERE cart_id = %s", (cart_id,))
        c.commit()
    # accepting a warning only overrides the guard model's judgment, never a failed rule
    r = client.post(f"/v1/cart/{cart_id}/confirm", json={"idempotency_key": str(uuid.uuid4()),
                                                         "accept_warning": True}).json()
    assert r["status"] != "placed", r["message"]


def _cart_id(text="black rectangle frames under Rs 1000") -> str:
    return next(e for e in chat(text) if e["type"] == "cart")["options"][0]["cart_id"]


def test_guard_block_warns_and_the_shopper_can_order_anyway(no_model, conn, restore_stock):
    cart_id = _cart_id()
    GUARD["decision"] = "block"
    key = str(uuid.uuid4())
    r = client.post(f"/v1/cart/{cart_id}/confirm", json={"idempotency_key": key}).json()
    assert r["status"] == "warning" and r["message"] and "guard model" in r["policy"]["reason"]
    assert [c for c in r["policy"]["checks"] if c["check"] == "guard_model" and not c["passed"]]
    with connect() as c:
        assert c.execute("SELECT count(*) AS n FROM orders WHERE cart_id = %s", (cart_id,)).fetchone()["n"] == 0
        assert c.execute("SELECT count(*) AS n FROM audit_log WHERE actor = 'guard_model' AND detail->>'cart_id' = %s",
                         (cart_id,)).fetchone()["n"] == 1

    r = client.post(f"/v1/cart/{cart_id}/confirm", json={"idempotency_key": key, "accept_warning": True}).json()
    assert r["status"] == "placed", r["message"]
    with connect() as c:  # the override is on the record, with what the guard said
        row = c.execute("SELECT detail FROM audit_log WHERE actor = 'shopper' AND detail->>'cart_id' = %s",
                        (cart_id,)).fetchone()
        assert row and row["detail"]["accepted_warning"]["decision"] == "block"


def test_guard_unavailable_goes_to_a_human(no_model, conn, restore_stock):
    cart_id = _cart_id()
    GUARD["decision"] = None  # model down / over budget / refused
    r = client.post(f"/v1/cart/{cart_id}/confirm", json={"idempotency_key": str(uuid.uuid4())}).json()
    assert r["status"] == "review" and r["policy"]["tier"] == "T3"


def test_guard_sees_only_shopper_words_and_the_order(no_model, conn):
    first = chat("black rectangle frames under 2000 delivered to Pune by Friday")
    sid = first[0]["session_id"]
    cart_id = next(e for e in chat("nahi, brown chahiye", sid) if e["type"] == "cart")["options"][0]["cart_id"]
    with connect() as c:
        msgs = guard.shopper_messages(c, cart_id)
        action = guard.proposed_action(c, cart_id)
    assert msgs == ["black rectangle frames under 2000 delivered to Pune by Friday", "nahi, brown chahiye"]
    assert action["payment"] == "COD" and action["items"][0]["qty"] == 1 and "reasons" not in str(action)


def ask(text: str, session_id: str | None = None) -> list[dict]:
    r = client.post("/v1/chat", json={"message": text, "session_id": session_id, "ask_face": True})
    return events(r)


def test_chat_ui_asks_about_the_face_before_recommending(no_model, conn):
    evs = ask("brown frames")
    sid = evs[0]["session_id"]
    q1 = next(e for e in evs if e["type"] == "clarify")
    assert "face" in q1["question"] and "Wide face" in q1["choices"]
    q2 = next(e for e in ask("Wide face", sid) if e["type"] == "clarify")
    assert "Round face" in q2["choices"]
    evs = ask("Round face", sid)
    cart = next(e for e in evs if e["type"] == "cart")
    sizes = {o["line"]["frame_size"] for o in cart["options"]}
    assert sizes <= {"Medium", "Wide", "Extra Wide"}, sizes  # the wide face set the size window
    assert all(o["line"]["frame_color"] == "Brown" for o in cart["options"])  # "round face" is not a round frame
    msg = next(e for e in evs if e["type"] == "message")["text"]
    assert "suit **a round face**" in msg


def test_not_sure_skips_the_face_questions(no_model, conn):
    sid = ask("brown frames")[0]["session_id"]
    assert any(e["type"] == "cart" for e in ask("Not sure, skip", sid))


JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


def photo_reads(monkeypatch, reading):
    """The face model answers `reading`; the parser falls back to rules and the photo bytes are captured."""
    seen = {}

    def fake(ctx, *, output, image=None, **_):
        if output is face.FaceRead:
            seen["image"] = image
            return reading
        return None

    monkeypatch.setattr(llm, "parse", fake)
    return seen


def test_face_photo_shows_frames_for_the_face_and_offers_ways_to_narrow(monkeypatch, conn):
    seen = photo_reads(monkeypatch, face.FaceRead(faces=1, face_width="wide", face_shape="round"))
    r = client.post("/v1/face", files={"photo": ("me.jpg", JPEG, "image/jpeg")})
    assert r.status_code == 200, r.text
    assert seen["image"] == ("image/jpeg", JPEG)
    text = r.json()["message"]
    assert text == "Wide face, Round face (from my photo)"
    image = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
    evs = events(client.post("/v1/chat", json={"message": text, "ask_face": True, "image": image}))
    sid = evs[0]["session_id"]
    cart = next(e for e in evs if e["type"] == "cart")  # picks right away, from the face alone
    assert {o["line"]["frame_size"] for o in cart["options"]} <= {"Medium", "Wide", "Extra Wide"}
    assert "Eyeglasses under ₹2,000" in cart["choices"]
    assert next(e for e in evs if e["type"] == "message")["text"].startswith("Based on your face")
    stored = client.get(f"/v1/session/{sid}").json()["turns"][0]["result"]
    assert stored["image"] == image and stored["choices"] == cart["choices"]  # the photo stays in the chat
    cart = next(e for e in ask("brown frames", sid) if e["type"] == "cart")  # narrowing keeps the face
    assert all(o["line"]["frame_color"] == "Brown" for o in cart["options"]) and not cart["choices"]


def test_chat_rejects_an_image_that_is_not_a_jpeg_data_url():
    for bad in ("data:image/png;base64,iVBORw0KGgo=", "data:image/jpeg;base64,bm90IGEganBlZw==", "not a url"):
        assert client.post("/v1/chat", json={"message": "hi", "image": bad}).status_code == 422


def test_face_photo_only_width_still_asks_the_shape(monkeypatch, conn):
    photo_reads(monkeypatch, face.FaceRead(faces=1, face_width="narrow", face_shape="unsure"))
    text = client.post("/v1/face", files={"photo": ("me.jpg", JPEG, "image/jpeg")}).json()["message"]
    sid = ask(text)[0]["session_id"]
    q = next(e for e in ask("brown frames", sid) if e["type"] == "clarify")
    assert "Round face" in q["choices"]


def test_face_photo_rejects_bad_input(monkeypatch):
    photo_reads(monkeypatch, face.FaceRead(faces=2, face_width="wide", face_shape="oval"))
    assert client.post("/v1/face", files={"photo": ("x.jpg", b"not an image", "image/jpeg")}).status_code == 415
    big = JPEG + b"0" * (5 * 1024 * 1024)
    assert client.post("/v1/face", files={"photo": ("x.jpg", big, "image/jpeg")}).status_code == 413
    r = client.post("/v1/face", files={"photo": ("x.jpg", JPEG, "image/jpeg")})
    assert r.status_code == 422 and "more than one face" in r.json()["detail"]
    photo_reads(monkeypatch, face.FaceRead(faces=1, face_width="unsure", face_shape="unsure"))
    assert client.post("/v1/face", files={"photo": ("x.jpg", JPEG, "image/jpeg")}).status_code == 422
    photo_reads(monkeypatch, None)
    assert client.post("/v1/face", files={"photo": ("x.jpg", JPEG, "image/jpeg")}).status_code == 503


def test_product_details(conn):
    pid = conn.execute("SELECT product_id FROM catalog LIMIT 1").fetchone()["product_id"]
    r = client.get(f"/v1/products/{pid}")
    assert r.status_code == 200 and r.json()["product_id"] == pid and "frame_material" in r.json()
    assert client.get("/v1/products/nope").status_code == 404


def test_steps_show_the_tool_calls_behind_them(no_model, conn):
    ev = chat("Black rectangle frames for men under 3000")
    steps = {e["step"]: e for e in ev if e["type"] == "step"}
    retrieve = steps["RETRIEVE"]["calls"]
    skill = next(c for c in retrieve if c["kind"] == "skill")
    assert skill["name"] == "search_catalog"
    sql = [c for c in skill["calls"] if c["kind"] == "sql"]
    assert sql and "FROM catalog" in sql[0]["query"] and sql[0]["rows"] >= 0
    # each call is reported once, on the step it belongs to
    assert not any(c["kind"] == "skill" and c["name"] == "search_catalog" for c in steps["PARSE"]["calls"])
    # a reopened conversation shows the same thinking
    sid = next(e["session_id"] for e in ev if e["type"] == "session")
    stored = client.get(f"/v1/session/{sid}").json()["turns"][-1]["result"]["steps"]
    assert [s["step"] for s in stored] == [e["step"] for e in ev if e["type"] == "step"]


def test_traces_need_langfuse():
    assert client.get("/v1/observability/traces").status_code == 503


def test_trace_of_another_user_is_hidden(monkeypatch):
    from app import tracing

    monkeypatch.setattr(tracing, "enabled", lambda: True)
    monkeypatch.setattr(tracing, "get_trace", lambda trace_id, user: {"trace_id": trace_id} if user == "owner" else None)
    assert client.get("/v1/observability/traces/abc").status_code == 404


@pytest.mark.parametrize("reply", __import__("app.orchestrator", fromlist=["START_OPTIONS"]).START_OPTIONS)
def test_every_start_suggestion_is_a_complete_answer(no_model, conn, reply):
    ev = chat("hi")
    assert next(e for e in ev if e["type"] == "clarify")["choices"]  # the vague question offers suggestions
    sid = next(e["session_id"] for e in ev if e["type"] == "session")
    assert not [e for e in chat(reply, sid) if e["type"] == "clarify" and "Happy to help" in e["question"]]


@pytest.mark.parametrize("city", __import__("app.orchestrator", fromlist=["CITY_OPTIONS"]).CITY_OPTIONS)
def test_every_city_suggestion_sets_the_city(no_model, conn, city, monkeypatch):
    # Only the model names cities we don't serve; stand in for it on this one turn.
    import app.skills.parse_request.handler as h

    real = h.normalize
    def unknown_city(*a, **k):
        c, notes = real(*a, **k)
        return c.model_copy(update={"unknown_city": "Timbuktu"}), notes

    monkeypatch.setattr(h, "normalize", unknown_city)
    ev = chat("black frames")
    monkeypatch.setattr(h, "normalize", real)
    ask = next(e for e in ev if e["type"] == "clarify")
    assert f"Deliver to {city}" in ask["choices"]
    sid = next(e["session_id"] for e in ev if e["type"] == "session")
    chat(f"Deliver to {city}", sid)
    stored = client.get(f"/v1/session/{sid}").json()
    assert stored["constraints"]["city"] == city


def test_catalog_follows_the_conversation(no_model, conn):
    everything = client.get("/v1/catalog?limit=5").json()
    assert everything["total"] > 100 and len(everything["products"]) == 5
    ev = chat("Black rectangle frames under 2000")
    sid = next(e["session_id"] for e in ev if e["type"] == "session")
    shown = client.get(f"/v1/catalog?session_id={sid}&limit=60").json()
    assert 0 < shown["total"] < everything["total"]
    assert all(p["frame_shape"] == "Rectangle" and "Black" in p["frame_color"] and p["frame_price"] <= 2000
               for p in shown["products"])
    # someone else's conversation filters nothing and reveals nothing
    other = TestClient(app, headers={"Authorization": f"Bearer {auth.issue('someone-else', 'x@example.com')}"})
    assert other.get(f"/v1/catalog?session_id={sid}").json()["total"] == everything["total"]


def test_picking_a_suggestion_drops_exactly_that_filter(no_model, conn):
    first = chat("white aviator rimless frames")
    sid = first[0]["session_id"]
    offered = next(e for e in first if e["type"] == "no_cart")["relaxations"]
    pick = next(r for r in offered if r.startswith("any shape instead of Aviator"))
    second = chat(pick, sid)
    parse = next(e for e in second if e["type"] == "step" and e["step"] == "PARSE")
    assert parse["summary"] == f"applied suggestion: {pick}"
    assert "shapes" not in parse["data"]["constraints"] and "avoid_shapes" not in parse["data"]["constraints"]
    assert parse["data"]["constraints"]["colors"] == ["White"]
    assert any(e["type"] == "cart" for e in second)


def test_yes_takes_the_first_suggestion(no_model, conn):
    sid = chat("white aviator rimless frames")[0]["session_id"]
    parse = next(e for e in chat("yes", sid) if e["type"] == "step" and e["step"] == "PARSE")
    assert parse["summary"].startswith("applied suggestion: any colour instead of White")


def test_buy_that_reshows_the_cart_instead_of_searching(no_model, conn):
    first = chat("black rectangle frames under Rs 1000")
    shown = next(e for e in first if e["type"] == "cart")["options"]
    second = chat(f"Please buy that {shown[-1]['line']['product_name']} for me", first[0]["session_id"])
    cart = next(e for e in second if e["type"] == "cart")
    assert {o["cart_id"] for o in cart["options"]} == {o["cart_id"] for o in shown}
    assert cart["options"][0]["cart_id"] == shown[-1]["cart_id"]  # the one they named comes first
    assert "Shall I place the order?" in next(e for e in second if e["type"] == "message")["text"]
    assert [e["step"] for e in second if e["type"] == "step"] == ["PARSE"]
