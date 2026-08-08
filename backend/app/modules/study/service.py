"""Unified Study Orchestrator: RAG + Symbolic Anchors + LLM Gateway + SSE Guardrail + Sessions."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID, uuid4

from fastapi import status as http_status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.telemetry import (
    REQUEST_ID_CTX,
    TELEMETRY_CTX,
    TelemetryRuntime,
    get_current_request_id,
    record_guardrail_repair,
    start_span,
)
from app.models.study_workspace import StudyMessage, StudySession
from app.models.user import User
from app.modules.corpus.embedding_provider import build_embedding_provider
from app.modules.corpus.repository import CorpusRepository
from app.modules.corpus.schemas import CorpusSearchHit, CorpusSearchRequest
from app.modules.corpus.service import CorpusService
from app.modules.curriculum.repository import CurriculumRepository
from app.modules.curriculum.schemas import CurriculumSearchHit, CurriculumSearchRequest
from app.modules.curriculum.service import CurriculumService
from app.modules.guardrail.corpus_index import CorpusCitationIndex
from app.modules.guardrail.schemas import GuardrailAuditResult
from app.modules.guardrail.service import GuardrailService
from app.modules.llm_gateway.adapters import LLMGatewayError
from app.modules.llm_gateway.gateway import LLMGateway
from app.modules.sessions.repository import SessionRepository
from app.modules.sessions.schemas import StudyMode
from app.modules.sessions.topic_shift_gate import (
    evaluate_topic_continuity,
    trim_conversation_history,
)
from app.modules.study.grader import grade_student_draft_deterministic
from app.modules.study.mode_router import ExamArchetype, detect_exam_archetype
from app.modules.study.ocr_normalizer import normalize_legal_ocr_and_abbreviations
from app.modules.study.prompts_and_synthesizer import (
    build_self_repair_answer,
    build_study_messages,
    synthesize_deterministic_answer,
)
from app.modules.study.schemas import (
    StudyChatRequest,
    StudyChatResponse,
    StudyGradeRequest,
    StudyGradeResponse,
)
from app.modules.symbolic.criminal_age_solver import (
    resolve_penalty_from_corpus,
    solve_criminal_age,
)
from app.modules.symbolic.inheritance_solver import apply_patches, solve_inheritance
from app.modules.symbolic.schemas import (
    CriminalAgeResult,
    InheritanceCaseState,
    InheritanceSolverResult,
)
from app.modules.symbolic.slot_extractor import (
    deterministic_extract_what_if_patches,
    extract_criminal_age_input,
    extract_inheritance_state,
)


def _format_sse(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@dataclass(frozen=True)
class PreparedStreamTurn:
    """Plain-value snapshot passed into SSE generator after request DB session closes."""

    session_id: UUID
    user_id: UUID
    title: str
    study_mode: StudyMode
    user_turn_index: int
    history_raw: list[dict[str, str]]
    prior_state: dict[str, Any]
    start_perf: float
    request_id: str | None = None


class StudyService:
    """Coordinates RAG, Neuro-Symbolic solvers, LLM streaming, Guardrail, and PostgreSQL state."""

    def __init__(
        self,
        *,
        db: AsyncSession,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        gateway: LLMGateway,
        citation_index: CorpusCitationIndex,
        telemetry: TelemetryRuntime | None = None,
    ) -> None:
        self._db = db
        self._session_factory = session_factory
        self._settings = settings
        self._gateway = gateway
        self._citation_index = citation_index
        self._telemetry = telemetry
        self._session_repo = SessionRepository(db)
        self._corpus_service = CorpusService(
            repo=CorpusRepository(db),
            embedder=build_embedding_provider(settings),
            on_corpus_mutated=citation_index.invalidate,
        )
        self._curriculum_service = CurriculumService(CurriculumRepository(db))

    async def _prepare_turn_context(
        self,
        *,
        user: User,
        session_obj: StudySession,
        existing_messages: list[StudyMessage],
        raw_query: str,
        study_mode: StudyMode,
        requested_archetype: str,
        as_of_date: date | None,
        prior_structured_state: dict[str, Any],
    ) -> dict[str, Any]:
        normalized_query = normalize_legal_ocr_and_abbreviations(raw_query)

        # 1. Topic-Shift Gate before deciding whether prior inheritance state continues
        keep_state, continuity_reason = evaluate_topic_continuity(
            normalized_query, prior_structured_state
        )

        if keep_state and requested_archetype.upper() == "AUTO":
            archetype = ExamArchetype.CIVIL_INHERIT
        else:
            archetype = detect_exam_archetype(
                normalized_query,
                requested_archetype=requested_archetype,
                study_mode=study_mode,
            )

        # 2. Retrieve PostgreSQL Hybrid Search + Curriculum Evidence
        corpus_resp = await self._corpus_service.search(
            CorpusSearchRequest(
                query=normalized_query[:1800],
                top_k=5,
                as_of_date=as_of_date,
            )
        )
        curriculum_resp = await self._curriculum_service.search(
            CurriculumSearchRequest(query=normalized_query[:1000], top_k=3)
        )

        # 3. Neuro-Symbolic Computation & Anchor Assembly
        symbolic_anchor: dict[str, Any] | None = None
        inheritance_result: InheritanceSolverResult | None = None
        criminal_age_result: CriminalAgeResult | None = None
        next_structured_state: dict[str, Any] = {}

        if archetype == ExamArchetype.CIVIL_INHERIT:
            if keep_state and "inheritance_state" in prior_structured_state:
                base_state = InheritanceCaseState.model_validate(
                    prior_structured_state["inheritance_state"]
                )
                patches = deterministic_extract_what_if_patches(normalized_query, base_state)
                state = apply_patches(base_state, patches) if patches else base_state
                extraction_method = "what_if_patch" if patches else "state_carryover"
            else:
                state, extraction_method = await extract_inheritance_state(
                    query=normalized_query,
                    gateway=self._gateway,
                )
            inheritance_result = solve_inheritance(state)
            next_structured_state = {
                "archetype": ExamArchetype.CIVIL_INHERIT.value,
                "extraction_method": extraction_method,
                "inheritance_state": state.model_dump(mode="json"),
            }
            symbolic_anchor = {
                "mode": ExamArchetype.CIVIL_INHERIT.value,
                "extraction_method": extraction_method,
                "verdict": (
                    f"Di sản ròng: {inheritance_result.net_estate_vnd:,} đ | "
                    f"Bảo toàn: {'ĐẠT' if inheritance_result.conservation_verified else 'LỖI'}"
                ),
                "net_estate_vnd": inheritance_result.net_estate_vnd,
                "art_644_applied": inheritance_result.art_644_applied,
                "structured_table": [
                    {
                        "heir_id": a.heir_id,
                        "heir_name": a.heir_name,
                        "relation": a.relation.value,
                        "exact_fraction": a.exact_fraction,
                        "amount_vnd": a.amount_vnd,
                        "forced_heir_644_topup_vnd": a.forced_heir_644_topup_vnd,
                    }
                    for a in inheritance_result.allocations
                ],
                "citations": inheritance_result.citations,
            }
        elif archetype == ExamArchetype.CRIMINAL_AGE:
            try:
                inp, extraction_method = await extract_criminal_age_input(
                    query=normalized_query,
                    gateway=self._gateway,
                )
                db_penalty = await resolve_penalty_from_corpus(self._db, inp)
                criminal_age_result = solve_criminal_age(inp, db_penalty=db_penalty)
            except ValueError:
                criminal_age_result = None
            if criminal_age_result is not None:
                next_structured_state = {
                    "archetype": ExamArchetype.CRIMINAL_AGE.value,
                    "extraction_method": extraction_method,
                    "criminal_input": inp.model_dump(mode="json"),
                }
                symbolic_anchor = {
                    "mode": ExamArchetype.CRIMINAL_AGE.value,
                    "extraction_method": extraction_method,
                    "verdict": (
                        "PHẢI chịu trách nhiệm hình sự"
                        if criminal_age_result.liable_for_criminal_responsibility
                        else "KHÔNG phải chịu trách nhiệm hình sự"
                    ),
                    "structured_table": [
                        {
                            "subject_name": criminal_age_result.subject_name,
                            "age_years": criminal_age_result.age_years,
                            "severity": criminal_age_result.severity_resolved.value,
                            "in_art_12_clause_2_catalog": (
                                criminal_age_result.in_art_12_clause_2_catalog
                            ),
                            "liable": criminal_age_result.liable_for_criminal_responsibility,
                        }
                    ],
                    "citations": criminal_age_result.applicable_articles,
                }

        history_raw = [{"role": m.role, "content": m.content} for m in existing_messages]
        trimmed_history = trim_conversation_history(history_raw)

        provenance = {
            "study_mode": study_mode.value,
            "archetype_mode": archetype.value,
            "topic_continuity": continuity_reason,
            "corpus_hits": [h.model_dump(mode="json") for h in corpus_resp.hits],
            "curriculum_hits": [u.model_dump(mode="json") for u in curriculum_resp.hits],
            "state_snapshot_after": next_structured_state,
        }

        return {
            "normalized_query": normalized_query,
            "archetype": archetype,
            "corpus_hits": corpus_resp.hits,
            "curriculum_hits": curriculum_resp.hits,
            "symbolic_anchor": symbolic_anchor,
            "inheritance_result": inheritance_result,
            "criminal_age_result": criminal_age_result,
            "next_structured_state": next_structured_state,
            "trimmed_history": trimmed_history,
            "provenance": provenance,
            "user_turn_index": (existing_messages[-1].turn_index + 1) if existing_messages else 0,
        }

    async def execute_chat_json(
        self,
        *,
        user: User,
        payload: StudyChatRequest,
    ) -> StudyChatResponse:
        t0 = time.perf_counter()
        if payload.session_id is not None:
            session_obj, existing_msgs = await self._session_repo.get_owned_session_with_messages(
                session_id=payload.session_id,
                user_id=user.id,
            )
        else:
            session_obj = await self._session_repo.create_session(
                user_id=user.id,
                title=None,
                study_mode=payload.study_mode.value,
            )
            existing_msgs = []

        return await self._finish_chat_json_on_session(
            user=user,
            session_obj=session_obj,
            existing_msgs=existing_msgs,
            raw_query=payload.query,
            study_mode=payload.study_mode,
            requested_archetype=payload.archetype_mode,
            enable_self_repair=payload.enable_self_repair,
            as_of_date=payload.as_of_date,
            start_perf=t0,
        )

    async def regenerate_json(
        self,
        *,
        user: User,
        session_id: UUID,
        turn_index: int,
        edited_content: str | None,
        study_mode: StudyMode | None,
        archetype_mode: str,
        enable_self_repair: bool,
    ) -> StudyChatResponse:
        t0 = time.perf_counter()
        (
            session_obj,
            _anchor_turn,
            effective_prompt,
            kept_msgs,
            restored_state,
        ) = await self._session_repo.prepare_regenerate_at_turn(
            session_id=session_id,
            user_id=user.id,
            requested_turn_index=turn_index,
            edited_content=edited_content,
        )
        effective_mode = study_mode or StudyMode(session_obj.study_mode)
        return await self._finish_chat_json_on_session(
            user=user,
            session_obj=session_obj,
            existing_msgs=kept_msgs,
            raw_query=effective_prompt,
            study_mode=effective_mode,
            requested_archetype=archetype_mode,
            enable_self_repair=enable_self_repair,
            as_of_date=None,
            start_perf=t0,
            prior_state_override=restored_state,
        )

    async def _finish_chat_json_on_session(
        self,
        *,
        user: User,
        session_obj: StudySession,
        existing_msgs: list[StudyMessage],
        raw_query: str,
        study_mode: StudyMode,
        requested_archetype: str,
        enable_self_repair: bool,
        as_of_date: date | None,
        start_perf: float,
        prior_state_override: dict[str, Any] | None = None,
    ) -> StudyChatResponse:
        prior_state = (
            prior_state_override
            if prior_state_override is not None
            else (session_obj.structured_state or {})
        )
        ctx = await self._prepare_turn_context(
            user=user,
            session_obj=session_obj,
            existing_messages=existing_msgs,
            raw_query=raw_query,
            study_mode=study_mode,
            requested_archetype=requested_archetype,
            as_of_date=as_of_date,
            prior_structured_state=prior_state,
        )
        archetype: ExamArchetype = ctx["archetype"]
        corpus_hits: list[CorpusSearchHit] = ctx["corpus_hits"]
        curriculum_hits: list[CurriculumSearchHit] = ctx["curriculum_hits"]
        symbolic_anchor: dict[str, Any] | None = ctx["symbolic_anchor"]

        raw_llm_used = False
        prompt_tokens = 0
        completion_tokens = 0
        provider_used = "offline"
        model_used = "deterministic_symbolic_rag"

        if self._gateway.is_configured:
            messages = build_study_messages(
                query=ctx["normalized_query"],
                study_mode=study_mode,
                archetype=archetype,
                corpus_hits=corpus_hits,
                curriculum_hits=curriculum_hits,
                symbolic_anchor=symbolic_anchor,
                history=ctx["trimmed_history"],
            )
            temp = 0.35 if study_mode == StudyMode.FLEXIBLE_LEGAL_QA else 0.05
            try:
                completion = await self._gateway.complete_text(
                    messages=messages,
                    temperature=temp,
                    max_tokens=2048,
                )
            except LLMGatewayError as exc:
                raise AppError(
                    status_code=(
                        http_status.HTTP_503_SERVICE_UNAVAILABLE
                        if exc.retryable
                        else http_status.HTTP_502_BAD_GATEWAY
                    ),
                    error_code=exc.code,
                    detail=exc.message,
                ) from exc
            if completion is not None:
                answer = completion.content
                reasoning_trace = completion.reasoning_content
                raw_llm_used = completion.raw_llm_used
                prompt_tokens = completion.usage.prompt_tokens
                completion_tokens = completion.usage.completion_tokens
                provider_used = completion.provider
                model_used = completion.model
            else:
                answer, reasoning_trace = synthesize_deterministic_answer(
                    query=ctx["normalized_query"],
                    study_mode=study_mode,
                    archetype=archetype,
                    corpus_hits=corpus_hits,
                    curriculum_hits=curriculum_hits,
                    inheritance_result=ctx["inheritance_result"],
                    criminal_age_result=ctx["criminal_age_result"],
                )
        else:
            answer, reasoning_trace = synthesize_deterministic_answer(
                query=ctx["normalized_query"],
                study_mode=study_mode,
                archetype=archetype,
                corpus_hits=corpus_hits,
                curriculum_hits=curriculum_hits,
                inheritance_result=ctx["inheritance_result"],
                criminal_age_result=ctx["criminal_age_result"],
            )

        await self._citation_index.ensure_loaded(self._db)
        guardrail = GuardrailService(self._citation_index)
        audit: GuardrailAuditResult = guardrail.audit_text(
            text=answer,
            symbolic_anchor=symbolic_anchor,
        )
        was_repaired = False
        if enable_self_repair and audit.severe_violation:
            answer = build_self_repair_answer(
                original_answer=answer,
                audit=audit,
                symbolic_anchor=symbolic_anchor,
            )
            was_repaired = True
            record_guardrail_repair()

        total_ms = round((time.perf_counter() - start_perf) * 1000.0, 3)
        telemetry: dict[str, Any] = {
            "raw_llm_used": raw_llm_used,
            "provider": provider_used,
            "model": model_used,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_ms": total_ms,
            "guardrail_ms": audit.latency_ms,
            "was_repaired": was_repaired,
        }
        suggested_title = ctx["normalized_query"][:80]
        await self._session_repo.append_turn_pair(
            session_obj=session_obj,
            user_turn_index=ctx["user_turn_index"],
            user_content=raw_query,
            assistant_content=answer,
            reasoning_trace=reasoning_trace,
            provenance=ctx["provenance"],
            telemetry=telemetry,
            new_structured_state=ctx["next_structured_state"],
            study_mode=study_mode.value,
            suggested_title=suggested_title,
        )

        return StudyChatResponse(
            session_id=session_obj.id,
            turn_index=ctx["user_turn_index"],
            study_mode=study_mode,
            archetype_mode=archetype,
            title=session_obj.title,
            answer=answer,
            reasoning_trace=reasoning_trace,
            provenance=ctx["provenance"],
            symbolic_anchor=symbolic_anchor,
            citation_audit=audit,
            telemetry=telemetry,
            was_repaired=was_repaired,
        )

    async def _prepare_stream_turn_context(
        self,
        *,
        prepared: PreparedStreamTurn,
        raw_query: str,
        requested_archetype: str,
        as_of_date: date | None,
    ) -> dict[str, Any]:
        """Execute short-lived DB reads inside closed session_factory blocks (no pool pinning)."""
        normalized_query = normalize_legal_ocr_and_abbreviations(raw_query)

        keep_state, continuity_reason = evaluate_topic_continuity(
            normalized_query, prepared.prior_state
        )
        if keep_state and requested_archetype.upper() == "AUTO":
            archetype = ExamArchetype.CIVIL_INHERIT
        else:
            archetype = detect_exam_archetype(
                normalized_query,
                requested_archetype=requested_archetype,
                study_mode=prepared.study_mode,
            )

        # Short-lived DB Block 1: Hybrid RAG + Curriculum + Citation Index warm-up
        async with self._session_factory() as db_read:
            corpus_svc = CorpusService(
                repo=CorpusRepository(db_read),
                embedder=build_embedding_provider(self._settings),
                on_corpus_mutated=self._citation_index.invalidate,
            )
            curriculum_svc = CurriculumService(CurriculumRepository(db_read))
            corpus_resp = await corpus_svc.search(
                CorpusSearchRequest(
                    query=normalized_query[:1800],
                    top_k=5,
                    as_of_date=as_of_date,
                )
            )
            curriculum_resp = await curriculum_svc.search(
                CurriculumSearchRequest(query=normalized_query[:1000], top_k=3)
            )
            await self._citation_index.ensure_loaded(db_read)

        symbolic_anchor: dict[str, Any] | None = None
        inheritance_result: InheritanceSolverResult | None = None
        criminal_age_result: CriminalAgeResult | None = None
        next_structured_state: dict[str, Any] = {}

        if archetype == ExamArchetype.CIVIL_INHERIT:
            if keep_state and "inheritance_state" in prepared.prior_state:
                base_state = InheritanceCaseState.model_validate(
                    prepared.prior_state["inheritance_state"]
                )
                patches = deterministic_extract_what_if_patches(normalized_query, base_state)
                state = apply_patches(base_state, patches) if patches else base_state
                extraction_method = "what_if_patch" if patches else "state_carryover"
            else:
                state, extraction_method = await extract_inheritance_state(
                    query=normalized_query,
                    gateway=self._gateway,
                )
            inheritance_result = solve_inheritance(state)
            next_structured_state = {
                "archetype": ExamArchetype.CIVIL_INHERIT.value,
                "extraction_method": extraction_method,
                "inheritance_state": state.model_dump(mode="json"),
            }
            symbolic_anchor = {
                "mode": ExamArchetype.CIVIL_INHERIT.value,
                "extraction_method": extraction_method,
                "verdict": (
                    f"Di sản ròng: {inheritance_result.net_estate_vnd:,} đ | "
                    f"Bảo toàn: {'ĐẠT' if inheritance_result.conservation_verified else 'LỖI'}"
                ),
                "net_estate_vnd": inheritance_result.net_estate_vnd,
                "art_644_applied": inheritance_result.art_644_applied,
                "structured_table": [
                    {
                        "heir_id": a.heir_id,
                        "heir_name": a.heir_name,
                        "relation": a.relation.value,
                        "exact_fraction": a.exact_fraction,
                        "amount_vnd": a.amount_vnd,
                        "forced_heir_644_topup_vnd": a.forced_heir_644_topup_vnd,
                    }
                    for a in inheritance_result.allocations
                ],
                "citations": inheritance_result.citations,
            }
        elif archetype == ExamArchetype.CRIMINAL_AGE:
            try:
                inp, extraction_method = await extract_criminal_age_input(
                    query=normalized_query,
                    gateway=self._gateway,
                )
                # Short-lived DB Block 2: BLHS penalty bracket lookup (outside LLM network call)
                async with self._session_factory() as db_pen:
                    db_penalty = await resolve_penalty_from_corpus(db_pen, inp)
                criminal_age_result = solve_criminal_age(inp, db_penalty=db_penalty)
            except ValueError:
                criminal_age_result = None
            if criminal_age_result is not None:
                next_structured_state = {
                    "archetype": ExamArchetype.CRIMINAL_AGE.value,
                    "extraction_method": extraction_method,
                    "criminal_input": inp.model_dump(mode="json"),
                }
                symbolic_anchor = {
                    "mode": ExamArchetype.CRIMINAL_AGE.value,
                    "extraction_method": extraction_method,
                    "verdict": (
                        "PHẢI chịu trách nhiệm hình sự"
                        if criminal_age_result.liable_for_criminal_responsibility
                        else "KHÔNG phải chịu trách nhiệm hình sự"
                    ),
                    "structured_table": [
                        {
                            "subject_name": criminal_age_result.subject_name,
                            "age_years": criminal_age_result.age_years,
                            "severity": criminal_age_result.severity_resolved.value,
                            "in_art_12_clause_2_catalog": (
                                criminal_age_result.in_art_12_clause_2_catalog
                            ),
                            "liable": criminal_age_result.liable_for_criminal_responsibility,
                        }
                    ],
                    "citations": criminal_age_result.applicable_articles,
                }

        trimmed_history = trim_conversation_history(prepared.history_raw)
        provenance = {
            "study_mode": prepared.study_mode.value,
            "archetype_mode": archetype.value,
            "topic_continuity": continuity_reason,
            "corpus_hits": [h.model_dump(mode="json") for h in corpus_resp.hits],
            "curriculum_hits": [u.model_dump(mode="json") for u in curriculum_resp.hits],
            "state_snapshot_after": next_structured_state,
        }

        return {
            "normalized_query": normalized_query,
            "archetype": archetype,
            "corpus_hits": corpus_resp.hits,
            "curriculum_hits": curriculum_resp.hits,
            "symbolic_anchor": symbolic_anchor,
            "inheritance_result": inheritance_result,
            "criminal_age_result": criminal_age_result,
            "next_structured_state": next_structured_state,
            "trimmed_history": trimmed_history,
            "provenance": provenance,
            "user_turn_index": prepared.user_turn_index,
        }

    async def prepare_chat_stream(
        self,
        *,
        user: User,
        payload: StudyChatRequest,
    ) -> PreparedStreamTurn:
        """Validate session ownership BEFORE opening SSE stream (prevents post-header 404)."""
        t0 = time.perf_counter()
        if payload.session_id is not None:
            session_obj, existing_msgs = await self._session_repo.get_owned_session_with_messages(
                session_id=payload.session_id,
                user_id=user.id,
            )
        else:
            session_obj = await self._session_repo.create_session(
                user_id=user.id,
                title=None,
                study_mode=payload.study_mode.value,
            )
            existing_msgs = []
        return PreparedStreamTurn(
            session_id=session_obj.id,
            user_id=user.id,
            title=session_obj.title,
            study_mode=payload.study_mode,
            user_turn_index=(existing_msgs[-1].turn_index + 1) if existing_msgs else 0,
            history_raw=[{"role": m.role, "content": m.content} for m in existing_msgs],
            prior_state=dict(session_obj.structured_state or {}),
            start_perf=t0,
            request_id=get_current_request_id(),
        )

    async def prepare_regenerate_stream(
        self,
        *,
        user: User,
        session_id: UUID,
        turn_index: int,
        edited_content: str | None,
        study_mode: StudyMode | None,
    ) -> tuple[PreparedStreamTurn, str]:
        t0 = time.perf_counter()
        (
            session_obj,
            _anchor_turn,
            effective_prompt,
            kept_msgs,
            restored_state,
        ) = await self._session_repo.prepare_regenerate_at_turn(
            session_id=session_id,
            user_id=user.id,
            requested_turn_index=turn_index,
            edited_content=edited_content,
        )
        effective_mode = study_mode or StudyMode(session_obj.study_mode)
        prepared = PreparedStreamTurn(
            session_id=session_obj.id,
            user_id=user.id,
            title=session_obj.title,
            study_mode=effective_mode,
            user_turn_index=(kept_msgs[-1].turn_index + 1) if kept_msgs else 0,
            history_raw=[{"role": m.role, "content": m.content} for m in kept_msgs],
            prior_state=dict(restored_state or {}),
            start_perf=t0,
            request_id=get_current_request_id(),
        )
        return prepared, effective_prompt

    async def stream_sse_events(
        self,
        *,
        prepared: PreparedStreamTurn,
        raw_query: str,
        requested_archetype: str,
        enable_self_repair: bool,
        as_of_date: date | None,
    ) -> AsyncIterator[str]:
        """Emit SSE: session_meta -> provenance -> anchor -> deltas -> audit -> done.

        Zero AsyncSession or asyncpg connections are ever held across any yield or LLM call.
        """
        req_token = REQUEST_ID_CTX.set(prepared.request_id)
        tel_token = TELEMETRY_CTX.set(self._telemetry)
        try:
            with start_span(
                "study.stream_sse",
                {
                    "request_id": prepared.request_id,
                    "study.mode": prepared.study_mode.value,
                },
            ):
                async for item in self._stream_sse_events_impl(
                    prepared=prepared,
                    raw_query=raw_query,
                    requested_archetype=requested_archetype,
                    enable_self_repair=enable_self_repair,
                    as_of_date=as_of_date,
                ):
                    yield item
        finally:
            TELEMETRY_CTX.reset(tel_token)
            REQUEST_ID_CTX.reset(req_token)

    async def _stream_sse_events_impl(
        self,
        *,
        prepared: PreparedStreamTurn,
        raw_query: str,
        requested_archetype: str,
        enable_self_repair: bool,
        as_of_date: date | None,
    ) -> AsyncIterator[str]:
        ctx = await self._prepare_stream_turn_context(
            prepared=prepared,
            raw_query=raw_query,
            requested_archetype=requested_archetype,
            as_of_date=as_of_date,
        )
        archetype: ExamArchetype = ctx["archetype"]
        symbolic_anchor: dict[str, Any] | None = ctx["symbolic_anchor"]

        # 1. session_meta
        yield _format_sse(
            "session_meta",
            {
                "session_id": str(prepared.session_id),
                "turn_index": ctx["user_turn_index"],
                "title": prepared.title,
                "study_mode": prepared.study_mode.value,
                "archetype_mode": archetype.value,
            },
        )

        # 2. retrieval_provenance
        yield _format_sse("retrieval_provenance", ctx["provenance"])

        # 3. symbolic_anchor (if applicable)
        if symbolic_anchor is not None:
            yield _format_sse("symbolic_anchor", symbolic_anchor)

        think_chunks: list[str] = []
        answer_chunks: list[str] = []
        raw_llm_used = False
        prompt_tokens = 0
        completion_tokens = 0
        provider_used = "offline"
        model_used = "deterministic_symbolic_rag"
        first_token_ms: float | None = None

        if self._gateway.is_configured:
            messages = build_study_messages(
                query=ctx["normalized_query"],
                study_mode=prepared.study_mode,
                archetype=archetype,
                corpus_hits=ctx["corpus_hits"],
                curriculum_hits=ctx["curriculum_hits"],
                symbolic_anchor=symbolic_anchor,
                history=ctx["trimmed_history"],
            )
            temp = 0.35 if prepared.study_mode == StudyMode.FLEXIBLE_LEGAL_QA else 0.05
            try:
                async for chunk in self._gateway.stream_chat(
                    messages=messages,
                    temperature=temp,
                    max_tokens=2048,
                ):
                    if first_token_ms is None and chunk.kind in ("think", "answer"):
                        first_token_ms = round(
                            (time.perf_counter() - prepared.start_perf) * 1000.0, 3
                        )
                    if chunk.kind == "think" and chunk.text:
                        think_chunks.append(chunk.text)
                        yield _format_sse("think_delta", {"content": chunk.text})
                    elif chunk.kind == "answer" and chunk.text:
                        answer_chunks.append(chunk.text)
                        yield _format_sse("answer_delta", {"content": chunk.text})
                    elif chunk.kind == "usage" and chunk.usage is not None:
                        prompt_tokens = chunk.usage.prompt_tokens
                        completion_tokens = chunk.usage.completion_tokens
                raw_llm_used = True
                provider_used = self._gateway.provider_name
                model_used = self._gateway.primary_model
            except LLMGatewayError as exc:
                yield _format_sse(
                    "error",
                    {"code": exc.code, "message": exc.message, "retryable": exc.retryable},
                )
                return
        else:
            t_det = time.perf_counter()
            with start_span(
                "llm.stream",
                {
                    "llm.provider": "offline",
                    "llm.model": "deterministic_symbolic_rag",
                    "llm.fallback_offline": True,
                },
            ) as llm_span:
                det_answer, det_think = synthesize_deterministic_answer(
                    query=ctx["normalized_query"],
                    study_mode=prepared.study_mode,
                    archetype=archetype,
                    corpus_hits=ctx["corpus_hits"],
                    curriculum_hits=ctx["curriculum_hits"],
                    inheritance_result=ctx["inheritance_result"],
                    criminal_age_result=ctx["criminal_age_result"],
                )
                llm_span.set_attribute(
                    "llm.duration_ms", round((time.perf_counter() - t_det) * 1000.0, 3)
                )
            first_token_ms = round((time.perf_counter() - prepared.start_perf) * 1000.0, 3)
            if det_think:
                think_chunks.append(det_think)
                yield _format_sse("think_delta", {"content": det_think})
            step = 180
            for idx in range(0, len(det_answer), step):
                part = det_answer[idx : idx + step]
                answer_chunks.append(part)
                yield _format_sse("answer_delta", {"content": part})

        full_answer = "".join(answer_chunks)
        full_think = "".join(think_chunks)

        # In-memory <10ms guardrail (citation_index already loaded in DB Block 1)
        guardrail = GuardrailService(self._citation_index)
        audit = guardrail.audit_text(text=full_answer, symbolic_anchor=symbolic_anchor)

        # 6. citation_audit
        yield _format_sse("citation_audit", audit.model_dump(mode="json"))

        # 7. Optional fast self-repair replacement
        was_repaired = False
        if enable_self_repair and audit.severe_violation:
            repaired = build_self_repair_answer(
                original_answer=full_answer,
                audit=audit,
                symbolic_anchor=symbolic_anchor,
            )
            if repaired != full_answer:
                full_answer = repaired
                was_repaired = True
                record_guardrail_repair()
                yield _format_sse(
                    "answer_replace",
                    {
                        "answer": full_answer,
                        "reason": "guardrail_severe_violation_repair",
                    },
                )

        total_ms = round((time.perf_counter() - prepared.start_perf) * 1000.0, 3)
        telemetry: dict[str, Any] = {
            "raw_llm_used": raw_llm_used,
            "provider": provider_used,
            "model": model_used,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "ttft_ms": first_token_ms,
            "total_ms": total_ms,
            "guardrail_ms": audit.latency_ms,
            "was_repaired": was_repaired,
        }

        # Short-lived DB Block 3: Persist turns atomically and return connection to pool
        async with self._session_factory() as db_write:
            saved_title = await SessionRepository(db_write).append_turn_pair_by_session_id(
                session_id=prepared.session_id,
                user_id=prepared.user_id,
                user_turn_index=ctx["user_turn_index"],
                user_content=raw_query,
                assistant_content=full_answer,
                reasoning_trace=full_think,
                provenance=ctx["provenance"],
                telemetry=telemetry,
                new_structured_state=ctx["next_structured_state"],
                study_mode=prepared.study_mode.value,
                suggested_title=ctx["normalized_query"][:80],
            )

        # 8. done
        yield _format_sse(
            "done",
            {
                "session_id": str(prepared.session_id),
                "turn_index": ctx["user_turn_index"],
                "title": saved_title,
                "telemetry": telemetry,
            },
        )

    async def grade_submission(
        self,
        *,
        user: User,
        payload: StudyGradeRequest,
    ) -> StudyGradeResponse:
        t0 = time.perf_counter()
        if payload.session_id is not None:
            await self._session_repo.get_owned_session(
                session_id=payload.session_id,
                user_id=user.id,
            )

        norm_q = normalize_legal_ocr_and_abbreviations(payload.question)
        archetype = detect_exam_archetype(
            norm_q,
            requested_archetype=payload.archetype_mode,
            study_mode=StudyMode.STUDENT_DRAFT_GRADER,
        )

        inheritance_res: InheritanceSolverResult | None = None
        criminal_res: CriminalAgeResult | None = None
        symbolic_anchor: dict[str, Any] | None = None

        if archetype == ExamArchetype.CIVIL_INHERIT:
            state, _ = await extract_inheritance_state(query=norm_q, gateway=self._gateway)
            inheritance_res = solve_inheritance(state)
            symbolic_anchor = {
                "mode": ExamArchetype.CIVIL_INHERIT.value,
                "citations": inheritance_res.citations,
                "net_estate_vnd": inheritance_res.net_estate_vnd,
            }
        elif archetype == ExamArchetype.CRIMINAL_AGE:
            try:
                inp, _ = await extract_criminal_age_input(query=norm_q, gateway=self._gateway)
                db_pen = await resolve_penalty_from_corpus(self._db, inp)
                criminal_res = solve_criminal_age(inp, db_penalty=db_pen)
            except ValueError:
                criminal_res = None
            if criminal_res is not None:
                symbolic_anchor = {
                    "mode": ExamArchetype.CRIMINAL_AGE.value,
                    "structured_table": [
                        {"liable": criminal_res.liable_for_criminal_responsibility}
                    ],
                    "citations": criminal_res.applicable_articles,
                }

        await self._citation_index.ensure_loaded(self._db)
        guardrail = GuardrailService(self._citation_index)
        sub_id = uuid4()

        telemetry: dict[str, Any] = {
            "raw_llm_used": False,
            "provider": "offline",
            "model": "deterministic_rubric_grader",
            "total_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }
        graded = grade_student_draft_deterministic(
            submission_id=sub_id,
            question=norm_q,
            student_draft=payload.student_draft,
            rubric_hint=payload.rubric_hint,
            archetype=archetype,
            guardrail_service=guardrail,
            inheritance_result=inheritance_res,
            criminal_age_result=criminal_res,
            symbolic_anchor=symbolic_anchor,
            telemetry=telemetry,
        )

        await self._session_repo.create_submission(
            submission_id=sub_id,
            user_id=user.id,
            session_id=payload.session_id,
            question_text=norm_q,
            student_draft=payload.student_draft,
            rubric_hint=payload.rubric_hint,
            archetype_code=archetype.value,
            total_score=graded.total_score,
            rubric_breakdown={
                "criteria": [c.model_dump(mode="json") for c in graded.criteria],
                "errors_detected": graded.errors_detected,
                "missing_elements": graded.missing_elements,
                "suggestions": graded.suggestions,
            },
            citation_audit=graded.citation_audit.model_dump(mode="json"),
            feedback_markdown=graded.feedback_markdown,
            telemetry=telemetry,
        )
        return graded
