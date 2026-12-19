"""Accounts end to end: register, log in, use the token, and see only your own conversations."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app import auth, llm
from app.db import connect
from app.main import app

client = TestClient(app)


@pytest.fixture
def no_model(monkeypatch):
    monkeypatch.setattr(llm, "parse", lambda *a, **k: None)  # rules parser: deterministic and free


@pytest.fixture
def email():
    e = f"t-{uuid.uuid4().hex[:8]}@example.com"
    yield e
    with connect() as c:
        c.execute("DELETE FROM users WHERE email = %s", (e,))
        c.commit()


def test_register_then_login(email):
    r = client.post("/v1/auth/register", json={"email": email.upper(), "password": "correct horse"})
    assert r.status_code == 200 and r.json()["user"]["email"] == email
    assert client.post("/v1/auth/register", json={"email": email, "password": "correct horse"}).status_code == 409
    assert client.post("/v1/auth/login", json={"email": email, "password": "wrong pass"}).status_code == 401
    token = client.post("/v1/auth/login", json={"email": email, "password": "correct horse"}).json()["token"]
    assert client.get("/v1/sessions", headers={"Authorization": f"Bearer {token}"}).json() == []


def test_requests_without_a_valid_token_are_refused():
    assert client.get("/v1/sessions").status_code == 401
    assert client.get("/v1/sessions", headers={"Authorization": "Bearer forged.token.here"}).status_code == 401


def test_password_hash_round_trip():
    h = auth.hash_password("s3cret-pass")
    assert auth.check_password("s3cret-pass", h) and not auth.check_password("other", h)


def test_sessions_lists_only_your_conversations(no_model, conn):
    mine = {"Authorization": f"Bearer {auth.issue('U-test-a', 'a@example.com')}"}
    theirs = {"Authorization": f"Bearer {auth.issue('U-test-b', 'b@example.com')}"}
    r = client.post("/v1/chat", json={"message": "black rectangle frames under Rs 1000"}, headers=mine)
    sid = json.loads(r.text.splitlines()[0][6:])["session_id"]
    listed = client.get("/v1/sessions", headers=mine).json()
    assert listed[0]["session_id"] == sid and listed[0]["title"] == "black rectangle frames under Rs 1000"
    assert sid not in [s["session_id"] for s in client.get("/v1/sessions", headers=theirs).json()]
    assert client.get(f"/v1/session/{sid}", headers=theirs).status_code == 404
