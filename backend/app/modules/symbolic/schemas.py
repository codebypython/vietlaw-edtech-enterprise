"""Strict Pydantic v2 schemas for Neuro-Symbolic extraction, solvers, and verification APIs."""

from __future__ import annotations

from datetime import date
from enum import Enum
from fractions import Fraction
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.core.validators import NoNullByte
from app.modules.guardrail.schemas import AuditedCitation, GuardrailAuditResult

MAX_HEIR_TREE_DEPTH = 4

NonBlankQuery = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=2, max_length=8000, pattern=r"\S"),
    NoNullByte,
]
NonBlankLabel = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"\S"),
    NoNullByte,
]

ExtractionMethod = Literal["llm_structured", "deterministic_fallback", "direct_state"]


class HeirRelation(str, Enum):
    """Statutory (Orders 1, 2, 3 under Art. 651), representation (Art. 652), or will relation."""

    # 1st order (Art. 651(1)(a))
    SPOUSE = "SPOUSE"
    CHILD = "CHILD"
    FATHER = "FATHER"
    MOTHER = "MOTHER"

    # 2nd order (Art. 651(1)(b))
    PATERNAL_GRANDFATHER = "PATERNAL_GRANDFATHER"
    PATERNAL_GRANDMOTHER = "PATERNAL_GRANDMOTHER"
    MATERNAL_GRANDFATHER = "MATERNAL_GRANDFATHER"
    MATERNAL_GRANDMOTHER = "MATERNAL_GRANDMOTHER"
    SIBLING = "SIBLING"
    GRANDCHILD_DIRECT = "GRANDCHILD_DIRECT"

    # 3rd order (Art. 651(1)(c))
    GREAT_GRANDPARENT = "GREAT_GRANDPARENT"
    UNCLE_AUNT = "UNCLE_AUNT"
    NEPHEW_NIECE = "NEPHEW_NIECE"

    # Representation & external testamentary beneficiaries
    GRANDCHILD_REPRESENTATION = "GRANDCHILD_REPRESENTATION"
    OTHER_WILL_BENEFICIARY = "OTHER_WILL_BENEFICIARY"


class HeirStatus(str, Enum):
    """Eligibility status under Civil Code 2015."""

    ALIVE = "ALIVE"
    PREDECEASED = "PREDECEASED"
    DISINHERITED = "DISINHERITED"
    UNWORTHY_621 = "UNWORTHY_621"
    DISCLAIMED_620 = "DISCLAIMED_620"


def _measure_tree_depth(nodes: list[HeirNode], current_depth: int = 1) -> int:
    if current_depth > MAX_HEIR_TREE_DEPTH:
        raise ValueError(f"Heir tree depth cannot exceed {MAX_HEIR_TREE_DEPTH} levels.")
    max_d = current_depth
    for child in nodes:
        if child.children:
            max_d = max(max_d, _measure_tree_depth(child.children, current_depth + 1))
    return max_d


