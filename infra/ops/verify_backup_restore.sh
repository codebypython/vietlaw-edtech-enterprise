#!/bin/sh
set -eu

DUMP_PATH="${1:-${DUMP_FILE:-}}"
if [ -z "$DUMP_PATH" ] || [ ! -f "$DUMP_PATH" ]; then
    echo "[ERROR] Usage: verify_backup_restore.sh <path_to_dump_file>" >&2
    exit 1
fi
DUMP_PATH="$(cd "$(dirname "$DUMP_PATH")" && pwd)/$(basename "$DUMP_PATH")"

PGHOST="${PGHOST:-127.0.0.1}"
PGPORT="${PGPORT:-5433}"
PGUSER="${PGUSER:-vietlaw_app}"
PG_ADMIN_USE_LOCAL_SUDO="${PG_ADMIN_USE_LOCAL_SUDO:-false}"
if [ "$PG_ADMIN_USE_LOCAL_SUDO" = "true" ]; then
    PG_ADMIN_USER="${PG_ADMIN_USER:-postgres}"
else
    PG_ADMIN_USER="${PG_ADMIN_USER:-$PGUSER}"
fi
DR_VERIFY_DB="${DR_VERIFY_DB:-vietlaw_edtech_dr_verify}"

SHA_PATH="${DUMP_PATH%.dump}.sha256"
if [ ! -f "$SHA_PATH" ]; then
    echo "[ERROR] Missing checksum file: $SHA_PATH" >&2
    exit 1
fi

T_START="$(date +%s)"

echo "[verify 1/3] Checking SHA-256 integrity..."
(
    cd "$(dirname "$DUMP_PATH")"
    sha256sum -c "$(basename "$SHA_PATH")"
)

echo "[verify 2/3] Inspecting binary pg_restore TOC..."
TOC_LIST="$(pg_restore --list "$DUMP_PATH")"
for required_item in \
    "EXTENSION - vector" \
    "TABLE public users" \
    "TABLE public legal_documents" \
    "TABLE public legal_articles" \
    "TABLE public legal_clauses" \
    "TABLE public curriculum_units" \
    "TABLE public study_sessions" \
    "TABLE public study_messages" \
    "TABLE public student_submissions" \
    "TABLE public alembic_version" \
    "ix_legal_clauses_embedding_hnsw" \
    "ix_legal_clauses_tsv" \
    "ix_legal_articles_embedding_hnsw" \
    "ix_legal_articles_tsv" \
    "ix_curriculum_units_tsv"
do
    if ! printf "%s\n" "$TOC_LIST" | grep -q "$required_item"; then
        echo "[ERROR] Dump TOC missing required object: $required_item" >&2
        exit 1
    fi
done
echo "[verify 2/3] TOC check passed (all 9 tables + pgvector extension + HNSW/GIN indexes present)."

echo "[verify 3/3] Non-destructive restore into isolated DR verification database..."
run_admin_psql() {
    target_db="$1"
    sql_cmd="$2"
    if [ "$PG_ADMIN_USE_LOCAL_SUDO" = "true" ]; then
        printf "%s\n" "$sql_cmd" | su - "$PG_ADMIN_USER" -c "psql -v ON_ERROR_STOP=1 -p ${PGPORT} -d '${target_db}' -At"
    else
        printf "%s\n" "$sql_cmd" | psql -v ON_ERROR_STOP=1 -h "$PGHOST" -p "$PGPORT" -U "$PG_ADMIN_USER" -d "$target_db" -At
    fi
}

DB_EXISTS="$(run_admin_psql "postgres" "SELECT 1 FROM pg_database WHERE datname='${DR_VERIFY_DB}';" || true)"
ACTUAL_DB="$DR_VERIFY_DB"
if [ "$DB_EXISTS" = "1" ]; then
    ACTUAL_DB="${DR_VERIFY_DB}_$(date -u +%Y%m%d_%H%M%S)"
    echo "[verify 3/3] Base DR DB '${DR_VERIFY_DB}' already exists; creating isolated DB '${ACTUAL_DB}'."
fi

run_admin_psql "postgres" "CREATE DATABASE \"${ACTUAL_DB}\" OWNER \"${PGUSER}\";" >/dev/null
run_admin_psql "$ACTUAL_DB" "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS unaccent; CREATE EXTENSION IF NOT EXISTS pg_trgm; CREATE EXTENSION IF NOT EXISTS pgcrypto;" >/dev/null

