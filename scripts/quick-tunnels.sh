#!/usr/bin/env bash
# Development only: run RELAY behind one Cloudflare Quick Tunnel.
#
#   console tunnel -> http://127.0.0.1:$RELAY_PORT   (password-protected console)
#
# Quick Tunnel addresses change on every start unless RELAY_PUBLIC_ORIGIN gives a
# permanent console address (e.g. Tailscale Funnel). There is no OAuth or media
# gateway to register anymore — the Instagram integration posts directly from the
# server. Stop everything with Ctrl+C.
set -euo pipefail
cd "$(dirname "$0")/.."

PORT="${RELAY_PORT:-8765}"
STATE="${RELAY_TUNNEL_STATE:-$PWD/data/tunnels}"
PY="${RELAY_PYTHON:-$PWD/.venv/bin/python}"
CLOUDFLARED="${CLOUDFLARED:-cloudflared}"

command -v "$CLOUDFLARED" >/dev/null || { echo "cloudflared is not on PATH." >&2; exit 1; }
[[ -x "$PY" ]] || { echo "Python environment not found at $PY. Create .venv first." >&2; exit 1; }
[[ -f .env ]] || { echo ".env not found. Copy .env.example to .env and fill it in." >&2; exit 1; }
if curl -fsS "http://127.0.0.1:${PORT}/api/v1/health" >/dev/null 2>&1; then
  echo "Something is already serving port ${PORT}. Stop it first." >&2; exit 1
fi
mkdir -p "$STATE"
chmod 700 "$STATE"

pids=()
cleanup() {
  trap - EXIT INT TERM
  echo; echo "Stopping RELAY and tunnel…"
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# A permanent console address (e.g. Tailscale Funnel) replaces the quick tunnel.
# Set RELAY_PUBLIC_ORIGIN in .env or the environment, e.g. https://my-pc.tail1234.ts.net
PUBLIC_ORIGIN="${RELAY_PUBLIC_ORIGIN:-$("$PY" -c 'from dotenv import dotenv_values; print(dotenv_values(".env").get("RELAY_PUBLIC_ORIGIN") or "")')}"
PUBLIC_ORIGIN="${PUBLIC_ORIGIN%/}"
if [[ -n "$PUBLIC_ORIGIN" ]]; then
  [[ "$PUBLIC_ORIGIN" == https://* ]] || { echo "RELAY_PUBLIC_ORIGIN must start with https://" >&2; exit 1; }
  echo "Using the permanent console address ${PUBLIC_ORIGIN} (keep it pointed at port ${PORT})."
  CONSOLE="$PUBLIC_ORIGIN"
else
  echo "Opening the console tunnel…"
  "$CLOUDFLARED" tunnel --no-autoupdate --protocol http2 --url "http://127.0.0.1:${PORT}" >"$STATE/console-tunnel.log" 2>&1 &
  CONSOLE_PID=$!
  pids+=("$CONSOLE_PID")
  CONSOLE=""
  for _ in $(seq 1 90); do
    CONSOLE="$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$STATE/console-tunnel.log" | head -1 || true)"
    [[ -n "$CONSOLE" ]] && break
    kill -0 "$CONSOLE_PID" 2>/dev/null || { echo "The console tunnel exited:" >&2; tail -5 "$STATE/console-tunnel.log" >&2; exit 1; }
    sleep 1
  done
  [[ -n "$CONSOLE" ]] || { echo "Cloudflare did not allocate a console address in time." >&2; exit 1; }
fi

echo "Starting RELAY…"
RELAY_PORT="$PORT" "$PY" -m relay.dev >"$STATE/relay.log" 2>&1 &
RELAY_PID=$!
pids+=("$RELAY_PID")
for _ in $(seq 1 60); do
  curl -fsS "http://127.0.0.1:${PORT}/api/v1/health" >/dev/null 2>&1 && break
  kill -0 "$RELAY_PID" 2>/dev/null || { echo "RELAY exited:" >&2; tail -15 "$STATE/relay.log" >&2; exit 1; }
  sleep 1
done

cat <<INFO

  RELAY console   ${CONSOLE}

  Instagram publishing and commenting run from the server via instagrapi; no
  callback URL or public media origin needs to be registered anywhere.
  Press Ctrl+C to stop.

INFO

wait -n "${pids[@]}"
echo "A process exited. Check the logs in $STATE." >&2
