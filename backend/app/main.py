import asyncio
import base64
import binascii
import logging
import os
import queue
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import uuid
from collections import defaultdict, deque
from datetime import date
from typing import Annotated, Literal

from dotenv import load_dotenv

load_dotenv()  # before app imports so SDKs see env vars

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, UploadFile  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402
from pydantic import BaseModel, EmailStr, Field, field_validator  # noqa: E402

from app import auth, face, graph, guard, policy, profile, search_index, tracing  # noqa: E402
from app.config import config  # noqa: E402
from app.context import Ctx  # noqa: E402
from app.db import connect, vocab  # noqa: E402
from app.models import Classification, Constraints, Line, Rx  # noqa: E402
from app.orchestrator import Turn  # noqa: E402
from app.skills import invoke, manifest  # noqa: E402
from app.streaming import sse_response  # noqa: E402
from app.verifier import verify  # noqa: E402

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(_: FastAPI):
    # Load the embedding models in the background so the first style query does not pay for it.
    threading.Thread(target=search_index.warm_up, daemon=True).start()
    yield


app = FastAPI(title="Vision Hack - Agentic Shopping API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------- auth + rate limit
def _tokens() -> dict[str, str]:
    # API_TOKENS="token1:user1,token2:user2": service callers (scripts, load tests). Shoppers log in for a JWT.
    pairs = [p.split(":", 1) for p in os.getenv("API_TOKENS", "").split(",") if ":" in p]
    return {t.strip(): u.strip() for t, u in pairs}


_hits: dict[str, deque] = defaultdict(deque)
RATE_LIMIT = int(os.getenv("RATE_LIMIT_PER_MIN", "30"))


def _rate(key: str) -> None:
    # shortcut: in-memory per-process limiter, move to Redis when running more than one API instance
    now, q = time.monotonic(), _hits[key]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        raise HTTPException(429, "Too many requests, slow down")
    q.append(now)


def current_user(authorization: Annotated[str | None, Header()] = None) -> str:
    token = (authorization or "").removeprefix("Bearer ").strip()
    claims = auth.decode(token) if token else None
    user = claims["sub"] if claims else _tokens().get(token) if token else None
    if not user:
        raise HTTPException(401, "Please log in")
    _rate(user)
    return user


User = Annotated[str, Depends(current_user)]


# ---------------------------------------------------------------- health
@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "database": bool(os.getenv("DATABASE_URL")),
        "anthropic": bool(os.getenv("ANTHROPIC_API_KEY")),
        "langfuse": tracing.enabled(),
        "model": config()["models"]["small"],
    }


@app.get("/v1/skills")
def skills():
    return manifest()


# ---------------------------------------------------------------- accounts
class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)


def _session_for(user_id: str, email: str) -> dict:
    return {"token": auth.issue(user_id, email), "user": {"id": user_id, "email": email}}


@app.post("/v1/auth/register")
def register(body: Credentials):
    email = body.email.lower()
    _rate(f"register:{email}")
    user_id = f"U-{uuid.uuid4().hex[:12]}"
    with connect() as conn:
        row = conn.execute("INSERT INTO users (user_id, email, password_hash) VALUES (%s, %s, %s) "
                           "ON CONFLICT (email) DO NOTHING RETURNING user_id",
                           (user_id, email, auth.hash_password(body.password))).fetchone()
        conn.commit()
    if not row:
        raise HTTPException(409, "An account with this email already exists")
    return _session_for(user_id, email)


@app.post("/v1/auth/login")
def login(body: Credentials):
    email = body.email.lower()
    _rate(f"login:{email}")
    with connect() as conn:
        row = conn.execute("SELECT user_id, password_hash FROM users WHERE email = %s", (email,)).fetchone()
    if not row or not auth.check_password(body.password, row["password_hash"]):
        raise HTTPException(401, "Wrong email or password")
    return _session_for(row["user_id"], email)


