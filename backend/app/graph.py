"""Neo4j context graph (semantic memory).

Static: Product -> Brand / Shape / Color / FrameType / SizeBand, Lens -[:COMPATIBLE_WITH {max_abs_sph}]-> FrameType,
Offer -[:APPLIES_TO]-> Brand, Warehouse -[:SHIPS_TO]-> City, Customer -[:HAS_FACE]-> FaceProfile -[:FITS]-> SizeBand (-[:SUITS]-> Shape after a face photo),
Customer -[:HAS_RX]-> Prescription -[:NEEDS]-> Lens, Customer -[:BOUGHT {date}]-> Product.
Dynamic, written every turn: Session -[:FOR]-> Customer, Session -[:HAS_CONSTRAINT]-> Constraint (superseded_by on
change), Session -[:SHOWN | REJECTED {reason} | CHOSE]-> Product, Customer -[:PREFERS {weight} | AVOIDS]-> Color/Shape/
Brand/FrameType across sessions.

Price, stock and ETA are never stored here: they change, and Postgres owns them.
Every call can fail; callers log the fallback and carry on from Postgres alone.
"""

import json
import logging
import os
from functools import cache

import psycopg
from neo4j import Driver, GraphDatabase

from app.config import config, fit_rules
from app.models import Eye, Rx
from app.rules import FACE_SHAPE_SUITS, pick_lens, sizes_for

log = logging.getLogger(__name__)
KINDS = {"color": "Color", "shape": "Shape", "brand": "Brand", "frame_type": "FrameType"}


@cache
def driver() -> Driver:
    t = config()["graph"]["timeout_s"]
    return GraphDatabase.driver(
        os.getenv("NEO4J_URI", "bolt://localhost:7687"),
        auth=(os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD", "")),
        connection_timeout=t, max_transaction_retry_time=t, connection_acquisition_timeout=t)


def _write(query: str, **params) -> list[dict]:
    with driver().session() as s:
        return s.execute_write(lambda tx: [r.data() for r in tx.run(query, **params)])


def _read(query: str, **params) -> list[dict]:
    with driver().session() as s:
        return s.execute_read(lambda tx: [r.data() for r in tx.run(query, **params)])


# ---------------------------------------------------------------- load (make index)
SCHEMA = [f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.{key} IS UNIQUE" for label, key in [
    ("Product", "id"), ("Brand", "name"), ("Shape", "name"), ("Color", "name"), ("FrameType", "name"),
    ("SizeBand", "name"), ("Lens", "id"), ("Warehouse", "id"), ("City", "name"), ("Offer", "id"),
    ("Customer", "id"), ("FaceProfile", "id"), ("Prescription", "id"), ("Session", "id"), ("Constraint", "id")]]


def _batches(rows: list, n: int = 1000):
    for i in range(0, len(rows), n):
        yield rows[i:i + n]


