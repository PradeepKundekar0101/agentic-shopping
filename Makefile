# One command per job. Fresh machine with new data:
#   make setup && make seed DATA=/path/to/folder && make eval
# DATA is a folder with catalog.csv, customers.csv, purchases.csv, warehouses.csv, stock.csv, delivery.csv,
# offers.csv, lenses.csv, fit_rules.json and (optional) practice_requests.jsonl. Default: data/generated.

DATA ?= data/generated
DATA_ABS := $(abspath $(DATA))

.PHONY: setup db seed index eval eval-hard promote test api web

setup:            ## install backend + frontend deps, start local Postgres
	cd backend && uv sync
	cd frontend && pnpm install
	cd backend && docker compose up -d --wait

db:               ## start the local stack: Postgres :5433, Neo4j :7474/:7687, Qdrant :6333
	cd backend && docker compose up -d --wait

seed: db          ## load DATA into Postgres (replaces existing data), then rebuild the graph and search index
	cd backend && ./scripts/db_up.sh $(DATA_ABS)
	$(MAKE) index DATA=$(DATA)

index:            ## rebuild the Neo4j context graph and the Qdrant product index from Postgres
	cd backend && FIT_RULES_PATH=$(DATA_ABS)/fit_rules.json uv run python -m app.index

eval:             ## run every eval set through the real agent; prints pass rates, p50/p95, cost
	cd backend && FIT_RULES_PATH=$(DATA_ABS)/fit_rules.json uv run python -m evals.run

eval-hard:        ## only the hand-written dirty cases
	cd backend && FIT_RULES_PATH=$(DATA_ABS)/fit_rules.json uv run python -m evals.run --only hard_v1

promote:          ## list eval candidates; ID=<id> EXPECT=cart|no_valid_cart|clarify adds one to regressions; DISMISS=<id>
	cd backend && uv run python -m evals.promote $(if $(ID),--id $(ID) --expect $(EXPECT)) $(if $(DISMISS),--dismiss $(DISMISS))

test:             ## unit + end-to-end tests (needs the seeded database)
	cd backend && FIT_RULES_PATH=$(DATA_ABS)/fit_rules.json uv run pytest -q

api:              ## FastAPI on :8000
	cd backend && FIT_RULES_PATH=$(DATA_ABS)/fit_rules.json uv run fastapi dev app/main.py --port 8000

web:              ## Next.js on :3000
	cd frontend && pnpm dev
