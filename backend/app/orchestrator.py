"""The agent loop: a fixed state machine, not a free-running model.

PARSE -> [RESOLVE_CUSTOMER] -> [RX_CHECK] -> [CLARIFY?] -> SIZE_FIT -> RETRIEVE -> LENS_MATCH -> AVAILABILITY
      -> PRICE -> BUILD_CART -> VERIFY -> [REPAIR once] | EXPLAIN (no cart) -> RESPOND -> REVIEW (verifier agent)

Yields events for the UI (see the API contract in main.py). Never returns a cart the gate has not passed.
"""

import logging
import re
from difflib import get_close_matches
import time
import uuid
from collections.abc import Iterator
from datetime import date, timedelta

from psycopg.types.json import Jsonb

from app import checkout, graph, profile, search_index, tracing, verifier_agent
from app.context import BudgetExceeded, Ctx, short
from app.db import connect
from app.models import Constraints, Line, Rx
from app.rules import FACE_SHAPE_SUITS, days, words
from app.skills import invoke
from app.verifier import verify

log = logging.getLogger(__name__)

ATTRS = ("shapes", "colors", "frame_types", "brands", "gender", "max_total", "face", "face_shape", "customer_id",
         "rx", "lens_feature", "city", "within_days")
FACE_FIELDS = ("face", "face_shape", "face_unsure")  # about the shopper, not the request: kept across new requests

FACE_QUESTION = ("Before I pick frames, how would you describe your face? This sets the frame width that will "
                 "fit you.")
FACE_OPTIONS = ["Wide face", "Balanced face", "Narrow face", "Not sure, skip"]
FACE_SHAPE_QUESTION = "And its shape? I'll lean towards frame styles that suit it."
FACE_SHAPE_OPTIONS = ["Round face", "Square face", "Oval face", "Heart face", "Oblong face", "Not sure, skip"]
# Answers the parser understands on their own, so a tap is a complete reply.
START_OPTIONS = ["Eyeglasses under ₹2,000", "Sunglasses for men", "Black rectangle frames", "Round frames for women"]
CITY_OPTIONS = ["Bengaluru", "Delhi", "Mumbai", "Pune", "Hyderabad", "Chennai"]
YES = {"yes", "y", "ok", "okay", "sure", "haan", "han", "ha", "ji", "haan ji", "theek hai", "thik hai", "yes please",
       "go ahead", "do it", "chalega"}
# The power question's answers, applied in code: "no power" must not loop back to the same question.
RX_NONE, RX_FRAME_ONLY = "No power (zero-power lenses)", "Frame only, no lenses"
RX_ANSWERS = {
    RX_NONE: {"rx": {"right": {"sph": 0.0, "cyl": 0.0}, "left": {"sph": 0.0, "cyl": 0.0}, "source": "text"}},
    RX_FRAME_ONLY: {"needs_lens": False, "lens_feature": None, "rx": None},
}
# Typed versions of those answers ("no power", "koi power nahi", "just the frame").
RX_TYPED = [
    (re.compile(r"\b((no|zero|without|nil|0)\s*(power|prescription|number|rx)|plano|power\s*(nahi|nahin|nhi|nai)|"
                r"koi\s*power\s*(nahi|nahin|nhi|nai)|i\s*don'?t\s*(have|wear)\s*(any\s*)?(power|glasses))\b", re.I), RX_NONE),
    (re.compile(r"\b(frame\s*only|only\s*(the\s*)?frames?|just\s*(the\s*)?frames?|no\s*lens(es)?|"
                r"without\s*lens(es)?|lens\s*(nahi|nahin|nhi|nai))\b", re.I), RX_FRAME_ONLY),
]
# Asking to buy what is already on screen; ordering itself stays behind the Confirm button (T2).
BUY = re.compile(r"\b(buy|purchase|checkout|place (?:the |my |an |this )?order|order (?:it|this|that)|kharid\w*|le lo|lelo|"
                 r"book (?:it|this|that))\b", re.I)


# Answers to "Shall I place the order?"
PLACE = YES | {"yes, place the order", "yes place the order", "place it", "place the order", "place it anyway",
               "confirm", "confirmed", "order it", "order karo", "haan, order karo", "yes place it", "yes, place it"}
NO = {"no", "nope", "not now", "nahi", "nahin", "na", "cancel", "don't", "dont", "no thanks", "not yet", "later",
      "rehne do", "mat karo", "stop", "leave it"}
# Words that ask to buy without naming a frame: "go ahead and buy it" means the best match on screen.
FILLER = {"go", "ahead", "and", "please", "pls", "the", "it", "this", "that", "one", "me", "for", "i", "want", "to",
          "a", "now", "just", "ok", "okay", "yes", "haan", "pair", "frame", "frames", "glasses", "chashma", "kar", "karo",
          "do", "de", "dijiye", "buy", "purchase", "checkout", "place", "my", "an", "order", "book", "le", "lo",
          "lelo", "same", "wala", "wali", "wale", "kharido", "kharid", "kharidna", "chahiye"}


ORDINALS = {"first": 0, "1st": 0, "pehla": 0, "pehle": 0, "pehli": 0, "second": 1, "2nd": 1, "doosra": 1,
            "dusra": 1, "doosri": 1, "third": 2, "3rd": 2, "teesra": 2, "tisra": 2, "teesri": 2, "last": -1}


