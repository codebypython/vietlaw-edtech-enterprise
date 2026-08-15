#!/bin/sh
set -eu

DUMP_PATH="${1:-${DUMP_FILE:-}}"
TARGET_DB="${2:-${TARGET_DB:-}}"

if [ -z "$DUMP_PATH" ] || [ ! -f "$DUMP_PATH" ] || [ -z "$TARGET_DB" ]; then
    echo "[ERROR] Usage: CONFIRM_RESTORE_TARGET_DB=<db> restore_postgres.sh <dump_file> <target_db>" >&2
    exit 1
fi
DUMP_PATH="$(cd "$(dirname "$DUMP_PATH")" && pwd)/$(basename "$DUMP_PATH")"

if [ "${CONFIRM_RESTORE_TARGET_DB:-}" != "$TARGET_DB" ]; then
    echo "[ERROR] Safety lock engaged: CONFIRM_RESTORE_TARGET_DB must exactly match '${TARGET_DB}'." >&2
    exit 1
fi

PGHOST="${PGHOST:-127.0.0.1}"
PGPORT="${PGPORT:-5433}"
PGUSER="${PGUSER:-vietlaw_app}"
PG_ADMIN_USE_LOCAL_SUDO="${PG_ADMIN_USE_LOCAL_SUDO:-false}"
if [ "$PG_ADMIN_USE_LOCAL_SUDO" = "true" ]; then
    PG_ADMIN_USER="${PG_ADMIN_USER:-postgres}"
else
    PG_ADMIN_USER="${PG_ADMIN_USER:-$PGUSER}"
fi
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

SHA_PATH="${DUMP_PATH%.dump}.sha256"
if [ -f "$SHA_PATH" ]; then
    echo "[restore] Verifying SHA-256 checksum..."
    (
        cd "$(dirname "$DUMP_PATH")"
        sha256sum -c "$(basename "$SHA_PATH")"
    )
fi

run_admin_psql() {
    target_db="$1"
    sql_cmd="$2"
    if [ "$PG_ADMIN_USE_LOCAL_SUDO" = "true" ]; then
        printf "%s\n" "$sql_cmd" | su - "$PG_ADMIN_USER" -c "psql -v ON_ERROR_STOP=1 -p ${PGPORT} -d '${target_db}' -At"
    else
        printf "%s\n" "$sql_cmd" | psql -v ON_ERROR_STOP=1 -h "$PGHOST" -p "$PGPORT" -U "$PG_ADMIN_USER" -d "$target_db" -At
    fi
}

DB_EXISTS="$(run_admin_psql "postgres" "SELECT 1 FROM pg_database WHERE datname='${TARGET_DB}';" || true)"
if [ "$DB_EXISTS" = "1" ]; then
    TABLE_COUNT="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$TARGET_DB" -Atc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")"
    if [ "${TABLE_COUNT:-0}" -gt 0 ]; then
        echo "[restore] Target database '${TARGET_DB}' is populated (${TABLE_COUNT} tables). Taking pre-restore snapshot..."
        PRE_DIR="${BACKUP_DIR:-./backups}/pre_restore"
        BACKUP_DIR="$PRE_DIR" PGDATABASE="$TARGET_DB" "${SCRIPT_DIR}/backup_postgres.sh"
        echo "[ERROR] Refusing in-place overwrite on non-empty '${TARGET_DB}'. Restore into a clean target database name and cut over DATABASE_URL per DR runbook." >&2
        exit 1
    fi
else
    echo "[restore] Creating target database '${TARGET_DB}' owned by '${PGUSER}'..."
    run_admin_psql "postgres" "CREATE DATABASE \"${TARGET_DB}\" OWNER \"${PGUSER}\";" >/dev/null
fi

run_admin_psql "$TARGET_DB" "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS unaccent; CREATE EXTENSION IF NOT EXISTS pg_trgm; CREATE EXTENSION IF NOT EXISTS pgcrypto;" >/dev/null

RESTORE_LIST_FILE="$(mktemp /tmp/vietlaw_restore_list.XXXXXX)"
chmod 0644 "$RESTORE_LIST_FILE"
trap 'rm -f "$RESTORE_LIST_FILE"' EXIT
pg_restore --list "$DUMP_PATH" | grep -Ev '^[0-9]+; [0-9]+ [0-9]+ (EXTENSION|COMMENT - EXTENSION) ' > "$RESTORE_LIST_FILE"

echo "[restore] Restoring dump into clean database '${TARGET_DB}'..."
if [ "$PG_ADMIN_USE_LOCAL_SUDO" = "true" ]; then
    su - "$PG_ADMIN_USER" -c "pg_restore --no-owner --no-privileges --exit-on-error --use-list='${RESTORE_LIST_FILE}' -p ${PGPORT} -d '${TARGET_DB}' '${DUMP_PATH}'"
    run_admin_psql "$TARGET_DB" "DO \$\$ DECLARE r RECORD; BEGIN FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP EXECUTE format('ALTER TABLE public.%I OWNER TO %I', r.tablename, '${PGUSER}'); END LOOP; FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' LOOP EXECUTE format('ALTER SEQUENCE public.%I OWNER TO %I', r.sequencename, '${PGUSER}'); END LOOP; FOR r IN SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace WHERE n.nspname = 'public' AND t.typtype = 'e' LOOP EXECUTE format('ALTER TYPE public.%I OWNER TO %I', r.typname, '${PGUSER}'); END LOOP; END \$\$;" >/dev/null
else
    pg_restore --no-owner --no-privileges --exit-on-error --use-list="$RESTORE_LIST_FILE" -h "$PGHOST" -p "$PGPORT" -U "$PG_ADMIN_USER" -d "$TARGET_DB" "$DUMP_PATH"
fi

echo "[RESTORE_OK] Successfully restored ${DUMP_PATH} into ${TARGET_DB}."