def load(conn: psycopg.Connection) -> dict[str, int]:
    """Rebuild the static graph from Postgres. Session memory (Session, PREFERS, AVOIDS) is cleared too,
    because a new data load can change every product id."""
    _write("MATCH (n) DETACH DELETE n")
    for q in SCHEMA:
        _write(q)
    products = conn.execute("""SELECT product_id, product_name, classification, product_gender, brand_name,
                                      frame_shape, frame_type, frame_size, frame_color FROM catalog""").fetchall()
    for b in _batches([{**p, "colors": (p["frame_color"] or "").split()} for p in products]):
        _write("""
            UNWIND $rows AS r
            MERGE (p:Product {id: r.product_id})
              SET p.name = r.product_name, p.classification = r.classification, p.gender = r.product_gender
            FOREACH (_ IN CASE WHEN r.brand_name IS NULL THEN [] ELSE [1] END |
              MERGE (b:Brand {name: r.brand_name}) MERGE (p)-[:OF_BRAND]->(b))
            FOREACH (_ IN CASE WHEN r.frame_shape IS NULL THEN [] ELSE [1] END |
              MERGE (s:Shape {name: r.frame_shape}) MERGE (p)-[:HAS_SHAPE]->(s))
            FOREACH (_ IN CASE WHEN r.frame_type IS NULL THEN [] ELSE [1] END |
              MERGE (t:FrameType {name: r.frame_type}) MERGE (p)-[:OF_TYPE]->(t))
            FOREACH (_ IN CASE WHEN r.frame_size IS NULL THEN [] ELSE [1] END |
              MERGE (z:SizeBand {name: r.frame_size}) MERGE (p)-[:IN_SIZE]->(z))
            FOREACH (c IN r.colors | MERGE (k:Color {name: c}) MERGE (p)-[:HAS_COLOR]->(k))""", rows=b)

    lenses = conn.execute("""SELECT lens_id, name, price::float AS price, "index"::float AS index, sph_min::float AS sph_min,
                                    sph_max::float AS sph_max, max_cyl::float AS max_cyl, features FROM lenses""").fetchall()
    hp = fit_rules()["high_power_rule"]
    compat = [{"lens_id": l["lens_id"], "frame_type": ft,
               "max_abs_sph": max(abs(l["sph_min"]), abs(l["sph_max"])) if (
                   ft not in hp["avoid_frame_types"] or l["index"] >= hp["unless_lens_index_at_least"])
               else min(hp["abs_sph_over"], max(abs(l["sph_min"]), abs(l["sph_max"])))}
              for l in lenses for ft in ("Full Rim", "Half Rim", "Rimless")]
    _write("UNWIND $rows AS r MERGE (l:Lens {id: r.lens_id}) SET l.name = r.name, l.index = r.index, "
           "l.features = r.features", rows=lenses)
    _write("UNWIND $rows AS r MATCH (l:Lens {id: r.lens_id}) MERGE (t:FrameType {name: r.frame_type}) "
           "MERGE (l)-[c:COMPATIBLE_WITH]->(t) SET c.max_abs_sph = r.max_abs_sph", rows=compat)

    offers = conn.execute("SELECT offer_id, type, brand, text FROM offers").fetchall()
    _write("""UNWIND $rows AS r MERGE (o:Offer {id: r.offer_id}) SET o.type = r.type, o.text = r.text
              WITH o, r WHERE r.brand IS NOT NULL
              MATCH (b:Brand) WHERE toLower(b.name) STARTS WITH toLower(r.brand) MERGE (o)-[:APPLIES_TO]->(b)""",
           rows=offers)
    routes = conn.execute("SELECT warehouse_id, city FROM delivery").fetchall()
    _write("UNWIND $rows AS r MERGE (w:Warehouse {id: r.warehouse_id}) MERGE (c:City {name: r.city}) "
           "MERGE (w)-[:SHIPS_TO]->(c)", rows=routes)

    customers = conn.execute("SELECT * FROM customers").fetchall()
    rows = []
    for c in customers:
        f = lambda v: float(v) if v is not None else 0.0  # noqa: E731
        rx = Rx(right=Eye(sph=f(c["sph_right"]), cyl=f(c["cyl_right"]), axis=c["axis_right"]),
                left=Eye(sph=f(c["sph_left"]), cyl=f(c["cyl_left"]), axis=c["axis_left"]))
        lens = pick_lens(lenses, rx, None, "Full Rim")
        rows.append({"id": c["customer_id"], "gender": c["customer_gender"], "zone": c["zone"],
                     "face": c["face_proportion"], "face_shape": c["face_shape"], "pd_band": c["pd_band"],
                     "sizes": sizes_for(c["face_proportion"], c["pd_band"]), "lens": lens["lens_id"] if lens else None,
                     "rx": json.dumps(rx.model_dump())})
    for b in _batches(rows):
        _write("""
            UNWIND $rows AS r
            MERGE (c:Customer {id: r.id}) SET c.gender = r.gender, c.zone = r.zone
            MERGE (f:FaceProfile {id: r.id}) SET f.proportion = r.face, f.shape = r.face_shape, f.pd_band = r.pd_band
            MERGE (c)-[:HAS_FACE]->(f)
            FOREACH (z IN r.sizes | MERGE (s:SizeBand {name: z}) MERGE (f)-[:FITS]->(s))
            MERGE (x:Prescription {id: r.id}) SET x.rx = r.rx
            MERGE (c)-[:HAS_RX]->(x)
            FOREACH (_ IN CASE WHEN r.lens IS NULL THEN [] ELSE [1] END |
              MERGE (l:Lens {id: r.lens}) MERGE (x)-[:NEEDS]->(l))""", rows=b)
    bought = conn.execute("SELECT customer_id, product_id, purchase_date::text AS d FROM purchases").fetchall()
    for b in _batches(bought, 2000):
        _write("UNWIND $rows AS r MATCH (c:Customer {id: r.customer_id}), (p:Product {id: r.product_id}) "
               "MERGE (c)-[x:BOUGHT]->(p) SET x.date = r.d", rows=b)
    return {"products": len(products), "customers": len(customers), "purchases": len(bought), "lenses": len(lenses)}


