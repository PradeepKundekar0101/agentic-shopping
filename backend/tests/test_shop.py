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
