# One command per job. Fresh machine with new data:
#   make all SRC=/path/to/odin_synthetic_customers_real_catalog.csv     (setup + seed + eval)
#   make setup && make seed DATA=/path/to/folder && make eval            (already split files)
# SRC is a raw purchase CSV in the official 48-column format; seed splits it into DATA first.
# DATA is a folder with catalog.csv, customers.csv, purchases.csv, warehouses.csv, stock.csv, delivery.csv,
# offers.csv, lenses.csv, fit_rules.json and (optional) practice_requests.jsonl. Default: data/generated.
# Given both, SRC wins: it is split into DATA, replacing what was there.

DATA ?= data/generated
DATA_ABS := $(abspath $(DATA))
SRC ?=
# zsh leaves ~ in SRC=~/x unexpanded, so expand it here
SRC_ABS := $(if $(SRC),$(abspath $(patsubst ~/%,$(HOME)/%,$(SRC))))

.PHONY: all setup db check-src seed index eval eval-hard promote test api web

all: check-src setup seed eval   ## graders: make all SRC=<raw.csv>

setup:            ## install backend + frontend deps, start local Postgres
	cd backend && uv sync
	cd frontend && pnpm install
	cd backend && docker compose up -d --wait

db:               ## start the local stack: Postgres :5433, Neo4j :7474/:7687, Qdrant :6333
	cd backend && docker compose up -d --wait

check-src:
	@$(if $(SRC),test -f "$(SRC_ABS)" || { echo "SRC not found: $(SRC_ABS)"; exit 1; },true)

seed: check-src db  ## [SRC=raw.csv] split SRC into DATA, load DATA into Postgres, rebuild the graph and search index
ifneq ($(SRC),)
# generate next to DATA first: a bad file must not leave DATA half-deleted
	rm -rf "$(DATA_ABS).new"
	cd backend && uv run python scripts/gen_synthetic.py "$(SRC_ABS)" "$(DATA_ABS).new"
	mkdir -p "$(DATA_ABS)"
	rm -f "$(DATA_ABS)"/*.csv "$(DATA_ABS)"/*.jsonl "$(DATA_ABS)/fit_rules.json"
	mv "$(DATA_ABS).new"/* "$(DATA_ABS)/" && rmdir "$(DATA_ABS).new"
endif
	cd backend && ./scripts/db_up.sh $(DATA_ABS)
	$(MAKE) index DATA=$(DATA)
	@echo "== seed summary"
	@echo "source:     $(if $(SRC),$(SRC_ABS) (raw CSV, split into $(DATA_ABS)),$(DATA_ABS) (folder))"
	@cd backend && docker compose exec -T db psql -U postgres -d lenskart -At -F ' ' -c \
	  "SELECT 'rows:       ' || string_agg(t || ' ' || n, ', ') FROM (VALUES \
	   ('catalog', (SELECT count(*) FROM catalog)), ('customers', (SELECT count(*) FROM customers)), \
	   ('purchases', (SELECT count(*) FROM purchases)), ('stock', (SELECT count(*) FROM stock)), \
	   ('delivery', (SELECT count(*) FROM delivery)), ('offers', (SELECT count(*) FROM offers)), \
	   ('lenses', (SELECT count(*) FROM lenses)), ('practice_requests', (SELECT count(*) FROM practice_requests))) v(t, n)"
	@echo "fit_rules:  $(DATA_ABS)/fit_rules.json"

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
