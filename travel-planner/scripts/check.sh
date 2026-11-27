#!/usr/bin/env bash
# Runs every check: backend tests, evaluation benchmark, frontend tests and build.
# Optional: TEST_DATABASE_URL=postgresql://user:pw@host/db  also runs the PostgreSQL tests.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== Backend tests =="
(cd backend && python -m pytest)

echo "== Evaluation benchmark (intent parsing, retrieval, planning) =="
(cd backend && python -m app.evaluation)

echo "== Frontend tests =="
(cd frontend && npm test --silent)

echo "== Frontend build =="
(cd frontend && npm run build --silent)

echo "All checks passed."