# ---------------------------------------------------------------- session memory
PREFERENCES_QUERY = """
        MATCH (c:Customer {id: $id})
        OPTIONAL MATCH (c)-[p:PREFERS]->(n)
        WITH c, collect(CASE WHEN n IS NULL THEN NULL ELSE {kind: labels(n)[0], name: n.name, w: p.weight} END) AS prefs
        OPTIONAL MATCH (c)-[:AVOIDS]->(a)
        WITH c, prefs, collect(CASE WHEN a IS NULL THEN NULL ELSE {kind: labels(a)[0], name: a.name} END) AS avoids
        OPTIONAL MATCH (c)-[:BOUGHT]->(:Product)-[:OF_BRAND|HAS_SHAPE]->(m)
        RETURN prefs, avoids, collect({kind: labels(m)[0], name: m.name}) AS bought"""


def read_preferences(customer_key: str) -> dict:
    """{"prefers": {"color:Black": 1.5, ...}, "avoids": {"shapes": [...], "colors": [...], "frame_types": [...]}}.
    Purchases count as preferences too (brand, shape of what they bought)."""
    rows = _read(PREFERENCES_QUERY, id=customer_key)
    if not rows:
        return {"prefers": {}, "avoids": {"shapes": [], "colors": [], "frame_types": []}}
    r = rows[0]
    kind_key = {v: k for k, v in KINDS.items()}
    prefers: dict[str, float] = {}
    for p in r["prefs"]:
        prefers[f"{kind_key[p['kind']]}:{p['name']}"] = prefers.get(f"{kind_key[p['kind']]}:{p['name']}", 0) + p["w"]
    for b in r["bought"]:
        if b.get("name"):  # history is weaker evidence than something said or chosen in a session
            key = f"{kind_key.get(b['kind'], b['kind'])}:{b['name']}"
            prefers[key] = prefers.get(key, 0) + 0.25
    avoids = {"shapes": [], "colors": [], "frame_types": []}
    for a in r["avoids"]:
        avoids[{"Shape": "shapes", "Color": "colors", "FrameType": "frame_types"}[a["kind"]]].append(a["name"])
    return {"prefers": prefers, "avoids": avoids}


