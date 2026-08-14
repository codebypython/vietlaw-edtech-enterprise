"""Locust load-test workload for VietLaw EdTech Enterprise (Students + Lecturers + SSE)."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from locust import HttpUser, between, task

_REPO_ROOT = Path(__file__).resolve().parents[2]
_ENV_CANDIDATE = _REPO_ROOT / (".env.test" if (_REPO_ROOT / ".env.test").exists() else ".env")
_DEFAULT_PW = (
    os.environ.get("SEED_DEFAULT_PASSWORD")
    or dotenv_values(_ENV_CANDIDATE).get("SEED_DEFAULT_PASSWORD")
    or "VietLawDev_2026_Strong"
)

_TOKEN_LOCK = threading.Lock()
_LOADED_TOKENS: dict[str, list[dict[str, str]]] | None = None
_TOKEN_CURSORS: dict[str, int] = {"student": 0, "lecturer": 0}


def _next_preprovisioned_token(role_key: str) -> str | None:
    global _LOADED_TOKENS
    tokens_path = os.environ.get("VIETLAW_LOAD_TOKENS_FILE", "").strip()
    if not tokens_path:
        return None
    with _TOKEN_LOCK:
        if _LOADED_TOKENS is None:
            raw = json.loads(Path(tokens_path).read_text(encoding="utf-8"))
            _LOADED_TOKENS = {
                "student": list(raw.get("student", [])),
                "lecturer": list(raw.get("lecturer", [])),
            }
        pool = _LOADED_TOKENS.get(role_key) or []
        if not pool:
            return None
        idx = _TOKEN_CURSORS[role_key] % len(pool)
        _TOKEN_CURSORS[role_key] += 1
        return pool[idx]["access_token"]


class StudentLoadUser(HttpUser):
    """Simulates authenticated student traffic: Hybrid Search, Symbolic Verify, SSE, Grader."""

    weight = 4
    wait_time = between(0.2, 0.5)

    def on_start(self) -> None:
        token = _next_preprovisioned_token("student")
        if token is None:
            resp = self.client.post(
                "/api/v1/auth/login",
                json={"email": "student@vietlaw.edu.vn", "password": _DEFAULT_PW},
                name="/api/v1/auth/login",
            )
            if resp.status_code == 200:
                token = resp.json()["access_token"]
            else:
                token = ""
        self.headers: dict[str, str] = {"Authorization": f"Bearer {token}"} if token else {}

    @task(3)
    def hybrid_corpus_search(self) -> None:
        self.client.post(
            "/api/v1/corpus/search",
            headers=self.headers,
            json={"query": "Điều 644 Bộ luật Dân sự 2015 kỷ phần bắt buộc", "top_k": 5},
            name="/api/v1/corpus/search",
        )

    @task(2)
    def verify_inheritance(self) -> None:
        self.client.post(
            "/api/v1/verify/inheritance",
            headers=self.headers,
            json={
                "query": (
                    "Ông A có tài sản riêng 1,2 tỷ đồng, lập di chúc hợp pháp cho con C1 "
                    "hưởng toàn bộ, còn vợ B và con C2 (14 tuổi)."
                )
            },
            name="/api/v1/verify/inheritance",
        )

    @task(2)
    def verify_criminal_age(self) -> None:
        self.client.post(
            "/api/v1/verify/criminal-age",
            headers=self.headers,
            json={"query": "Nam (15 tuổi) cố ý phạm tội giết người Điều 123 BLHS 2015."},
            name="/api/v1/verify/criminal-age",
        )

    @task(3)
    def study_chat_sse_stream(self) -> None:
        with self.client.post(
            "/api/v1/study/chat",
            headers=self.headers,
            json={
                "query": (
                    "Phân tích cấu thành vi phạm pháp luật của hành vi trộm cắp tài sản."
                ),
                "study_mode": "EXAM_BAREM_SOLVER",
                "stream": True,
            },
            stream=True,
            catch_response=True,
            name="/api/v1/study/chat [SSE]",
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"Unexpected SSE status {resp.status_code}")
                return
            saw_done = False
            for raw_line in resp.iter_lines(decode_unicode=True):
                if raw_line and "event: done" in raw_line:
                    saw_done = True
            if not saw_done:
                resp.failure("SSE stream terminated without event: done")

    @task(1)
    def draft_grader(self) -> None:
        self.client.post(
            "/api/v1/study/grade",
            headers=self.headers,
            json={
                "question": "Xác định căn cứ xử phạt gây rối trật tự công cộng.",
                "student_draft": (
                    "Hành vi là vi phạm hành chính theo Nghị định 282/2025/NĐ-CP."
                ),
            },
            name="/api/v1/study/grade",
        )


class LecturerLoadUser(HttpUser):
    """Simulates authenticated lecturer traffic: LLM status, Corpus & Curriculum inspection."""

    weight = 1
    wait_time = between(0.25, 0.6)

    def on_start(self) -> None:
        token = _next_preprovisioned_token("lecturer")
        if token is None:
            resp = self.client.post(
                "/api/v1/auth/login",
                json={"email": "lecturer@vietlaw.edu.vn", "password": _DEFAULT_PW},
                name="/api/v1/auth/login",
            )
            token = resp.json()["access_token"] if resp.status_code == 200 else ""
        self.headers: dict[str, str] = {"Authorization": f"Bearer {token}"} if token else {}

    @task(2)
    def check_admin_llm_status(self) -> None:
        self.client.get(
            "/api/v1/admin/llm/status",
            headers=self.headers,
            name="/api/v1/admin/llm/status",
        )

    @task(2)
    def browse_curriculum(self) -> None:
        self.client.get(
            "/api/v1/curriculum/chapters",
            headers=self.headers,
            name="/api/v1/curriculum/chapters",
        )

    @task(2)
    def browse_corpus_articles(self) -> None:
        self.client.get(
            "/api/v1/corpus/articles?limit=20&offset=0",
            headers=self.headers,
            name="/api/v1/corpus/articles",
        )


def describe_load_profile() -> dict[str, Any]:
    """Return declarative summary of Locust user mix for inspection."""
    return {
        "user_classes": ["StudentLoadUser", "LecturerLoadUser"],
        "student_weight": StudentLoadUser.weight,
        "lecturer_weight": LecturerLoadUser.weight,
    }