class HeirNode(BaseModel):
    """Recursive heir tree node for Art. 651 orders 1-3, Art. 652 representation, and wills."""

    model_config = ConfigDict(extra="forbid")

    id: NonBlankLabel
    name: NonBlankLabel
    relation: HeirRelation
    age: int | None = Field(default=None, ge=0, le=150)
    is_minor: bool = False
    is_incapable_of_work: bool = False
    status: HeirStatus = HeirStatus.ALIVE
    will_share_fraction: str | None = Field(default=None, max_length=32)
    will_amount_vnd: int | None = Field(default=None, ge=0)
    is_di_tang_646: bool = False
    children: list[HeirNode] = Field(default_factory=list)

    @field_validator("will_share_fraction")
    @classmethod
    def _validate_fraction_str(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        try:
            frac = Fraction(cleaned)
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError(f"Invalid will_share_fraction '{value}'.") from exc
        if frac < 0 or frac > 1:
            raise ValueError("will_share_fraction must be between 0 and 1.")
        return cleaned

    @model_validator(mode="after")
    def _validate_depth(self) -> HeirNode:
        if self.children:
            _measure_tree_depth(self.children, current_depth=2)
        return self


HeirNode.model_rebuild()


class InheritanceCaseState(BaseModel):
    """Canonical structured state for deterministic Civil Code 2015 inheritance solving."""

    model_config = ConfigDict(extra="forbid")

    deceased_name: NonBlankLabel = "Người để lại di sản"
    spouse_name: str | None = None
    tai_san_chung_vnd: int = Field(default=0, ge=0)
    tai_san_rieng_vnd: int = Field(default=0, ge=0)
    no_chung_vo_chong_vnd: int = Field(default=0, ge=0)
    no_rieng_vnd: int = Field(default=0, ge=0)
    chi_phi_mai_tang_vnd: int = Field(default=0, ge=0)
    has_valid_will: bool = False
    heirs: list[HeirNode] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_tree(self) -> InheritanceCaseState:
        if self.heirs:
            _measure_tree_depth(self.heirs, current_depth=1)
        return self

    def compute_net_estate_fraction(self) -> Fraction:
        """Compute exact net estate in VND using Fractions (Art. 612, 615, 658 BLDS 2015)."""
        if self.spouse_name is not None:
            deceased_joint_portion = Fraction(
                self.tai_san_chung_vnd - self.no_chung_vo_chong_vnd,
                2,
            )
        else:
            deceased_joint_portion = Fraction(
                self.tai_san_chung_vnd - self.no_chung_vo_chong_vnd,
                1,
            )
        raw_net = (
            deceased_joint_portion
            + Fraction(self.tai_san_rieng_vnd, 1)
            - Fraction(self.no_rieng_vnd, 1)
            - Fraction(self.chi_phi_mai_tang_vnd, 1)
        )
        return max(Fraction(0, 1), raw_net)


class PatchOpType(str, Enum):
    """Supported deterministic What-If state mutations."""

    SET_FIELD = "SET_FIELD"
    UPDATE_HEIR_STATUS = "UPDATE_HEIR_STATUS"
    ADD_HEIR = "ADD_HEIR"
    REMOVE_HEIR = "REMOVE_HEIR"


class PatchOperation(BaseModel):
    """Single deterministic mutation applied to InheritanceCaseState."""

    model_config = ConfigDict(extra="forbid")

    op: PatchOpType
    target_id: str | None = None
    field: str | None = None
    value: Any = None


class HeirShareAllocation(BaseModel):
    """Exact fraction and VND allocation for one beneficiary."""

    model_config = ConfigDict(extra="forbid")

    heir_id: str
    heir_name: str
    relation: HeirRelation
    exact_fraction: str
    amount_vnd: int = Field(ge=0)
    forced_heir_644_topup_vnd: int = Field(default=0, ge=0)
    legal_basis: list[str] = Field(default_factory=list)


class InheritanceSolverResult(BaseModel):
    """Verified deterministic output from the inheritance solver."""

    model_config = ConfigDict(extra="forbid")

    net_estate_vnd: int = Field(ge=0)
    intestate_order_used: int | None = None
    art_644_applied: bool = False
    state_escheat_622_vnd: int = Field(default=0, ge=0)
    allocations: list[HeirShareAllocation] = Field(default_factory=list)
    conservation_verified: bool
    steps: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)


class CrimeSeverity(str, Enum):
    """Crime classification under Article 9 Penal Code 2015 (amended 2017)."""

    LESS_SERIOUS = "LESS_SERIOUS"
    SERIOUS = "SERIOUS"
    VERY_SERIOUS = "VERY_SERIOUS"
    EXTREMELY_SERIOUS = "EXTREMELY_SERIOUS"