# ---------------------------------------------------------------- chat
MAX_TURN_IMAGE_CHARS = 400_000  # a 640 px JPEG is about 60 KB; base64 adds a third


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=10_000)
    session_id: str | None = Field(None, max_length=64)
    ask_face: bool = False  # the chat UI asks about the shopper's face before recommending
    product_id: str | None = Field(None, max_length=64)  # "Add to cart" in the shop: a cart for this frame only
    # The face photo with its mesh, drawn in the browser: shown in the chat and kept with the turn.
    image: str | None = Field(None, max_length=MAX_TURN_IMAGE_CHARS)

    @field_validator("image")
    @classmethod
    def _jpeg_data_url(cls, v: str | None) -> str | None:
        if v is None:
            return v
        head, _, data = v.partition(",")
        try:
            ok = head == "data:image/jpeg;base64" and _image_type(base64.b64decode(data, validate=True)) == "image/jpeg"
        except binascii.Error:
            ok = False
        if not ok:
            raise ValueError("image must be a JPEG data URL")
        return v


@app.post("/v1/chat")
def chat(body: ChatIn, user: User):
    """Streams the agent's steps, then a cart / no_cart / clarify event, as Server-Sent Events."""
    turn = Turn(body.message, body.session_id, user, ask_face=body.ask_face, product_id=body.product_id,
                image=body.image)
    return sse_response(_in_one_thread(turn))


MAX_PHOTO_BYTES = 5 * 1024 * 1024


def _image_type(data: bytes) -> str | None:
    """The media type from the file's own bytes; the browser's content type is not trusted."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@app.post("/v1/face")
def face_photo(photo: UploadFile, user: User):
    """Reads face width and shape from a photo and returns the chat message to send. The photo is not stored."""
    data = photo.file.read(MAX_PHOTO_BYTES + 1)
    if len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "That photo is too large. Please use one under 5 MB.")
    media_type = _image_type(data)
    if media_type is None:
        raise HTTPException(415, "Please use a JPEG, PNG or WebP photo.")
    request_id = f"R-{uuid.uuid4().hex[:12]}"
    with connect() as conn, tracing.trace("face_photo", session_id=None, user_id=user, request_id=request_id, tags=["face"],
                                          input={"bytes": len(data), "type": media_type}):
        ctx = Ctx(conn=conn, today=date.today(), request_id=request_id, session_id="", user_id=user)
        reading = face.read(ctx, media_type, data)
    if reading is None:
        raise HTTPException(503, "I couldn't read the photo right now. Please pick your face shape instead.")
    if reading.faces != 1:
        raise HTTPException(422, "I couldn't find a face in that photo." if reading.faces == 0 else
                            "I see more than one face. Please use a photo with just you in it.")
    text = face.message(reading)
    if text is None:
        raise HTTPException(422, "I couldn't judge your face shape. Try a front-facing photo in good light.")
    try:  # the scan joins the shopper's memory; the chat works without it
        graph.record_face(customer_key=graph.customer_key(None, user), proportion=face.proportion(reading),
                          shape=face.shape(reading))
    except Exception as e:
        log.warning("graph face write failed: %s", e)
    return {"face_width": reading.face_width, "face_shape": reading.face_shape, "message": text}


async def _in_one_thread(events) -> AsyncIterator[dict]:
    """Run a sync event generator start to finish on ONE worker thread. Tracing keeps the current span in
    context variables, which do not follow a generator that resumes on a different pool thread each step."""
    q: queue.Queue = queue.Queue()
    done = object()

    def pump():
        try:
            for ev in events:
                q.put(ev)
        except Exception as e:  # surfaced to the client by sse_response
            q.put(e)
        finally:
            q.put(done)

    threading.Thread(target=pump, daemon=True).start()
    while (item := await asyncio.to_thread(q.get)) is not done:
        if isinstance(item, Exception):
            raise item
        yield item


@app.get("/v1/sessions")
def sessions(user: User):
    """The user's conversations, newest first, titled by their first message."""
    with connect() as conn:
        return conn.execute(
            """SELECT s.session_id, first.text AS title, coalesce(last.at, s.created_at) AS updated_at
               FROM sessions s
               JOIN LATERAL (SELECT text FROM turns t WHERE t.session_id = s.session_id ORDER BY id LIMIT 1) first ON true
               LEFT JOIN LATERAL (SELECT max(created_at) AS at FROM turns t WHERE t.session_id = s.session_id) last ON true
               WHERE s.user_id = %s ORDER BY updated_at DESC LIMIT 200""", (user,)).fetchall()


