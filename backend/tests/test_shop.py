"""The shop's filter bar and "Add to cart", end to end against the seeded database. Models are stubbed off."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app import auth, llm
from app.db import connect
from app.main import app

client = TestClient(app, headers={"Authorization": f"Bearer {auth.issue('dev', 'dev@example.com')}"})
other = TestClient(app, headers={"Authorization": f"Bearer {auth.issue('someone-else', 'x@example.com')}"})


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    """No model calls: the guard allows, everything else falls back to rules."""
    from app import guard

    monkeypatch.setattr(llm, "parse", lambda ctx, *, output, **_: guard.Verdict(decision="allow", reason="stub")
                        if output is guard.Verdict else None)


def new_session() -> str:
    return f"S-{uuid.uuid4().hex[:12]}"


def test_filters_drive_the_catalog_and_keep_the_rest():
    sid = new_session()
    with connect() as c:  # something the assistant learned earlier, which the bar must not wipe
        c.execute("INSERT INTO sessions (session_id, user_id, constraints) VALUES (%s, 'dev', %s)",
                  (sid, json.dumps({"city": "Pune", "shapes": ["Square"]})))
        c.commit()

    r = client.put(f"/v1/session/{sid}/filters", json={"shapes": ["Round"], "classification": "eyeframe",
                                                       "max_total": 3000})
    assert r.status_code == 200, r.text
    assert r.json()["city"] == "Pune" and r.json()["shapes"] == ["Round"]

    cat = client.get(f"/v1/catalog?session_id={sid}&limit=60").json()
    assert cat["total"] > 0
    assert all(p["frame_shape"] == "Round" and p["classification"] == "eyeframe" and p["frame_price"] <= 3000
               for p in cat["products"])
    assert "Round" in cat["options"]["shapes"] and cat["options"]["colors"]


def test_filters_reject_unknown_values_and_other_users():
    sid = new_session()
    assert client.put(f"/v1/session/{sid}/filters", json={"shapes": ["Hexagon; DROP"]}).status_code == 422
    assert client.put("/v1/session/not-an-id/filters", json={}).status_code == 422
    assert client.put(f"/v1/session/{sid}/filters", json={}).status_code == 200
    assert other.put(f"/v1/session/{sid}/filters", json={}).status_code == 404


def test_add_to_cart_builds_a_cart_for_that_frame_only():
    with connect() as c:
        pid = c.execute("""SELECT c.product_id FROM catalog c JOIN stock s USING (product_id)
                           WHERE s.qty > 0 AND c.frame_shape <> 'Round' AND c.lenskart_price IS NOT NULL
                           ORDER BY c.product_id LIMIT 1""").fetchone()["product_id"]
    sid = new_session()
    client.put(f"/v1/session/{sid}/filters", json={"shapes": ["Round"]})  # the picked frame is not round

    r = client.post("/v1/chat", json={"message": "Add this frame to my cart", "session_id": sid, "product_id": pid,
                                      "ask_face": True})
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    cart = next(e for e in events if e["type"] in ("cart", "no_cart", "clarify"))
    assert cart["type"] == "cart", cart
    assert [o["line"]["product_id"] for o in cart["options"]] == [pid]
    assert client.get(f"/v1/session/{sid}").json()["constraints"]["shapes"] == ["Round"]  # the shop's filters stay


def _opts(*names):
    return [{"cart_id": f"C-{i}", "line": {"product_name": n}} for i, n in enumerate(names)]


@pytest.mark.parametrize("said, expected", [
    ("please buy the da vinci one", "C-0"),
    ("go ahead and buy it", "C-0"),            # nothing named: the best match
    ("buy the eyeglasses", "C-0"),              # a word every option shares names nothing
    ("buy the brown half rim", "C-2"),
    ("haan, Vincent Chase black wala kharido", "C-1"),  # Hinglish, part of the name
    ("haan kharido", "C-0"),
    ("buy the vincent chase", None),            # two of them: ask
    ("buy the brown one", None),
    ("buy the ray ban", None),                  # not on screen
])
def test_buy_picks_the_frame_the_shopper_named(said, expected):
    from app.orchestrator import _named

    options = _opts("Da Vinci 10022 Brown Eyeglasses", "Vincent Chase Black Full Rim Rectangle Eyeglasses",
                    "Vincent Chase Brown Half Rim Eyeglasses")
    ranked, pick = _named(said, options)
    assert (pick or {}).get("cart_id") == expected
    assert sorted(o["cart_id"] for o in ranked) == ["C-0", "C-1", "C-2"]


def test_buy_by_part_of_the_name_asks_the_ui_to_confirm_that_cart():
    def chat(message, sid=None):
        r = client.post("/v1/chat", json={"message": message, "session_id": sid})
        return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]

    first = chat("black rectangle frames under Rs 1000")
    shown = next(e for e in first if e["type"] == "cart")["options"]
    target = shown[-1]
    words = [w for w in target["line"]["product_name"].split()
             if not all(w in o["line"]["product_name"].split() for o in shown)][:2]  # a part only it has
    second = chat(f"go ahead and buy the {' '.join(words)}", first[0]["session_id"])
    cart = next(e for e in second if e["type"] == "cart")
    assert cart["confirm_cart_id"] == target["cart_id"] and cart["options"][0]["cart_id"] == target["cart_id"]
    with connect() as c:  # asking opens a confirmation; only the shopper's tap places an order
        assert c.execute("SELECT count(*) AS n FROM orders WHERE cart_id = %s", (target["cart_id"],)).fetchone()["n"] == 0


def _chat(message, sid=None):
    r = client.post("/v1/chat", json={"message": message, "session_id": sid})
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]


def _power_question():
    first = _chat("black rectangle frames under Rs 2000 with blue-cut lenses")
    q = next(e for e in first if e["type"] == "clarify")
    assert "power" in q["question"].lower()
    assert q["choices"] == ["No power (zero-power lenses)", "Frame only, no lenses"]  # answers to this question
    return first[0]["session_id"]


@pytest.mark.parametrize("answer", ["No power", "koi power nahi", "No power (zero-power lenses)"])
def test_no_power_answers_the_power_question(answer):
    sid = _power_question()
    evs = _chat(answer, sid)
    cart = next(e for e in evs if e["type"] in ("cart", "no_cart", "clarify"))
    assert cart["type"] == "cart", cart  # not the same question again
    assert all(o["line"]["lens_id"] for o in cart["options"])  # zero-power blue-cut lenses
    rx = client.get(f"/v1/session/{sid}").json()["constraints"]["rx"]
    assert rx["right"]["sph"] == 0 and rx["left"]["sph"] == 0


def test_frame_only_drops_the_lenses():
    sid = _power_question()
    cart = next(e for e in _chat("Frame only, no lenses", sid) if e["type"] in ("cart", "no_cart", "clarify"))
    assert cart["type"] == "cart", cart
    assert not any(o["line"]["lens_id"] for o in cart["options"])


def test_a_bare_yes_does_not_answer_the_power_question():
    sid = _power_question()
    q = next(e for e in _chat("yes", sid) if e["type"] in ("cart", "no_cart", "clarify"))
    assert q["type"] == "clarify" and "power" in q["question"].lower()


def test_a_pincode_word_is_not_a_colour():
    from app.skills.parse_request.handler import rules_extract

    assert rules_extract("pin 411005, red frames").colors == ["red"]  # "pin" is not "pink"; exact short words count


# ---------------------------------------------------------------- profile and delivery address
from tests.test_api import restore_stock  # noqa: E402,F401  (fixture: puts stock back, drops test orders)


@pytest.fixture
def shopper():
    """A throwaway shopper with no profile yet."""
    uid = f"test-{uuid.uuid4().hex[:8]}"
    yield uid, TestClient(app, headers={"Authorization": f"Bearer {auth.issue(uid, f'{uid}@example.com')}"})
    with connect() as c:
        c.execute("DELETE FROM profiles WHERE user_id = %s", (uid,))
        c.commit()


ADDRESS = {"full_name": "Asha Rao", "phone": "+91 98765 43210", "line": "Flat 4B, 21 FC Road, Shivajinagar",
           "city": "pune", "pincode": "411 005"}


def test_profile_is_validated_and_normalised(shopper):
    _, me = shopper
    assert me.get("/v1/profile").json()["line"] is None
    for bad, why in [({"phone": "12345"}, "mobile"), ({"pincode": "41100"}, "pincode"), ({"city": "Shimla"}, "Shimla")]:
        r = me.put("/v1/profile", json=ADDRESS | bad)
        assert r.status_code == 422 and why in r.text
    p = me.put("/v1/profile", json=ADDRESS).json()
    assert (p["phone"], p["city"], p["pincode"], p["source"]) == ("9876543210", "Pune", "411005", "shopper")
    assert "Pune" in p["cities"]


def test_a_pincode_word_is_not_a_colour():
    from app.skills.parse_request.handler import rules_extract

    assert rules_extract("pin 411005, red frames").colors == ["red"]  # "pin" is not "pink"; exact short words count


# ---------------------------------------------------------------- profile and delivery address
from tests.test_api import restore_stock  # noqa: E402,F401  (fixture: puts stock back, drops test orders)


@pytest.fixture
def shopper():
    """A throwaway shopper with no profile yet."""
    uid = f"test-{uuid.uuid4().hex[:8]}"
    yield uid, TestClient(app, headers={"Authorization": f"Bearer {auth.issue(uid, f'{uid}@example.com')}"})
    with connect() as c:
        c.execute("DELETE FROM profiles WHERE user_id = %s", (uid,))
        c.commit()


ADDRESS = {"full_name": "Asha Rao", "phone": "+91 98765 43210", "line": "Flat 4B, 21 FC Road, Shivajinagar",
           "city": "pune", "pincode": "411 005"}


def test_profile_is_validated_and_normalised(shopper):
    _, me = shopper
    assert me.get("/v1/profile").json()["line"] is None
    for bad, why in [({"phone": "12345"}, "mobile"), ({"pincode": "41100"}, "pincode"), ({"city": "Shimla"}, "Shimla")]:
        r = me.put("/v1/profile", json=ADDRESS | bad)
        assert r.status_code == 422 and why in r.text
    p = me.put("/v1/profile", json=ADDRESS).json()
    assert (p["phone"], p["city"], p["pincode"], p["source"]) == ("9876543210", "Pune", "411005", "shopper")
    assert "Pune" in p["cities"]


def _cart_for(me, text):
    evs = [json.loads(line[6:]) for line in me.post("/v1/chat", json={"message": text}).text.splitlines()
           if line.startswith("data: ")]
    return next(e for e in evs if e["type"] == "cart")["options"][0]


def test_an_order_needs_an_address_and_keeps_it(shopper, restore_stock):
    _, me = shopper
    opt = _cart_for(me, "black rectangle frames under Rs 1000")
    key = str(uuid.uuid4())
    r = me.post(f"/v1/cart/{opt['cart_id']}/confirm", json={"idempotency_key": key}).json()
    assert r["status"] == "need_address"

    me.put("/v1/profile", json=ADDRESS)
    eta = me.get(f"/v1/cart/{opt['cart_id']}/eta", params={"city": "Pune"}).json()["eta_days"]
    r = me.post(f"/v1/cart/{opt['cart_id']}/confirm", json={"idempotency_key": key}).json()
    assert r["status"] == "placed", r["message"]
    assert r["delivery"]["eta_days"] == eta and "Asha Rao" in r["message"] and "Pune" in r["message"]
    with connect() as c:
        o = c.execute("SELECT city, delivery_address FROM orders WHERE order_id = %s", (r["order_id"],)).fetchone()
    assert o["city"] == "Pune" and o["delivery_address"]["line"] == ADDRESS["line"]


def test_an_address_that_misses_the_deadline_is_flagged(shopper, restore_stock):
    _, me = shopper
    opt = _cart_for(me, "black rectangle frames under Rs 1000, deliver to Delhi in 2 days")
    with connect() as c:  # the city this frame's warehouse reaches slowest
        far = c.execute("SELECT city, days FROM delivery WHERE warehouse_id = %s ORDER BY days DESC LIMIT 1",
                        (opt["line"]["warehouse_id"],)).fetchone()
    assert far["days"] > 2
    me.put("/v1/profile", json=ADDRESS | {"city": far["city"]})
    r = me.post(f"/v1/cart/{opt['cart_id']}/confirm", json={"idempotency_key": str(uuid.uuid4())}).json()
    assert r["status"] == "late" and far["city"] in r["message"]


def test_a_pincode_word_is_not_a_colour():
    from app.skills.parse_request.handler import rules_extract

    assert rules_extract("pin 411005, red frames").colors == ["red"]  # "pin" is not "pink"; exact short words count


# ---------------------------------------------------------------- profile and delivery address
from tests.test_api import restore_stock  # noqa: E402,F401  (fixture: puts stock back, drops test orders)


@pytest.fixture
def shopper():
    """A throwaway shopper with no profile yet."""
    uid = f"test-{uuid.uuid4().hex[:8]}"
    yield uid, TestClient(app, headers={"Authorization": f"Bearer {auth.issue(uid, f'{uid}@example.com')}"})
    with connect() as c:
        c.execute("DELETE FROM profiles WHERE user_id = %s", (uid,))
        c.commit()


ADDRESS = {"full_name": "Asha Rao", "phone": "+91 98765 43210", "line": "Flat 4B, 21 FC Road, Shivajinagar",
           "city": "pune", "pincode": "411 005"}


def test_profile_is_validated_and_normalised(shopper):
    _, me = shopper
    assert me.get("/v1/profile").json()["line"] is None
    for bad, why in [({"phone": "12345"}, "mobile"), ({"pincode": "41100"}, "pincode"), ({"city": "Shimla"}, "Shimla")]:
        r = me.put("/v1/profile", json=ADDRESS | bad)
        assert r.status_code == 422 and why in r.text
    p = me.put("/v1/profile", json=ADDRESS).json()
    assert (p["phone"], p["city"], p["pincode"], p["source"]) == ("9876543210", "Pune", "411005", "shopper")
    assert "Pune" in p["cities"]


def test_only_details_in_the_message_are_kept():
    from app.skills.parse_request.handler import contact
    from app.skills.parse_request.schema import Extraction

    text = "Deliver to Asha at 21 FC Road Shivajinagar, Pune 411005, call 98765 43210"
    got = contact(Extraction.empty(delivery_name="Asha", delivery_line="21 FC Road Shivajinagar"), text)
    assert got == {"full_name": "Asha", "line": "21 FC Road Shivajinagar", "phone": "9876543210", "pincode": "411005"}
    invented = contact(Extraction.empty(delivery_name="Asha Rao", delivery_line="7 MG Road"), text)
    assert "line" not in invented and "full_name" not in invented  # words not in the message
    assert "pincode" not in contact(Extraction.empty(), "frames under 150000 rupees")  # a number, not a pincode


def test_delivery_details_typed_in_chat_fill_the_profile(shopper):
    uid, me = shopper
    r = me.post("/v1/chat", json={"message": "black rectangle frames under 2000, deliver to Pune, pin 411005, "
                                             "phone 9876543210"})
    assert r.status_code == 200
    p = me.get("/v1/profile").json()
    assert (p["phone"], p["pincode"], p["city"], p["source"]) == ("9876543210", "411005", "Pune", "assistant")
    with connect() as c:  # never in the graph-bound constraints
        row = c.execute("SELECT constraints FROM sessions WHERE user_id = %s", (uid,)).fetchone()
        assert "9876543210" not in json.dumps(row["constraints"])


def _cart_for(me, text):
    evs = [json.loads(line[6:]) for line in me.post("/v1/chat", json={"message": text}).text.splitlines()
           if line.startswith("data: ")]
    return next(e for e in evs if e["type"] == "cart")["options"][0]


def test_an_order_needs_an_address_and_keeps_it(shopper, restore_stock):
    _, me = shopper
    opt = _cart_for(me, "black rectangle frames under Rs 1000")
    key = str(uuid.uuid4())
    r = me.post(f"/v1/cart/{opt['cart_id']}/confirm", json={"idempotency_key": key}).json()
    assert r["status"] == "need_address"

    me.put("/v1/profile", json=ADDRESS)
    eta = me.get(f"/v1/cart/{opt['cart_id']}/eta", params={"city": "Pune"}).json()["eta_days"]
    r = me.post(f"/v1/cart/{opt['cart_id']}/confirm", json={"idempotency_key": key}).json()
    assert r["status"] == "placed", r["message"]
    assert r["delivery"]["eta_days"] == eta and "Asha Rao" in r["message"] and "Pune" in r["message"]
    with connect() as c:
        o = c.execute("SELECT city, delivery_address FROM orders WHERE order_id = %s", (r["order_id"],)).fetchone()
    assert o["city"] == "Pune" and o["delivery_address"]["line"] == ADDRESS["line"]


def test_an_address_that_misses_the_deadline_is_flagged(shopper, restore_stock):
    _, me = shopper
    opt = _cart_for(me, "black rectangle frames under Rs 1000, deliver to Delhi in 2 days")
    with connect() as c:  # the city this frame's warehouse reaches slowest
        far = c.execute("SELECT city, days FROM delivery WHERE warehouse_id = %s ORDER BY days DESC LIMIT 1",
                        (opt["line"]["warehouse_id"],)).fetchone()
    assert far["days"] > 2
    me.put("/v1/profile", json=ADDRESS | {"city": far["city"]})
    r = me.post(f"/v1/cart/{opt['cart_id']}/confirm", json={"idempotency_key": str(uuid.uuid4())}).json()
    assert r["status"] == "late" and far["city"] in r["message"]


def test_a_pincode_word_is_not_a_colour():
    from app.skills.parse_request.handler import rules_extract

    assert rules_extract("pin 411005, red frames").colors == ["red"]  # "pin" is not "pink"; exact short words count
