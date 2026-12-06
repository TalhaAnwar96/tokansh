#!/usr/bin/env bash
# Start the TokANSH API on a host such as Render: migrate, seed demo users, serve.
# Safe to run on every boot (migrations and seed are idempotent).
#
# SEED_SHOWCASE_ON_START=1 also runs main's showcase provisioning (scripts/seed_showcase.py) once the
# API is up: real DRUNIX registrations, issuances and transfers through the configured gateway. It is
# resume-safe (fixed idempotency keys), but set it only for the one deploy that loads the data, then
# remove it. Progress is in the logs; the last line is "SHOWCASE_SEED: DONE" or "SHOWCASE_SEED: FAILED".
set -euo pipefail
cd "$(dirname "$0")/.."
alembic upgrade head
python -m scripts.seed_demo --with-showcase
PORT="${PORT:-8000}"
if [ "${SEED_SHOWCASE_ON_START:-}" = "1" ]; then
  (
    python - "$PORT" <<'PY'
import sys, time, urllib.request
for _ in range(90):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{sys.argv[1]}/health", timeout=2)
        break
    except Exception:
        time.sleep(2)
PY
    echo "SHOWCASE_SEED: starting"
    if python -u -m scripts.seed_showcase --apply --allow-live-writes --api "http://127.0.0.1:$PORT"; then
      echo "SHOWCASE_SEED: DONE"
    else
      echo "SHOWCASE_SEED: FAILED (see the lines above)"
    fi
  ) &
fi
exec uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --proxy-headers --forwarded-allow-ips='*'
