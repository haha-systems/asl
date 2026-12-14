#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

BACKEND_HOST="${ASL_HOST:-127.0.0.1}"
BACKEND_PORT="${ASL_PORT:-8000}"

cleanup() {
  if [[ -n "${BACKEND_PID:-}" ]]; then
    kill "$BACKEND_PID" 2>/dev/null || true
  fi
  if [[ -n "${FRONTEND_PID:-}" ]]; then
    kill "$FRONTEND_PID" 2>/dev/null || true
  fi
}

trap cleanup EXIT INT TERM

echo "Starting ASL FastAPI backend on http://${BACKEND_HOST}:${BACKEND_PORT}..."
uv run asl-server --host "$BACKEND_HOST" --port "$BACKEND_PORT" &
BACKEND_PID=$!

echo "Starting ASL Research Console (Vite) on http://127.0.0.1:5173..."
npm --prefix "$ROOT_DIR/frontend" run dev -- --host 127.0.0.1 --port 5173 &
FRONTEND_PID=$!

wait
