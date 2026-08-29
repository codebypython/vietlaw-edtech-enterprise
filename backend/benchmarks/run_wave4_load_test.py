"""Wave 4 End-to-End Load, SSE Disconnect Storm, Event-Loop & Rate-Limit Verification.

Boots a live uvicorn server connected to real PostgreSQL 18 + pgvector + Redis, runs:
  1. 40-concurrency mixed async workload (Corpus Search, Symbolic, Grader, SSE, Upload+Health)
  2. 25-client abrupt SSE disconnect storm (verifying 0 pool exhaustion & ready=200)
  3. Headless Locust run (-u 30 -r 10 -t 10s --exit-code-on-error 1 --json)
  4. Rate-Limit flood (429 + Retry-After + X-RateLimit-* + TTL > 0 + clean recovery)
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from docx import Document as DocxDocument
from dotenv import dotenv_values
from redis.asyncio import Redis
from sqlalchemy import delete

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_ENV_PATH = REPO_ROOT / (".env.test" if (REPO_ROOT / ".env.test").exists() else ".env")
for _k, _v in dotenv_values(_ENV_PATH).items():
    if _v is not None:
        os.environ[_k] = _v

from app.core.config import get_settings  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.db.session import build_async_engine, build_session_factory  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402

get_settings.cache_clear()


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 3)


def _build_sample_docx_bytes() -> bytes:
    doc = DocxDocument()
    doc.add_paragraph("Phần I: Bài tập tình huống")
    for i in range(1, 5):
        doc.add_paragraph(
            f"Câu {i}: Phân tích cấu thành vi phạm pháp luật trộm cắp tài sản đợt {i}."
        )
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


async def _wait_for_server_ready(base_url: str, timeout_s: float = 25.0) -> None:
    deadline = time.perf_counter() + timeout_s
    async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
        while time.perf_counter() < deadline:
            try:
                r = await client.get("/api/v1/health/ready")
                if r.status_code == 200 and r.json().get("status") == "ready":
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.25)
    raise RuntimeError(f"uvicorn server at {base_url} did not become ready within {timeout_s}s")


async def _provision_load_users(
    *,
    student_count: int = 40,
    lecturer_count: int = 5,
) -> tuple[dict[str, list[dict[str, str]]], list[str]]:
    settings = get_settings()
    engine = build_async_engine(settings.database_url)
    factory = build_session_factory(engine)
    pw_hash = hash_password("Wave4LoadTest_Strong2026")
    created_emails: list[str] = []
    tokens_by_role: dict[str, list[dict[str, str]]] = {"student": [], "lecturer": []}

    try:
        async with factory() as db:
            batch_id = uuid4().hex[:8]
            for i in range(student_count):
                email = f"load_st_{batch_id}_{i:02d}@example.com"
                u = User(
                    email=email,
                    password_hash=pw_hash,
                    full_name=f"Load Student {i}",
                    role=UserRole.STUDENT,
                    is_active=True,
                )
                db.add(u)
                created_emails.append(email)
                tokens_by_role["student"].append({"email": email, "user_obj": u})  # type: ignore[dict-item]
            for j in range(lecturer_count):
                email = f"load_lec_{batch_id}_{j:02d}@example.com"
                u = User(
                    email=email,
                    password_hash=pw_hash,
                    full_name=f"Load Lecturer {j}",
                    role=UserRole.LECTURER,
                    is_active=True,
                )
                db.add(u)
                created_emails.append(email)
                tokens_by_role["lecturer"].append({"email": email, "user_obj": u})  # type: ignore[dict-item]
            await db.commit()

            for role_key, items in tokens_by_role.items():
                formatted: list[dict[str, str]] = []
                for item in items:
                    user_ent: User = item["user_obj"]  # type: ignore[assignment]
                    tok, _ = create_access_token(
                        user_id=user_ent.id,
                        email=user_ent.email,
                        role=user_ent.role.value,
                        settings=settings,
                    )
                    formatted.append({"email": user_ent.email, "access_token": tok})
                tokens_by_role[role_key] = formatted
    finally:
        await engine.dispose()

    return tokens_by_role, created_emails


async def _cleanup_load_users(emails: list[str]) -> None:
    if not emails:
        return
    settings = get_settings()
    engine = build_async_engine(settings.database_url)
    factory = build_session_factory(engine)
    try:
        async with factory() as db:
            await db.execute(delete(User).where(User.email.in_(emails)))
            await db.commit()
    finally:
        await engine.dispose()


async def _reset_redis_db() -> None:
    settings = get_settings()
    r = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        await r.flushdb()
    finally:
        await r.aclose()


async def _run_stage1_concurrent_storm(
    base_url: str,
    student_tokens: list[dict[str, str]],
) -> dict[str, Any]:
    latencies_ms: list[float] = []
    sse_ttft_ms: list[float] = []
    guardrail_ms_list: list[float] = []
    health_during_upload_ms: list[float] = []
    status_counts: dict[int, int] = {}
    errors_5xx = 0
    sample_docx = _build_sample_docx_bytes()

    async with httpx.AsyncClient(
        base_url=base_url,
        timeout=30.0,
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=50),
    ) as client:
        async def _worker(idx: int) -> None:
            nonlocal errors_5xx
            tok = student_tokens[idx % len(student_tokens)]["access_token"]
            headers = {"Authorization": f"Bearer {tok}"}

            # 1. Corpus hybrid search
            t0 = time.perf_counter()
            r_search = await client.post(
                "/api/v1/corpus/search",
                headers=headers,
                json={"query": "Điều 644 BLDS 2015 kỷ phần bắt buộc", "top_k": 5},
            )
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            status_counts[r_search.status_code] = status_counts.get(r_search.status_code, 0) + 1
            if r_search.status_code >= 500:
                errors_5xx += 1

            # 2. Symbolic verification
            t1 = time.perf_counter()
            r_sym = await client.post(
                "/api/v1/verify/inheritance",
                headers=headers,
                json={
                    "query": (
                        "Ông A có tài sản riêng 900 triệu đồng, chết không di chúc, "
                        "để lại vợ B và 2 con C1, C2."
                    )
                },
            )
            latencies_ms.append((time.perf_counter() - t1) * 1000.0)
            status_counts[r_sym.status_code] = status_counts.get(r_sym.status_code, 0) + 1
            if r_sym.status_code >= 500:
                errors_5xx += 1

            # 3. Full SSE chat stream
            t2 = time.perf_counter()
            first_delta_ms: float | None = None
            async with client.stream(
                "POST",
                "/api/v1/study/chat",
                headers=headers,
                json={
                    "query": (
                        "Phân tích cấu thành vi phạm pháp luật của hành vi trộm cắp tài sản."
                    ),
                    "study_mode": "EXAM_BAREM_SOLVER",
                    "stream": True,
                },
            ) as r_sse:
                status_counts[r_sse.status_code] = status_counts.get(r_sse.status_code, 0) + 1
                if r_sse.status_code >= 500:
                    errors_5xx += 1
                current_ev = ""
                async for line in r_sse.aiter_lines():
                    if line.startswith("event: "):
                        current_ev = line[7:].strip()
                    elif line.startswith("data: "):
                        if first_delta_ms is None and current_ev in (
                            "think_delta",
                            "answer_delta",
                        ):
                            first_delta_ms = (time.perf_counter() - t2) * 1000.0
                        if current_ev == "citation_audit":
                            audit_data = json.loads(line[6:].strip())
                            guardrail_ms_list.append(float(audit_data["latency_ms"]))
            latencies_ms.append((time.perf_counter() - t2) * 1000.0)
            if first_delta_ms is not None:
                sse_ttft_ms.append(first_delta_ms)

        async def _upload_worker(idx: int) -> None:
            nonlocal errors_5xx
            tok = student_tokens[idx % len(student_tokens)]["access_token"]
            r_up = await client.post(
                "/api/v1/study/extract-document",
                headers={"Authorization": f"Bearer {tok}"},
                files={
                    "file": (
                        f"exam_{idx}.docx",
                        sample_docx,
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
            status_counts[r_up.status_code] = status_counts.get(r_up.status_code, 0) + 1
            if r_up.status_code >= 500:
                errors_5xx += 1

        async def _health_probe() -> None:
            nonlocal errors_5xx
            for _ in range(10):
                tp = time.perf_counter()
                rh = await client.get("/api/v1/health/live")
                health_during_upload_ms.append((time.perf_counter() - tp) * 1000.0)
                if rh.status_code >= 500:
                    errors_5xx += 1
                await asyncio.sleep(0.05)

        t_stage = time.perf_counter()
        await asyncio.gather(
            *[_worker(i) for i in range(40)],
            *[_upload_worker(i) for i in range(6)],
            _health_probe(),
        )
        elapsed_s = round(time.perf_counter() - t_stage, 3)

    return {
        "concurrent_workers": 40,
        "total_requests": sum(status_counts.values()),
        "elapsed_seconds": elapsed_s,
        "status_counts": status_counts,
        "errors_5xx": errors_5xx,
        "latency_ms": {
            "p50": _percentile(latencies_ms, 50),
            "p95": _percentile(latencies_ms, 95),
            "p99": _percentile(latencies_ms, 99),
        },
        "sse_ttft_ms": {
            "p50": _percentile(sse_ttft_ms, 50),
            "p95": _percentile(sse_ttft_ms, 95),
        },
        "guardrail_ms": {
            "p50": _percentile(guardrail_ms_list, 50),
            "p95": _percentile(guardrail_ms_list, 95),
        },
        "health_probe_during_upload_p95_ms": _percentile(health_during_upload_ms, 95),
    }


async def _run_stage2_sse_disconnect_storm(
    base_url: str,
    student_tokens: list[dict[str, str]],
) -> dict[str, Any]:
    aborted_count = 0
    async with httpx.AsyncClient(
        base_url=base_url,
        timeout=20.0,
        limits=httpx.Limits(max_connections=60),
    ) as client:
        async def _abort_one(idx: int) -> None:
            nonlocal aborted_count
            tok = student_tokens[idx % len(student_tokens)]["access_token"]
            async with client.stream(
                "POST",
                "/api/v1/study/chat",
                headers={"Authorization": f"Bearer {tok}"},
                json={
                    "query": f"Hỏi đáp pháp luật đại cương tình huống ngắt kết nối {idx}.",
                    "stream": True,
                },
            ) as resp:
                if resp.status_code == 200:
                    async for _line in resp.aiter_lines():
                        aborted_count += 1
                        break

        await asyncio.gather(*[_abort_one(i) for i in range(25)])
        ready_resp = await client.get("/api/v1/health/ready")
        followup_resp = await client.post(
            "/api/v1/verify/criminal-age",
            headers={"Authorization": f"Bearer {student_tokens[0]['access_token']}"},
            json={"query": "Nam 15 tuổi giết người Điều 123 BLHS."},
        )

    return {
        "aborted_streams": aborted_count,
        "health_ready_status": ready_resp.status_code,
        "health_ready_body": ready_resp.json(),
        "post_storm_db_verify_status": followup_resp.status_code,
    }


def _run_stage3_locust(
    base_url: str,
    tokens_file: Path,
) -> dict[str, Any]:
    env = os.environ.copy()
    env["VIETLAW_LOAD_TOKENS_FILE"] = str(tokens_file)
    locustfile = Path(__file__).resolve().parent / "locustfile.py"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "locust",
            "-f",
            str(locustfile),
            "--headless",
            "-u",
            "30",
            "-r",
            "10",
            "-t",
            "10s",
            "--host",
            base_url,
            "--only-summary",
            "--exit-code-on-error",
            "1",
            "--json",
        ],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Locust headless run failed (exit={proc.returncode}):\n"
            f"STDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-1500:]}"
        )

    # Extract JSON array/object printed by --json
    parsed_stats: Any = []
    stdout_txt = proc.stdout.strip()
    json_start = stdout_txt.find("[")
    if json_start == -1:
        json_start = stdout_txt.find("{")
    if json_start != -1:
        try:
            parsed_stats = json.loads(stdout_txt[json_start:])
        except json.JSONDecodeError:
            parsed_stats = []

    total_reqs = 0
    total_fails = 0
    max_p95 = 0.0
    if isinstance(parsed_stats, list):
        for entry in parsed_stats:
            if not isinstance(entry, dict):
                continue
            if entry.get("name") == "Aggregated" or len(parsed_stats) == 1:
                total_reqs = int(entry.get("num_requests", 0))
                total_fails = int(entry.get("num_failures", 0))
            if entry.get("num_failures", 0):
                total_fails = max(total_fails, int(entry["num_failures"]))
            # Compute p95 from response_times if present
            rt_map = entry.get("response_times") or {}
            if isinstance(rt_map, dict) and rt_map:
                numeric_rts = [float(k) for k in rt_map]
                if numeric_rts:
                    max_p95 = max(max_p95, max(numeric_rts))

    if total_reqs == 0 and isinstance(parsed_stats, list):
        total_reqs = sum(
            int(e.get("num_requests", 0))
            for e in parsed_stats
            if isinstance(e, dict) and e.get("name") != "Aggregated"
        )
        total_fails = sum(
            int(e.get("num_failures", 0))
            for e in parsed_stats
            if isinstance(e, dict) and e.get("name") != "Aggregated"
        )

    return {
        "exit_code": proc.returncode,
        "users": 30,
        "duration_s": 10,
        "total_requests": total_reqs,
        "total_failures": total_fails,
        "max_observed_ms": max_p95,
    }


async def _run_stage4_rate_limit_flood(
    base_url: str,
    student_tokens: list[dict[str, str]],
) -> dict[str, Any]:
    await _reset_redis_db()
    settings = get_settings()
    tok = student_tokens[0]["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
        # Flood authenticated per-user bucket past rate_limit_study_rpm
        flood_codes: list[int] = []
        last_429_headers: dict[str, str] = {}
        for _ in range(settings.rate_limit_study_rpm + 5):
            r = await client.post(
                "/api/v1/verify/guardrail",
                headers=headers,
                json={"text": "Điều 12 BLHS 2015"},
            )
            flood_codes.append(r.status_code)
            if r.status_code == 429:
                last_429_headers = {
                    "Retry-After": r.headers.get("Retry-After", ""),
                    "X-RateLimit-Limit": r.headers.get("X-RateLimit-Limit", ""),
                    "X-RateLimit-Remaining": r.headers.get("X-RateLimit-Remaining", ""),
                    "X-RateLimit-Reset": r.headers.get("X-RateLimit-Reset", ""),
                }

        # Flood /auth/login IP bucket past rate_limit_auth_rpm
        auth_codes: list[int] = []
        for _ in range(settings.rate_limit_auth_rpm + 3):
            ra = await client.post(
                "/api/v1/auth/login",
                json={"email": "missing_rl_test@example.com", "password": "BadPassword123"},
            )
            auth_codes.append(ra.status_code)

        # Verify all Redis rl:* keys have positive TTL (never -1)
        r_client = Redis.from_url(settings.redis_url, decode_responses=True)
        bad_ttls: list[tuple[str, int]] = []
        try:
            async for key in r_client.scan_iter(match="rl:*"):
                t_val = int(await r_client.ttl(key))
                if t_val <= 0:
                    bad_ttls.append((str(key), t_val))
        finally:
            await r_client.aclose()

        # Verify clean recovery after clearing Redis RL keys
        await _reset_redis_db()
        recovery = await client.post(
            "/api/v1/verify/guardrail",
            headers=headers,
            json={"text": "Điều 12 BLHS 2015"},
        )

    return {
        "study_limit_rpm": settings.rate_limit_study_rpm,
        "study_429_count": flood_codes.count(429),
        "auth_limit_rpm": settings.rate_limit_auth_rpm,
        "auth_429_count": auth_codes.count(429),
        "rate_limit_429_headers": last_429_headers,
        "permanent_ttl_locks": bad_ttls,
        "post_reset_recovery_status": recovery.status_code,
    }


async def execute_wave4_load_suite() -> dict[str, Any]:
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    await _reset_redis_db()
    tokens_by_role, created_emails = await _provision_load_users(
        student_count=40, lecturer_count=5
    )

    tmp_file = Path(tempfile.gettempdir()) / f"vietlaw_load_tokens_{uuid4().hex[:8]}.json"
    tmp_file.write_text(json.dumps(tokens_by_role), encoding="utf-8")

    uvicorn_proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(BACKEND_DIR),
        env=os.environ.copy(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    try:
        await _wait_for_server_ready(base_url)
        stage1 = await _run_stage1_concurrent_storm(base_url, tokens_by_role["student"])
        stage2 = await _run_stage2_sse_disconnect_storm(base_url, tokens_by_role["student"])
        stage3 = await asyncio.to_thread(_run_stage3_locust, base_url, tmp_file)
        stage4 = await _run_stage4_rate_limit_flood(base_url, tokens_by_role["student"])

        return {
            "target_server": base_url,
            "stage1_concurrent_storm": stage1,
            "stage2_sse_disconnect_storm": stage2,
            "stage3_locust_headless": stage3,
            "stage4_rate_limit_429": stage4,
        }
    finally:
        uvicorn_proc.terminate()
        try:
            uvicorn_proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            uvicorn_proc.kill()
            uvicorn_proc.wait(timeout=4)
        if tmp_file.exists():
            tmp_file.unlink()
        await _cleanup_load_users(created_emails)
        await _reset_redis_db()


def main() -> int:
    report = asyncio.run(execute_wave4_load_suite())
    print(json.dumps(report, ensure_ascii=False, indent=2))

    s1 = report["stage1_concurrent_storm"]
    s2 = report["stage2_sse_disconnect_storm"]
    s3 = report["stage3_locust_headless"]
    s4 = report["stage4_rate_limit_429"]

    ok = (
        s1["errors_5xx"] == 0
        and s1["guardrail_ms"]["p95"] < 10.0
        and s2["health_ready_status"] == 200
        and s2["post_storm_db_verify_status"] == 200
        and s3["exit_code"] == 0
        and s3["total_failures"] == 0
        and s4["study_429_count"] >= 1
        and s4["auth_429_count"] >= 1
        and s4["rate_limit_429_headers"]["X-RateLimit-Remaining"] == "0"
        and int(s4["rate_limit_429_headers"]["Retry-After"]) >= 1
        and s4["permanent_ttl_locks"] == []
        and s4["post_reset_recovery_status"] == 200
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
