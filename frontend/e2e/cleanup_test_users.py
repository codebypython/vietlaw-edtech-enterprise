"""Strictly scoped E2E teardown (Zero Table-Wipe, exact email & doc_code lists via CASCADE)."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from dotenv import dotenv_values
from redis.asyncio import Redis
from sqlalchemy import delete

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

env_file_name = os.environ.get("VIETLAW_E2E_ENV_FILE", ".env.test")
for key, val in dotenv_values(ROOT_DIR / env_file_name).items():
    if val is not None and key not in os.environ:
        os.environ[key] = val

from app.core.config import get_settings  # noqa: E402
from app.db.session import build_async_engine, build_session_factory  # noqa: E402
from app.models.user import User  # noqa: E402
from app.modules.corpus.repository import CorpusRepository  # noqa: E402


async def run_scoped_cleanup(
    emails: list[str],
    doc_codes: list[str],
    reset_rate_limits: bool = False,
) -> tuple[int, int, int]:
    norm_emails = [e.strip().lower() for e in emails if e.strip()]
    norm_codes = [c.strip().upper() for c in doc_codes if c.strip()]
    deleted_users = 0
    cleared_rl_keys = 0
    settings = get_settings()

    if reset_rate_limits:
        redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
        try:
            rl_keys = [k async for k in redis_client.scan_iter(match="rl:*")]
            if rl_keys:
                cleared_rl_keys = int(await redis_client.delete(*rl_keys))
        finally:
            await redis_client.aclose()

    if norm_emails or norm_codes:
        engine = build_async_engine(settings.database_url)
        factory = build_session_factory(engine)
        try:
            async with factory() as session:
                if norm_emails:
                    res = await session.execute(delete(User).where(User.email.in_(norm_emails)))
                    await session.commit()
                    deleted_users = int(res.rowcount or 0)
                if norm_codes:
                    repo = CorpusRepository(session)
                    await repo.delete_documents_by_codes(norm_codes)
        finally:
            await engine.dispose()

    return deleted_users, len(norm_codes), cleared_rl_keys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("emails", nargs="*", default=[])
    parser.add_argument("--doc-codes", nargs="*", default=[])
    parser.add_argument("--reset-rate-limits", action="store_true")
    args = parser.parse_args()

    u_cnt, d_cnt, rl_cnt = asyncio.run(
        run_scoped_cleanup(args.emails, args.doc_codes, args.reset_rate_limits)
    )
    print(
        f"E2E_CLEANUP_OK: deleted_users={u_cnt}, cleaned_docs={d_cnt}, cleared_rl_keys={rl_cnt}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
