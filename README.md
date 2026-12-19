# Lenskart Vision Hack: Agentic Shopping (Track 04)

A shopping assistant for eyewear.
One message in, one checked cart out, then a safe cash-on-delivery order.

> "black rectangle frames for a wide face, under Rs 2,000, blue-cut lenses, delivered to Pune by Friday"

The agent reads that (in English, Hindi or Hinglish, typos included), finds frames that truly fit, checks every rule against live data, and only then shows a cart.
Placing the order goes through two independent guards.

![How the Lenskart shopping agent works](docs/architecture.png)

The diagram source is [`docs/architecture.excalidraw`](docs/architecture.excalidraw): open it on [excalidraw.com](https://excalidraw.com) to edit it.

## Quick start

For graders, with a new dataset in the official 48-column CSV format:

```bash
make all SRC=/path/to/odin_synthetic_customers_real_catalog.csv   # setup + seed + eval
```

With a folder of already split CSVs:

```bash
make setup
make seed DATA=/path/to/folder
make eval
```

Then run the app:

```bash
make api   # FastAPI on http://localhost:8000  (docs: /docs)
make web   # Next.js on http://localhost:3000
```

You need Docker, [uv](https://docs.astral.sh/uv/) and [pnpm](https://pnpm.io).
Copy `backend/.env.example` to `backend/.env` and fill in the keys first (see [Configuration](#configuration)).

## How it works, in plain words

Think of a careful shop assistant with a notebook, a stockroom and a security guard.

| Part | Role in one line | Code |
|---|---|---|
| **Agent** (orchestrator) | Runs a fixed recipe of steps in order, not an AI looping freely, so every step is checkable, cheap and repeatable. | `backend/app/orchestrator.py` |
| **Claude** (the AI brain) | Turns messy text into clean filters and writes short explanations. It never decides a price, stock level or delivery date. | `backend/app/llm.py` |
| **Postgres** (the DB) | The single source of truth: products, prices, stock, delivery times, offers, lenses, carts, orders, audit log. Every number shown comes from here. | `backend/db/migrations/` |
| **Qdrant** (RAG search) | Finds frames by meaning ("nerdy", "pastel") and by exact words (SKU, brand). It only ranks what the DB already allowed. | `backend/app/search_index.py` |
| **Neo4j** (memory) | A graph of each shopper: sessions, what they saw, rejected and bought. A "no round frames" today is remembered next time. | `backend/app/graph.py` |
| **Langfuse** (flight recorder) | Records every step's time, cost, input and output. Evals and debugging read it. | `backend/app/tracing.py` |

**RAG here** means: Retrieve real products first (SQL filters, then Qdrant ranking), then Generate the answer only from them.
The AI never invents a product, price or delivery date; code fills those in from Postgres.

If Qdrant or Neo4j is down, the agent still works from Postgres alone and logs the fallback in the trace.

## The agent flow

Each message runs the same steps.
Each step is a skill: a folder in `backend/app/skills/<name>/` with `SKILL.md`, `schema.py`, `handler.py` and `tests/`.

| # | Step | What it does | Uses |
|---|---|---|---|
| 1 | Understand | Reads the text into filters: shape, colour, budget, city, deadline, power. Unknown words stay empty; numbers are never guessed. | Claude (Haiku, Opus when unsure) + rules |
| 2 | Remember | Loads the shopper's past likes and dislikes. What they ask for now wins. | Neo4j |
| 3 | Size fit | Face width (and PD) gives the allowed frame sizes, from `fit_rules.json`. | code |
| 4 | Search | SQL filters pick valid frames; style words rank them. | Postgres + Qdrant |
| 5 | Lens | Cheapest lens with the asked feature that covers the power. High power in rimless or half-rim frames needs index 1.61 or more. | code |
| 6 | Stock + ETA | Best warehouse with stock that reaches the city in time. | Postgres |
| 7 | Price | Frame + lens minus the best valid offer. Expired, stacked or made-up coupons are rejected. | Postgres |
| 8 | Build cart | Best pick plus two alternatives, with a reason per rule. | code |
| 9 | Verify | Code re-checks every rule on fresh reads. A failed option is dropped and the cart rebuilt once; a failed cart is never shown. | Postgres |
| 10 | Answer | A cart, one clarifying question, or what to change. | |

After a cart, a separate **verifier agent** (Claude) checks soft fit the rules cannot: were the style words honoured, are trade-offs explained.
It cannot pass or fail a cart; its findings are scored on the trace and saved as eval candidates.

When nothing fits, `explain_alternatives` says which rule failed and offers the nearest changes (raise the budget to Rs X, allow N days, any colour).
The changes are computed in code and shown as quick replies; tapping one, or saying "yes", applies it exactly.

The hard rules every cart must pass: **size, budget, stock, delivery time, prescription, offer** and **match** (the asked attributes).
They live once in `backend/app/rules.py`; `backend/app/verifier.py` re-applies them.

## Ordering safely

Tapping **Place COD order** runs two independent guards; both must agree.

1. **Policy engine** (`backend/app/policy.py`, code only): re-checks every rule on live data, quantity and value limits, cart ownership and the idempotency key.
   Off-policy actions (price override, expired or stacked offer, more than 2 frames, over Rs 10,000, refund) go to the human review queue.
2. **Guard model** (`backend/app/guard.py`, a separate Claude call): sees only the shopper's own words and the exact order, never the agent's reasoning.
   It answers `allow`, `block` or `escalate`.
   A `block` shows the shopper a plain-words warning with a **Place order anyway** button; ordering anyway still passes every policy check and is written to the audit log.
   An `escalate`, or no answer, sends the order to a human.
3. **Reserve and place** (`reserve_and_order` skill): one database transaction, so the last unit goes to exactly one buyer and a double tap places one order.

Every decision is written to `audit_log`.

## Evals

```bash
make eval        # every eval set through the real agent
make eval-hard   # only the hand-written dirty cases
```

- **Sets:** `practice_v1` (49 requests generated from the data), `hard_v1` (8 hand-written: conflicting power, Hinglish mid-checkout change, impossible request, expired coupon, prompt injection, unknown city, Hindi), and `regressions` (real failures promoted from chats).
- **Grading is code, not an AI judge.** A returned cart is re-verified against the dataset's ground-truth constraints, so a misread request fails even if the agent's own check passed.
- **Report:** pass rate overall, per dataset, per difficulty and per rule, plus p50/p95 latency and cost per request.
  Results go to `backend/evals/results/<run>.json` and a Langfuse dataset run.
- **Last run (2026-12-19):** 57/57 passed, p50 2.6 s, p95 4.5 s, about Rs 0.12 of model cost per request.

**Closed loop:** a failed check, a verifier finding, a thumbs down or a crash in a live chat is saved to `eval_candidates`.

```bash
make promote                      # list new candidates
make promote ID=12 EXPECT=cart    # replay that conversation as a regression test (cart | no_valid_cart | clarify)
make promote DISMISS=12           # not a real failure
```

## Data

`make seed SRC=<raw.csv>` checks the header (it lists any missing columns and changes nothing), splits the file into `DATA` (default `data/generated`), loads Postgres and rebuilds the graph and search index.
It ends with a summary: the source used, row counts per table and the `fit_rules.json` in use.

- The organisers' CSV gives `catalog`, `customers` and `purchases`.
- `backend/scripts/gen_synthetic.py` generates the rest: `warehouses`, `stock`, `delivery`, `offers`, `lenses`, `fit_rules.json` and the practice requests.
  It is seeded, so the same input always gives the same files.
- Given both `SRC` and `DATA`, `SRC` wins and is written into `DATA`.
- `TODAY=YYYY-MM-DD` sets the date the practice requests are dated from (default 2026-12-19).
- Data files are never committed.

Seeding replaces the catalog tables, which also clears carts, orders and reservations; rebuilding the index clears the Neo4j memory.
Restart the API after a seed: it caches the catalog vocabulary at start-up.

## Local development

| Command | What it does |
|---|---|
| `make setup` | Install backend and frontend dependencies, start the Docker stack. |
| `make db` | Start Postgres (:5433), Neo4j (:7474, :7687) and Qdrant (:6333). |
| `make seed` | Load data (see [Data](#data)). |
| `make index` | Rebuild the Neo4j graph and Qdrant index from Postgres. |
| `make api` | FastAPI on :8000. |
| `make web` | Next.js on :3000. |
| `make test` | Unit and end-to-end tests (needs the seeded database). |
| `make eval`, `make eval-hard`, `make promote` | See [Evals](#evals). |

To run on other ports, point the frontend at the API and allow its origin:

```bash
cd backend  && CORS_ORIGINS=http://localhost:3004 FIT_RULES_PATH=../data/generated/fit_rules.json uv run fastapi dev app/main.py --port 8001
cd frontend && NEXT_PUBLIC_API_URL=http://localhost:8001 pnpm dev -p 3004
```

`make test` uses requests written for the default dataset (for example "black rectangle frames under Rs 1000"), so a few tests can fail on a different catalog even when the agent is right.

## Configuration

`backend/.env` (template: `backend/.env.example`):

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | Claude calls. |
| `DATABASE_URL` | Postgres (`postgresql://postgres:postgres@localhost:5433/lenskart` for the local stack). |
| `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, `QDRANT_URL` | Memory and search. Optional: the agent falls back to Postgres. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` | Traces, evals and the traces view. Optional. |
| `CORS_ORIGINS` | Frontend origins allowed to call the API, comma-separated. |
| `JWT_SECRET` | Signs login tokens; at least 32 random characters. |
| `API_TOKENS` | Optional service tokens for scripts, `token:user,token2:user2`. |
| `RATE_LIMIT_PER_MIN` | Chat requests per user per minute (default 30). |
| `FIT_RULES_PATH` | Path to `fit_rules.json` when the data is not in `data/generated`. |

`backend/config.yaml` holds models, prices, per-request budgets and risk-tier limits.
`frontend/.env.local` needs `NEXT_PUBLIC_API_URL`.

## API

Interactive docs: http://localhost:8000/docs.
Every `/v1` route except register and login needs `Authorization: Bearer <token>` (JWT, HS256, 7 days).
Passwords are stored as scrypt hashes.

| Route | Purpose |
|---|---|
| `POST /v1/auth/register`, `POST /v1/auth/login` | `{email, password}` returns `{token, user}`. |
| `POST /v1/chat` | `{message, session_id?, ask_face?, product_id?}`. Server-sent events: `session`, `step`..., then `cart`, `no_cart` or `clarify`, then `message` and `trace`. |
| `GET /v1/sessions`, `GET /v1/session/{id}` | The user's conversations and one conversation's turns. |
| `PUT /v1/session/{id}/filters` | The shop's filter bar; the same filters the assistant fills from chat. |
| `GET /v1/catalog` | Products matching the conversation's filters, for the shop grid. |
| `GET /v1/products/{id}` | One product's full record. |
| `POST /v1/cart/{cart_id}/confirm` | `{idempotency_key, accept_warning?}`: policy engine, guard model, then reserve and place. |
| `GET /v1/review-queue`, `POST /v1/review-queue/{id}/decide` | Orders waiting for a human. |
| `POST /v1/feedback` | `{request_id, value}`: thumbs up or down; a thumbs down becomes an eval candidate. |
| `GET /v1/graph` | The shopper's slice of the Neo4j memory graph. |
| `GET /v1/traces/{request_id}`, `GET /v1/observability/traces` | Langfuse trace links and the traces dashboard. |
| `GET /v1/skills`, `GET /api/health` | Skill manifest and service health. |

## Repository layout

```
backend/
  app/
    orchestrator.py      the agent's fixed recipe of steps
    skills/<name>/       one folder per step: SKILL.md, schema.py, handler.py, tests/
    rules.py, verifier.py   business rules, and the gate that re-checks them
    verifier_agent.py    soft-fit review after the gate
    policy.py, guard.py  the two order guards
    graph.py             Neo4j memory
    search_index.py      Qdrant hybrid search
    llm.py               the only place that calls Claude: routing, budget, cost
    main.py              the API
  evals/                 eval runner, hand-written cases, promote
  db/migrations/         Postgres schema
  scripts/               seeding and the data generator
  config.yaml            models, budgets, limits
frontend/                Next.js shop + chat UI
docs/                    architecture diagram
```

## Deploy

**Backend, DigitalOcean App Platform:**

1. Create an app from the repo with **Source directory** `backend`; it builds `backend/Dockerfile` and listens on port 8080.
2. Add the variables from `backend/.env.example` as encrypted environment variables, including a random `JWT_SECRET`.
3. Set `CORS_ORIGINS` to the frontend URL (comma-separate several).
4. Set the health check path to `/api/health`.

**Frontend, Vercel:**

1. Import the repo with **Root Directory** `frontend`.
2. Set `NEXT_PUBLIC_API_URL` to the backend URL.
   It is baked in at build time, so redeploy after changing it.

Each Vercel preview has its own URL and can only call the API if that URL is in `CORS_ORIGINS`.

## Checks before a push

```bash
make test
make eval
cd frontend && pnpm lint && pnpm build
```
