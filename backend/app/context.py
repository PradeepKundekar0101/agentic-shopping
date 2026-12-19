import json
import textwrap
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date

import psycopg


class BudgetExceeded(Exception):
    pass


def short(v, limit: int = 400) -> str:
    """A value as display text, capped: tool-call records go to the browser and into the turns table."""
    s = v if isinstance(v, str) else json.dumps(v, default=str)
    return s if len(s) <= limit else s[:limit] + f"… (+{len(s) - limit} chars)"


@dataclass
class Ctx:
    """Per-request state shared by the orchestrator and skills."""

    conn: psycopg.Connection
    today: date
    request_id: str
    session_id: str
    user_id: str
    skill_calls: int = 0
    cost_inr: float = 0.0
    model_calls: list[dict] = field(default_factory=list)   # model, why, tokens, cost, ms
    fallbacks: list[str] = field(default_factory=list)       # logged degradations
    grants: set[tuple[str, str]] = field(default_factory=set)  # (write skill, cart_id) the policy engine allowed
    calls: list[dict] = field(default_factory=list)  # tool calls since the last step event, shown in the chat
    _open: list[dict] = field(default_factory=list)

    def __post_init__(self):
        if not isinstance(self.conn, _RecordingConn):
            self.conn = _RecordingConn(self.conn, self)

    @contextmanager
    def tool(self, kind: str, name: str, **detail):
        """Record one tool call (skill, sql, graph, vector, llm). Calls made inside it nest under it."""
        rec = {"kind": kind, "name": name, **detail, "status": "ok", "ms": 0, "calls": []}
        (self._open[-1]["calls"] if self._open else self.calls).append(rec)
        self._open.append(rec)
        t0 = time.perf_counter()
        try:
            yield rec
        except Exception as e:
            rec.update(status="fail", error=short(f"{type(e).__name__}: {e}", 200))
            raise
        finally:
            rec["ms"] = int((time.perf_counter() - t0) * 1000)
            self._open.pop()

    def take_calls(self) -> list[dict]:
        out, self.calls = self.calls, []
        return out


class _RecordingConn:
    """Delegates to the psycopg connection and records every execute() as a sql tool call."""

    def __init__(self, conn, ctx: Ctx):
        self._conn, self._ctx = conn, ctx

    def execute(self, query, params=None, **kw):
        sql = textwrap.dedent(str(query)).strip()
        with self._ctx.tool("sql", "postgres", query=short(sql, 2000),
                            params=[short(p, 160) for p in params] if params else []) as rec:
            cur = self._conn.execute(query, params, **kw)
            rec["rows"] = cur.rowcount
        return cur

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return self._conn.__exit__(*exc)
