# Database setup (Track 04 - Agentic Shopping)

One schema, one seed script, works on any Postgres (local Docker, RDS, Supabase).

## Run it (one command)

```bash
# 1. Build the derived tables from the organisers' CSV (stays on your laptop)
python3 scripts/gen_synthetic.py ~/Downloads/odin_synthetic_customers_real_catalog.csv ../data/generated

# 2. Start local Postgres, create the schema, load everything
./scripts/db_up.sh
# -> DATABASE_URL=postgres://postgres:postgres@localhost:5433/lenskart
```

## Use a different Postgres (RDS in us-east-1, Supabase, ...)

```bash
export DATABASE_URL='postgres://user:pass@host:5432/dbname'
./scripts/seed.sh ../data/generated
```

## Load new data (for example, the organisers' real stock / offers files)

Put the CSVs in a folder under the repo-root `data/` with the same file names and columns, then:

```bash
./scripts/seed.sh ../data/<that_folder>
```

Column order in the CSV does not matter: the loader reads each header.
Re-running replaces the data, it never duplicates it.

## Tables

| Table | What it holds | Source |
|---|---|---|
| catalog | 757 products, price, shape, size, colour, measurements | organisers' CSV |
| customers | face, prescription (SPH/CYL/AXIS), PD | organisers' CSV |
| purchases | purchase history | organisers' CSV |
| warehouses, stock | where each product is in stock | generated (not provided) |
| delivery | days from each warehouse to each city, COD | generated (not provided) |
| offers | discount rules, including one expired offer | generated (not provided) |
| lenses | lens options, power range, price, refractive index | generated (not provided) |
| practice_requests | 49 practice requests with expected outcome | generated |

View `product_availability`: for each product and city, the fastest delivery and total stock.

## Data rules

`data/` is git-ignored. The organisers' data is confidential and must never be committed.
