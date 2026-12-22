import os

import pytest
from dotenv import load_dotenv

load_dotenv()
# Tests never write traces to the shared Langfuse project. Empty, not unset: app.main calls load_dotenv() again,
# and that refills unset keys from .env.
for _k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
    os.environ[_k] = ""
os.environ.setdefault("JWT_SECRET", "test-secret-" + "x" * 32)

VOCAB = {
    "shapes": ["Aviator", "Cat Eye", "Clubmaster", "Geometric", "Oval", "Rectangle", "Round", "Square"],
    "frame_types": ["Full Rim", "Half Rim", "Rimless"],
    "brands": ["John Jacobs", "Lenskart Air", "Vincent Chase", "Vincent Chase Online"],
    "colors": ["Black", "Blue", "Brown", "Gold", "Gray", "Grey", "Matte", "Tortoise", "Transparent", "White"],
    "cities": ["Bengaluru", "Chennai", "Delhi", "Mumbai", "Pune"],
    "offer_ids": ["OFF-10-2500", "OFF-BLUE-FREE", "OFF-EXPIRED", "OFF-VC-300"],
}


@pytest.fixture
def db_vocab(monkeypatch):
    """Fixed catalog vocabulary, so parser tests run without a database."""
    import app.skills.parse_request.handler as h

    monkeypatch.setattr(h, "vocab", lambda: VOCAB)
    return VOCAB


@pytest.fixture
def conn():
    """A real connection to the seeded database, rolled back after the test."""
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL not set")
    from app.db import connect

    with connect() as c:
        yield c
        c.rollback()


@pytest.fixture(autouse=True)
def no_shared_memory(request, monkeypatch):
    """Tests never touch the shared graph memory, except tests marked `real_graph` (they use a throwaway user)."""
    if request.node.get_closest_marker("real_graph"):
        return
    import app.graph as g

    monkeypatch.setattr(g, "read_preferences", lambda key: {"prefers": {}, "avoids": {"shapes": [], "colors": [], "frame_types": []}})
    monkeypatch.setattr(g, "record_turn", lambda **_: None)
    monkeypatch.setattr(g, "record_choice", lambda **_: None)
    monkeypatch.setattr(g, "record_face", lambda **_: None)


@pytest.fixture(autouse=True)
def fresh_rate_limit():
    """Every test starts under the per-minute limit; the suite as a whole sends far more than 30 requests."""
    import sys

    yield
    if "app.main" in sys.modules:
        sys.modules["app.main"]._hits.clear()


@pytest.fixture(autouse=True, scope="session")
def dev_has_an_address():
    """Orders need a delivery address: the shared test shopper "dev" has one."""
    if not os.getenv("DATABASE_URL"):
        return
    from app import profile
    from app.db import connect

    with connect() as c:
        profile.save(c, "dev", {"full_name": "Dev Shopper", "phone": "9876543210", "line": "12 MG Road, Indiranagar",
                                "city": "Bengaluru", "pincode": "560038"}, source="shopper")
        c.commit()