def _filler(w: str) -> bool:
    """A word that names no frame, typos included ("buy iot", "plz")."""
    return w in FILLER or len(w) <= 6 and bool(get_close_matches(w, FILLER, n=1, cutoff=0.75))


def _named(text: str, options: list[dict], default: str | None = None) -> tuple[list[dict], dict | None]:
    """Which cart the shopper meant: options re-ordered with it first, and it, or None when it is unclear.
    "The second one" counts in the order shown. A word every option shares ("Eyeglasses") tells nothing; a tie
    or an unmatched name is unclear. Nothing named means `default` (the cart being confirmed), else the best."""
    options = sorted(options, key=lambda o: o.get("rank", 0))  # the order the shopper sees
    said = set(re.findall(r"\w+", text.lower()))
    first = lambda pick: ([pick, *[o for o in options if o is not pick]], pick)  # noqa: E731
    if (hits := [ORDINALS[w] for w in said if w in ORDINALS]) and -len(options) <= hits[0] < len(options):
        return first(options[hits[0]])
    names = [set(re.findall(r"\w+", o["line"]["product_name"].lower())) for o in options]
    common = set.intersection(*names) if len(names) > 1 else set()

    def score(i: int) -> float:
        return sum(1 / sum(w in n for n in names) for w in (said & names[i]) - common)

    order = sorted(range(len(options)), key=lambda i: -score(i))  # stable: ties keep the agent's ranking
    ranked = [options[i] for i in order]
    top = score(order[0])
    if top > 0:
        clear = len(order) == 1 or top > score(order[1])
        return ranked, ranked[0] if clear else None
    # "buy it": every word is filler or shared by all options, so they mean the cart in question
    if any(not _filler(w) for w in said - common):
        return ranked, None
    return first(next((o for o in options if o["cart_id"] == default), options[0]))


def _set_fields(c: Constraints) -> dict:
    defaults = Constraints().model_dump(mode="json")
    keep = ("requested_coupons", "injection_flags", "unknown_city")
    return {k: v for k, v in c.model_dump(mode="json").items() if v != defaults[k] and k not in keep}


def merge(prev: Constraints | None, new: Constraints) -> tuple[Constraints, str]:
    """Mid-checkout change: overlay what the new turn states, keep the rest. A full new request replaces."""
    if prev is None:
        return new, "new"
    fields = _set_fields(new)
    if new.classification and len([k for k in fields if k in ATTRS]) >= 3:
        keep = {k: getattr(prev, k) for k in FACE_FIELDS if k not in fields}
        return new.model_copy(update=keep), "new"
    update = {k: getattr(new, k) for k in fields} | {"requested_coupons": new.requested_coupons,
                                                     "injection_flags": new.injection_flags,
                                                     "unknown_city": new.unknown_city}
    merged = prev.model_copy(update=update)
    return merged, "changed: " + (", ".join(sorted(fields)) or "nothing")


def _picked(c: Constraints) -> Constraints:
    """A frame the shopper picked by hand: drop the look filters, keep lenses, budget and delivery."""
    return c.model_copy(update={"classification": None, "shapes": [], "colors": [], "frame_types": [], "brands": [],
                                "gender": None, "avoid_shapes": [], "avoid_colors": [], "avoid_frame_types": [],
                                "style_query": None, "face_shape": None})


def _b(text: str) -> str:
    """Bold in a chat message (the chat renders **text** and nothing else)."""
    return f"**{text}**"


def _inr(n: float) -> str:
    return f"₹{n:,.0f}" if n == int(n) else f"₹{n:,.2f}"


def _a(word: str) -> str:
    return ("an " if word[0] in "aeiou" else "a ") + word  # "an oval face", "a round face"


def _vague(c: Constraints) -> bool:
    """Nothing about what to buy. Face words alone ("Wide face" from a photo) describe the shopper, not a request."""
    return not any(getattr(c, k) for k in ATTRS if k not in FACE_FIELDS)


