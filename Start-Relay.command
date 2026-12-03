#!/bin/bash
# Open the locally packaged RELAY application on macOS.
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null; then
  printf '%s\n' 'Python 3.12 or later is required.'
  exit 1
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' || {
  printf '%s\n' 'Python 3.12 or later is required.'
  exit 1
}
if [[ ! -d .venv ]]; then
  python3 -m venv .venv
fi
if [[ ! -f .venv/relay-dependencies ]] || ! cmp -s requirements.txt .venv/relay-dependencies; then
  .venv/bin/python -m pip install -r requirements.txt
  cp requirements.txt .venv/relay-dependencies
fi
if [[ ! -f web/dist/index.html ]]; then
  if ! command -v npm >/dev/null; then
    printf '%s\n' 'Node.js is required to rebuild the web console.'
    exit 1
  fi
  npm --prefix web ci
  npm --prefix web run build
fi
export RELAY_PORT="${RELAY_PORT:-8765}"
if curl -fsS "http://127.0.0.1:${RELAY_PORT}/api/v1/health" >/dev/null 2>&1; then
  open "http://127.0.0.1:${RELAY_PORT}/"
  exit 0
fi
.venv/bin/python -m relay.dev &
relay_pid=$!
trap 'kill "$relay_pid" 2>/dev/null || true' EXIT
trap 'exit 130' INT TERM
for attempt in {1..40}; do
  if curl -fsS "http://127.0.0.1:${RELAY_PORT}/api/v1/health" >/dev/null 2>&1; then
    open "http://127.0.0.1:${RELAY_PORT}/"
    wait "$relay_pid"
    exit 0
  fi
  kill -0 "$relay_pid" 2>/dev/null || break
  sleep 0.25
done
printf '%s\n' 'RELAY did not start. Check the error shown above.'
exit 1
