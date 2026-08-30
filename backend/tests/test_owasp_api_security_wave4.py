"""OWASP API Security Top 10 (2023) & Zero-Leak SSE Lifecycle Test Suite (Wave 4)."""

from __future__ import annotations

import asyncio
import base64
import gc
import io
import json
import os
import zipfile
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import jwt
import pytest
from httpx import AsyncClient
from pypdf import PdfWriter

from app.core.config import get_settings
from app.modules.llm_gateway.adapters import OpenAICompatibleAdapter
from app.modules.llm_gateway.schemas import ChatMessage
from tests.conftest import unique_email


async def _register_and_headers(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
    prefix: str,
) -> tuple[dict[str, str], dict[str, str]]:
    email = unique_email(prefix)
    cleanup_registry["emails"].append(email)
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "OwaspStrongPassword_2026",
            "full_name": f"OWASP {prefix}",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    return (
        {"Authorization": f"Bearer {body['access_token']}"},
        body,
    )


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _build_zip_bomb_docx(
    *,
    payload_bytes: int = 52 * 1024 * 1024,
    entry_count: int = 1,
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", "<w:document><w:body/></w:document>")
        if entry_count > 1:
            for idx in range(entry_count):
                zf.writestr(f"word/extra_{idx}.txt", "x")
        else:
            zf.writestr("word/bomb.txt", b"\x00" * payload_bytes)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_sse_abrupt_disconnect_zero_asyncpg_connection_leak(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """Aborting 12 concurrent & sequential SSE streams mid-flight leaks 0 asyncpg connections."""
    headers, _ = await _register_and_headers(client, cleanup_registry, "sse_abort")
    app = client._transport.app  # type: ignore[attr-defined]

    # Create one baseline session for regenerate-abort checks
    sess = (
        await client.post(
            "/api/v1/sessions",
            headers=headers,
            json={"study_mode": "EXAM_BAREM_SOLVER"},
        )
    ).json()
    sess_id = sess["id"]

    # Complete turn 0 normally first
    r_turn0 = await client.post(
        "/api/v1/study/chat",
        headers=headers,
        json={
            "session_id": sess_id,
            "query": (
                "Ông A có tài sản riêng 600 triệu đồng, chết không di chúc, để lại 2 con C1, C2."
            ),
            "stream": False,
        },
    )
    assert r_turn0.status_code == 200

    async def _abort_chat_stream(idx: int) -> None:
        async with client.stream(
            "POST",
            "/api/v1/study/chat",
            headers=headers,
            json={
                "query": f"Phân tích cấu thành vi phạm pháp luật trộm cắp tài sản đợt {idx}.",
                "stream": True,
            },
        ) as resp:
            assert resp.status_code == 200
            assert "X-RateLimit-Limit" in resp.headers
            async for _line in resp.aiter_lines():
                # Abort right after the first SSE line!
                break

    await asyncio.gather(*[_abort_chat_stream(i) for i in range(10)])

    # Also abort regenerate SSE stream mid-flight
    async with client.stream(
        "PUT",
        f"/api/v1/sessions/{sess_id}/messages/0/regenerate",
        headers=headers,
        json={"content": "Chia di sản 900 triệu đồng cho 3 con.", "stream": True},
    ) as regen_stream:
        assert regen_stream.status_code == 200
        assert "X-RateLimit-Limit" in regen_stream.headers
        async for _line in regen_stream.aiter_lines():
            break

    gc.collect()
    assert app.state.db_engine.pool.checkedout() == 0
    ready = await client.get("/api/v1/health/ready")
    assert ready.status_code == 200


@pytest.mark.asyncio
async def test_owasp_api1_bola_idor_isolation_across_all_study_and_session_routes(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """API1:2023 — User B receives 404 on every session/chat/grade/regenerate access to User A."""
    headers_a, _ = await _register_and_headers(client, cleanup_registry, "bola_a")
    headers_b, _ = await _register_and_headers(client, cleanup_registry, "bola_b")

    sess_id = (
        await client.post(
            "/api/v1/sessions",
            headers=headers_a,
            json={"study_mode": "EXAM_BAREM_SOLVER"},
        )
    ).json()["id"]
    t0 = await client.post(
        "/api/v1/study/chat",
        headers=headers_a,
        json={"session_id": sess_id, "query": "Điều 651 BLDS 2015 quy định gì?"},
    )
    assert t0.status_code == 200

    # User B attacks User A's session_id across JSON and SSE endpoints
    assert (await client.get(f"/api/v1/sessions/{sess_id}", headers=headers_b)).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/sessions/{sess_id}", headers=headers_b, json={"title": "Pwned"}
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/sessions/{sess_id}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.post(
            "/api/v1/study/chat",
            headers=headers_b,
            json={"session_id": sess_id, "query": "IDOR SSE", "stream": True},
        )
    ).status_code == 404
    assert (
        await client.post(
            "/api/v1/study/grade",
            headers=headers_b,
            json={
                "session_id": sess_id,
                "question": "Câu hỏi",
                "student_draft": "Bài làm nháp đủ dài",
                "stream": True,
            },
        )
    ).status_code == 404
    assert (
        await client.put(
            f"/api/v1/sessions/{sess_id}/messages/0/regenerate",
            headers=headers_b,
            json={"content": "IDOR regen", "stream": True},
        )
    ).status_code == 404


@pytest.mark.asyncio
async def test_owasp_api2_broken_auth_alg_none_type_confusion_expiry_and_replay(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """API2:2023 — Reject forged, alg=none, wrong-typ, expired JWTs and replayed refresh tokens."""
    headers, tokens = await _register_and_headers(client, cleanup_registry, "api2")
    settings = get_settings()

    # 1. Forged signature JWT -> 401
    forged = jwt.encode(
        {
            "sub": tokens["user"]["id"],
            "email": tokens["user"]["email"],
            "role": "ADMIN",
            "typ": "access",
            "jti": str(uuid4()),
            "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
        },
        "wrong-signing-secret-key-00000000000000",
        algorithm="HS256",
    )
    assert (
        await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {forged}"})
    ).status_code == 401

    # 2. alg=none unsigned token -> 401
    alg_none_hdr = _b64url(json.dumps({"alg": "none", "typ": "JWT"}).encode("utf-8"))
    alg_none_pay = _b64url(
        json.dumps(
            {
                "sub": tokens["user"]["id"],
                "email": tokens["user"]["email"],
                "role": "ADMIN",
                "typ": "access",
                "jti": str(uuid4()),
                "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
            }
        ).encode("utf-8")
    )
    assert (
        await client.get(
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {alg_none_hdr}.{alg_none_pay}."},
        )
    ).status_code == 401

    # 3. Token type confusion (refresh token used as Bearer, access token used at /refresh)
    assert (
        await client.get(
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {tokens['refresh_token']}"},
        )
    ).status_code == 401
    assert (
        await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["access_token"]})
    ).status_code == 401

    # 4. Expired access & refresh tokens -> 401
    expired_access = jwt.encode(
        {
            "sub": tokens["user"]["id"],
            "email": tokens["user"]["email"],
            "role": "STUDENT",
            "typ": "access",
            "jti": str(uuid4()),
            "exp": int((datetime.now(UTC) - timedelta(minutes=5)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    assert (
        await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {expired_access}"})
    ).status_code == 401

    expired_refresh = jwt.encode(
        {
            "sub": tokens["user"]["id"],
            "typ": "refresh",
            "jti": str(uuid4()),
            "exp": int((datetime.now(UTC) - timedelta(minutes=5)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    assert (
        await client.post("/api/v1/auth/refresh", json={"refresh_token": expired_refresh})
    ).status_code == 401

    # 5. Refresh rotation + replay rejection + post-logout rejection
    r_rot = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert r_rot.status_code == 200
    new_rt = r_rot.json()["refresh_token"]
    assert (
        await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    ).status_code == 401
    assert (
        await client.post("/api/v1/auth/logout", json={"refresh_token": new_rt})
    ).status_code == 204
    assert (
        await client.post("/api/v1/auth/refresh", json={"refresh_token": new_rt})
    ).status_code == 401


@pytest.mark.asyncio
async def test_owasp_api3_mass_assignment_and_patch_injection_blocked(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """API3:2023 — Block privilege escalation fields and dunder/method patch injection."""
    # Mass assignment on /register
    r_mass = await client.post(
        "/api/v1/auth/register",
        json={
            "email": unique_email("mass"),
            "password": "StrongPassword123",
            "full_name": "Attacker",
            "role": "ADMIN",
            "is_active": False,
        },
    )
    assert r_mass.status_code == 422

    headers, _ = await _register_and_headers(client, cleanup_registry, "api3")
    sess_id = (
        await client.post(
            "/api/v1/sessions",
            headers=headers,
            json={"study_mode": "EXAM_BAREM_SOLVER"},
        )
    ).json()["id"]

    # Mass assignment on SessionUpdateRequest and StudyChatRequest
    assert (
        await client.patch(
            f"/api/v1/sessions/{sess_id}",
            headers=headers,
            json={"title": "OK", "is_title_locked": False, "user_id": str(uuid4())},
        )
    ).status_code == 422
    assert (
        await client.post(
            "/api/v1/study/chat",
            headers=headers,
            json={"query": "Hỏi thử", "user_id": str(uuid4())},
        )
    ).status_code == 422

    # Patch injection on /verify/inheritance (root & target_id) -> 422, NEVER 500
    base_state = {
        "deceased_name": "Ông A",
        "tai_san_rieng_vnd": 600_000_000,
        "heirs": [{"id": "c1", "name": "Con C1", "relation": "CHILD"}],
    }
    for bad_field in ("__class__", "model_dump", "model_fields", "__dict__"):
        r_root = await client.post(
            "/api/v1/verify/inheritance",
            headers=headers,
            json={
                "case_state": base_state,
                "patches": [{"op": "SET_FIELD", "field": bad_field, "value": "pwned"}],
            },
        )
        assert r_root.status_code == 422
        r_child = await client.post(
            "/api/v1/verify/inheritance",
            headers=headers,
            json={
                "case_state": base_state,
                "patches": [
                    {
                        "op": "SET_FIELD",
                        "target_id": "c1",
                        "field": bad_field,
                        "value": "pwned",
                    }
                ],
            },
        )
        assert r_child.status_code == 422

    # Malformed slots_override must return 422, never 500
    r_bad_slots = await client.post(
        "/api/v1/verify/inheritance",
        headers=headers,
        json={
            "query": "Ông A có tài sản riêng 600 triệu đồng.",
            "slots_override": {"tai_san_chung": "not_a_number"},
        },
    )
    assert r_bad_slots.status_code == 422


@pytest.mark.asyncio
async def test_owasp_api4_atomic_rate_limit_zip_bomb_and_corrupted_uploads(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """API4:2023 — Atomic Redis Lua TTL (>0), per-user isolation, zip-bomb, corrupt uploads."""
    headers_u1, _ = await _register_and_headers(client, cleanup_registry, "rl_u1")
    headers_u2, _ = await _register_and_headers(client, cleanup_registry, "rl_u2")
    app = client._transport.app  # type: ignore[attr-defined]
    settings = get_settings()

    # 1. Concurrent calls under rate_limit_by_user -> zero ttl == -1 locks
    async def _hit_verify() -> int:
        r = await client.post(
            "/api/v1/verify/guardrail",
            headers=headers_u1,
            json={"text": "Điều 12 BLHS 2015"},
        )
        return r.status_code

    first_batch = await asyncio.gather(*[_hit_verify() for _ in range(15)])
    assert all(code == 200 for code in first_batch)
    async for rl_key in app.state.redis.scan_iter(match="rl:*"):
        ttl_val = await app.state.redis.ttl(rl_key)
        assert ttl_val > 0, f"Detected permanent lock ttl={ttl_val} on {rl_key}"

    # 2. Exhaust user 1 limit -> 429 with full headers; user 2 unaffected
    remaining_budget = settings.rate_limit_study_rpm - 15
    for _ in range(remaining_budget):
        ok = await client.post(
            "/api/v1/verify/guardrail",
            headers=headers_u1,
            json={"text": "Điều 12 BLHS 2015"},
        )
        assert ok.status_code == 200

    throttled = await client.post(
        "/api/v1/verify/guardrail",
        headers=headers_u1,
        json={"text": "Điều 12 BLHS 2015"},
    )
    assert throttled.status_code == 429
    assert int(throttled.headers["Retry-After"]) >= 1
    assert throttled.headers["X-RateLimit-Limit"] == str(settings.rate_limit_study_rpm)
    assert throttled.headers["X-RateLimit-Remaining"] == "0"
    assert int(throttled.headers["X-RateLimit-Reset"]) >= 1

    u2_ok = await client.post(
        "/api/v1/verify/guardrail",
        headers=headers_u2,
        json={"text": "Điều 12 BLHS 2015"},
    )
    assert u2_ok.status_code == 200

    # 3. Zip-Bomb .docx (>50 MB decompressed & >2000 entries) -> 413/422, NEVER 500
    bomb_bytes = _build_zip_bomb_docx(payload_bytes=52 * 1024 * 1024)
    r_bomb = await client.post(
        "/api/v1/study/extract-document",
        headers=headers_u2,
        files={
            "file": (
                "bomb.docx",
                bomb_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert r_bomb.status_code in (413, 422)

    many_entries_bytes = _build_zip_bomb_docx(entry_count=2050)
    r_many = await client.post(
        "/api/v1/study/extract-document",
        headers=headers_u2,
        files={
            "file": (
                "many.docx",
                many_entries_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert r_many.status_code == 422

    # 4. Corrupted DOCX XML, corrupted PDF, and encrypted PDF -> 422, NEVER 500
    bad_xml_buf = io.BytesIO()
    with zipfile.ZipFile(bad_xml_buf, mode="w") as zf:
        zf.writestr("word/document.xml", "<<<NOT_VALID_XML>>>")
    r_bad_docx = await client.post(
        "/api/v1/study/extract-document",
        headers=headers_u2,
        files={"file": ("corrupt.docx", bad_xml_buf.getvalue(), "application/octet-stream")},
    )
    assert r_bad_docx.status_code == 422

    r_bad_pdf = await client.post(
        "/api/v1/study/extract-document",
        headers=headers_u2,
        files={"file": ("corrupt.pdf", b"%PDF-1.4\n%%corrupted-stream", "application/pdf")},
    )
    assert r_bad_pdf.status_code == 422

    enc_writer = PdfWriter()
    enc_writer.add_blank_page(width=400, height=400)
    enc_writer.encrypt("secret123")
    enc_buf = io.BytesIO()
    enc_writer.write(enc_buf)
    r_enc_pdf = await client.post(
        "/api/v1/study/extract-document",
        headers=headers_u2,
        files={"file": ("locked.pdf", enc_buf.getvalue(), "application/pdf")},
    )
    assert r_enc_pdf.status_code == 422
    assert r_enc_pdf.json()["detail"]["error_code"] == "ENCRYPTED_PDF_UNSUPPORTED"


@pytest.mark.asyncio
async def test_owasp_api5_bfla_four_role_matrix(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """API5:2023 — Enforce 4-role RBAC matrix (Unauth, STUDENT, LECTURER, ADMIN)."""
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

    # 1. /admin/llm/status: Unauth 401, Student 403, Lecturer 200, Admin 200
    assert (await client.get("/api/v1/admin/llm/status")).status_code == 401
    assert (await client.get("/api/v1/admin/llm/status", headers=st_h)).status_code == 403
    assert (await client.get("/api/v1/admin/llm/status", headers=lec_h)).status_code == 200
    assert (await client.get("/api/v1/admin/llm/status", headers=adm_h)).status_code == 200

    # 2. /admin/users: Unauth 401, Student 403, Lecturer 403, Admin 201
    user_payload = {
        "email": unique_email("bfla_prov"),
        "password": "StrongPassword123",
        "full_name": "Provisioned User",
        "role": "STUDENT",
    }
    assert (await client.post("/api/v1/admin/users", json=user_payload)).status_code == 401
    assert (
        await client.post("/api/v1/admin/users", headers=st_h, json=user_payload)
    ).status_code == 403
    assert (
        await client.post("/api/v1/admin/users", headers=lec_h, json=user_payload)
    ).status_code == 403
    cleanup_registry["emails"].append(user_payload["email"])
    assert (
        await client.post("/api/v1/admin/users", headers=adm_h, json=user_payload)
    ).status_code == 201

    # 3. /admin/corpus/documents & supersede: Unauth 401, Student 403, Lecturer 201/200
    doc_code = f"OWASP_{uuid4().hex[:6].upper()}"
    cleanup_registry["doc_codes"].append(doc_code)
    doc_payload = {
        "code": doc_code,
        "title": "Văn bản Kiểm thử BFLA",
        "doc_type": "Nghị quyết",
        "official_number": "10/2026/NQ-TEST",
        "issuing_body": "Hội đồng Thẩm định",
        "effective_from": "2026-01-01",
        "status": "ACTIVE",
        "articles": [
            {
                "article_number": 1,
                "title": "Điều 1. Phạm vi",
                "full_text": "1. Áp dụng kiểm thử phân quyền BFLA.",
            }
        ],
    }
    assert (
        await client.post("/api/v1/admin/corpus/documents", json=doc_payload)
    ).status_code == 401
    assert (
        await client.post("/api/v1/admin/corpus/documents", headers=st_h, json=doc_payload)
    ).status_code == 403
    assert (
        await client.post("/api/v1/admin/corpus/documents", headers=lec_h, json=doc_payload)
    ).status_code == 201

    sup_payload = {"superseded_by_code": "VBQPPL2025", "effective_to": "2026-12-31"}
    assert (
        await client.patch(
            f"/api/v1/admin/corpus/documents/{doc_code}/supersede", json=sup_payload
        )
    ).status_code == 401
    assert (
        await client.patch(
            f"/api/v1/admin/corpus/documents/{doc_code}/supersede",
            headers=st_h,
            json=sup_payload,
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/admin/corpus/documents/{doc_code}/supersede",
            headers=adm_h,
            json=sup_payload,
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_owasp_api7_api8_api10_security_headers_cors_error_hygiene_and_upstream_safety(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """API7/API8/API10 — Security headers, no-store, strict CORS & error hygiene."""
    headers, _ = await _register_and_headers(client, cleanup_registry, "sec_hdr")

    # 1. Security headers + no-store on /sessions and /study
    r_health = await client.get("/api/v1/health/live")
    assert r_health.headers.get("x-content-type-options") == "nosniff"
    assert r_health.headers.get("x-frame-options") == "DENY"
    assert r_health.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert "geolocation=()" in (r_health.headers.get("permissions-policy") or "")

    r_sess = await client.get("/api/v1/sessions", headers=headers)
    assert r_sess.status_code == 200
    assert r_sess.headers.get("cache-control") == "no-store"

    r_chat = await client.post(
        "/api/v1/study/chat",
        headers=headers,
        json={"query": "Điều 612 BLDS 2015 quy định di sản gồm những gì?"},
    )
    assert r_chat.status_code == 200
    assert r_chat.headers.get("cache-control") == "no-store"

    # 2. CORS must NOT reflect untrusted origin
    r_cors_evil = await client.options(
        "/api/v1/corpus/documents",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert r_cors_evil.headers.get("access-control-allow-origin") != "https://evil.example.com"

    # 3. 422 validation error redacts submitted password and never leaks env secrets
    secret_pw = "SuperSecretPassword_98765"
    r_bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "not-an-email", "password": secret_pw},
    )
    assert r_bad_login.status_code == 422
    assert secret_pw not in r_bad_login.text
    settings = get_settings()
    assert settings.jwt_secret_key not in r_bad_login.text
    assert settings.database_url not in r_bad_login.text
    assert settings.redis_url not in r_bad_login.text

    # 4. API10: Upstream LLM returning HTML/non-JSON with HTTP 200 fails cleanly as LLMGatewayError
    def _bad_upstream(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>Bad Gateway Proxy</html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(_bad_upstream)) as mock_http:
        adapter = OpenAICompatibleAdapter(
            provider="openai_compatible",
            base_url="https://upstream.example.com/v1",
            api_key="sk-test-only",
            http_client=mock_http,
            timeout_seconds=5.0,
            max_retries=0,
            require_api_key=True,
        )
        with pytest.raises(Exception) as exc_info:
            await adapter.complete(
                messages=[ChatMessage(role="user", content="test")],
                model="test-model",
                temperature=0.0,
                max_tokens=64,
            )
        assert "LLM_INVALID_RESPONSE" in str(getattr(exc_info.value, "code", ""))
        assert "sk-test-only" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_wave4_audit_regressions_slow_sse_abort_null_bytes_and_malformed_inputs(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """Verify real mid-stream ASGI SSE disconnect, slots_override, NUL bytes, and malformed JSON."""
    from collections.abc import AsyncIterator

    from app.modules.llm_gateway.schemas import LLMCompletion, LLMStreamChunk, LLMUsage
    from app.modules.symbolic.slot_extractor import deterministic_extract_inheritance_state

    headers, _ = await _register_and_headers(client, cleanup_registry, "reg_w4")
    app = client._transport.app  # type: ignore[attr-defined]

    # 1. Real ASGI mid-stream disconnect during slow-streaming LLM -> 0 checkedout connections
    class _SlowMockAdapter:
        provider_name = "slow_mock"
        is_configured = True
        endpoint_label = "mock://slow"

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
            return LLMCompletion(content="{}", model=model, provider="slow_mock", raw_llm_used=True)

        async def stream_chat(
            self,
            *,
            messages: list[ChatMessage],
            model: str,
            temperature: float,
            max_tokens: int,
        ) -> AsyncIterator[LLMStreamChunk]:
            yield LLMStreamChunk(kind="think", text="Đang xử lý.")
            for idx in range(15):
                await asyncio.sleep(0.03)
                yield LLMStreamChunk(kind="answer", text=f"Đoạn trả lời {idx}. ")
            yield LLMStreamChunk(kind="usage", usage=LLMUsage(prompt_tokens=8, completion_tokens=8))

    gateway = app.state.llm_gateway
    prev_adapter = gateway._adapter
    gateway.set_adapter(_SlowMockAdapter())
    try:
        body_bytes = json.dumps(
            {
                "query": "Thời hiệu khởi kiện thừa kế bất động sản BLDS 2015?",
                "study_mode": "FLEXIBLE_LEGAL_QA",
                "stream": True,
            }
        ).encode("utf-8")
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/study/chat",
            "raw_path": b"/api/v1/study/chat",
            "query_string": b"",
            "headers": [
                (b"authorization", headers["Authorization"].encode("ascii")),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body_bytes)).encode("ascii")),
            ],
            "client": ("127.0.0.1", 55555),
            "server": ("testserver", 80),
        }
        sent_body_chunks = 0
        disconnect_event = asyncio.Event()
        req_sent = False

        async def _receive() -> dict[str, object]:
            nonlocal req_sent
            if not req_sent:
                req_sent = True
                return {"type": "http.request", "body": body_bytes, "more_body": False}
            await disconnect_event.wait()
            return {"type": "http.disconnect"}

        async def _send(message: dict[str, object]) -> None:
            nonlocal sent_body_chunks
            if message.get("type") == "http.response.body":
                raw_chunk = message.get("body", b"")
                if isinstance(raw_chunk, bytes) and raw_chunk:
                    sent_body_chunks += 1
                    if sent_body_chunks >= 2:
                        disconnect_event.set()

        await app(scope, _receive, _send)
        assert sent_body_chunks >= 2
    finally:
        gateway.set_adapter(prev_adapter)

    gc.collect()
    assert app.state.db_engine.pool.checkedout() == 0

    # 2. slots_override rejects infinity, unknown keys, and boolean coercion -> 422 (never 500)
    for bad_override in (
        {"tai_san_chung": "inf"},
        {"role": "ADMIN"},
        {"tai_san_chung": True},
        {"co_vo_chong": "false"},
    ):
        r_ov = await client.post(
            "/api/v1/verify/inheritance",
            headers=headers,
            json={
                "query": "Ông A có tài sản riêng 600 triệu đồng.",
                "slots_override": bad_override,
            },
        )
        assert r_ov.status_code == 422

    # 3. Malformed symbolic_anchor on /verify/guardrail -> 200 (never 500 AttributeError)
    r_bad_anchor = await client.post(
        "/api/v1/verify/guardrail",
        headers=headers,
        json={
            "text": "Điều 12 BLHS 2015",
            "symbolic_anchor": {"mode": "CRIMINAL_AGE", "structured_table": ["bad"]},
        },
    )
    assert r_bad_anchor.status_code == 200

    # 4. NUL bytes (\x00) rejected cleanly at DTO layer with 422 (never 500 / MissingGreenlet)
    r_null_reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": unique_email("null_reg"),
            "password": "StrongPassword123",
            "full_name": "Bad\x00Name",
        },
    )
    assert r_null_reg.status_code == 422
    r_null_chat = await client.post(
        "/api/v1/study/chat",
        headers=headers,
        json={"query": "Điều 644\x00BLDS 2015"},
    )
    assert r_null_chat.status_code == 422
    r_grade_null_hint = await client.post(
        "/api/v1/study/grade",
        headers=headers,
        json={
            "question": "Xác định căn cứ xử phạt gây rối trật tự công cộng.",
            "student_draft": "Căn cứ Nghị định 282/2025/NĐ-CP.",
            "rubric_hint": None,
        },
    )
    assert r_grade_null_hint.status_code == 200

    # 5. Study chat handles unseeded 15yo crime and impossible DOB gracefully (never 500)
    r_unseeded = await client.post(
        "/api/v1/study/chat",
        headers=headers,
        json={"query": "Nguyễn Văn X (15 tuổi) phạm tội trốn thuế có chịu TNHS không?"},
    )
    assert r_unseeded.status_code == 200
    r_bad_dob = await client.post(
        "/api/v1/study/chat",
        headers=headers,
        json={"query": "An sinh ngày 31/02/2011 phạm tội giết người Điều 123 BLHS", "stream": True},
    )
    assert r_bad_dob.status_code == 200

    # 6. Corrupted deflate stream inside .docx -> 422 (never 500 zlib.error)
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", b"<w:document>" + b"hello " * 100 + b"</w:document>")
    corrupt_zip = bytearray(zip_buf.getvalue())
    with zipfile.ZipFile(io.BytesIO(corrupt_zip)) as zf:
        info = zf.getinfo("word/document.xml")
        corrupt_offset = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra) + 5
        corrupt_zip[corrupt_offset] ^= 0xFF
    r_corrupt_stream = await client.post(
        "/api/v1/study/extract-document",
        headers=headers,
        files={
            "file": (
                "corrupt_deflate.docx",
                bytes(corrupt_zip),
                "application/octet-stream",
            )
        },
    )
    assert r_corrupt_stream.status_code == 422

    # 7. Upstream LLM malformed usage field and secret redaction (API10)
    def _corrupt_usage_and_secret_upstream(req: httpx.Request) -> httpx.Response:
        if "fail" in str(req.url):
            return httpx.Response(500, text="Upstream auth error sk-secret-leak-999")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Trả lời hợp lệ."}}], "usage": "corrupt"},
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(_corrupt_usage_and_secret_upstream)
    ) as mock_http:
        ok_ad = OpenAICompatibleAdapter(
            provider="openai_compatible",
            base_url="https://ok.example.com/v1",
            api_key="sk-secret-leak-999",
            http_client=mock_http,
            timeout_seconds=5.0,
            max_retries=0,
            require_api_key=True,
        )
        comp = await ok_ad.complete(
            messages=[ChatMessage(role="user", content="test")],
            model="test-model",
            temperature=0.0,
            max_tokens=32,
        )
        assert comp.content == "Trả lời hợp lệ."
        assert comp.usage.prompt_tokens == 0

        err_ad = OpenAICompatibleAdapter(
            provider="openai_compatible",
            base_url="https://fail.example.com/v1",
            api_key="sk-secret-leak-999",
            http_client=mock_http,
            timeout_seconds=5.0,
            max_retries=0,
            require_api_key=True,
        )
        with pytest.raises(Exception) as err_info:
            await err_ad.complete(
                messages=[ChatMessage(role="user", content="test")],
                model="test-model",
                temperature=0.0,
                max_tokens=32,
            )
        assert "sk-secret-leak-999" not in str(err_info.value)

    # 8. Slot extractor: 'toàn bộ' phrase elsewhere does not override '1/2', nor lowercase 'hưởng'
    st_frac = deterministic_extract_inheritance_state(
        "Ông Dũng có toàn bộ tài sản riêng 1,2 tỷ đồng, lập di chúc cho người bạn là ông Minh "
        "hưởng 1/2 di sản, vợ là bà Lan."
    )
    minh = next(h for h in st_frac.heirs if "Minh" in h.name)
    assert minh.will_share_fraction == "1/2"

    st_lower = deterministic_extract_inheritance_state(
        "Ông A lập di chúc cho bạn hưởng toàn bộ di sản, có con C1."
    )
    assert all("hưởng" not in h.name.lower() for h in st_lower.heirs)

    # 9. Non-streaming /study/chat maps upstream LLMGatewayError to 502 (never 500)
    from app.modules.llm_gateway.adapters import LLMGatewayError

    class _ErroringMockAdapter:
        provider_name = "err_mock"
        is_configured = True
        endpoint_label = "mock://err"

        async def check_ready(self) -> tuple[bool, str]:
            return False, "down"

        async def complete(
            self,
            *,
            messages: list[ChatMessage],
            model: str,
            temperature: float,
            max_tokens: int,
            json_mode: bool = False,
        ) -> LLMCompletion:
            raise LLMGatewayError(
                "LLM_INVALID_RESPONSE", "Malformed upstream payload", retryable=False
            )

        async def stream_chat(
            self,
            *,
            messages: list[ChatMessage],
            model: str,
            temperature: float,
            max_tokens: int,
        ) -> AsyncIterator[LLMStreamChunk]:
            if False:
                yield LLMStreamChunk(kind="answer", text="")

    gateway.set_adapter(_ErroringMockAdapter())
    try:
        r_gw_err = await client.post(
            "/api/v1/study/chat",
            headers=headers,
            json={
                "query": "Thời hiệu khởi kiện thừa kế BLDS 2015?",
                "study_mode": "FLEXIBLE_LEGAL_QA",
                "stream": False,
            },
        )
        assert r_gw_err.status_code == 502
        assert r_gw_err.json()["detail"]["error_code"] == "LLM_INVALID_RESPONSE"
    finally:
        gateway.set_adapter(prev_adapter)
