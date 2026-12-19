#!/usr/bin/env bash
# Load a folder of CSVs (+ practice_requests.jsonl) into Postgres. Safe to re-run: it replaces the data.
#
#   ./scripts/seed.sh [data_dir]           # default: ../data/generated (repo-root data/)
#
# Where it connects:
#   - DATABASE_URL set  -> uses your local psql with that URL (RDS, Supabase, any Postgres)
#   - not set           -> uses the docker compose "db" service (local Postgres)
set -euo pipefail
cd "$(dirname "$0")/.."

DATA_DIR="${1:-../data/generated}"

if [[ -n "${DATABASE_URL:-}" ]]; then
  # SET in-session, not PGOPTIONS: poolers (Supabase Supavisor, PgBouncer) drop startup options
  run_psql() { { echo "SET client_min_messages = warning;"; cat; } | psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -q "$@"; }
  FILE_DIR="$DATA_DIR"
else
  run_psql() { docker compose exec -T -e PGOPTIONS="-c client_min_messages=warning" db psql -U postgres -d lenskart -v ON_ERROR_STOP=1 -q "$@"; }
  # copy the folder in, so any data path works (not only the repo's data/)
  docker compose exec -T db rm -rf /tmp/seed && docker compose exec -T db mkdir -p /tmp/seed
  docker compose cp "$DATA_DIR/." db:/tmp/seed/ >/dev/null
  FILE_DIR="/tmp/seed"
fi

for f in catalog customers purchases warehouses stock delivery offers lenses; do
  [[ -f "$DATA_DIR/$f.csv" ]] || { echo "missing $DATA_DIR/$f.csv"; exit 1; }
done

echo "applying migrations"
for m in db/migrations/*.sql; do run_psql < "$m"; done

# Build "\copy table (col, col, ...)" from each CSV header, so column order in the file does not matter.
copy_cmd() {
  local table="$1" file="$2" header cols
  header="$(head -n1 "$DATA_DIR/$file" | tr -d '\r' | sed 's/^\xEF\xBB\xBF//')"
  cols="$(echo "$header" | awk -F, '{for(i=1;i<=NF;i++){printf "%s\"%s\"", (i>1?",":""), $i}}')"
  echo "\\copy $table ($cols) FROM '$FILE_DIR/$file' WITH (FORMAT csv, HEADER true)"
}

echo "loading $DATA_DIR"
{
  echo "BEGIN;"
  echo "TRUNCATE practice_requests, purchases, stock, delivery, offers, lenses, warehouses, customers, catalog RESTART IDENTITY CASCADE;"
  copy_cmd catalog    catalog.csv
  copy_cmd customers  customers.csv
  copy_cmd purchases  purchases.csv
  copy_cmd warehouses warehouses.csv
  copy_cmd stock      stock.csv
  copy_cmd delivery   delivery.csv
  copy_cmd offers     offers.csv
  copy_cmd lenses     lenses.csv
  if [[ -f "$DATA_DIR/practice_requests.jsonl" ]]; then
    echo "CREATE TEMP TABLE _req (payload jsonb);"
    # one JSON object per line; delimiter/quote set to bytes that never appear in JSON
    echo "\\copy _req (payload) FROM '$FILE_DIR/practice_requests.jsonl' WITH (FORMAT csv, DELIMITER E'\\x01', QUOTE E'\\x02')"
    echo "INSERT INTO practice_requests (id, payload) SELECT payload->>'id', payload FROM _req;"
  fi
  echo "COMMIT;"
} | run_psql

run_psql -At -F ' ' <<'SQL'
SELECT 'catalog', count(*) FROM catalog
UNION ALL SELECT 'customers', count(*) FROM customers
UNION ALL SELECT 'purchases', count(*) FROM purchases
UNION ALL SELECT 'stock', count(*) FROM stock
UNION ALL SELECT 'delivery', count(*) FROM delivery
UNION ALL SELECT 'offers', count(*) FROM offers
UNION ALL SELECT 'lenses', count(*) FROM lenses
UNION ALL SELECT 'practice_requests', count(*) FROM practice_requests;
SQL
echo "done"
