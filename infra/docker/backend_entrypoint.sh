#!/bin/sh
set -eu

if [ "${RUN_MIGRATIONS_ON_START:-true}" = "true" ]; then
    echo "[entrypoint] Running Alembic migrations (upgrade head)..."
    alembic upgrade head
fi

if [ "${SEED_CORPUS_ON_EMPTY:-false}" = "true" ]; then
    echo "[entrypoint] Checking if corpus seed is required..."
    python -m app.cli.seed_database --if-empty
fi

WORKERS="${UVICORN_WORKERS:-2}"
FORWARDED_IPS="${TRUSTED_PROXY_IPS:-127.0.0.1}"

echo "[entrypoint] Starting uvicorn (workers=${WORKERS})..."
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8010}" \
    --workers "${WORKERS}" \
    --proxy-headers \
    --forwarded-allow-ips "${FORWARDED_IPS}"
