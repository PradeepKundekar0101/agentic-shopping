"""make index: build the Neo4j context graph and the Qdrant product index from Postgres.

Run after every seed. Either store can be down; the agent then works from Postgres alone (and says so in traces).
Usage: uv run python -m app.index [--only graph|search]
"""

import argparse
import sys
import time

from dotenv import load_dotenv

load_dotenv()

from app import graph, search_index  # noqa: E402
from app.db import connect  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["graph", "search"])
    args = ap.parse_args()
    ok = True
    with connect() as conn:
        for name, build in (("graph", graph.load), ("search", search_index.build)):
            if args.only and args.only != name:
                continue
            t0 = time.perf_counter()
            try:
                out = build(conn)
                print(f"{name}: {out} in {time.perf_counter() - t0:.1f}s", flush=True)
            except Exception as e:
                ok = False
                print(f"{name}: FAILED {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