RESTORE_LIST_FILE="$(mktemp /tmp/vietlaw_restore_list.XXXXXX)"
chmod 0644 "$RESTORE_LIST_FILE"
trap 'rm -f "$RESTORE_LIST_FILE"' EXIT
printf "%s\n" "$TOC_LIST" | grep -Ev '^[0-9]+; [0-9]+ [0-9]+ (EXTENSION|COMMENT - EXTENSION) ' > "$RESTORE_LIST_FILE"

if [ "$PG_ADMIN_USE_LOCAL_SUDO" = "true" ]; then
    su - "$PG_ADMIN_USER" -c "pg_restore --no-owner --no-privileges --exit-on-error --use-list='${RESTORE_LIST_FILE}' -p ${PGPORT} -d '${ACTUAL_DB}' '${DUMP_PATH}'"
    run_admin_psql "$ACTUAL_DB" "DO \$\$ DECLARE r RECORD; BEGIN FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP EXECUTE format('ALTER TABLE public.%I OWNER TO %I', r.tablename, '${PGUSER}'); END LOOP; FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' LOOP EXECUTE format('ALTER SEQUENCE public.%I OWNER TO %I', r.sequencename, '${PGUSER}'); END LOOP; FOR r IN SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace WHERE n.nspname = 'public' AND t.typtype = 'e' LOOP EXECUTE format('ALTER TYPE public.%I OWNER TO %I', r.typname, '${PGUSER}'); END LOOP; END \$\$;" >/dev/null
else
    pg_restore --no-owner --no-privileges --exit-on-error --use-list="$RESTORE_LIST_FILE" -h "$PGHOST" -p "$PGPORT" -U "$PG_ADMIN_USER" -d "$ACTUAL_DB" "$DUMP_PATH"
fi

RESTORED_ALEMBIC="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$ACTUAL_DB" -Atc "SELECT version_num FROM alembic_version LIMIT 1;")"
RESTORED_DOCS="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$ACTUAL_DB" -Atc "SELECT count(*) FROM legal_documents;")"
RESTORED_ARTS="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$ACTUAL_DB" -Atc "SELECT count(*) FROM legal_articles;")"
RESTORED_CLAUSES="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$ACTUAL_DB" -Atc "SELECT count(*) FROM legal_clauses;")"
RESTORED_UNITS="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$ACTUAL_DB" -Atc "SELECT count(*) FROM curriculum_units;")"
VECTOR_HIT="$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$ACTUAL_DB" -Atc "SELECT lc.clause_path || '|' || round((lc.embedding <=> (SELECT embedding FROM legal_clauses LIMIT 1))::numeric, 6) FROM legal_clauses lc ORDER BY lc.embedding <=> (SELECT embedding FROM legal_clauses LIMIT 1) ASC LIMIT 1;")"

if [ "$RESTORED_ALEMBIC" != "0002_wave2_sessions_submissions" ]; then
    echo "[ERROR] Unexpected alembic_version in ${ACTUAL_DB}: ${RESTORED_ALEMBIC}" >&2
    exit 1
fi
if [ "$RESTORED_DOCS" -lt 17 ] || [ "$RESTORED_ARTS" -lt 263 ] || [ "$RESTORED_CLAUSES" -lt 998 ] || [ "$RESTORED_UNITS" -lt 71 ]; then
    echo "[ERROR] Row count verification failed: docs=${RESTORED_DOCS}, articles=${RESTORED_ARTS}, clauses=${RESTORED_CLAUSES}, units=${RESTORED_UNITS}" >&2
    exit 1
fi
if [ -z "$VECTOR_HIT" ]; then
    echo "[ERROR] pgvector cosine distance query returned empty result." >&2
    exit 1
fi

T_END="$(date +%s)"
RTO_SECS="$((T_END - T_START))"

echo "DR_VERIFY_DB=${ACTUAL_DB}"
echo "RESTORED_ALEMBIC=${RESTORED_ALEMBIC}"
echo "RESTORED_DOCS=${RESTORED_DOCS}"
echo "RESTORED_ARTS=${RESTORED_ARTS}"
echo "RESTORED_CLAUSES=${RESTORED_CLAUSES}"
echo "RESTORED_UNITS=${RESTORED_UNITS}"
echo "PGVECTOR_PROBE=${VECTOR_HIT}"
echo "RTO_SECONDS=${RTO_SECS}"
echo "[DR_VERIFY_PASS] Verified restore into ${ACTUAL_DB} in ${RTO_SECS}s."
