"""Authenticated Neuro-Symbolic Verification and Guardrail API routers."""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import rate_limit_by_user
from app.db.session import get_db_session
from app.models.user import User
from app.modules.auth.dependencies import get_current_user
from app.modules.guardrail.corpus_index import CorpusCitationIndex
from app.modules.guardrail.service import GuardrailService
from app.modules.llm_gateway.gateway import LLMGateway
from app.modules.symbolic.criminal_age_solver import (
    resolve_penalty_from_corpus,
    solve_criminal_age,
)
from app.modules.symbolic.inheritance_solver import apply_patches, solve_inheritance
from app.modules.symbolic.schemas import (
    ExtractionMethod,
    GuardrailAuditResponse,
    VerifyCriminalAgeRequest,
    VerifyCriminalAgeResponse,
    VerifyGuardrailRequest,
    VerifyInheritanceRequest,
    VerifyInheritanceResponse,
)
from app.modules.symbolic.slot_extractor import (
    extract_criminal_age_input,
    extract_inheritance_state,
)

verify_router = APIRouter(prefix="/api/v1/verify", tags=["Symbolic Verification"])


def _get_gateway(request: Request) -> LLMGateway | None:
    return getattr(request.app.state, "llm_gateway", None)


async def _get_guardrail_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> GuardrailService:
    index: CorpusCitationIndex = request.app.state.citation_index
    await index.ensure_loaded(db)
    return GuardrailService(index)


def format_inheritance_solution_lines(
    net_estate_vnd: int,
    steps: list[str],
    allocations: list[tuple[str, str, int, str]],
) -> str:
    lines = [
        f"Di sản ròng: {net_estate_vnd:,} đồng",
        "",
        *steps,
        "",
        "Bảng phân bổ chi tiết:",
    ]
    for name, relation, amount_vnd, exact_frac in allocations:
        lines.append(f"- {name} ({relation}): {amount_vnd:,} đ (Tỷ lệ: {exact_frac})")
    return "\n".join(lines)


@verify_router.post(
    "/inheritance",
    response_model=VerifyInheritanceResponse,
    dependencies=[
        Depends(rate_limit_by_user("verify_inheritance", lambda s: s.rate_limit_study_rpm))
    ],
)
async def verify_inheritance(
    payload: VerifyInheritanceRequest,
    _: Annotated[User, Depends(get_current_user)],
    request: Request,
) -> VerifyInheritanceResponse:
    t0 = time.perf_counter()
    extraction_method: ExtractionMethod
    if payload.case_state is not None:
        state = payload.case_state
        extraction_method = "direct_state"
    else:
        assert payload.query is not None
        try:
            state, extraction_method = await extract_inheritance_state(
                query=payload.query,
                gateway=_get_gateway(request),
                slots_override=payload.slots_override,
            )
        except (ValueError, TypeError, OverflowError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"error_code": "INVALID_SLOTS_OVERRIDE", "message": str(exc)},
            ) from exc

    if payload.patches:
        try:
            state = apply_patches(state, payload.patches)
        except (ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"error_code": "INVALID_PATCH_OPERATION", "message": str(exc)},
            ) from exc

    result = solve_inheritance(state)
    solution_text = format_inheritance_solution_lines(
        result.net_estate_vnd,
        result.steps,
        [
            (a.heir_name, a.relation.value, a.amount_vnd, a.exact_fraction)
            for a in result.allocations
        ],
    )
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return VerifyInheritanceResponse(
        extraction_method=extraction_method,
        case_state=state,
        result=result,
        solution_text=solution_text,
        latency_ms=latency_ms,
    )


@verify_router.post(
    "/criminal-age",
    response_model=VerifyCriminalAgeResponse,
    dependencies=[
        Depends(rate_limit_by_user("verify_criminal_age", lambda s: s.rate_limit_study_rpm))
    ],
)
async def verify_criminal_age(
    payload: VerifyCriminalAgeRequest,
    _: Annotated[User, Depends(get_current_user)],
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> VerifyCriminalAgeResponse:
    t0 = time.perf_counter()
    extraction_method: ExtractionMethod
    if payload.structured_input is not None:
        inp = payload.structured_input
        extraction_method = "direct_state"
    else:
        assert payload.query is not None
        inp, extraction_method = await extract_criminal_age_input(
            query=payload.query,
            gateway=_get_gateway(request),
        )

    db_penalty = await resolve_penalty_from_corpus(db, inp)
    try:
        result = solve_criminal_age(inp, db_penalty=db_penalty)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": "INSUFFICIENT_CRIMINAL_INPUT", "message": str(exc)},
        ) from exc

    conclusion = (
        "PHẢI chịu trách nhiệm hình sự"
        if result.liable_for_criminal_responsibility
        else "KHÔNG phải chịu trách nhiệm hình sự"
    )
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return VerifyCriminalAgeResponse(
        extraction_method=extraction_method,
        structured_input=inp,
        result=result,
        conclusion=conclusion,
        latency_ms=latency_ms,
    )


@verify_router.post(
    "/guardrail",
    response_model=GuardrailAuditResponse,
    dependencies=[
        Depends(rate_limit_by_user("verify_guardrail", lambda s: s.rate_limit_study_rpm))
    ],
)
async def verify_guardrail(
    payload: VerifyGuardrailRequest,
    _: Annotated[User, Depends(get_current_user)],
    service: Annotated[GuardrailService, Depends(_get_guardrail_service)],
) -> GuardrailAuditResponse:
    audit = service.audit_text(
        text=payload.text,
        symbolic_anchor=payload.symbolic_anchor,
    )
    return GuardrailAuditResponse(citations=audit.citations, guardrail=audit)
