#!/usr/bin/env bash
# One command: start local Postgres, wait until ready, create schema, load data.
#   ./scripts/db_up.sh [data_dir]
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose up -d db
echo -n "waiting for postgres"
until docker compose exec -T db pg_isready -U postgres -d lenskart >/dev/null 2>&1; do echo -n "."; sleep 1; done
echo
./scripts/seed.sh "${1:-data/generated}"
echo "DATABASE_URL=postgres://postgres:postgres@localhost:5432/lenskart"
