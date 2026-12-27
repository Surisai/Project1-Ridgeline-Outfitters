#!/usr/bin/env bash
# Rebuild the whole project from scratch:
#   synthetic data -> PostgreSQL (raw -> staging -> analytics) -> charts
#
# Usage:   ./run_pipeline.sh            (database name defaults to "ridgeline")
#          DB=mydb ./run_pipeline.sh
set -euo pipefail
cd "$(dirname "$0")"
DB="${DB:-ridgeline}"
export PGOPTIONS="-c client_min_messages=warning"

echo "1/4  Generating synthetic data ..."
python scripts/generate_data.py

echo "2/4  Loading and cleaning in PostgreSQL ($DB) ..."
createdb "$DB" 2>/dev/null || true
for f in 01_create_raw 02_load_raw 03_profile_raw 04_clean 05_model; do
  echo "     sql/$f.sql"
  psql -X -q -v ON_ERROR_STOP=1 -d "$DB" -f "sql/$f.sql" > "sql/output/$f.txt"
done

echo "3/4  Running analysis queries and exporting clean tables ..."
psql -X -v ON_ERROR_STOP=1 -d "$DB" -f sql/06_analysis.sql > sql/output/06_analysis.txt
mkdir -p data/clean
psql -X -q -v ON_ERROR_STOP=1 -d "$DB" -f sql/07_export.sql

echo "4/4  Building EDA charts ..."
python python/eda.py

echo "Done. Query results are in sql/output/, charts in images/."