@app.get("/v1/session/{session_id}")
def session(session_id: str, user: User):
    with connect() as conn:
        s = conn.execute("SELECT * FROM sessions WHERE session_id = %s AND user_id = %s", (session_id, user)).fetchone()
        if not s:
            raise HTTPException(404, "No such session")
        turns = conn.execute("SELECT request_id, text, outcome, result, latency_ms, cost_inr, created_at FROM turns "
                             "WHERE session_id = %s ORDER BY id", (session_id,)).fetchall()
    return {**s, "turns": turns}


class FiltersIn(BaseModel):
    """The shop's filter bar: the same fields the assistant fills from chat, so both always agree."""

    classification: Classification | None = None
    shapes: list[str] = Field([], max_length=20)
    colors: list[str] = Field([], max_length=20)
    frame_types: list[str] = Field([], max_length=10)
    gender: Literal["Men", "Women"] | None = None
    max_total: float | None = Field(None, gt=0, le=1_000_000)


@app.put("/v1/session/{session_id}/filters")
def set_filters(session_id: Annotated[str, Path(pattern=r"^S-[0-9a-f]{12}$")], body: FiltersIn, user: User):
    """Overwrite the session's look and budget filters; everything else the assistant learned stays."""
    v = vocab()  # the chat may have saved any catalog word, so check against all of them, not just the bar's
    for field in ("shapes", "colors", "frame_types"):
        known = {x.lower() for x in v[field]}
        if bad := [x for x in getattr(body, field) if x.lower() not in known]:
            raise HTTPException(422, f"Unknown {field}: {', '.join(bad)}")
    with connect() as conn:
        row = conn.execute("SELECT user_id, constraints FROM sessions WHERE session_id = %s", (session_id,)).fetchone()
        if row and row["user_id"] != user:
            raise HTTPException(404, "No such session")
        c = Constraints.model_validate(row["constraints"]) if row and row["constraints"] else Constraints()
        c = c.model_copy(update=body.model_dump())
        conn.execute(
            """INSERT INTO sessions (session_id, user_id, constraints) VALUES (%s, %s, %s)
               ON CONFLICT (session_id) DO UPDATE SET constraints = EXCLUDED.constraints, updated_at = now()""",
            (session_id, user, Jsonb(c.model_dump(mode="json"))))
        conn.commit()
    return c.model_dump(mode="json")


# shortcut: colour words minus finish words, from today's vocabulary; curate in the data if the list grows noisy
_FINISHES = {"dark", "light", "matte", "shiny", "demi", "milky"}


def filter_options() -> dict[str, list[str]]:
    v = vocab()
    colors = {c.title(): None for c in v["colors"] if c.lower() not in _FINISHES}  # "BLACK" and "Black" are one
    return {"shapes": v["shapes"], "frame_types": v["frame_types"], "colors": sorted(colors)}


@app.get("/v1/graph")
def knowledge_graph(user: User, session_id: str | None = None):
    """What the context graph knows about this shopper, for the Knowledge graph view. One conversation, or all."""
    with connect() as conn:
        rows = conn.execute("SELECT session_id FROM sessions WHERE user_id = %s AND (%s::text IS NULL OR session_id = %s) "
                            "ORDER BY updated_at DESC LIMIT 50", (user, session_id, session_id)).fetchall()
    try:
        return graph.user_graph([r["session_id"] for r in rows], graph.customer_key(None, user))
    except Exception as e:  # memory is optional everywhere else too; say so instead of a blank 500
        log.warning("graph read failed: %s", e)
        raise HTTPException(503, "The knowledge graph is unavailable right now") from e


