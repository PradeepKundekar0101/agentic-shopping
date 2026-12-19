"""Langfuse tracing. Every helper is a no-op when Langfuse is not configured, so the agent never depends on it."""

import json
import logging
import os
from contextlib import contextmanager

from app.context import short

log = logging.getLogger(__name__)


def enabled() -> bool:
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))


def _client():
    from langfuse import get_client

    return get_client()


class _Null:
    def update(self, **_):
        return self

    def score_trace(self, **_):
        pass

    def score(self, **_):
        pass

    def end(self):
        pass


@contextmanager
def trace(name: str, *, session_id: str, user_id: str, request_id: str, tags: list[str], input=None, metadata=None):
    """Root span for one request; session/user/tags propagate to every child span."""
    if not enabled():
        yield _Null()
        return
    from langfuse import propagate_attributes
    from opentelemetry import trace as otel_trace

    with propagate_attributes(session_id=session_id, user_id=user_id, tags=tags, trace_name=name,
                              metadata={"request_id": request_id, **(metadata or {})}):
        # end_on_exit=False: a caller may end the root early (the chat turn does, once the answer is sent) and
        # keep adding spans to the trace; otherwise it ends here.
        with _client().start_as_current_observation(name=name, as_type="agent", input=input,
                                                    end_on_exit=False) as root:
            try:
                yield root
            finally:
                if otel_trace.get_current_span().is_recording():
                    root.end()


@contextmanager
def span(name: str, as_type: str = "span", **kwargs):
    if not enabled():
        yield _Null()
        return
    with _client().start_as_current_observation(name=name, as_type=as_type, **kwargs) as s:
        yield s


def current_trace_id() -> str | None:
    return _client().get_current_trace_id() if enabled() else None


def trace_url(trace_id: str | None) -> str | None:
    if not (enabled() and trace_id):
        return None
    try:
        return _client().get_trace_url(trace_id=trace_id)
    except Exception:  # a missing link must never fail a request
        log.warning("could not build trace url", exc_info=True)
        return None


def flush():
    if enabled():
        _client().flush()


# ---------------------------------------------------------------- read back (traces dashboard)
def _io(raw):
    """The v2 observations API returns input/output as raw JSON strings."""
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _ms(start, end) -> int | None:
    return int((end - start).total_seconds() * 1000) if start and end else None


def list_traces(user_id: str, session_id: str | None = None, limit: int = 25) -> list[dict]:
    """This user's recent agent turns, newest first, with cost and tokens summed from their generations."""
    api = _client().api
    roots = api.observations.get_many(user_id=user_id, session_id=session_id, is_root_observation=True,
                                      limit=limit, fields="core,basic,time,io,metadata").data
    if not roots:
        return []
    # shortcut: one page of generations covers ~25 turns (1-2 model calls each); paginate if limits grow
    gens = api.observations.get_many(user_id=user_id, session_id=session_id, type="GENERATION", limit=1000,
                                     from_start_time=min(r.start_time for r in roots), fields="core,usage").data
    by_trace: dict[str, dict] = {}
    for g in gens:
        t = by_trace.setdefault(g.trace_id, {"cost_usd": 0.0, "tokens": 0, "model_calls": 0})
        t["cost_usd"] += g.total_cost or 0
        t["tokens"] += (g.usage_details or {}).get("total", 0)
        t["model_calls"] += 1
    out = []
    for r in roots:
        inp, outp = _io(r.input) or {}, _io(r.output) or {}
        out.append({
            "trace_id": r.trace_id, "name": r.name, "session_id": r.session_id,
            "request_id": (r.metadata or {}).get("request_id"), "start_time": r.start_time.isoformat(),
            "latency_ms": _ms(r.start_time, r.end_time), "level": r.level,
            "input": inp.get("text") if isinstance(inp, dict) else short(inp, 200),
            "outcome": outp.get("outcome") if isinstance(outp, dict) else None,
            "message": outp.get("message") if isinstance(outp, dict) else None,
            **by_trace.get(r.trace_id, {"cost_usd": 0.0, "tokens": 0, "model_calls": 0}),
        })
    return out


def get_trace(trace_id: str, user_id: str) -> dict | None:
    """Every observation and score of one trace, or None when it is not this user's."""
    api = _client().api
    obs = api.observations.get_many(trace_id=trace_id, limit=500,
                                    fields="core,basic,time,io,usage,model,metadata").data
    root = next((o for o in obs if o.is_root_observation), None)
    if not root or root.user_id != user_id:
        return None
    scores = api.scores.get_many(trace_id=trace_id, fields="core").data
    obs.sort(key=lambda o: o.start_time)
    return {
        "trace_id": trace_id, "name": root.name, "session_id": root.session_id,
        "start_time": root.start_time.isoformat(), "latency_ms": _ms(root.start_time, root.end_time),
        "url": trace_url(trace_id),
        "scores": [{"name": s.name, "value": s.value, "data_type": s.data_type, "comment": s.comment}
                   for s in scores],
        "observations": [{
            "id": o.id, "parent_id": o.parent_observation_id, "name": o.name, "type": o.type,
            "start_time": o.start_time.isoformat(), "offset_ms": _ms(root.start_time, o.start_time),
            "latency_ms": _ms(o.start_time, o.end_time), "level": o.level, "status_message": o.status_message,
            "model": o.model or None, "input_tokens": (o.usage_details or {}).get("input", 0),
            "output_tokens": (o.usage_details or {}).get("output", 0),
            "cost_usd": o.total_cost or 0, "input": short(_io(o.input), 3000) if o.input else None,
            "output": short(_io(o.output), 3000) if o.output else None,
        } for o in obs],
    }
