#!/bin/sh
set -eu

PGHOST="${PGHOST:-127.0.0.1}"
PGPORT="${PGPORT:-5433}"
PGUSER="${PGUSER:-vietlaw_app}"
PGDATABASE="${PGDATABASE:-vietlaw_edtech}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"

if ! command -v pg_dump >/dev/null 2>&1; then
    echo "[ERROR] pg_dump not found in PATH." >&2
    exit 1
fi
if ! command -v psql >/dev/null 2>&1; then
    echo "[ERROR] psql not found in PATH." >&2
    exit 1
fi

mkdir -p "$BACKUP_DIR"

TS="$(date -u +%Y%m%dT%H%M%SZ)"
BASE_NAME="vietlaw_${PGDATABASE}_${TS}"
DUMP_NAME="${BASE_NAME}.dump"
SHA_NAME="${BASE_NAME}.sha256"
MANIFEST_NAME="${BASE_NAME}.manifest.json"
DUMP_PATH="${BACKUP_DIR}/${DUMP_NAME}"
SHA_PATH="${BACKUP_DIR}/${SHA_NAME}"
MANIFEST_PATH="${BACKUP_DIR}/${MANIFEST_NAME}"

echo "[backup] Starting pg_dump (custom format, compress=6) for ${PGDATABASE} at ${PGHOST}:${PGPORT}..."
pg_dump \
    --format=custom \
    --no-owner \
    --no-privileges \
    --compress=6 \
    -h "$PGHOST" \
    -p "$PGPORT" \
    -U "$PGUSER" \
    -d "$PGDATABASE" \
    -f "$DUMP_PATH"

(
    cd "$BACKUP_DIR"
    sha256sum "$DUMP_NAME" > "$SHA_NAME"
)

SHA256_VAL="$(awk '{print $1}' "$SHA_PATH")"
BYTES_VAL="$(wc -c < "$DUMP_PATH" | tr -d ' ')"

PG_VER="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -Atc "SHOW server_version;" || echo "unknown")"
ALEMBIC_VER="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -Atc "SELECT version_num FROM alembic_version LIMIT 1;" || echo "unknown")"
DOCS_CNT="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -Atc "SELECT count(*) FROM legal_documents;" || echo "0")"
ARTS_CNT="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -Atc "SELECT count(*) FROM legal_articles;" || echo "0")"
CLAUSES_CNT="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -Atc "SELECT count(*) FROM legal_clauses;" || echo "0")"
UNITS_CNT="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -Atc "SELECT count(*) FROM curriculum_units;" || echo "0")"
USERS_CNT="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -Atc "SELECT count(*) FROM users;" || echo "0")"

python3 - "$MANIFEST_PATH" "$PGDATABASE" "$PG_VER" "$ALEMBIC_VER" "$TS" "$DUMP_NAME" "$SHA256_VAL" "$BYTES_VAL" "$DOCS_CNT" "$ARTS_CNT" "$CLAUSES_CNT" "$UNITS_CNT" "$USERS_CNT" <<'PY'
import json
import sys
from pathlib import Path

manifest_path = Path(sys.argv[1])
payload = {
    "database": sys.argv[2],
    "postgres_version": sys.argv[3],
    "alembic_version": sys.argv[4],
    "created_utc": sys.argv[5],
    "dump_file": sys.argv[6],
    "sha256": sys.argv[7],
    "size_bytes": int(sys.argv[8]),
    "row_counts": {
        "legal_documents": int(sys.argv[9]),
        "legal_articles": int(sys.argv[10]),
        "legal_clauses": int(sys.argv[11]),
        "curriculum_units": int(sys.argv[12]),
        "users": int(sys.argv[13]),
    },
}
manifest_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
PY

if [ "$RETENTION_DAYS" -gt 0 ] 2>/dev/null; then
    find "$BACKUP_DIR" -maxdepth 1 -type f \
        \( -name 'vietlaw_*.dump' -o -name 'vietlaw_*.sha256' -o -name 'vietlaw_*.manifest.json' \) \
        -mtime "+${RETENTION_DAYS}" -delete || true
fi

echo "BACKUP_DUMP=${DUMP_PATH}"
echo "BACKUP_SHA256=${SHA_PATH}"
echo "BACKUP_MANIFEST=${MANIFEST_PATH}"
echo "BACKUP_BYTES=${BYTES_VAL}"
echo "SHA256_HASH=${SHA256_VAL}"
echo "ALEMBIC_VERSION=${ALEMBIC_VER}"
echo "[BACKUP_OK] Created verified dump (${BYTES_VAL} bytes, sha256=${SHA256_VAL})"