# ---------------------------------------------------------------- product details
@app.get("/v1/products/{product_id}")
def product(product_id: str, user: User):
    """Everything the catalog knows about one frame, for the details drawer. Price and stock live on the cart."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM catalog WHERE product_id = %s", (product_id,)).fetchone()
    if not row:
        raise HTTPException(404, "No such product")
    return row


# ---------------------------------------------------------------- profile (delivery address)
class ProfileIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=80)
    phone: str = Field(max_length=20)
    line: str = Field(min_length=5, max_length=200)
    city: str = Field(max_length=60)
    pincode: str = Field(max_length=10)


def _profile_out(conn, user: str) -> dict:
    email = conn.execute("SELECT email FROM users WHERE user_id = %s", (user,)).fetchone()
    return profile.get(conn, user) | {"email": email["email"] if email else None, "cities": vocab()["cities"]}


@app.get("/v1/profile")
def get_profile(user: User):
    with connect() as conn:
        return _profile_out(conn, user)


@app.put("/v1/profile")
def put_profile(body: ProfileIn, user: User):
    fields = {"full_name": body.full_name.strip(), "line": body.line.strip(), "phone": profile.phone(body.phone),
              "pincode": profile.pincode(body.pincode), "city": profile.city(body.city)}
    if not fields["phone"]:
        raise HTTPException(422, "Enter a 10-digit mobile number.")
    if not fields["pincode"]:
        raise HTTPException(422, "Enter a 6-digit pincode.")
    if not fields["city"]:
        raise HTTPException(422, f"We don't deliver to {body.city.strip()} yet.")
    with connect() as conn:
        profile.save(conn, user, fields, source="shopper")
        conn.commit()
        return _profile_out(conn, user)


# ---------------------------------------------------------------- confirm (HITL for T2)
class ConfirmIn(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=200)
    # The shopper saw the guard model's warning and chose to order anyway. Code policy still has to pass.
    accept_warning: bool = False


def _cart_line(conn, cart_id: str) -> Line | None:
    r = conn.execute(
        """SELECT ci.*, c.offer_id, c.discount::float AS discount, c.total::float AS total, p.product_name, p.brand_name,
                  p.frame_shape, p.frame_type, p.frame_color, p.frame_size, p.image_url, l.name AS lens_name
             FROM cart_items ci JOIN carts c USING (cart_id) JOIN catalog p USING (product_id)
             LEFT JOIN lenses l USING (lens_id) WHERE ci.cart_id = %s""", (cart_id,)).fetchone()
    if not r:
        return None
    return Line(product_id=r["product_id"], product_name=r["product_name"], brand_name=r["brand_name"],
                frame_shape=r["frame_shape"], frame_type=r["frame_type"], frame_color=r["frame_color"],
                frame_size=r["frame_size"], image_url=r["image_url"], frame_price=float(r["frame_price"]),
                lens_id=r["lens_id"], lens_name=r["lens_name"], lens_price=float(r["lens_price"]),
                warehouse_id=r["warehouse_id"], eta_days=r["eta_days"], offer_id=r["offer_id"],
                discount=r["discount"], total=r["total"])


def _next_best(conn, cart_id: str, today: date) -> dict | None:
    """The next option from the same request that still passes the gate on fresh data."""
    rows = conn.execute(
        """SELECT o.cart_id, o.constraints FROM carts o JOIN carts c ON c.request_id = o.request_id
            WHERE c.cart_id = %s AND o.cart_id <> c.cart_id AND o.status = 'open' ORDER BY o.created_at""",
        (cart_id,)).fetchall()
    for r in rows:
        line = _cart_line(conn, r["cart_id"])
        state = r["constraints"]
        rx = Rx.model_validate(state["rx"]) if state.get("rx") else None
        if line and verify(conn, Constraints.model_validate(state["constraints"]), state.get("sizes") or [], rx,
                           line, today).passed:
            return {"cart_id": r["cart_id"], "line": line.model_dump(mode="json")}
    return None


def _remember_choice(conn, cart_id: str, session_id: str, user: str) -> None:
    """Best-effort: the order is already placed in Postgres; the graph only learns the preference."""
    try:
        row = conn.execute("""SELECT ci.product_id, c.constraints->'constraints'->>'customer_id' AS customer_id
                                FROM cart_items ci JOIN carts c USING (cart_id) WHERE cart_id = %s""",
                           (cart_id,)).fetchone()
        graph.record_choice(session_id=session_id, customer_key=graph.customer_key(row["customer_id"], user),
                            product_id=row["product_id"])
    except Exception:
        log.warning("could not record the choice in the graph", exc_info=True)


@app.post("/v1/cart/{cart_id}/confirm")
def confirm(cart_id: str, body: ConfirmIn, user: User):
    today = date.today()
    request_id = f"R-{uuid.uuid4().hex[:12]}"
    with connect() as conn:
        cart = conn.execute("SELECT session_id, user_id FROM carts WHERE cart_id = %s", (cart_id,)).fetchone()
        if not cart or cart["user_id"] != user:
            raise HTTPException(404, "No such cart")
        done = conn.execute("SELECT order_id FROM orders WHERE idempotency_key = %s AND cart_id = %s",
                            (body.idempotency_key, cart_id)).fetchone()
        if done:  # retry or double click: same answer, nothing placed twice
            return {"status": "already_placed", "order_id": done["order_id"], "message": "Order already placed.",
                    "policy": None}
        ctx = Ctx(conn=conn, today=today, request_id=request_id, session_id=cart["session_id"], user_id=user)
        with tracing.trace("confirm_order", session_id=cart["session_id"], user_id=user, request_id=request_id,
                           tags=["confirm"], input={"cart_id": cart_id}) as root:
            with tracing.span("policy_engine", as_type="guardrail", input={"cart_id": cart_id}) as s:
                d = policy.check_order(conn, cart_id, user, body.idempotency_key, today)
                s.update(output=d.model_dump())
            policy.audit(conn, session_id=cart["session_id"], user_id=user, request_id=request_id,
                         actor="policy_engine", action="reserve_and_order", d=d, extra={"cart_id": cart_id})
            root.score_trace(name="guard_decision", value=d.decision, data_type="CATEGORICAL")
            pol = d.model_dump()
            if d.decision == "escalate":
                rid = policy.send_to_review(conn, session_id=cart["session_id"], user_id=user, request_id=request_id,
                                            action={"action": "reserve_and_order", "cart_id": cart_id}, d=d)
                conn.execute("UPDATE carts SET status = 'review' WHERE cart_id = %s", (cart_id,))
                conn.commit()
                return {"status": "review", "message": f"Sent to a human for review (#{rid}): {d.reason}.",
                        "policy": pol}
            if d.decision == "block" and not d.out_of_stock:
                conn.commit()
                return {"status": "blocked", "message": f"Not placed: {d.reason}.", "policy": pol}
            if d.decision == "allow":
                # Layer 2: the independent guard model. Policy and guard must both allow.
                verdict, seen = guard.review(ctx, cart_id)
                d = d.model_copy(update={"checks": [*d.checks, policy.Check(
                    check="guard_model", passed=verdict.decision == "allow", detail=verdict.reason)]})
                pol = d.model_dump()
                if verdict.decision != "allow":
                    d = d.model_copy(update={"decision": verdict.decision,
                                             "tier": "T3" if verdict.decision == "escalate" else "T2",
                                             "reason": f"guard model: {verdict.reason}"})
                    pol = d.model_dump()
                policy.audit(conn, session_id=cart["session_id"], user_id=user, request_id=request_id,
                             actor="guard_model", action="reserve_and_order", d=d,
                             extra={"cart_id": cart_id, "verdict": verdict.model_dump(), "saw": seen})
                root.score_trace(name="guard_model", value=verdict.decision, data_type="CATEGORICAL")
                if verdict.decision == "escalate":
                    rid = policy.send_to_review(conn, session_id=cart["session_id"], user_id=user,
                                                request_id=request_id,
                                                action={"action": "reserve_and_order", "cart_id": cart_id}, d=d)
                    conn.execute("UPDATE carts SET status = 'review' WHERE cart_id = %s", (cart_id,))
                    conn.commit()
                    return {"status": "review", "policy": pol,
                            "message": f"Sent to a human for review (#{rid}): {verdict.reason}"}
                if verdict.decision == "block":
                    if not body.accept_warning:  # a judgment call, not a rule: the shopper decides, once warned
                        conn.commit()
                        return {"status": "warning", "policy": pol,
                                "message": verdict.shopper_note or "This may not match what you asked for."}
                    policy.audit(conn, session_id=cart["session_id"], user_id=user, request_id=request_id,
                                 actor="shopper", action="reserve_and_order",
                                 d=d.model_copy(update={"decision": "allow", "reason": "shopper ordered despite the "
                                                        f"guard model's warning: {verdict.reason}"}),
                                 extra={"cart_id": cart_id, "accepted_warning": verdict.model_dump()})
                ctx.grants.add(("reserve_and_order", cart_id))
                out = invoke("reserve_and_order", ctx, cart_id=cart_id, idempotency_key=body.idempotency_key)
                root.update(output=out.model_dump())
                if out.status == "placed":
                    _remember_choice(conn, cart_id, cart["session_id"], user)
                if out.status in ("placed", "already_placed"):
                    return {"status": out.status, "order_id": out.order_id, "policy": pol,
                            "message": f"Order {out.order_id} placed, cash on delivery."}
                if out.status == "not_open":
                    return {"status": "blocked", "message": "This cart is no longer open.", "policy": pol}
            conn.commit()
            nxt = _next_best(conn, cart_id, today)
            return {"status": "out_of_stock", "policy": pol, "next_best": nxt,
                    "message": "Just sold out." + (" Here is the next best option that still passes every rule."
                                                   if nxt else " No other option from this search is still available.")}


# ---------------------------------------------------------------- review queue (T3, human)
@app.get("/v1/review-queue")
def review_queue(user: User):
    with connect() as conn:
        return conn.execute("SELECT id, tier, action, reasons, status, request_id, created_at FROM review_queue "
                            "ORDER BY status = 'pending' DESC, id DESC LIMIT 50").fetchall()


class DecideIn(BaseModel):
    decision: Literal["approve", "reject"]


@app.post("/v1/review-queue/{item_id}/decide")
def decide(item_id: int, body: DecideIn, user: User):
    with connect() as conn:
        item = conn.execute("SELECT * FROM review_queue WHERE id = %s FOR UPDATE", (item_id,)).fetchone()
        if not item or item["status"] != "pending":
            raise HTTPException(404, "No pending review item")
        status = "approved" if body.decision == "approve" else "rejected"
        conn.execute("UPDATE review_queue SET status = %s, decided_by = %s, decided_at = now() WHERE id = %s",
                     (status, user, item_id))
        conn.execute("""INSERT INTO audit_log (session_id, user_id, request_id, actor, action, tier, decision, detail)
                        VALUES (%s, %s, %s, 'human', %s, %s, %s, %s)""",
                     (item["session_id"], user, item["request_id"], item["action"].get("action", "unknown"),
                      item["tier"], "allow" if status == "approved" else "block", Jsonb({"review_id": item_id})))
        result = {"status": status}
        cart_id = item["action"].get("cart_id")
        if status == "approved" and cart_id:
            conn.execute("UPDATE carts SET status = 'open' WHERE cart_id = %s AND status = 'review'", (cart_id,))
            ctx = Ctx(conn=conn, today=date.today(), request_id=item["request_id"] or "", session_id=item["session_id"] or "",
                      user_id=item["user_id"] or "")
            ctx.grants.add(("reserve_and_order", cart_id))  # a human approved this exact cart
            out = invoke("reserve_and_order", ctx, cart_id=cart_id, idempotency_key=f"review-{item_id}-{cart_id}")
            result["order"] = out.model_dump()
        conn.commit()
        return result


# ---------------------------------------------------------------- feedback + traces
class FeedbackIn(BaseModel):
    request_id: str
    value: Literal[1, -1]
    comment: str | None = Field(None, max_length=2000)


@app.post("/v1/feedback")
def feedback(body: FeedbackIn, user: User):
    with connect() as conn:
        t = conn.execute("SELECT text, constraints, result FROM turns WHERE request_id = %s AND user_id = %s",
                         (body.request_id, user)).fetchone()
        if not t:
            raise HTTPException(404, "No such request")
        trace_id = (t["result"] or {}).get("trace_id")
        if trace_id and tracing.enabled():
            from langfuse import get_client

            get_client().create_score(trace_id=trace_id, name="user_feedback", value=float(body.value),
                                      comment=body.comment)
            tracing.flush()
        if body.value == -1:  # closed loop: a thumbs down becomes an eval candidate
            conn.execute("INSERT INTO eval_candidates (request_id, text, constraints, reason, detail) "
                         "VALUES (%s, %s, %s, 'thumbs_down', %s)",
                         (body.request_id, t["text"], Jsonb(t["constraints"]), Jsonb({"comment": body.comment})))
        conn.commit()
    return {"ok": True}


@app.get("/v1/traces/{request_id}")
def trace_link(request_id: str, user: User):
    with connect() as conn:
        t = conn.execute("SELECT result FROM turns WHERE request_id = %s AND user_id = %s",
                         (request_id, user)).fetchone()
    if not t:
        raise HTTPException(404, "No such request")
    trace_id = (t["result"] or {}).get("trace_id")
    return {"request_id": request_id, "trace_id": trace_id, "trace_url": tracing.trace_url(trace_id)}


# ---------------------------------------------------------------- traces dashboard (read from Langfuse)
def _langfuse_on() -> None:
    if not tracing.enabled():
        raise HTTPException(503, "Tracing is off: set LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY")


@app.get("/v1/observability/traces")
def observability_traces(user: User, session_id: str | None = None, limit: int = Query(25, ge=1, le=100)):
    _langfuse_on()
    try:
        return {"traces": tracing.list_traces(user, session_id=session_id, limit=limit)}
    except Exception as e:
        log.warning("langfuse list failed: %s", e)
        raise HTTPException(502, "Could not reach Langfuse") from e


@app.get("/v1/observability/traces/{trace_id}")
def observability_trace(trace_id: str, user: User):
    _langfuse_on()
    try:
        trace = tracing.get_trace(trace_id, user)
    except Exception as e:
        log.warning("langfuse get failed: %s", e)
        raise HTTPException(502, "Could not reach Langfuse") from e
    if not trace:  # missing, still ingesting, or someone else's: the same answer for all three
        raise HTTPException(404, "No such trace")
    return trace


# ---------------------------------------------------------------- catalog (the shop grid the chat filters)
@app.get("/v1/catalog")
def catalog(user: User, session_id: str | None = None, limit: int = Query(24, ge=1, le=60),
            offset: int = Query(0, ge=0)):
    """Products matching the conversation's current filters, the same SQL filters the agent searches with.
    Style words rank (Qdrant hybrid), never filter. No session, or one not yet saved: the whole catalog."""
    from app.skills.search_catalog.handler import COLUMNS, where
    from app.skills.size_fit.handler import run as size_fit
    from app.skills.size_fit.schema import Input as SizeIn

    c = Constraints()
    with connect() as conn:
        if session_id:
            row = conn.execute("SELECT constraints FROM sessions WHERE session_id = %s AND user_id = %s",
                               (session_id, user)).fetchone()
            if row and row["constraints"]:
                c = Constraints.model_validate(row["constraints"])
        # shortcut: sizes from the face words only; a known customer's measured face is applied by the agent
        sizes = size_fit(SizeIn(face_text=c.face), None).sizes if c.face else []
        w, args = where(c, sizes)
        if c.max_total:
            w, args = w + " AND lenskart_price <= %s", [*args, c.max_total]
        rows = conn.execute(f"SELECT {COLUMNS} FROM catalog WHERE {w} ORDER BY lenskart_price, product_id",
                            args).fetchall()
    ranked_by = None
    if c.style_query and rows:
        try:
            rank = search_index.rank(c.style_query)
            rows.sort(key=lambda p: rank.get(p["product_id"], len(rank)))
            ranked_by = c.style_query
        except Exception as e:  # ranking is a nicety; the filtered list stands without it
            log.warning("catalog ranking unavailable: %s", e)
    return {"total": len(rows), "products": rows[offset:offset + limit], "ranked_by": ranked_by,
            "sizes": sizes, "constraints": c.model_dump(mode="json"), "options": filter_options()}