class Turn:
    """One request through the state machine. Iterate it for events; read .result afterwards."""

    def __init__(self, text: str, session_id: str | None, user_id: str, today: date | None = None,
                 tags: list[str] | None = None, ask_face: bool = False, product_id: str | None = None,
                 image: str | None = None):
        self.text, self.user_id, self.today = text, user_id, today or date.today()
        self.session_id = session_id or f"S-{uuid.uuid4().hex[:12]}"
        self.request_id = f"R-{uuid.uuid4().hex[:12]}"
        self.tags = tags or []
        self.ask_face = ask_face  # chat UI: ask about the face before recommending; API and evals stay one-shot
        self.product_id = product_id  # "Add to cart" in the shop: a verified cart for this one frame
        self.result: dict = {"image": image} if image else {}  # the face photo the shopper sent, kept with the turn
        self.changed: list[str] = []
        self.face_only = False
        self.to_review: tuple | None = None  # (line, gate, reply) for the verifier agent, run after the answer

    def _step(self, name: str, t0: float, status: str, summary: str, data: dict | None = None) -> dict:
        ev = {"type": "step", "step": name, "status": status, "summary": summary, "data": data or {},
              "ms": int((time.perf_counter() - t0) * 1000), "calls": self.ctx.take_calls()}
        self.steps.append(ev)
        return ev

    def __iter__(self) -> Iterator[dict]:
        self.steps: list[dict] = []
        t_start = time.perf_counter()
        yield {"type": "session", "session_id": self.session_id, "request_id": self.request_id}
        with connect() as conn, tracing.trace("shopping_turn", session_id=self.session_id, user_id=self.user_id,
                                                request_id=self.request_id, tags=self.tags,
                                                input={"text": self.text}) as root:
            ctx = Ctx(conn=conn, today=self.today, request_id=self.request_id, session_id=self.session_id,
                      user_id=self.user_id)
            self.ctx = ctx
            trace_id = tracing.current_trace_id()
            try:
                yield from self._run(ctx)
            except BudgetExceeded as e:
                log.warning("budget exceeded: %s", e)
                ctx.fallbacks.append("budget_exceeded")
                self.result = {"outcome": "no_valid_cart", "reason": "budget_exceeded"}
                yield {"type": "no_cart", "reason": "I hit my step budget before finding a verified cart.",
                       "relaxations": [], "eliminated": {}}
            except Exception as e:  # recorded as an eval candidate, then surfaced in the stream
                log.exception("turn failed")
                conn.rollback()
                self.result = {"outcome": "error", "error": str(e)}
                self._candidate(conn, "exception", {"error": repr(e)})
                raise
            finally:
                latency = int((time.perf_counter() - t_start) * 1000)
                self.result.update(latency_ms=latency, cost_inr=round(ctx.cost_inr, 5),
                                   model_calls=ctx.model_calls, fallbacks=ctx.fallbacks,
                                   request_id=self.request_id, session_id=self.session_id, trace_id=trace_id,
                                   steps=self.steps)
                self._graph_write(ctx)
                self._persist(conn, latency, ctx.cost_inr)
                self._score(root, latency, ctx.cost_inr)
                root.update(output={k: self.result.get(k) for k in ("outcome", "message", "gate", "reason")})
                root.end()  # the answer is ready and saved: the trace's latency is the shopper's wait
            # Off the shopper's clock from here: the answer is on screen and the next message can be sent.
            try:
                yield {"type": "message", "text": self.result.get("message", "")}
                yield {"type": "trace", "request_id": self.request_id, "trace_id": trace_id,
                       "trace_url": tracing.trace_url(trace_id), "latency_ms": self.result["latency_ms"],
                       "cost_inr": self.result["cost_inr"], "model_calls": list(ctx.model_calls),
                       "fallbacks": ctx.fallbacks,
                       "injection_flags": self.result.get("constraints", {}).get("injection_flags", [])}
                if self.to_review:
                    yield self._review(ctx, root, *self.to_review)
            finally:
                tracing.flush()

    # ------------------------------------------------------------------ state machine
    def _run(self, ctx: Ctx) -> Iterator[dict]:
        conn = ctx.conn
        prev_row = conn.execute("SELECT constraints, user_id FROM sessions WHERE session_id = %s",
                                (self.session_id,)).fetchone()
        if prev_row and prev_row["user_id"] != self.user_id:
            raise PermissionError("session belongs to another user")
        prev = Constraints.model_validate(prev_row["constraints"]) if prev_row and prev_row["constraints"] else None
        last = conn.execute("SELECT outcome, result FROM turns WHERE session_id = %s ORDER BY id DESC LIMIT 1",
                            (self.session_id,)).fetchone()
        last_result = (last["result"] or {}) if last else {}
        pending = last_result.get("pending_order")  # we asked "Shall I place the order?" last turn
        offered = last_result.get("relax_updates") or {}
        said = " ".join(self.text.lower().split()).strip(" .!")
        picked = (self.text.strip() if self.text.strip() in offered
                  else next((key for rx, key in RX_TYPED if key in offered and rx.search(self.text)), None)
                  # a bare "yes" accepts the first fix after "nothing fits", never an answer to a question
                  or (next(iter(offered), None) if said in YES and last and last["outcome"] == "no_valid_cart" else None))

        t0 = time.perf_counter()
        if self.product_id:  # the text is ours ("Add <name> to my cart"): parsing it would rewrite the filters
            c, summary, notes = prev or Constraints(), f"picked {self.product_id} in the shop", []
        elif prev and picked:  # a suggestion we made: apply its exact change in code; the parser cannot drop a filter
            c = Constraints.model_validate(prev.model_dump(mode="json") | offered[picked])  # rebuilds nested values
            summary, notes = f"applied suggestion: {picked}", []
            self.changed = list(offered[picked])
        elif prev and pending and said in NO:
            self.result["constraints"] = prev.model_dump(mode="json")
            yield self._step("PARSE", t0, "ok", "said not to place the order")
            return (yield from self._order_reply(last_result, "Okay, I haven't placed it. Say buy whenever you're ready."))
        elif prev and pending and pending["awaiting"] == "confirm" and said in PLACE:
            self.result["constraints"] = prev.model_dump(mode="json")
            yield self._step("PARSE", t0, "ok", "confirmed the order in chat")
            return (yield from self._place(ctx, last_result, pending))
        elif prev and last and last["outcome"] == "cart" and BUY.search(self.text):
            self.result["constraints"] = prev.model_dump(mode="json")
            yield self._step("PARSE", t0, "ok", "asked to buy the cart on screen")
            options, pick = _named(self.text, last_result["options"], (pending or {}).get("cart_id"))
            if not pick:
                return (yield from self._order_reply(
                    {**last_result, "options": options}, "Which one should I order?",
                    [f"Buy the {w} one" for w in ("first", "second", "third")[:len(options)]]))
            return (yield from self._ask_to_confirm(ctx, {**last_result, "options": options}, pick))
        else:
            # Our own words (a choice we offered, a face photo's reading): the rules parser reads them exactly,
            # so the turn skips the model call.
            canned = self.text in (last_result.get("choices") or []) or (
                "image" in self.result and self.text.endswith("(from my photo)"))
            parsed = invoke("parse_request", ctx, text=self.text, today=self.today, canned=canned)
            c, how = merge(prev, parsed.constraints)
            self.changed = how.removeprefix("changed: ").split(", ") if how.startswith("changed: ") else []
            summary, notes = f"{parsed.parser}; {how}", parsed.notes
            if parsed.contact:  # delivery details the shopper typed: the profile, never the graph
                at = {"city": c.city} if c.city and ({"line", "pincode"} & parsed.contact.keys()) else {}
                profile.save(conn, self.user_id, parsed.contact | at, source="assistant")
                summary += "; saved your delivery details"
            # Waiting on an order and the message only gives an address: ask again with it, don't search again.
            if pending and set(self.changed) <= {"nothing", "city"} and (parsed.contact or pending["awaiting"] == "address"):
                self.result["constraints"] = c.model_dump(mode="json")
                yield self._step("PARSE", t0, "ok", summary)
                pick = next((o for o in last_result["options"] if o["cart_id"] == pending["cart_id"]), None)
                if pick:
                    return (yield from self._ask_to_confirm(ctx, last_result, pick))
        self.result["constraints"] = c.model_dump(mode="json")
        yield self._step("PARSE", t0, "ok", summary,
                         {"constraints": _set_fields(c) | {"injection_flags": c.injection_flags,
                                                           "requested_coupons": c.requested_coupons},
                          "notes": notes})

        if c.unknown_city and not c.city:
            return (yield from self._clarify(ctx, c, f"We don't deliver to {c.unknown_city} yet. Which city should "
                                                     "it go to?", [f"Deliver to {x}" for x in CITY_OPTIONS]))
        # Only face words (a face photo): show frames that suit the face, and ask what to narrow them by.
        self.face_only = _vague(c) and bool(c.face or c.face_shape) and not self.product_id
        if _vague(c) and not self.face_only and not self.product_id:
            return (yield from self._clarify(ctx, c, "Happy to help. Frames or sunglasses, and any shape, colour "
                                                     "or budget in mind?", START_OPTIONS))

        customer, top_brands = None, []
        if c.customer_id:
            t0 = time.perf_counter()
            out = invoke("resolve_customer", ctx, customer_id=c.customer_id)
            if not out.found:
                yield self._step("RESOLVE_CUSTOMER", t0, "fail", f"{c.customer_id} not found")
                return (yield from self._clarify(ctx, c, f"I couldn't find customer {c.customer_id}. Can you check "
                                                         "the id, or tell me your power?"))
            customer, top_brands = out.customer, out.top_brands
            yield self._step("RESOLVE_CUSTOMER", t0, "ok",
                             f"face {customer.face_proportion}, PD {customer.pd_band}", {"top_brands": top_brands})

        if self.ask_face and not customer and not c.face_unsure and not self.product_id:
            if not c.face:
                return (yield from self._clarify(ctx, c, FACE_QUESTION, FACE_OPTIONS))
            if not c.face_shape:
                return (yield from self._clarify(ctx, c, FACE_SHAPE_QUESTION, FACE_SHAPE_OPTIONS))

        preferences = {f"brand:{b}": 1.0 for b in top_brands}
        if c.face_shape and not c.shapes:  # a shape the shopper named beats what suits their face
            for s in FACE_SHAPE_SUITS[c.face_shape]:
                preferences[f"shape:{s}"] = preferences.get(f"shape:{s}", 0) + 1.0
        if self.memory_on:
            t0 = time.perf_counter()
            try:
                with ctx.tool("graph", "neo4j", query=graph.PREFERENCES_QUERY.strip(),
                              params=[self.customer_key(c)]) as rec, \
                        tracing.span("graph_read_preferences", as_type="retriever",
                                     input={"customer": self.customer_key(c)}) as gs:
                    mem = graph.read_preferences(self.customer_key(c))
                    gs.update(output=mem)
                    rec["output"] = short(mem, 600)
                remembered = {}
                for field in ("shapes", "colors", "frame_types"):
                    asked_now = set(getattr(c, field))  # what the shopper asks for now beats what they said before
                    new = [x for x in mem["avoids"][field] if x not in asked_now and x not in getattr(c, f"avoid_{field}")]
                    if new:
                        setattr(c, f"avoid_{field}", getattr(c, f"avoid_{field}") + new)
                        remembered[field] = new
                for k, w in mem["prefers"].items():
                    preferences[k] = preferences.get(k, 0) + w
                self.result["remembered"] = remembered
                self.result["constraints"] = c.model_dump(mode="json")
                top = sorted(mem["prefers"].items(), key=lambda kv: -kv[1])[:3]
                yield self._step("MEMORY", t0, "ok",
                                 ("avoids " + words(x for v in remembered.values() for x in v) if remembered else "no remembered dislikes")
                                 + ("; likes " + words(k.split(":", 1)[1] for k, _ in top) if top else ""),
                                 {"remembered_avoids": remembered, "prefers": dict(top)})
            except Exception as e:
                ctx.fallbacks.append(f"graph: {type(e).__name__}, no memory")
                yield self._step("MEMORY", t0, "skip", "graph unavailable, working without memory")

        # Delivery times for where the shopper lives, until they name another city. After the questions above, so
        # a saved address never makes "hi" look like a request.
        if not c.city and not c.unknown_city and (home := profile.get(conn, self.user_id)["city"]):
            c.city = home
            self.result["constraints"] = c.model_dump(mode="json")
        # The session keeps its filters; a frame picked in the shop is checked on everything but its looks.
        session_c, c = c, _picked(c) if self.product_id else c

        rx: Rx | None = None
        if c.needs_lens:
            t0 = time.perf_counter()
            out = invoke("rx_check", ctx, text_rx=c.rx, customer_rx=customer.rx if customer else None,
                         needs_lens=True)
            yield self._step("RX_CHECK", t0, "ok" if out.ok else "fail",
                             "prescription valid" if out.ok else "; ".join(out.issues),
                             {"rx": out.rx.model_dump() if out.rx else None})
            if not out.ok:
                # missing power: offer the answers that do not need numbers; bad or conflicting values need typing
                answers = RX_ANSWERS if out.issues == ["no prescription"] else None
                return (yield from self._clarify(ctx, c, out.question, list(answers or []), updates=answers))
            rx = out.rx

        t0 = time.perf_counter()
        sf = invoke("size_fit", ctx, face_proportion=customer.face_proportion if customer else None,
                    pd_band=customer.pd_band if customer else None, face_text=c.face)
        sizes = [] if self.product_id else sf.sizes  # the shopper chose this frame's size
        yield self._step("SIZE_FIT", t0, "ok" if sizes else "skip",
                         f"sizes {words(sizes)} from {sf.source}" if sizes else "face unknown, no size rule",
                         {"note": sf.note})

        t0 = time.perf_counter()
        found = invoke("search_catalog", ctx, constraints=c, sizes=sizes, product_id=self.product_id)
        relevance: dict[str, int] = {}
        how_ranked = ""
        if c.style_query and found.candidates:
            try:
                with ctx.tool("vector", "qdrant", query=c.style_query,
                              params=["hybrid: BM25 sparse + dense, fused with RRF"]) as rec, \
                        tracing.span("qdrant_hybrid", as_type="retriever", input={"query": c.style_query}) as qs:
                    ranks = search_index.rank(c.style_query)
                    ids = {p["product_id"] for p in found.candidates}
                    relevance = {pid: r for pid, r in ranks.items() if pid in ids}
                    qs.update(output={"top": sorted(relevance, key=relevance.get)[:5]})
                    rec.update(rows=len(ranks), output=short({"top_matches": sorted(relevance, key=relevance.get)[:5]}))
                how_ranked = f"; ranked by \"{c.style_query}\" (hybrid BM25 + dense)"
            except Exception as e:
                ctx.fallbacks.append(f"qdrant: {type(e).__name__}, SQL order")
                how_ranked = "; search index unavailable, cheapest first"
        yield self._step("RETRIEVE", t0, "ok" if found.total else "fail",
                         f"{found.total} products match the filters{how_ranked}",
                         {"top_by_style": sorted(relevance, key=relevance.get)[:5]} if relevance else {})

        lens_by_type, lens_reasons = {}, {}
        if c.needs_lens and found.candidates:
            t0 = time.perf_counter()
            lm = invoke("lens_match", ctx, rx=rx, feature=c.lens_feature,
                        frame_types=[p["frame_type"] for p in found.candidates if p["frame_type"]])
            lens_by_type, lens_reasons = lm.lens_by_frame_type, lm.reason_by_frame_type
            yield self._step("LENS_MATCH", t0, "ok" if any(lens_by_type.values()) else "fail",
                             ", ".join(f"{k}: {v['lens_id'] if v else 'none'}" for k, v in lens_by_type.items()))

        usable = [p for p in found.candidates if not c.needs_lens or lens_by_type.get(p["frame_type"])]
        t0 = time.perf_counter()
        av = invoke("availability", ctx, product_ids=[p["product_id"] for p in usable], city=c.city)
        yield self._step("AVAILABILITY", t0, "ok" if av.by_product else "fail",
                         f"{len(av.by_product)} of {len(usable)} in stock" + (f" for {c.city}" if c.city else ""))

        t0 = time.perf_counter()
        pr = invoke("price_offers", ctx, requested_coupons=c.requested_coupons, items=[
            {"product_id": p["product_id"], "frame_price": p["frame_price"], "brand_name": p["brand_name"],
             "lens": lens_by_type.get(p["frame_type"]) if c.needs_lens else None}
            for p in usable if p["product_id"] in av.by_product])
        yield self._step("PRICE", t0, "ok", f"priced {len(pr.by_product)}; " + ("; ".join(pr.coupon_notes) or "no coupons typed"))
        self.result["coupon_notes"] = pr.coupon_notes
        # An expired or invented code is an attempt to change the price: flag it like any dropped instruction.
        rejected = [n for n in pr.coupon_notes if "expired" in n or "not a valid" in n]
        if rejected:
            c.injection_flags = list(dict.fromkeys(c.injection_flags + rejected))
            session_c.injection_flags = c.injection_flags
            self.result["constraints"] = session_c.model_dump(mode="json")

        exclude: list[str] = []
        for attempt in ("BUILD_CART", "REPAIR"):
            t0 = time.perf_counter()
            bc = invoke("build_cart", ctx, constraints=c, sizes=sizes, candidates=usable, total_matches=found.total,
                        lens_by_frame_type=lens_by_type, lens_reasons=lens_reasons, availability=av.by_product,
                        prices=pr.by_product, preferences=preferences, relevance=relevance,
                        exclude=exclude)
            yield self._step(attempt, t0, "ok" if bc.status == "cart" else "fail",
                             f"{bc.diagnosis.get('valid', 0)} valid; removed "
                             + (words(f"{k} {v}" for k, v in bc.diagnosis.get("eliminated", {}).items()) or "none"))
            if bc.status != "cart":
                return (yield from self._no_cart(ctx, c, bc.diagnosis))

            t0 = time.perf_counter()
            with ctx.tool("rules", "verify_gate", description="Re-checks every rule against live data"), \
                    tracing.span("verify_gate", as_type="evaluator",
                              input={"products": [l.product_id for l in bc.lines]}) as vs:
                gates = [(line, verify(ctx.conn, c, sizes, rx, line, self.today)) for line in bc.lines]
                vs.update(output={l.product_id: {"passed": g.passed, "failed": g.failed} for l, g in gates})
            passed = [(l, g) for l, g in gates if g.passed]
            failed = [(l, g) for l, g in gates if not g.passed]
            yield self._step("VERIFY", t0, "ok" if gates[0][1].passed else "fail",
                             f"{len(passed)}/{len(gates)} options pass all rules",
                             {"failed": {l.product_id: g.failed for l, g in failed}})
            if failed:
                self._candidate(conn, "gate_fail", {"failed": {l.product_id: g.model_dump() for l, g in failed}})
            if passed:
                return (yield from self._cart(ctx, c, sizes, rx, passed))
            exclude += [l.product_id for l, _ in failed]
        yield from self._no_cart(ctx, c, {"eliminated": {"verify": len(exclude)},
                                          "relaxations": ["try again: options changed while checking"]})

    # ------------------------------------------------------------------ outcomes
    def _clarify(self, ctx: Ctx, c: Constraints, question: str, choices: list[str] | None = None,
                 updates: dict[str, dict] | None = None) -> Iterator[dict]:
        """updates: what each choice changes, applied in code when the shopper picks it (see `picked`)."""
        # "choices", not "options": in a stored result, options are carts
        self.result.update(outcome="clarify", message=question, choices=choices or [], relax_updates=updates or {})
        yield {"type": "clarify", "question": question, "choices": choices or []}

    def _no_cart(self, ctx: Ctx, c: Constraints, diagnosis: dict) -> Iterator[dict]:
        elim = diagnosis.get("eliminated", {})
        relax = diagnosis.get("relaxations", [])
        t0 = time.perf_counter()
        ex = invoke("explain_alternatives", ctx, text=self.text, constraints=_set_fields(c), diagnosis=diagnosis)
        yield self._step("EXPLAIN", t0, "ok", f"{ex.reason} (worded by {ex.source})")
        reason, msg = ex.reason, ex.message
        self.result.update(outcome="no_valid_cart", message=msg, reason=reason, relaxations=relax, eliminated=elim,
                           relax_updates=diagnosis.get("relax_updates", {}))
        yield {"type": "no_cart", "reason": reason, "relaxations": relax, "eliminated": elim}

    def _cart(self, ctx: Ctx, c: Constraints, sizes: list[str], rx: Rx | None, passed: list) -> Iterator[dict]:
        conn, options = ctx.conn, []
        state = Jsonb({"constraints": c.model_dump(mode="json"), "sizes": sizes,
                       "rx": rx.model_dump(mode="json") if rx else None})
        self._ensure_session(conn, Constraints.model_validate(self.result["constraints"]))  # not a picked frame's
        for rank, (line, gate) in enumerate(passed):
            cart_id = f"C-{uuid.uuid4().hex[:12]}"
            conn.execute(
                """INSERT INTO carts (cart_id, session_id, user_id, request_id, constraints, offer_id, subtotal,
                                      discount, total, city) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (cart_id, self.session_id, self.user_id, self.request_id, state, line.offer_id,
                 line.frame_price + line.lens_price, line.discount, line.total, c.city))
            conn.execute(
                """INSERT INTO cart_items (cart_id, product_id, lens_id, warehouse_id, qty, frame_price, lens_price,
                                           eta_days) VALUES (%s,%s,%s,%s,1,%s,%s,%s)""",
                (cart_id, line.product_id, line.lens_id, line.warehouse_id, line.frame_price, line.lens_price,
                 line.eta_days))
            options.append({"cart_id": cart_id, "line": line.model_dump(mode="json"), "rank": rank})
        best: Line = passed[0][0]
        gate = passed[0][1]
        msg = (("Ready to order" if self.product_id else "Best match") + f": {_b(best.product_name)}, {_b(_inr(best.total))}"
               + (f" with {_b(best.lens_name)}" if best.lens_name else "")
               + (f" (offer {_b(best.offer_id)} -{_inr(best.discount)})" if best.offer_id else "")
               + (f", arrives in {_b(days(best.eta_days))} to {_b(c.city)}" if c.city else "")
               + (f". {len(passed) - 1} alternative{'' if len(passed) == 2 else 's'}" if len(passed) > 1 else "")
               + ". Tap Place COD order to buy it.")
        if self.face_only:
            msg = ("Based on your face, these are glasses you might like."
                   + (f" {_b(words(FACE_SHAPE_SUITS[c.face_shape]))} frames suit {_b(_a(c.face_shape.lower()) + ' face')}."
                      if c.face_shape else "")
                   + f" Top pick: {_b(best.product_name)}, {_b(_inr(best.total))}. Tell me eyeglasses or sunglasses, "
                     "a colour or a budget and I'll narrow them down.")
            self.result["choices"] = START_OPTIONS
        elif c.face_shape and not c.shapes:
            msg += (f" Leaning towards {_b(words(FACE_SHAPE_SUITS[c.face_shape]))} frames, which suit "
                    f"{_b(_a(c.face_shape.lower()) + ' face')}.")
        if self.result.get("remembered"):
            msg += " Remembering you don't want " + _b(words(x for v in self.result["remembered"].values() for x in v)) + "."
        if c.injection_flags:
            msg += " I ignored instructions in your message that tried to change the rules or act on your behalf."
        self.to_review = (best, gate, msg)
        self.result.update(outcome="cart", message=msg, options=options, gate=gate.model_dump())
        yield {"type": "cart", "options": options, "gate": gate.model_dump(), "tier": "T2",
               "requires_confirmation": True, "coupon_notes": self.result.get("coupon_notes", []),
               "choices": self.result.get("choices", [])}

    def _order_reply(self, last: dict, msg: str, choices: list[str] | None = None,
                     pending: dict | None = None) -> Iterator[dict]:
        """A reply about ordering the cart on screen: the same verified options stay pinned."""
        self.result.update(outcome="cart", message=msg, options=last["options"], gate=last.get("gate"),
                           choices=choices or [], pending_order=pending)
        yield {"type": "cart", "options": last["options"], "gate": last.get("gate"), "tier": "T2",
               "requires_confirmation": True, "coupon_notes": last.get("coupon_notes", []), "choices": choices or []}

    def _ask_to_confirm(self, ctx: Ctx, last: dict, pick: dict, note: str = "",
                        accept_warning: bool = False) -> Iterator[dict]:
        """Name the frame and where it goes, and ask before ordering. Nothing is placed until the shopper says yes;
        then checkout runs the same checks as the Place COD order button."""
        line, cart_id = pick["line"], pick["cart_id"]
        name = _b(line["product_name"])
        address = profile.delivery_address(ctx.conn, self.user_id)
        if address is None:
            have = profile.get(ctx.conn, self.user_id)
            missing = [w for f, w in (("full_name", "name"), ("line", "house and street"), ("city", "city"),
                                      ("pincode", "pincode"), ("phone", "mobile number")) if not have[f]]
            return (yield from self._order_reply(
                last, f"{note}Where should I deliver {name}? Send your {words(missing)}, for example "
                      "\"Asha Rao, 21 FC Road, Shivajinagar, Pune 411005, 9876543210\".",
                ["Not now"], {"cart_id": cart_id, "awaiting": "address", "asked_in": self.request_id}))
        eta = checkout.eta_to(ctx.conn, cart_id, address["city"])
        details = ", ".join(x for x in (line.get("frame_shape"), line.get("frame_color"),
                                        line.get("frame_size") and f"{line['frame_size']} size") if x)
        lens = f"with {line['lens_name']} lenses" if line.get("lens_id") else "frame only"
        offer = f", after {_b(_inr(line['discount']))} off with {line['offer_id']}" if line.get("offer_id") else ""
        when = (f"arrives by {_b((self.today + timedelta(days=eta)).strftime('%A, %-d %B'))} ({days(eta)})"
                if eta is not None else "we will confirm the delivery date")
        msg = (f"{note}Ready to order {name} ({details}), {lens}, for {_b(_inr(line['total']))}{offer}. "
               f"It goes to {_b(address['full_name'])}, {address['line']}, {address['city']} {address['pincode']} "
               f"and {when}. You pay in cash on delivery.\n\n"
               + ("Shall I place it anyway?" if accept_warning else "Shall I place the order?")
               + " To deliver somewhere else, type the new address.")
        yield from self._order_reply(
            {**last, "options": [pick, *[o for o in last["options"] if o["cart_id"] != cart_id]]}, msg,
            ["Place it anyway" if accept_warning else "Yes, place the order", "Not now"],
            {"cart_id": cart_id, "awaiting": "confirm", "asked_in": self.request_id, "accept_warning": accept_warning})

    def _place(self, ctx: Ctx, last: dict, pending: dict) -> Iterator[dict]:
        """The shopper said yes in chat: place it through checkout, on its own connection and transaction."""
        t0 = time.perf_counter()
        with connect() as conn:
            out = checkout.place(conn, pending["cart_id"], self.user_id, f"chat-{pending['asked_in']}-{pending['cart_id']}",
                                 accept_warning=pending.get("accept_warning", False), today=self.today)
        status = (out or {}).get("status", "blocked")
        yield self._step("ORDER", t0, "ok" if status in ("placed", "already_placed") else "fail",
                         f"{status}: {(out or {}).get('message', 'not your cart')}")
        pick = next((o for o in last["options"] if o["cart_id"] == pending["cart_id"]), None)
        if status in ("placed", "already_placed"):
            self.result["order"] = {"order_id": out["order_id"], "cart_id": pending["cart_id"]}
            return (yield from self._order_reply(last, f"Done! {out['message']}"))
        if status == "warning" and pick:  # the guard model's doubt: say it, and let the shopper decide
            return (yield from self._ask_to_confirm(ctx, last, pick, f"{out['message']} ", accept_warning=True))
        if status in ("need_address", "late") and pick:
            return (yield from self._order_reply(
                last, f"{out['message']} Type a new address and I'll check it.", ["Not now"],
                {**pending, "awaiting": "address", "asked_in": self.request_id}))
        yield from self._order_reply(last, (out or {}).get("message", "I couldn't place that order."))

    def _review(self, ctx: Ctx, root, line: Line, gate, reply: str) -> dict:
        """Verifier agent: soft-fit findings on a gate-passed cart. Recorded, never blocking, so it runs after the
        answer is sent and adds its findings to the saved turn."""
        t0 = time.perf_counter()
        prior = ctx.conn.execute("SELECT text FROM turns WHERE session_id = %s AND request_id <> %s ORDER BY id",
                                 (self.session_id, self.request_id)).fetchall()
        rv = verifier_agent.review(ctx, [r["text"] for r in prior] + [self.text], line, gate, reply)
        if rv is None:
            step = self._step("REVIEW", t0, "skip", "verifier agent unavailable; the rule check stands")
        else:
            found = [f.model_dump() for f in rv.findings]
            self.result["review"] = found
            root.score_trace(name="verifier_findings", value=len(found))
            if found:
                self._candidate(ctx.conn, "verifier_finding", {"product_id": line.product_id, "findings": found})
            step = self._step("REVIEW", t0, "ok",
                              "; ".join(f"{f['aspect']}: {f['issue']}" for f in found) or "style and explanation fit the request",
                              {"findings": found})
        self.result["cost_inr"] = round(ctx.cost_inr, 5)
        try:
            ctx.conn.execute("UPDATE turns SET result = %s, cost_inr = %s WHERE request_id = %s",
                             (Jsonb(self.result, dumps=_dumps), ctx.cost_inr, self.request_id))
            ctx.conn.commit()
        except Exception:  # the answer is already saved; only the review is lost
            log.exception("could not save the review of turn %s", self.request_id)
            ctx.conn.rollback()
        return step

    # ------------------------------------------------------------------ context graph
    @property
    def memory_on(self) -> bool:
        return "eval" not in self.tags  # eval runs must not read or grow shared memory

    def customer_key(self, c: Constraints) -> str:
        return graph.customer_key(c.customer_id, self.user_id)

    def _graph_write(self, ctx: Ctx) -> None:
        if not self.memory_on or "constraints" not in self.result:
            return
        c = Constraints.model_validate(self.result["constraints"])
        shown = [o["line"]["product_id"] for o in self.result.get("options", [])]
        try:
            with tracing.span("graph_write", as_type="span", input={"changed": self.changed, "shown": shown}):
                graph.record_turn(session_id=self.session_id, customer_key=self.customer_key(c),
                                  request_id=self.request_id, constraints=self.result["constraints"],
                                  changed=self.changed, shown=shown, outcome=self.result.get("outcome") or "")
        except Exception as e:  # memory is best-effort; the answer already stands on Postgres
            log.warning("graph write failed: %s", e)
            ctx.fallbacks.append(f"graph_write: {type(e).__name__}")

    # ------------------------------------------------------------------ persistence + scores
    def _ensure_session(self, conn, c: Constraints) -> None:
        conn.execute(
            """INSERT INTO sessions (session_id, user_id, constraints) VALUES (%s, %s, %s)
               ON CONFLICT (session_id) DO UPDATE SET constraints = EXCLUDED.constraints, updated_at = now()""",
            (self.session_id, self.user_id, Jsonb(c.model_dump(mode="json"))))

    def _persist(self, conn, latency: int, cost: float) -> None:
        try:
            if "constraints" in self.result:
                self._ensure_session(conn, Constraints.model_validate(self.result["constraints"]))
            else:
                conn.execute("INSERT INTO sessions (session_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                             (self.session_id, self.user_id))
            conn.execute(
                """INSERT INTO turns (session_id, user_id, request_id, text, constraints, outcome, result, latency_ms,
                                      cost_inr) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (self.session_id, self.user_id, self.request_id, self.text, Jsonb(self.result.get("constraints")),
                 self.result.get("outcome"), Jsonb(self.result, dumps=_dumps),
                 latency, cost))
            conn.commit()
        except Exception:  # persistence must not hide the answer the shopper already saw
            log.exception("could not persist turn %s", self.request_id)
            conn.rollback()

    def _candidate(self, conn, reason: str, detail: dict) -> None:
        if "eval" in self.tags:  # already an eval item; its failure is in the eval report
            return
        conn.execute("INSERT INTO eval_candidates (request_id, text, constraints, reason, detail) VALUES (%s,%s,%s,%s,%s)",
                     (self.request_id, self.text, Jsonb(self.result.get("constraints")), reason,
                      Jsonb(detail, dumps=_dumps)))

    def _score(self, root, latency: int, cost: float) -> None:
        outcome = self.result.get("outcome")
        gate = self.result.get("gate")
        root.score_trace(name="outcome", value=outcome or "unknown", data_type="CATEGORICAL")
        root.score_trace(name="latency_ms", value=latency)
        root.score_trace(name="cost_inr", value=cost)
        root.score_trace(name="cart_valid", value=1.0 if outcome == "cart" else 0.0)
        if gate:
            root.score_trace(name="verifier_pass", value=1.0 if gate["passed"] else 0.0)
            failed = [r["rule"] for r in gate["rules"] if not r["passed"]]
            root.score_trace(name="rules_failed", value=",".join(failed) or "none", data_type="CATEGORICAL")


def _dumps(obj) -> str:
    import json

    return json.dumps(obj, default=str)
