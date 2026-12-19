# One command per job. Fresh machine with new data:
#   make setup && make seed DATA=/path/to/folder && make eval
# DATA is a folder with catalog.csv, customers.csv, purchases.csv, warehouses.csv, stock.csv, delivery.csv,
# offers.csv, lenses.csv, fit_rules.json and (optional) practice_requests.jsonl. Default: data/generated.

DATA ?= data/generated
DATA_ABS := $(abspath $(DATA))

.PHONY: setup db seed eval eval-hard test api web dev promote

setup:            ## install backend + frontend deps, start local Postgres
	cd backend && uv sync
	cd frontend && pnpm install
	cd backend && docker compose up -d db

db:               ## start local Postgres (port 5433)
	cd backend && docker compose up -d db

seed: db          ## create schema + load DATA into local Postgres (replaces existing data)
	cd backend && ./scripts/db_up.sh $(DATA_ABS)

eval:             ## run every eval set through the real agent; prints pass rates, p50/p95, cost
	cd backend && FIT_RULES_PATH=$(DATA_ABS)/fit_rules.json uv run python -m evals.run

eval-hard:        ## only the hand-written dirty cases
	cd backend && FIT_RULES_PATH=$(DATA_ABS)/fit_rules.json uv run python -m evals.run --only hard_v1

test:             ## unit + end-to-end tests (needs the seeded database)
	cd backend && FIT_RULES_PATH=$(DATA_ABS)/fit_rules.json uv run pytest -q

api:              ## FastAPI on :8000
	cd backend && FIT_RULES_PATH=$(DATA_ABS)/fit_rules.json uv run fastapi dev app/main.py --port 8000

web:              ## Next.js on :3000
	cd frontend && pnpm dev
