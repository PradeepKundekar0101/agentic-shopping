"""Qdrant hybrid search over product documents: BM25 sparse (SKU, brand, model, colour words) + dense
(style words like "nerdy", "pastel", "see-through"), fused with RRF.

It only RANKS. Hard filters stay in SQL, and price/stock/ETA are never read from here.
Embeddings run locally with fastembed (models download once into the fastembed cache).
"""

import logging
import os
import uuid
from functools import cache

import psycopg
from qdrant_client import QdrantClient, models

from app.config import config

log = logging.getLogger(__name__)
NAMESPACE = uuid.UUID("6f1c1d1e-5d7e-4a43-9a5c-6d1f2e3a4b5c")


def _cfg() -> dict:
    return config()["search"]


@cache
def client() -> QdrantClient:
    return QdrantClient(url=os.getenv("QDRANT_URL", "http://localhost:6333"), timeout=_cfg()["timeout_s"])


def doc_text(p: dict) -> str:
    """One product as text. Everything a shopper might type, nothing that changes (no price, no stock)."""
    parts = [p["product_name"], p.get("brand_name"), p.get("collection_group"), p.get("model_name"),
             f"{p.get('frame_color') or ''} {p.get('frame_shape') or ''} {p.get('frame_type') or ''}",
             f"{p.get('frame_material') or ''} frame, {p.get('temple_material') or ''} temples",
             f"{p.get('classification')} for {p.get('product_gender')}", f"size {p.get('frame_size') or 'unknown'}"]
    return ". ".join(x.strip() for x in parts if x and x.strip())


def _point_id(product_id: str) -> str:
    return str(uuid.uuid5(NAMESPACE, product_id))


def build(conn: psycopg.Connection, batch: int = 64) -> int:
    """Recreate the collection from the catalog. Run after every seed (make index)."""
    cfg, c = _cfg(), client()
    name = cfg["collection"]
    if c.collection_exists(name):
        c.delete_collection(name)
    c.create_collection(
        name,
        vectors_config={"dense": models.VectorParams(size=cfg["dense_size"], distance=models.Distance.COSINE)},
        sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)},
    )
    rows = conn.execute("SELECT * FROM catalog ORDER BY product_id").fetchall()
    for i in range(0, len(rows), batch):
        c.upsert(name, points=[
            models.PointStruct(
                id=_point_id(p["product_id"]),
                vector={"dense": models.Document(text=doc_text(p), model=cfg["dense_model"]),
                        "bm25": models.Document(text=doc_text(p), model=cfg["sparse_model"])},
                payload={"product_id": p["product_id"]},
            ) for p in rows[i:i + batch]])
    return len(rows)


def rank(query: str, limit: int = 1000) -> dict[str, int]:
    """product_id -> rank (0 = most relevant). Raises on any Qdrant problem; callers fall back to SQL order."""
    cfg = _cfg()
    res = client().query_points(
        cfg["collection"],
        prefetch=[
            models.Prefetch(query=models.Document(text=query, model=cfg["sparse_model"]), using="bm25", limit=limit),
            models.Prefetch(query=models.Document(text=query, model=cfg["dense_model"]), using="dense", limit=limit),
        ],
        query=models.FusionQuery(fusion=models.Fusion.RRF), limit=limit, with_payload=["product_id"])
    return {p.payload["product_id"]: i for i, p in enumerate(res.points)}


def warm_up() -> None:
    """Load the embedding models once at startup so the first shopper does not wait for them."""
    try:
        rank("warm up", limit=1)
    except Exception:
        log.warning("qdrant warm-up failed; search falls back to SQL order until it is up", exc_info=True)
