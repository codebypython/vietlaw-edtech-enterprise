"""Wave 5 Tests: Production Telemetry, X-Request-ID, JSON Logs, OTel Spans & Packaging Hygiene."""

from __future__ import annotations

import importlib.util
import io
import json
import logging
import os
import re
import tomllib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import ASGITransport, AsyncClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core.config import Settings, get_settings
from app.core.rate_limit import extract_client_ip
from app.core.telemetry import (
    REQUEST_ID_CTX,
    StructuredJsonFormatter,
    TelemetryRuntime,
    configure_logging,
    normalize_otlp_traces_endpoint,
    redact_log_secrets,
    sanitize_request_id,
)
from app.main import _redact_value, create_app
from app.modules.llm_gateway.schemas import ChatMessage, LLMCompletion, LLMStreamChunk, LLMUsage
from tests.conftest import unique_email

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FaultyGuardrailTestAdapter:
    """Controlled mock LLM adapter emitting unverified Art. 999 + CJK to exercise repair."""

    @property
    def provider_name(self) -> str:
        return "mock_wave5_telemetry"

    @property
    def is_configured(self) -> bool:
        return True

    @property
    def endpoint_label(self) -> str | None:
        return "mock://wave5"

    async def check_ready(self) -> tuple[bool, str]:
        return True, "ok"

    async def complete(
        self,
        *,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool = False,
    ) -> LLMCompletion:
        return LLMCompletion(
            content="{}",
            model=model,
            provider=self.provider_name,
            raw_llm_used=True,
        )

    async def stream_chat(
        self,
        *,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[LLMStreamChunk]:
        yield LLMStreamChunk(kind="think", text="Đang phân tích.")
        yield LLMStreamChunk(
            kind="answer",
            text="Theo Điều 999 BLDS 2015 错误测试内容 thì không đúng.",
        )
        yield LLMStreamChunk(kind="usage", usage=LLMUsage(prompt_tokens=10, completion_tokens=12))


@pytest.mark.asyncio
async def test_x_request_id_propagation_sanitization_and_error_responses(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """X-Request-ID is echoed on 200/422/SSE/500 and unsafe values are replaced with UUIDv4."""
    # 1. Valid custom X-Request-ID preserved on 200 JSON
    valid_id = "req-wave5_trace-01.abc"
    r_live = await client.get("/api/v1/health/live", headers={"X-Request-ID": valid_id})
    assert r_live.status_code == 200
    assert r_live.headers.get("x-request-id") == valid_id

    # 2. Malicious / oversized X-Request-ID sanitized to fresh UUIDv4
    bad_request_ids = (
        "bad\r\ninjection",
        "spaces not allowed",
        "a" * 65,
        "<script>alert(1)</script>",
    )
    for bad_val in bad_request_ids:
        r_bad = await client.get("/api/v1/health/live", headers={"X-Request-ID": bad_val})
        assert r_bad.status_code == 200
        returned_id = r_bad.headers.get("x-request-id", "")
        assert returned_id != bad_val
        UUID(returned_id)  # Must parse cleanly as UUID

    # 3. 422 ValidationError preserves valid X-Request-ID
    r_422 = await client.post(
        "/api/v1/auth/login",
        headers={"X-Request-ID": valid_id},
        json={"email": "invalid-email", "password": "secret"},
    )
    assert r_422.status_code == 422
    assert r_422.headers.get("x-request-id") == valid_id

    # 4. CORS allows X-Request-ID on preflight and exposes X-Request-ID on actual CORS responses
    r_cors_preflight = await client.options(
        "/api/v1/health/live",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Authorization, X-Request-ID",
        },
    )
    allow_hdrs = (r_cors_preflight.headers.get("access-control-allow-headers") or "").lower()
    assert "x-request-id" in allow_hdrs
    r_cors_get = await client.get(
        "/api/v1/health/live",
        headers={"Origin": "http://localhost:5173", "X-Request-ID": valid_id},
    )
    assert "x-request-id" in (r_cors_get.headers.get("access-control-expose-headers") or "").lower()

    # 5. SSE StreamingResponse preserves valid X-Request-ID
    email = unique_email("w5_sse_reqid")
    cleanup_registry["emails"].append(email)
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Wave5StrongPassword_2026",
            "full_name": "Wave 5 SSE Tester",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    r_sse = await client.post(
        "/api/v1/study/chat",
        headers={"Authorization": f"Bearer {token}", "X-Request-ID": valid_id},
        json={"query": "Điều 612 BLDS 2015 quy định di sản gồm gì?", "stream": True},
    )
    assert r_sse.status_code == 200
    assert r_sse.headers.get("x-request-id") == valid_id
    assert "event: done" in r_sse.text

    # 6. Unhandled 500 returns X-Request-ID, security headers, CORS, no-store & JSON trace IDs
    app_500 = create_app()

    @app_500.get("/api/v1/corpus/__wave5_test_boom")
    async def _boom() -> dict[str, str]:
        raise RuntimeError("simulated upstream failure api_key=sk-secret-12345")

    log_buf = io.StringIO()
    json_handler = logging.StreamHandler(log_buf)
    json_handler.setFormatter(StructuredJsonFormatter())
    vietlaw_logger = logging.getLogger("vietlaw")
    vietlaw_logger.addHandler(json_handler)
    try:
        async with app_500.router.lifespan_context(app_500):
            async with AsyncClient(
                transport=ASGITransport(app=app_500, raise_app_exceptions=False),
                base_url="http://testserver",
            ) as boom_client:
                r_500 = await boom_client.get(
                    "/api/v1/corpus/__wave5_test_boom",
                    headers={
                        "X-Request-ID": valid_id,
                        "Origin": "http://localhost:5173",
                    },
                )
                assert r_500.status_code == 500
                assert r_500.headers.get("x-request-id") == valid_id
                assert r_500.headers.get("x-content-type-options") == "nosniff"
                assert r_500.headers.get("x-frame-options") == "DENY"
                assert r_500.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
                assert "geolocation=()" in (r_500.headers.get("permissions-policy") or "")
                assert r_500.headers.get("cache-control") == "no-store"
                assert r_500.headers.get("access-control-allow-origin") == "http://localhost:5173"
                assert "sk-secret-12345" not in r_500.text
    finally:
        vietlaw_logger.removeHandler(json_handler)
        json_handler.close()

    emitted_lines = [line for line in log_buf.getvalue().splitlines() if line.strip()]
    assert len(emitted_lines) >= 2
    for raw_line in emitted_lines:
        parsed_line = json.loads(raw_line)
        assert parsed_line["request_id"] == valid_id
        assert re.fullmatch(r"[0-9a-f]{32}", parsed_line["trace_id"])
        assert re.fullmatch(r"[0-9a-f]{16}", parsed_line["span_id"])
        assert "sk-secret-12345" not in raw_line


def test_structured_json_logging_trace_correlation_and_secret_redaction() -> None:
    """StructuredJsonFormatter emits single-line JSON with request_id, trace/span & redacts."""
    settings = get_settings()
    prod_settings = Settings(
        app_env="production",
        database_url=settings.database_url,
        redis_url=settings.redis_url,
        jwt_secret_key=settings.jwt_secret_key,
        log_format="auto",
    )
    assert prod_settings.resolved_log_format == "json"

    runtime = TelemetryRuntime(prod_settings)
    exporter = InMemorySpanExporter()
    runtime.attach_span_exporter(exporter)

    formatter = StructuredJsonFormatter()
    token = REQUEST_ID_CTX.set(sanitize_request_id("req-json-log-check"))
    try:
        with runtime.tracer.start_as_current_span("test.json.log"):
            record = logging.LogRecord(
                name="vietlaw.http",
                level=logging.INFO,
                pathname=__file__,
                lineno=1,
                msg="Outbound call failed with Bearer tok_abc123 and api_key=sk-secret999",
                args=(),
                exc_info=None,
            )
            record.method = "POST"
            record.path = "/api/v1/study/chat"
            record.status_code = 200
            record.duration_ms = 12.34
            formatted = formatter.format(record)
    finally:
        REQUEST_ID_CTX.reset(token)
        runtime.shutdown()

    assert "\n" not in formatted
    parsed = json.loads(formatted)
    assert parsed["request_id"] == "req-json-log-check"
    assert parsed["method"] == "POST"
    assert parsed["path"] == "/api/v1/study/chat"
    assert parsed["status_code"] == 200
    assert parsed["duration_ms"] == 12.34
    assert re.fullmatch(r"[0-9a-f]{32}", parsed["trace_id"])
    assert re.fullmatch(r"[0-9a-f]{16}", parsed["span_id"])
    assert "tok_abc123" not in parsed["message"]
    assert "sk-secret999" not in parsed["message"]
    assert "[REDACTED]" in parsed["message"]
    assert "my_pw" not in redact_log_secrets("password=my_pw")
    assert "quoted_pw_123" not in redact_log_secrets('password="quoted_pw_123"')
    assert "secret with spaces" not in redact_log_secrets(
        '{"password": "my secret with spaces"}'
    )
    assert "single quoted" not in redact_log_secrets("password='single quoted secret'")
    assert "dXNlcjpwYXNz" not in redact_log_secrets("Authorization: Basic dXNlcjpwYXNz")
    assert "sk-json-999" not in redact_log_secrets('{"api_key": "sk-json-999"}')
    assert "rt-json-888" not in redact_log_secrets('{"refresh_token": "rt-json-888"}')
    assert "my_jwt_val" not in redact_log_secrets("jwt_secret_key=my_jwt_val")
    assert "pg_secret_val" not in redact_log_secrets(
        "postgresql+asyncpg://vietlaw_app:pg_secret_val@127.0.0.1:5433/vietlaw_edtech"
    )
    assert "redis_secret_val" not in redact_log_secrets("redis://:redis_secret_val@127.0.0.1:6380/0")
    redacted_payload = _redact_value(
        {"llm_api_key": "sk-123", "new_password": "pw", "prompt_tokens": 42}
    )
    assert redacted_payload == {
        "llm_api_key": "[REDACTED]",
        "new_password": "[REDACTED]",
        "prompt_tokens": 42,
    }

    # Text logging mode also scrubs secrets from messages and tracebacks
    text_settings = Settings(
        app_env="development",
        database_url=settings.database_url,
        redis_url=settings.redis_url,
        jwt_secret_key=settings.jwt_secret_key,
        log_format="text",
    )
    try:
        configure_logging(text_settings)
        vietlaw_logger = logging.getLogger("vietlaw")
        managed_handler = next(
            h for h in vietlaw_logger.handlers if getattr(h, "_vietlaw_managed", False)
        )
        assert managed_handler.formatter is not None
        try:
            raise RuntimeError("boom secret_key=text_mode_leak_999")
        except RuntimeError as exc:
            err_rec = logging.LogRecord(
                name="vietlaw.api",
                level=logging.ERROR,
                pathname=__file__,
                lineno=1,
                msg="Failure with password='quoted leak' and api_key=text_msg_leak",
                args=(),
                exc_info=(type(exc), exc, exc.__traceback__),
            )
            err_rec.request_id = "req-text-redact"
            text_out = managed_handler.formatter.format(err_rec)
        assert "text_mode_leak_999" not in text_out
        assert "quoted leak" not in text_out
        assert "text_msg_leak" not in text_out
        assert "[REDACTED]" in text_out
    finally:
        configure_logging(settings)

    assert normalize_otlp_traces_endpoint("") is None
    assert (
        normalize_otlp_traces_endpoint("http://otel-collector:4318")
        == "http://otel-collector:4318/v1/traces"
    )
    assert (
        normalize_otlp_traces_endpoint("http://otel-collector:4318/v1/traces")
        == "http://otel-collector:4318/v1/traces"
    )


@pytest.mark.asyncio
async def test_opentelemetry_spans_and_admin_telemetry_rbac_status(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """InMemorySpanExporter records HTTP/RAG/Symbolic/LLM/Guardrail spans & RBAC enforces ADMIN."""
    app = client._transport.app  # type: ignore[attr-defined]
    telemetry: TelemetryRuntime = app.state.telemetry
    exporter = InMemorySpanExporter()
    telemetry.attach_span_exporter(exporter)

    seed_pw = os.environ["SEED_DEFAULT_PASSWORD"]
    st_tok = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "student@vietlaw.edu.vn", "password": seed_pw},
        )
    ).json()["access_token"]
    lec_tok = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "lecturer@vietlaw.edu.vn", "password": seed_pw},
        )
    ).json()["access_token"]
    adm_tok = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "admin@vietlaw.edu.vn", "password": seed_pw},
        )
    ).json()["access_token"]

    st_h = {"Authorization": f"Bearer {st_tok}"}
    lec_h = {"Authorization": f"Bearer {lec_tok}"}
    adm_h = {"Authorization": f"Bearer {adm_tok}"}

    # 1. RBAC matrix on GET /api/v1/admin/telemetry/status (ADMIN only)
    assert (await client.get("/api/v1/admin/telemetry/status")).status_code == 401
    assert (await client.get("/api/v1/admin/telemetry/status", headers=st_h)).status_code == 403
    assert (await client.get("/api/v1/admin/telemetry/status", headers=lec_h)).status_code == 403

    r_adm0 = await client.get("/api/v1/admin/telemetry/status", headers=adm_h)
    assert r_adm0.status_code == 200
    assert r_adm0.headers.get("cache-control") == "no-store"

    # 2. Run inheritance SSE turn + criminal-age solve + faulty SSE self-repair turn
    unique_student_email = unique_email("w5_otel")
    cleanup_registry["emails"].append(unique_student_email)
    user_tok = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": unique_student_email,
                "password": "Wave5UserStrong_2026",
                "full_name": "Wave 5 OTel Student",
            },
        )
    ).json()["access_token"]
    user_h = {"Authorization": f"Bearer {user_tok}"}

    inh_prompt = (
        "Ông A và bà B có tài sản chung 1,2 tỷ đồng, có 2 con C1, C2 đều thành niên. "
        "Ông A chết không di chúc. Hãy chia di sản."
    )
    r_sse_inh = await client.post(
        "/api/v1/study/chat",
        headers=user_h,
        json={"query": inh_prompt, "stream": True},
    )
    assert r_sse_inh.status_code == 200
    assert "event: done" in r_sse_inh.text

    r_crim = await client.post(
        "/api/v1/verify/criminal-age",
        headers=user_h,
        json={
            "query": (
                "K sinh ngày 10/03/2010, ngày 15/05/2025 thực hiện hành vi cướp tài sản "
                "(Điều 168 BLHS). Hỏi K có phải chịu TNHS không?"
            )
        },
    )
    assert r_crim.status_code == 200

    # Trigger Guardrail Self-Repair via controlled faulty adapter (SSE + JSON)
    gateway = app.state.llm_gateway
    prev_adapter = gateway._adapter
    gateway.set_adapter(_FaultyGuardrailTestAdapter())
    try:
        r_repair = await client.post(
            "/api/v1/study/chat",
            headers=user_h,
            json={
                "query": "Điều 651 BLDS 2015 quy định những hàng thừa kế nào?",
                "stream": True,
                "enable_self_repair": True,
            },
        )
        assert r_repair.status_code == 200
        assert "event: answer_replace" in r_repair.text

        r_json_llm = await client.post(
            "/api/v1/study/chat",
            headers=user_h,
            json={
                "query": "Phân tích khái niệm quy phạm pháp luật.",
                "stream": False,
                "enable_self_repair": True,
            },
        )
        assert r_json_llm.status_code == 200
    finally:
        gateway.set_adapter(prev_adapter)

    # Trigger a 429 rate-limit response to verify status_429 counter
    for _ in range(6):
        await client.post(
            "/api/v1/auth/login",
            json={"email": "nonexistent@example.com", "password": "WrongPassword_123"},
        )

    # Verify abrupt mid-stream SSE disconnect still closes study.stream_sse span cleanly
    async with client.stream(
        "POST",
        "/api/v1/study/chat",
        headers=user_h,
        json={"query": inh_prompt, "stream": True},
    ) as abort_resp:
        assert abort_resp.status_code == 200
        async for line in abort_resp.aiter_lines():
            if line.startswith("event: session_meta"):
                break

    # 3. Inspect captured OTel spans
    finished_spans = exporter.get_finished_spans()
    span_names = {sp.name for sp in finished_spans}
    for expected_span in (
        "study.stream_sse",
        "corpus.hybrid_search",
        "symbolic.solve_inheritance",
        "symbolic.solve_criminal_age",
        "llm.generate",
        "llm.stream",
        "guardrail.audit",
    ):
        assert expected_span in span_names, f"Missing span '{expected_span}' in {span_names}"

    # Verify zero secret/prompt leakage in span attributes
    settings = get_settings()
    for sp in finished_spans:
        attrs = dict(sp.attributes or {})
        serialized_attrs = json.dumps(attrs, ensure_ascii=False, default=str)
        assert settings.jwt_secret_key not in serialized_attrs
        assert "Wave5UserStrong_2026" not in serialized_attrs
        assert "WrongPassword_123" not in serialized_attrs
        assert "authorization" not in {k.lower() for k in attrs}

    # 4. Inspect live metrics snapshot via ADMIN endpoint
    r_adm1 = await client.get("/api/v1/admin/telemetry/status", headers=adm_h)
    assert r_adm1.status_code == 200
    assert r_adm1.headers.get("cache-control") == "no-store"
    stats = r_adm1.json()
    assert stats["service_name"] == settings.otel_service_name
    assert stats["uptime_seconds"] >= 0.0
    assert stats["requests_total"] >= 10
    assert stats["status_2xx"] >= 5
    assert stats["status_4xx"] >= 3
    assert stats["status_429"] >= 1
    assert stats["symbolic_solves_total"] >= 2
    assert stats["guardrail_audits_total"] >= 2
    assert stats["guardrail_repairs_total"] >= 1
    assert stats["recent_latency_p95_ms"] >= 0.0
    assert stats["recent_guardrail_p95_ms"] >= 0.0


