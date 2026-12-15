#!/usr/bin/env bash
# Start the API and the web dev server together; Ctrl-C stops both.
set -euo pipefail
cd "$(dirname "$0")/.."

VENV_BIN="${VENV:-.venv}/bin"
if [[ ! -x "$VENV_BIN/uvicorn" ]]; then
  echo "Backend dependencies are missing — run 'make install' first." >&2
  exit 1
fi
if [[ ! -d web/node_modules ]]; then
  echo "Frontend dependencies are missing — run 'make install' first." >&2
  exit 1
fi

"$VENV_BIN/uvicorn" app.api.main:app --reload --port "${API_PORT:-8000}" &
API_PID=$!
trap 'kill "$API_PID" 2>/dev/null || true' EXIT INT TERM

echo "API  → http://localhost:${API_PORT:-8000}/docs"
echo "Web  → http://localhost:5173"
(cd web && npm run dev -- --clearScreen false)
