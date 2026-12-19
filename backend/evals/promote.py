"""make promote: turn a reviewed eval candidate into a regression item (plan section 6.2).

Candidates come from a gate fail, a verifier-agent finding, a thumbs down or an exception. A human reads one
and says what the right outcome was; it is appended to evals/regressions.jsonl, and the next `make eval` runs it.

  uv run python -m evals.promote                          # list new candidates
  uv run python -m evals.promote --id 12 --expect cart    # promote, with the right outcome
  uv run python -m evals.promote --dismiss 12             # not a real failure
"""

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from app.db import connect  # noqa: E402

PATH = Path(__file__).parent / "regressions.jsonl"
OUTCOMES = ("cart", "no_valid_cart", "clarify")


def shopper_turns(conn, request_id: str | None, fallback: str) -> list[str]:
    """Every shopper message in the session up to the failing one, so a mid-checkout change replays."""
    rows = conn.execute(
        """SELECT t.text FROM turns t JOIN turns f ON f.session_id = t.session_id AND t.id <= f.id
            WHERE f.request_id = %s ORDER BY t.id""", (request_id,)).fetchall()
    return [r["text"] for r in rows] or [fallback]


def item_for(conn, cand: dict, expect: str) -> dict:
    return {"id": f"reg-{cand['id']}", "turns": shopper_turns(conn, cand["request_id"], cand["text"]),
            "today": cand["created_at"].date().isoformat(), "expect": expect, "difficulty": "regression",
            "tags": [cand["reason"]], "source": {"candidate": cand["id"], "request_id": cand["request_id"],
                                                 "reason": cand["reason"], "detail": cand["detail"]}}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", type=int)
    ap.add_argument("--expect", choices=OUTCOMES)
    ap.add_argument("--dismiss", type=int)
    a = ap.parse_args()
    with connect() as conn:
        if a.dismiss:
            n = conn.execute("UPDATE eval_candidates SET status = 'dismissed' WHERE id = %s AND status = 'new'",
                             (a.dismiss,)).rowcount
            conn.commit()
            print(f"dismissed {a.dismiss}" if n else f"no new candidate {a.dismiss}")
            return 0 if n else 1
        if a.id:
            if not a.expect:
                ap.error("--id needs --expect " + "|".join(OUTCOMES))
            cand = conn.execute("SELECT * FROM eval_candidates WHERE id = %s AND status = 'new' FOR UPDATE",
                                (a.id,)).fetchone()
            if not cand:
                print(f"no new candidate {a.id}")
                return 1
            item = item_for(conn, cand, a.expect)
            with PATH.open("a") as f:
                f.write(json.dumps(item, default=str) + "\n")
            conn.execute("UPDATE eval_candidates SET status = 'promoted' WHERE id = %s", (a.id,))
            conn.commit()
            print(f"promoted {a.id} -> {PATH.name} as {item['id']} (expect {a.expect}, {len(item['turns'])} turn(s))")
            return 0
        rows = conn.execute("""SELECT id, reason, text, created_at FROM eval_candidates WHERE status = 'new'
                                ORDER BY id DESC LIMIT 50""").fetchall()
    for r in rows:
        print(f"{r['id']:>5}  {r['created_at']:%m-%d %H:%M}  {r['reason']:<17} {r['text'][:80]}")
    print(f"{len(rows)} new candidate(s). Promote: make promote ID=<id> EXPECT={'|'.join(OUTCOMES)}"
          "  Dismiss: make promote DISMISS=<id>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