def record_turn(*, session_id: str, customer_key: str, request_id: str, constraints: dict, changed: list[str],
                shown: list[str], outcome: str) -> None:
    """Write this turn: constraints (superseding old values of changed fields), shown and rejected products,
    and the shopper's stated likes/dislikes as cross-session preferences."""
    w = config()["graph"]["prefer_weight_asked"]
    fields = {k: json.dumps(v, sort_keys=True) for k, v in constraints.items()
              if k not in ("injection_flags", "requested_coupons", "unknown_city", "deliver_by") and v not in (None, [], False)}
    _write("""
        MERGE (s:Session {id: $sid}) ON CREATE SET s.created = datetime()
        MERGE (c:Customer {id: $cust}) MERGE (s)-[:FOR]->(c)
        WITH s
        UNWIND keys($fields) AS f
        OPTIONAL MATCH (s)-[:HAS_CONSTRAINT]->(old:Constraint {field: f, active: true})
        WITH s, f, old
        WHERE old IS NULL OR old.value <> $fields[f]
        CREATE (k:Constraint {id: $rid + ':' + f, field: f, value: $fields[f], request_id: $rid, active: true,
                              at: datetime()})
        MERGE (s)-[:HAS_CONSTRAINT]->(k)
        FOREACH (_ IN CASE WHEN old IS NULL THEN [] ELSE [1] END |
          SET old.active = false, old.superseded_by = k.id)""", sid=session_id, cust=customer_key, rid=request_id,
           fields=fields)
    if shown:
        _write("""MATCH (s:Session {id: $sid}) UNWIND $shown AS pid MATCH (p:Product {id: pid})
                  MERGE (s)-[r:SHOWN]->(p) SET r.request_id = $rid""", sid=session_id, shown=shown, rid=request_id)
    if changed:  # what was on screen before the change, and why it was dropped
        _write("""MATCH (s:Session {id: $sid})-[sh:SHOWN]->(p:Product)
                  WHERE sh.request_id <> $rid AND NOT p.id IN $shown AND NOT (s)-[:CHOSE]->(p)
                  MERGE (s)-[r:REJECTED]->(p) SET r.reason = $reason, r.request_id = $rid""",
               sid=session_id, rid=request_id, shown=shown, reason="changed " + ", ".join(changed))
    likes = [("Color", x) for x in constraints.get("colors") or []] + [("Shape", x) for x in constraints.get("shapes") or []] \
        + [("Brand", x) for x in constraints.get("brands") or []]
    dislikes = [("Color", x) for x in constraints.get("avoid_colors") or []] \
        + [("Shape", x) for x in constraints.get("avoid_shapes") or []] \
        + [("FrameType", x) for x in constraints.get("avoid_frame_types") or []]
    dislikes = [d for d in dislikes if d not in likes]  # asked for now beats said no to
    _write("""
        MATCH (c:Customer {id: $cust})
        FOREACH (l IN $likes |
          FOREACH (_ IN CASE WHEN l[0] = 'Color' THEN [1] ELSE [] END | MERGE (n:Color {name: l[1]})
            MERGE (c)-[p:PREFERS]->(n) SET p.weight = coalesce(p.weight, 0) + $w, p.source_session = $sid)
          FOREACH (_ IN CASE WHEN l[0] = 'Shape' THEN [1] ELSE [] END | MERGE (n:Shape {name: l[1]})
            MERGE (c)-[p:PREFERS]->(n) SET p.weight = coalesce(p.weight, 0) + $w, p.source_session = $sid)
          FOREACH (_ IN CASE WHEN l[0] = 'Brand' THEN [1] ELSE [] END | MERGE (n:Brand {name: l[1]})
            MERGE (c)-[p:PREFERS]->(n) SET p.weight = coalesce(p.weight, 0) + $w, p.source_session = $sid))
        FOREACH (d IN $dislikes |
          FOREACH (_ IN CASE WHEN d[0] = 'Color' THEN [1] ELSE [] END | MERGE (n:Color {name: d[1]})
            MERGE (c)-[a:AVOIDS]->(n) SET a.source_session = $sid)
          FOREACH (_ IN CASE WHEN d[0] = 'Shape' THEN [1] ELSE [] END | MERGE (n:Shape {name: d[1]})
            MERGE (c)-[a:AVOIDS]->(n) SET a.source_session = $sid)
          FOREACH (_ IN CASE WHEN d[0] = 'FrameType' THEN [1] ELSE [] END | MERGE (n:FrameType {name: d[1]})
            MERGE (c)-[a:AVOIDS]->(n) SET a.source_session = $sid))
        WITH c
        UNWIND $likes AS l
        MATCH (c)-[a:AVOIDS]->(n {name: l[1]}) WHERE l[0] IN labels(n)
        DELETE a""", cust=customer_key, sid=session_id, likes=likes, dislikes=dislikes, w=w)
    if dislikes:  # the newest word wins: a dislike ends an old like of the same thing, as a like ends a dislike
        _write("""MATCH (c:Customer {id: $cust}) UNWIND $dislikes AS d
                  MATCH (c)-[p:PREFERS]->(n {name: d[1]}) WHERE d[0] IN labels(n)
                  DELETE p""", cust=customer_key, dislikes=dislikes)


def record_choice(*, session_id: str, customer_key: str, product_id: str) -> None:
    """The shopper ordered it: CHOSE, and its brand/shape/colours become stronger preferences (no longer avoided)."""
    _write("""
        MATCH (p:Product {id: $pid})
        MERGE (s:Session {id: $sid}) MERGE (c:Customer {id: $cust}) MERGE (s)-[:FOR]->(c)
        MERGE (s)-[:CHOSE]->(p)
        WITH c, p
        MATCH (p)-[:OF_BRAND|HAS_SHAPE|HAS_COLOR]->(n)
        MERGE (c)-[r:PREFERS]->(n) SET r.weight = coalesce(r.weight, 0) + $w, r.source_session = $sid
        WITH c, n
        OPTIONAL MATCH (c)-[a:AVOIDS]->(n)
        DELETE a""",
           pid=product_id, sid=session_id, cust=customer_key, w=config()["graph"]["prefer_weight_chosen"])


