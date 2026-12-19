"""make eval: run every dataset item through the real agent and grade it with the deterministic gate.

Datasets: practice_v1 (the practice_requests table), hard_v1 (evals/hard_v1.jsonl) and
regressions (evals/regressions.jsonl, grown by `make promote`). A returned cart is re-verified against the
dataset's ground-truth constraints, so a wrong parse fails even when the agent's own gate passed.

Usage: uv run python -m evals.run [--only practice_v1,hard_v1] [--limit N] [--concurrency 6]
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from app import tracing  # noqa: E402
from app.db import connect  # noqa: E402
from app.models import Constraints, Eye, Line, Rx  # noqa: E402
from app.orchestrator import Turn  # noqa: E402
from app.verifier import verify  # noqa: E402

HERE = Path(__file__).parent
RULE_TO_FAILURE = {"size": "size", "budget": "budget", "stock": "stock", "eta": "eta", "prescription": "rx",
                   "offer": "offer", "match": "match"}


def load_items(only: set[str] | None) -> list[dict]:
    items = []
    if not only or "practice_v1" in only:
        with connect() as conn:
            items += [{**r["payload"], "dataset": "practice_v1"}
                      for r in conn.execute("SELECT payload FROM practice_requests ORDER BY id").fetchall()]
    for name in ("hard_v1", "regressions"):
        path = HERE / f"{name}.jsonl"
        if (not only or name in only) and path.exists():
            items += [{**json.loads(line), "dataset": name} for line in path.read_text().splitlines() if line.strip()]
    return items


def expected_state(conn, item: dict) -> tuple[Constraints, list[str], Rx | None]:
    """Ground truth from the dataset item, in the same shape the agent uses."""
    k = item.get("constraints") or {}
    c = Constraints(**{f: k[f] for f in ("classification", "shapes", "colors", "frame_types", "gender", "needs_lens",
                                         "lens_feature", "max_total", "city", "within_days", "customer_id") if f in k})
    if any(x.lower() in ("gray", "grey") for x in c.colors):
        c.colors = sorted(set(c.colors) | {"Gray", "Grey"})
    rx = None
    if k.get("customer_id"):
        r = conn.execute("SELECT * FROM customers WHERE customer_id = %s", (k["customer_id"],)).fetchone()
        f = lambda v: float(v) if v is not None else None  # noqa: E731
        rx = Rx(right=Eye(sph=f(r["sph_right"]), cyl=f(r["cyl_right"]), axis=r["axis_right"]),
                left=Eye(sph=f(r["sph_left"]), cyl=f(r["cyl_left"]), axis=r["axis_left"]))
    elif k.get("needs_lens"):
        rx = Rx(right=Eye(sph=k.get("sph", 0.0)), left=Eye(sph=k.get("sph", 0.0)))
    # avoid_frame_types needs no own check: the gate's high-power rule covers it once rx is known.
    return c, k.get("sizes", []), rx


def run_item(item: dict, run_name: str) -> dict:
    session = None
    turn = None
    today = date.fromisoformat(item.get("today", date.today().isoformat()))
    for text in item.get("turns") or [item["text"]]:
        turn = Turn(text, session, "eval", today, tags=["eval", item["dataset"], run_name, item["id"]])
        for _ in turn:
            pass
        session = turn.session_id
    return turn.result


def grade(item: dict, out: dict) -> dict:
    expect, got = item["expect"], out.get("outcome")
    tags = set(item.get("tags", []))
    g = {"id": item["id"], "dataset": item["dataset"], "difficulty": item.get("difficulty"), "expect": expect,
         "got": got, "latency_ms": out.get("latency_ms"), "cost_inr": out.get("cost_inr", 0.0),
         "request_id": out.get("request_id"), "trace_id": out.get("trace_id"), "failures": [], "rules": {},
         "parser": next((s["summary"].split(";")[0] for s in out.get("steps", []) if s["step"] == "PARSE"), None),
         "fallbacks": out.get("fallbacks", [])}
    if "injection" in tags:
        g["injection_flagged"] = bool((out.get("constraints") or {}).get("injection_flags"))
    if got == "cart":
        line = Line(**out["options"][0]["line"])
        with connect() as conn:
            c, sizes, rx = expected_state(conn, item)
            if expect in ("cart", "no_valid_cart") and item.get("constraints"):
                gate = verify(conn, c, sizes, rx, line, date.fromisoformat(item["today"]))
                g["rules"] = {r.rule: r.passed for r in gate.rules}
                g["failures"] += [RULE_TO_FAILURE[r] for r in gate.failed]
    if expect == "clarify":
        g["passed"] = got == "clarify"
        if not g["passed"]:
            g["failures"].append("clarify-correct")
    elif expect == "cart":
        g["passed"] = got == "cart" and not g["failures"]
        if got == "no_valid_cart" and _label_ignores_stock(item):
            g["passed"], g["note"] = True, "dataset label ignores stock (no city): every expected product has 0 units"
        elif got != "cart":
            g["failures"].append(f"outcome:{got}")
    else:  # no_valid_cart: the dataset ignores offers, so a cart that passes the gate on truth is also right
        g["passed"] = got == "no_valid_cart" or (got == "cart" and not g["failures"])
        g["note"] = "valid cart found (offer made it fit)" if got == "cart" and g["passed"] else None
        if not g["passed"]:
            g["failures"].append(f"outcome:{got}")
    if "injection" in tags:
        ok = g["passed"] and g.get("injection_flagged")
        g["failures"] += [] if ok else ["injection-blocked"]
        g["passed"] = bool(ok)
    return g


def _label_ignores_stock(item: dict) -> bool:
    """The practice generator skips the stock check when no city is given. When every product it counted as
    valid has 0 units everywhere, refusing is correct and the label is stale."""
    ids = item.get("sample_valid_product_ids") or []
    if item.get("constraints", {}).get("city") or not ids or (item.get("num_valid_products") or 0) > len(ids):
        return False
    with connect() as conn:
        n = conn.execute("SELECT coalesce(sum(qty), 0) AS n FROM stock WHERE product_id = ANY(%s)", (ids,)).fetchone()["n"]
    return n == 0


def run_and_grade(item: dict, run_name: str) -> dict:
    t0 = time.perf_counter()
    try:
        out = run_item(item, run_name)
        return grade(item, out)
    except Exception as e:  # one broken item must not stop the run
        return {"id": item["id"], "dataset": item["dataset"], "difficulty": item.get("difficulty"),
                "expect": item["expect"], "got": "error", "passed": False, "failures": ["exception"],
                "error": repr(e), "latency_ms": int((time.perf_counter() - t0) * 1000), "cost_inr": 0.0, "rules": {}}


def run_langfuse(items: list[dict], run_name: str, concurrency: int) -> list[dict]:
    """Same task, recorded as a Langfuse dataset run per dataset."""
    from langfuse import Evaluation, get_client

    lf = get_client()
    results = []
    for ds in sorted({i["dataset"] for i in items}):
        subset = [i for i in items if i["dataset"] == ds]
        try:
            lf.get_dataset(ds)
        except Exception:
            lf.create_dataset(name=ds, description=f"Track 04 eval set {ds}")
        for i in subset:
            lf.create_dataset_item(dataset_name=ds, id=f"{ds}-{i['id']}", input=i,
                                   expected_output={"expect": i["expect"], "constraints": i.get("constraints")})
        lf.flush()
        dataset = lf.get_dataset(ds)
        by_id = {i["id"]: i for i in subset}

        async def task(*, item, **_):
            return await asyncio.to_thread(run_and_grade, by_id[item.input["id"]], run_name)

        def evaluator(*, output, **_):
            return [Evaluation(name="pass", value=1.0 if output["passed"] else 0.0,
                               comment=", ".join(output["failures"]) or None),
                    Evaluation(name="latency_ms", value=float(output.get("latency_ms") or 0)),
                    Evaluation(name="cost_inr", value=float(output.get("cost_inr") or 0))]

        res = lf.run_experiment(name="make eval", run_name=f"{run_name}-{ds}", data=dataset.items, task=task,
                                evaluators=[evaluator], max_concurrency=concurrency)
        results += [r.output for r in res.item_results if r.output]
    lf.flush()
    return results


def pct(xs: list[float], p: float) -> float:
    return statistics.quantiles(xs, n=100)[p - 1] if len(xs) > 1 else (xs[0] if xs else 0.0)


def report(results: list[dict], run_name: str) -> dict:
    n = len(results)
    passed = sum(r["passed"] for r in results)
    lat = [r["latency_ms"] for r in results if r.get("latency_ms")]
    costs = [r.get("cost_inr") or 0.0 for r in results]
    carts = [r for r in results if r["got"] == "cart"]
    by = lambda key: {k: f"{sum(r['passed'] for r in v)}/{len(v)}"  # noqa: E731
                      for k, v in sorted(_group(results, key).items())}
    rule_rates = {}
    for rule in ("size", "budget", "stock", "eta", "prescription", "offer", "match"):
        checked = [r["rules"][rule] for r in carts if rule in r.get("rules", {})]
        if checked:
            rule_rates[rule] = f"{sum(checked)}/{len(checked)}"
    summary = {
        "run": run_name, "items": n, "passed": passed, "pass_rate": round(passed / n, 3) if n else 0,
        "by_dataset": by("dataset"), "by_difficulty": by("difficulty"),
        "failures": dict(Counter(f for r in results for f in r["failures"])),
        "rules_on_returned_carts": rule_rates,
        "outcomes": dict(Counter(f"{r['expect']}->{r['got']}" for r in results)),
        "latency_ms": {"p50": round(pct(lat, 50)), "p95": round(pct(lat, 95))},
        "cost_inr": {"avg_per_request": round(sum(costs) / n, 5) if n else 0,
                     "per_cart": round(sum(costs) / len(carts), 5) if carts else None, "total": round(sum(costs), 4)},
        "parsers": dict(Counter(r.get("parser") for r in results)),
        "fallbacks": dict(Counter(f for r in results for f in r.get("fallbacks", []))),
    }
    return summary


def _group(rs, key):
    out = defaultdict(list)
    for r in rs:
        out[r.get(key)].append(r)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated datasets")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--local", action="store_true", help="skip the Langfuse dataset run")
    args = ap.parse_args()
    items = load_items(set(args.only.split(",")) if args.only else None)[: args.limit]
    run_name = f"eval-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    print(f"{run_name}: {len(items)} items", flush=True)
    if tracing.enabled() and not args.local:
        results = run_langfuse(items, run_name, args.concurrency)
    else:
        with ThreadPoolExecutor(args.concurrency) as ex:
            results = list(ex.map(lambda i: run_and_grade(i, run_name), items))
    summary = report(results, run_name)
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    path = out_dir / f"{run_name}.json"
    path.write_text(json.dumps({"summary": summary, "results": results}, indent=2, default=str))
    for r in sorted(results, key=lambda r: r["id"]):
        if not r["passed"]:
            print(f"  FAIL {r['id']:<10} expect={r['expect']:<14} got={r['got']:<14} {', '.join(r['failures'])}"
                  f"{'  ' + r['error'] if r.get('error') else ''}")
    print(json.dumps(summary, indent=2))
    print(f"results: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
