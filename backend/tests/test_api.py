import json

from fastapi.testclient import TestClient

from app import agent
from app.main import app

client = TestClient(app)
PNG = b"\x89PNG\r\n\x1a\nfake"


def events(r) -> list[dict]:
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]


def fake_stream(monkeypatch):
    seen = {}

    async def stream(content):
        seen["content"] = content
        yield "Hel"
        yield "lo"

    monkeypatch.setattr(agent, "stream", stream)
    return seen


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_chat_streams_tokens(monkeypatch):
    seen = fake_stream(monkeypatch)
    r = client.post("/api/chat", data={"message": "hi"})
    assert r.headers["content-type"].startswith("text/event-stream")
    assert events(r) == [
        {"type": "token", "text": "Hel"},
        {"type": "token", "text": "lo"},
        {"type": "done"},
    ]
    assert seen["content"] == "hi"


def test_chat_sends_images_as_content_blocks(monkeypatch):
    seen = fake_stream(monkeypatch)
    r = client.post(
        "/api/chat", data={"message": "what is this?"}, files=[("images", ("a.png", PNG, "image/png"))]
    )
    assert r.status_code == 200
    image, text = seen["content"]
    assert image["source"]["media_type"] == "image/png"
    assert text == {"type": "text", "text": "what is this?"}


def test_chat_rejects_bad_images(monkeypatch):
    fake_stream(monkeypatch)
    pdf = client.post("/api/chat", data={"message": "x"}, files=[("images", ("a.pdf", b"%PDF", "application/pdf"))])
    assert pdf.status_code == 415
    big = client.post(
        "/api/chat", data={"message": "x"}, files=[("images", ("a.png", b"0" * (5 * 1024 * 1024 + 1), "image/png"))]
    )
    assert big.status_code == 413
    many = client.post("/api/chat", data={"message": "x"}, files=[("images", ("a.png", PNG, "image/png"))] * 5)
    assert many.status_code == 413


def test_stream_error_becomes_event(monkeypatch):
    async def boom(content):
        yield "partial"
        raise RuntimeError("no key")

    monkeypatch.setattr(agent, "stream", boom)
    r = client.post("/api/chat", data={"message": "hi"}, headers={"Origin": "http://localhost:3000"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert events(r)[1:] == [{"type": "error", "message": "no key"}, {"type": "done"}]


def test_chat_rejects_empty():
    assert client.post("/api/chat", data={"message": ""}).status_code == 422