def record_face(*, customer_key: str, proportion: str | None, shape: str | None) -> None:
    """A face photo scan: the shopper's FaceProfile, the frame sizes that fit it and the frame shapes that suit it.
    A part the photo could not judge (None) keeps what the profile already had."""
    _write("""
        MERGE (c:Customer {id: $cust})
        MERGE (f:FaceProfile {id: $cust})
          SET f.proportion = coalesce($proportion, f.proportion), f.shape = coalesce($shape, f.shape),
              f.source = 'photo', f.scanned_at = datetime()
        MERGE (c)-[:HAS_FACE]->(f)""", cust=customer_key, proportion=proportion, shape=shape)
    for rel, label, names in (("FITS", "SizeBand", sizes_for(proportion) if proportion else []),
                              ("SUITS", "Shape", FACE_SHAPE_SUITS.get(shape or "", []))):
        if names:  # the new scan replaces the old links of this kind
            _write(f"""MATCH (f:FaceProfile {{id: $cust}})
                       OPTIONAL MATCH (f)-[old:{rel}]->() DELETE old
                       WITH DISTINCT f UNWIND $names AS n
                       MERGE (x:{label} {{name: n}}) MERGE (f)-[:{rel}]->(x)""", cust=customer_key, names=names)


def customer_key(customer_id: str | None, user_id: str) -> str:
    """A known customer id when the shopper gave one, else the API user (so memory works without an id)."""
    return customer_id or f"user:{user_id}"


# ---------------------------------------------------------------- read for the UI
_USER_GRAPH = [
    # the shopper's sessions: what they asked for, and what they were shown, turned down and ordered
    """MATCH (a:Session)-[r:FOR|HAS_CONSTRAINT|SHOWN|REJECTED|CHOSE]->(b) WHERE a.id IN $sids
       RETURN labels(a)[0] AS al, properties(a) AS a, type(r) AS t, properties(r) AS rp,
              labels(b)[0] AS bl, properties(b) AS b""",
    # what memory knows about them across sessions
    """MATCH (a:Customer)-[r:PREFERS|AVOIDS|HAS_FACE|HAS_RX|BOUGHT]->(b) WHERE a.id IN $cids
       RETURN labels(a)[0] AS al, properties(a) AS a, type(r) AS t, properties(r) AS rp,
              labels(b)[0] AS bl, properties(b) AS b""",
    """MATCH (c:Customer)-[:HAS_FACE|HAS_RX]->(a)-[r:FITS|SUITS|NEEDS]->(b) WHERE c.id IN $cids
       RETURN labels(a)[0] AS al, properties(a) AS a, type(r) AS t, properties(r) AS rp,
              labels(b)[0] AS bl, properties(b) AS b""",
]
_PRODUCT_ATTRS = """MATCH (a:Product)-[r:OF_BRAND|HAS_SHAPE|HAS_COLOR|OF_TYPE]->(b) WHERE a.id IN $pids
       RETURN labels(a)[0] AS al, properties(a) AS a, type(r) AS t, properties(r) AS rp,
              labels(b)[0] AS bl, properties(b) AS b"""


def _plain(props: dict) -> dict:
    return {k: v if isinstance(v, (str, int, float, bool, type(None), list)) else str(v) for k, v in props.items()}


def user_graph(session_ids: list[str], me: str) -> dict:
    """The part of the graph about one shopper: their sessions, memory, and the products and catalog facts those
    touch. Nodes are keyed "<Label>:<id or name>"; a superseded constraint links to the value that replaced it."""
    nodes: dict[str, dict] = {}
    edges: dict[tuple, dict] = {}

    def node(label: str, props: dict) -> str:
        key = f"{label}:{props.get('id') or props.get('name')}"
        nodes.setdefault(key, {"id": key, "kind": label, "props": _plain(props)})
        return key

    def add(rows: list[dict]) -> None:
        for r in rows:
            a, b = node(r["al"], r["a"]), node(r["bl"], r["b"])
            edges.setdefault((a, r["t"], b), {"source": a, "target": b, "type": r["t"], "props": _plain(r["rp"])})

    add(_read(_USER_GRAPH[0], sids=session_ids))
    cids = sorted({me} | {n["props"]["id"] for n in nodes.values() if n["kind"] == "Customer"})
    for q in _USER_GRAPH[1:]:
        add(_read(q, cids=cids))
    add(_read(_PRODUCT_ATTRS, pids=[n["props"]["id"] for n in nodes.values() if n["kind"] == "Product"]))
    by_constraint = {n["props"]["id"]: k for k, n in nodes.items() if n["kind"] == "Constraint"}
    for k, n in list(nodes.items()):
        if n["kind"] == "Constraint" and (new := by_constraint.get(n["props"].get("superseded_by"))):
            edges[(k, "SUPERSEDED_BY", new)] = {"source": k, "target": new, "type": "SUPERSEDED_BY", "props": {}}
    return {"me": f"Customer:{me}", "nodes": list(nodes.values()), "edges": list(edges.values())}
