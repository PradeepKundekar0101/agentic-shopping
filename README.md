# Vision Hack

Boilerplate for the Lenskart Vision Hack.

- `frontend/`: Next.js 16, Tailwind v4, shadcn/ui (all components in `src/components/ui`), TanStack Query.
- `backend/`: FastAPI, Postgres (psycopg), Anthropic SDK, Langfuse tracing.

## Setup

```bash
# backend (needs uv)
cd backend
cp .env.example .env   # fill in keys
uv sync
./scripts/db_up.sh     # local Postgres in Docker on port 5433, schema + data
uv run fastapi dev app/main.py --port 8000

# frontend (needs pnpm)
cd frontend
cp .env.example .env.local
pnpm install
pnpm dev
```

Open http://localhost:3000.
The header badges show which services the backend sees as configured.

## Shopping agent (Track 04)

```bash
# New data, one command:
make all SRC=/path/to/odin_synthetic_customers_real_catalog.csv
# Already split folder:
make seed DATA=/path/to/folder && make eval
```

`SRC` is the raw purchase CSV in the official 48-column format. `make seed SRC=...` checks its header,
splits it into `DATA` (default `data/generated`, old files replaced), loads Postgres and rebuilds the graph and
search index, so `make eval`, `make test` and `make api` need no extra arguments afterwards.
Given both `SRC` and `DATA`, `SRC` wins and is written into `DATA`.
`TODAY=YYYY-MM-DD` sets the date the practice requests are generated for (default 2026-12-19).

One request in, one verified cart out, then a safe COD order.

```
PARSE -> [RESOLVE_CUSTOMER] -> MEMORY -> [RX_CHECK] -> [CLARIFY] -> SIZE_FIT -> RETRIEVE -> LENS_MATCH -> AVAILABILITY
      -> PRICE -> BUILD_CART -> VERIFY (deterministic gate) -> [REPAIR once] -> REVIEW (verifier agent) -> RESPOND
      no cart: EXPLAIN (explain_alternatives) -> RESPOND
confirm: POLICY ENGINE (code) -> GUARD MODEL (independent) -> reserve_and_order (one transaction) | review_queue (T3)
```

- `backend/app/orchestrator.py`: the state machine. Streams each step; never returns a cart the gate failed.
- `backend/app/skills/<name>/`: `SKILL.md` (front-matter is all a router reads), `schema.py`, `handler.py`, `tests/`.
- `backend/app/rules.py`: every business rule, once. `verifier.py` re-applies them on fresh Postgres reads.
- `backend/app/verifier_agent.py`: a separate Haiku call after the gate on soft fit only (style words, lens feature,
  trade-offs the reply hides). It sees only gate-passed carts and cannot change the verdict; findings are a trace
  score and an eval candidate.
- `explain_alternatives` skill: when no cart fits, words the code-computed relaxations in the shopper's language.
  Any number not in its input sends it back to the plain code message.
- `backend/app/policy.py`: risk tiers and the code-only guard in front of every write; decisions go to `audit_log`.
- `backend/app/guard.py`: the second write guard. A separate Haiku call that sees only the shopper's messages and the
  exact order; `allow | block | escalate`. Both layers must allow; no answer means a human reviews it.
- `backend/app/graph.py`: Neo4j context graph. Catalog, customers, faces, prescriptions and purchases as a graph;
  each turn writes Session -> Constraint (superseded on change), SHOWN / REJECTED {reason} / CHOSE products, and
  cross-session PREFERS / AVOIDS. The MEMORY step reads them: a remembered "no round frames" is applied unless
  the shopper asks for round now. Price, stock and ETA never live in the graph.
- `backend/app/search_index.py`: Qdrant hybrid search (BM25 + dense via fastembed, RRF). Style words and SKUs
  rank the candidates that passed the SQL filters; they never filter. If Qdrant or Neo4j is down, the agent runs
  on Postgres alone and logs the fallback.
- `backend/app/llm.py`: the only Claude call (Haiku 5.5 parse, Opus 5.5 when unsure), with cost and budget.
- `backend/config.yaml`: models, prices, budgets, tier limits. `fit_rules.json` comes with the data folder.
- `backend/evals/`: `make eval` runs `practice_v1` (DB), `hard_v1.jsonl` and `regressions.jsonl` through the real agent,
  re-verifies each cart against ground truth, and writes `evals/results/<run>.json` plus a Langfuse dataset run.
- Closed loop: a gate fail, a verifier finding, a thumbs down or an exception in a live chat goes to `eval_candidates`.
  `make promote` lists them; `make promote ID=12 EXPECT=cart` replays that session's messages as a new
  `regressions.jsonl` item (the next `make eval` runs it); `make promote DISMISS=12` drops one.
  Eval runs never add candidates: their failures are in the eval report.

## API

- `POST /v1/auth/register`, `POST /v1/auth/login` `{email, password}`: returns `{token, user}`; send the token as `Authorization: Bearer <token>`.
- `GET /v1/sessions`: the user's conversations, newest first, titled by their first message.
- `POST /v1/chat` `{message, session_id?, ask_face?}`: SSE stream of `session`, `step`..., then `cart` | `no_cart` | `clarify` (with answer `choices`), `message`, `trace`.
  `ask_face: true` (the chat UI) asks for face width, then face shape, before recommending, unless a customer id gives the measurement or the shopper says "not sure".
  Width sets the allowed frame sizes; shape ranks frame styles that suit it. The API default and the evals stay one-shot.
- `GET /v1/products/{product_id}`: the full catalog record, for the details drawer.
- `POST /v1/cart/{cart_id}/confirm` `{idempotency_key}`: policy engine, then reserve + place (`placed`, `already_placed`, `out_of_stock` with `next_best`, `review`, `blocked`).
- `GET /v1/review-queue`, `POST /v1/review-queue/{id}/decide` `{decision}`: T3 actions for a human.
- `POST /v1/feedback` `{request_id, value}`: score on the trace; a thumbs down becomes an eval candidate.
- `GET /v1/session/{id}`, `GET /v1/traces/{request_id}`, `GET /v1/skills`, `GET /api/health`.

Auth: every `/v1` route except register and login needs a JWT (HS256, 7 days, signed with `JWT_SECRET`).
Passwords are stored as scrypt hashes in `users`.
`API_TOKENS` adds optional service tokens for scripts.
Interactive docs: http://localhost:8000/docs.

## Deploy

### Backend: DigitalOcean App Platform

1. Push this repo to GitHub.
2. In App Platform, create an app from the repo and set **Source directory** to `backend`.
   It builds `backend/Dockerfile` and listens on port 8080.
3. Add the variables from `backend/.env.example` as encrypted environment variables, including a random `JWT_SECRET`.
   Set `CORS_ORIGINS` to the Vercel URL, for example `https://vision-hack.vercel.app` (comma-separate several).
4. Set the health check path to `/api/health`.

### Frontend: Vercel

1. Import the repo and set **Root Directory** to `frontend`.
2. Add `NEXT_PUBLIC_API_URL` with the App Platform URL, for example `https://vision-hack-api-xxxxx.ondigitalocean.app`.
   It is baked in at build time, so redeploy after changing it.

Each Vercel preview deploy has its own URL, and it can only call the API if that URL is in `CORS_ORIGINS`.

## Checks

```bash
make test      # needs the seeded local database
make eval
cd frontend && pnpm lint && pnpm build
```