class CriminalAgeInput(BaseModel):
    """Structured input for CRIMINAL_AGE deterministic solver."""

    model_config = ConfigDict(extra="forbid")

    subject_name: NonBlankLabel = "Chủ thể"
    age_years: float | None = Field(default=None, ge=0.0, le=150.0)
    offense_date: date | None = None
    birth_year: int | None = Field(default=None, ge=1900, le=2100)
    birth_month: int | None = Field(default=None, ge=1, le=12)
    birth_day: int | None = Field(default=None, ge=1, le=31)
    birth_quarter: int | None = Field(default=None, ge=1, le=4)
    birth_half: int | None = Field(default=None, ge=1, le=2)
    forensic_age_min: int | None = Field(default=None, ge=0, le=150)
    forensic_age_max: int | None = Field(default=None, ge=0, le=150)
    offense_name: NonBlankLabel
    offense_article_blhs: int | None = Field(default=None, ge=1, le=500)
    offense_clause_blhs: int | None = Field(default=None, ge=1, le=10)
    asset_or_damage_vnd: int | None = Field(default=None, ge=0)
    max_penalty_years: int | None = Field(default=None, ge=0, le=50)
    severity: CrimeSeverity | None = None
    is_intentional: bool = True


class Art417AgeResolution(BaseModel):
    """Result of resolving exact or favor-of-minor DOB under Article 417 BLTTHS 2015."""

    model_config = ConfigDict(extra="forbid")

    effective_dob: date | None = None
    age_years: float
    art_417_applied: bool
    rule_applied: str
    legal_basis: str


class DbPenaltyResolution(BaseModel):
    """Result of resolving offense article and maximum statutory penalty from PostgreSQL."""

    model_config = ConfigDict(extra="forbid")

    article_number: int | None = None
    clause_number: int | None = None
    max_penalty_years: int | None = None
    source_clause_path: str | None = None
    resolved_from_db: bool = False


class CriminalAgeResult(BaseModel):
    """Verified criminal age determination covering Art. 9, Art. 12(1)/(2), and Art. 417 BLTTHS."""

    model_config = ConfigDict(extra="forbid")

    subject_name: str
    age_years: float
    art_417_applied: bool
    art_417_rule: str | None = None
    liable_for_criminal_responsibility: bool
    severity_resolved: CrimeSeverity
    in_art_12_clause_2_catalog: bool
    matched_article_blhs: int | None = None
    resolved_from_db: bool = False
    source_clause_path: str | None = None
    applicable_articles: list[str] = Field(default_factory=list)
    reasoning_summary: str


class VerifyInheritanceRequest(BaseModel):
    """Request payload for POST /api/v1/verify/inheritance."""

    model_config = ConfigDict(extra="forbid")

    query: NonBlankQuery | None = None
    case_state: InheritanceCaseState | None = None
    patches: list[PatchOperation] = Field(default_factory=list)
    slots_override: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _require_input(self) -> VerifyInheritanceRequest:
        if self.query is None and self.case_state is None:
            raise ValueError("Provide either 'query' or 'case_state'.")
        return self


class VerifyInheritanceResponse(BaseModel):
    """Response payload for POST /api/v1/verify/inheritance."""

    extraction_method: ExtractionMethod
    case_state: InheritanceCaseState
    result: InheritanceSolverResult
    solution_text: str
    latency_ms: float


class VerifyCriminalAgeRequest(BaseModel):
    """Request payload for POST /api/v1/verify/criminal-age."""

    model_config = ConfigDict(extra="forbid")

    query: NonBlankQuery | None = None
    structured_input: CriminalAgeInput | None = None

    @model_validator(mode="after")
    def _require_input(self) -> VerifyCriminalAgeRequest:
        if self.query is None and self.structured_input is None:
            raise ValueError("Provide either 'query' or 'structured_input'.")
        return self


class VerifyCriminalAgeResponse(BaseModel):
    """Response payload for POST /api/v1/verify/criminal-age."""

    extraction_method: ExtractionMethod
    structured_input: CriminalAgeInput
    result: CriminalAgeResult
    conclusion: str
    latency_ms: float


class VerifyGuardrailRequest(BaseModel):
    """Request payload for POST /api/v1/verify/guardrail."""

    model_config = ConfigDict(extra="forbid")

    text: NonBlankQuery
    symbolic_anchor: dict[str, Any] | None = None


class GuardrailAuditResponse(BaseModel):
    """Unified citation audit contract for Wave 2 SSE and Wave 3 Frontend."""

    citations: list[AuditedCitation]
    guardrail: GuardrailAuditResult