def _load_verify_repository() -> Any:
    hygiene_path = REPO_ROOT / "infra" / "ci" / "verify_repo_hygiene.py"
    spec = importlib.util.spec_from_file_location("verify_repo_hygiene", hygiene_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.verify_repository


def test_wave5_production_packaging_nginx_and_ops_hygiene_invariants() -> None:
    """Verify static production invariants for Compose, Dockerfile, Nginx, CI & DR scripts."""
    # 1. Cross-platform repo hygiene script passes (0 emojis, 0 SQLite, 0 CRLF .sh, AST/JSON/YAML)
    verify_repository = _load_verify_repository()

    ok, failures, _counts = verify_repository(REPO_ROOT)
    assert ok, f"Repository hygiene failed: {failures}"

    # 2. docker-compose.yml has zero fallback passwords for Postgres/Redis and parameterized ports
    compose_raw = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "change_me_strong_pg_password" not in compose_raw
    assert "change_me_strong_redis_password" not in compose_raw
    assert "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD must be set}" in compose_raw
    assert "${REDIS_PASSWORD:?REDIS_PASSWORD must be set}" in compose_raw
    assert "${JWT_SECRET_KEY:?JWT_SECRET_KEY must be set}" in compose_raw
    assert "${POSTGRES_HOST_PORT:-5433}:5432" in compose_raw
    assert "${BACKEND_HOST_PORT:-8010}:8010" in compose_raw
    assert "${FRONTEND_HOST_PORT:-5173}:8080" in compose_raw
    compose_obj = yaml.safe_load(compose_raw)
    backend_env = compose_obj["services"]["backend"]["environment"]
    for req_var in (
        "TRUSTED_PROXY_IPS",
        "OTEL_ENABLED",
        "OTEL_SERVICE_NAME",
        "LOG_FORMAT",
        "UVICORN_WORKERS",
        "RUN_MIGRATIONS_ON_START",
        "SEED_CORPUS_ON_EMPTY",
        "SEED_DEFAULT_PASSWORD",
    ):
        assert req_var in backend_env, f"Missing {req_var} in docker-compose backend environment"

    # 3. backend/Dockerfile uses LF entrypoint with migration/seed flags
    dockerfile_raw = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert 'ENTRYPOINT ["/usr/local/bin/backend_entrypoint.sh"]' in dockerfile_raw
    entrypoint_bytes = (REPO_ROOT / "infra" / "docker" / "backend_entrypoint.sh").read_bytes()
    assert b"\r" not in entrypoint_bytes
    entrypoint_txt = entrypoint_bytes.decode("utf-8")
    assert "RUN_MIGRATIONS_ON_START" in entrypoint_txt
    assert "SEED_CORPUS_ON_EMPTY" in entrypoint_txt
    assert "alembic upgrade head" in entrypoint_txt

    # 4. frontend/nginx.conf sets Security Headers on BOTH /assets/ and /, forwards X-Request-ID
    nginx_raw = (REPO_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "server_tokens off;" in nginx_raw
    assert "proxy_set_header X-Request-ID $http_x_request_id;" in nginx_raw
    assert "proxy_hide_header X-Content-Type-Options;" in nginx_raw
    assert "proxy_hide_header X-Frame-Options;" in nginx_raw
    assert "gzip on;" in nginx_raw
    assert "gzip off;" in nginx_raw
    for loc_header in ("location /assets/", "location / {"):
        idx = nginx_raw.find(loc_header)
        assert idx != -1
        block = nginx_raw[idx : nginx_raw.find("}", idx)]
        if loc_header == "location /assets/":
            assert "expires " not in block
            assert "Cache-Control" in block
        for sec_hdr in (
            "X-Content-Type-Options",
            "X-Frame-Options",
            "Referrer-Policy",
            "Permissions-Policy",
        ):
            assert sec_hdr in block, f"Missing {sec_hdr} inside Nginx '{loc_header}' block"

    # 5. All shell scripts strictly obey Terminal Safety Fence (0 DROP/TRUNCATE statements)
    forbidden_sql = re.compile(r"\b(DROP\s+DATABASE|DROP\s+TABLE|TRUNCATE\s+TABLE)\b", re.I)
    for sh_file in list((REPO_ROOT / "infra" / "ops").glob("*.sh")) + list(
        (REPO_ROOT / "infra" / "docker").glob("*.sh")
    ):
        raw_bytes = sh_file.read_bytes()
        assert b"\r" not in raw_bytes, f"CR byte found in {sh_file}"
        txt = raw_bytes.decode("utf-8")
        assert not forbidden_sql.search(txt), f"Forbidden destructive SQL found in {sh_file}"
        if sh_file.name in {"verify_backup_restore.sh", "restore_postgres.sh"}:
            assert 'cd "$(dirname "$DUMP_PATH")" && pwd' in txt
            assert "ALTER TYPE public.%I OWNER TO %I" in txt
            assert "ALTER SEQUENCE public.%I OWNER TO %I" in txt

    # 6. pyproject.toml [dev] extras, runtime python-dotenv & CI workflow single-source-of-truth
    pyproject_obj = tomllib.loads((REPO_ROOT / "backend" / "pyproject.toml").read_text("utf-8"))
    runtime_deps = [d.lower() for d in pyproject_obj["project"]["dependencies"]]
    dev_deps = [d.lower() for d in pyproject_obj["project"]["optional-dependencies"]["dev"]]
    assert any(d.startswith("python-dotenv==") or d == "python-dotenv" for d in runtime_deps)
    assert any(d.startswith("pyyaml==") or d == "pyyaml" for d in dev_deps)
    assert not any(d.startswith("pyyaml") for d in runtime_deps)
    assert "pip install ." in dockerfile_raw
    assert "pip install -e .[dev]" not in dockerfile_raw
    assert "pip install .[dev]" not in dockerfile_raw

    ci_obj = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    g1_install = next(
        step["run"]
        for step in ci_obj["jobs"]["gate-g1-static-and-contracts"]["steps"]
        if step.get("name") == "Install backend & lint toolchain"
    )
    assert 'pip install -e "./backend[dev]"' in g1_install
    assert "pyyaml" not in g1_install
    g2_install = next(
        step["run"]
        for step in ci_obj["jobs"]["gate-g2-g3-g5-backend-and-ai"]["steps"]
        if step.get("name") == "Install backend and dev test dependencies"
    )
    assert 'pip install -e "./backend[dev]"' in g2_install


def test_trusted_proxy_cidr_and_production_seed_fail_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """Trusted proxy CIDR matching blocks leftmost XFF spoofing; prod seed rejects empty pw."""
    import asyncio
    from types import SimpleNamespace

    from app.cli import seed_database

    settings = get_settings()
    cidr_settings = Settings(
        app_env="production",
        database_url=settings.database_url,
        redis_url=settings.redis_url,
        jwt_secret_key=settings.jwt_secret_key,
        trusted_proxy_ips="172.18.0.0/16, 127.0.0.1",
    )
    fake_req = SimpleNamespace(
        client=SimpleNamespace(host="172.18.0.5"),
        headers={"x-forwarded-for": "9.9.9.9, 203.0.113.42, 172.18.0.5"},
    )
    assert extract_client_ip(fake_req, cidr_settings) == "203.0.113.42"  # type: ignore[arg-type]

    untrusted_req = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.7"),
        headers={"x-forwarded-for": "1.2.3.4"},
    )
    assert (
        extract_client_ip(untrusted_req, cidr_settings)  # type: ignore[arg-type]
        == "198.51.100.7"
    )

    prod_settings = Settings(
        app_env="production",
        database_url=settings.database_url,
        redis_url=settings.redis_url,
        jwt_secret_key=settings.jwt_secret_key,
    )
    monkeypatch.delenv("SEED_DEFAULT_PASSWORD", raising=False)
    monkeypatch.setattr(seed_database, "get_settings", lambda: prod_settings)
    monkeypatch.setattr(seed_database, "dotenv_values", lambda _p: {})
    with pytest.raises(RuntimeError, match="SEED_DEFAULT_PASSWORD"):
        asyncio.run(seed_database.seed_all())
