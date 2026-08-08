"""Next-Gen Neuro-Symbolic Engine (Pydantic v2 Slot Extraction + Fraction & BLHS Solvers)."""

from app.modules.symbolic.criminal_age_solver import (
    ART_12_CLAUSE_2_CATALOG,
    resolve_age_art_417_bltths,
    resolve_penalty_from_corpus,
    solve_criminal_age,
)
from app.modules.symbolic.inheritance_solver import (
    apply_patches,
    hamilton_allocate_vnd,
    solve_inheritance,
)
from app.modules.symbolic.router import verify_router
from app.modules.symbolic.schemas import (
    CrimeSeverity,
    CriminalAgeInput,
    CriminalAgeResult,
    HeirNode,
    HeirRelation,
    HeirShareAllocation,
    HeirStatus,
    InheritanceCaseState,
    InheritanceSolverResult,
    PatchOperation,
    PatchOpType,
)

__all__ = [
    "ART_12_CLAUSE_2_CATALOG",
    "CrimeSeverity",
    "CriminalAgeInput",
    "CriminalAgeResult",
    "HeirNode",
    "HeirRelation",
    "HeirShareAllocation",
    "HeirStatus",
    "InheritanceCaseState",
    "InheritanceSolverResult",
    "PatchOpType",
    "PatchOperation",
    "apply_patches",
    "hamilton_allocate_vnd",
    "resolve_age_art_417_bltths",
    "resolve_penalty_from_corpus",
    "solve_criminal_age",
    "solve_inheritance",
    "verify_router",
]
