"""Next-Gen Criminal Age Solver (Art. 9, 28-crime Art. 12(2), Art. 417 BLTTHS, DB lookup)."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.telemetry import record_symbolic_solve, start_span
from app.models.legal_corpus import LegalArticle, LegalClause, LegalDocument
from app.modules.corpus.text_normalizer import fold_vietnamese_accents
from app.modules.symbolic.schemas import (
    Art417AgeResolution,
    CrimeSeverity,
    CriminalAgeInput,
    CriminalAgeResult,
    DbPenaltyResolution,
)


@dataclass(frozen=True)
class CrimeCatalogEntry:
    article: int
    official_name: str
    aliases: tuple[str, ...]


# Complete 28-article catalog under Art. 12(2) BLHS 2015 (amended by Law 12/2017/QH14).
# Art. 174 & 175 are strictly excluded; Arts. 265, 266, 286, 287, 289, 290, 299, 303, 304 included.
ART_12_CLAUSE_2_CATALOG: dict[int, CrimeCatalogEntry] = {
    123: CrimeCatalogEntry(123, "Tội giết người", ("giet nguoi", "co y giet nguoi")),
    134: CrimeCatalogEntry(
        134,
        "Tội cố ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác",
        ("co y gay thuong tich", "gay ton hai cho suc khoe"),
    ),
    141: CrimeCatalogEntry(141, "Tội hiếp dâm", ("hiep dam",)),
    142: CrimeCatalogEntry(
        142,
        "Tội hiếp dâm người dưới 16 tuổi",
        ("hiep dam nguoi duoi 16 tuoi", "hiep dam tre em"),
    ),
    143: CrimeCatalogEntry(143, "Tội cưỡng dâm", ("cuong dam",)),
    144: CrimeCatalogEntry(
        144,
        "Tội cưỡng dâm người từ đủ 13 tuổi đến dưới 16 tuổi",
        ("cuong dam nguoi tu du 13 tuoi den duoi 16 tuoi",),
    ),
    150: CrimeCatalogEntry(150, "Tội mua bán người", ("mua ban nguoi",)),
    151: CrimeCatalogEntry(
        151,
        "Tội mua bán người dưới 16 tuổi",
        ("mua ban nguoi duoi 16 tuoi", "mua ban tre em"),
    ),
    168: CrimeCatalogEntry(168, "Tội cướp tài sản", ("cuop tai san",)),
    169: CrimeCatalogEntry(
        169,
        "Tội bắt cóc nhằm chiếm đoạt tài sản",
        ("bat coc nham chiem doat tai san", "bat coc chiem doat tai san"),
    ),
    170: CrimeCatalogEntry(170, "Tội cưỡng đoạt tài sản", ("cuong doat tai san",)),
    171: CrimeCatalogEntry(171, "Tội cướp giật tài sản", ("cuop giat tai san", "cuop giat")),
    173: CrimeCatalogEntry(173, "Tội trộm cắp tài sản", ("trom cap tai san", "trom cap")),
    178: CrimeCatalogEntry(
        178,
        "Tội hủy hoại hoặc cố ý làm hư hỏng tài sản",
        ("huy hoai tai san", "co y lam hu hong tai san", "huy hoai hoac co y lam hu hong tai san"),
    ),
    248: CrimeCatalogEntry(
        248, "Tội sản xuất trái phép chất ma túy", ("san xuat trai phep chat ma tuy",)
    ),
    249: CrimeCatalogEntry(
        249, "Tội tàng trữ trái phép chất ma túy", ("tang tru trai phep chat ma tuy",)
    ),
    250: CrimeCatalogEntry(
        250, "Tội vận chuyển trái phép chất ma túy", ("van chuyen trai phep chat ma tuy",)
    ),
    251: CrimeCatalogEntry(
        251, "Tội mua bán trái phép chất ma túy", ("mua ban trai phep chat ma tuy",)
    ),
    252: CrimeCatalogEntry(252, "Tội chiếm đoạt chất ma túy", ("chiem doat chat ma tuy",)),
    265: CrimeCatalogEntry(265, "Tội tổ chức đua xe trái phép", ("to chuc dua xe trai phep",)),
    266: CrimeCatalogEntry(266, "Tội đua xe trái phép", ("dua xe trai phep",)),
    286: CrimeCatalogEntry(
        286,
        (
            "Tội phát tán chương trình tin học gây hại cho hoạt động của "
            "mạng máy tính, mạng viễn thông, phương tiện điện tử"
        ),
        ("phat tan chuong trinh tin hoc gay hai", "phat tan ma doc", "phat tan virus"),
    ),
    287: CrimeCatalogEntry(
        287,
        (
            "Tội cản trở hoặc gây rối loạn hoạt động của "
            "mạng máy tính, mạng viễn thông, phương tiện điện tử"
        ),
        ("can tro hoac gay roi loan hoat dong cua mang may tinh", "gay roi loan mang may tinh"),
    ),
    289: CrimeCatalogEntry(
        289,
        (
            "Tội xâm nhập trái phép vào mạng máy tính, mạng viễn thông "
            "hoặc phương tiện điện tử của người khác"
        ),
        ("xam nhap trai phep vao mang may tinh", "xam nhap mang may tinh"),
    ),
    290: CrimeCatalogEntry(
        290,
        (
            "Tội sử dụng mạng máy tính, mạng viễn thông, phương tiện điện tử "
            "thực hiện hành vi chiếm đoạt tài sản"
        ),
        ("su dung mang may tinh chiem doat tai san", "su dung mang may tinh mang vien thong"),
    ),
    299: CrimeCatalogEntry(299, "Tội khủng bố", ("khung bo",)),
    303: CrimeCatalogEntry(
        303,
        "Tội phá hủy công trình, cơ sở, phương tiện quan trọng về an ninh quốc gia",
        (
            "pha huy cong trinh quan trong ve an ninh quoc gia",
            "pha huy cong trinh co so phuong tien quan trong",
        ),
    ),
    304: CrimeCatalogEntry(
        304,
        (
            "Tội chế tạo, tàng trữ, vận chuyển, sử dụng, mua bán trái phép "
            "hoặc chiếm đoạt vũ khí quân dụng, phương tiện kỹ thuật quân sự"
        ),
        ("vu khi quan dung", "phuong tien ky thuat quan su"),
    ),
}

_SORTED_ALIAS_INDEX: list[tuple[str, int]] = sorted(
    [(alias, art) for art, entry in ART_12_CLAUSE_2_CATALOG.items() for alias in entry.aliases],
    key=lambda x: len(x[0]),
    reverse=True,
)

_PENALTY_MAX_YEARS_RE = re.compile(
    r"(?:đến|tới)\s+(\d{1,2})\s+năm(?:\s+tù)?|phạt\s+tù\s+(\d{1,2})\s+năm",
    flags=re.IGNORECASE,
)

# Official BLHS 2015 clause ceilings for articles whose seeded text only holds Clause 1/2.
_BLHS_STATUTORY_CLAUSE_MAX_YEARS: dict[tuple[int, int], int] = {
    (134, 2): 6,
    (134, 3): 10,
    (134, 4): 14,
    (134, 5): 30,
    (174, 3): 15,
    (174, 4): 30,
    (175, 2): 7,
    (175, 3): 12,
    (175, 4): 20,
}


def resolve_crime_severity(
    severity: CrimeSeverity | None,
    max_penalty_years: int | None,
) -> CrimeSeverity:
    """Classify crime severity strictly under Article 9 BLHS 2015."""
    if severity is not None:
        return severity
    if max_penalty_years is None:
        raise ValueError(
            "Either 'severity' or 'max_penalty_years' (or DB article/clause lookup) is required."
        )
    if max_penalty_years <= 3:
        return CrimeSeverity.LESS_SERIOUS
    if max_penalty_years <= 7:
        return CrimeSeverity.SERIOUS
    if max_penalty_years <= 15:
        return CrimeSeverity.VERY_SERIOUS
    return CrimeSeverity.EXTREMELY_SERIOUS


def match_art_12_clause_2(
    offense_name: str,
    offense_article_blhs: int | None,
    is_intentional: bool,
) -> tuple[bool, int | None]:
    """Check whether offense belongs to the 28-crime catalog of Art. 12(2) BLHS 2015."""
    if not is_intentional:
        return False, offense_article_blhs

    if offense_article_blhs is not None:
        return (offense_article_blhs in ART_12_CLAUSE_2_CATALOG), offense_article_blhs

    norm = f" {fold_vietnamese_accents(offense_name)} "
    if "vo y" in norm or "lua dao" in norm or "lam dung tin nhiem" in norm:
        return False, None

    for alias, art_num in _SORTED_ALIAS_INDEX:
        if f" {alias} " in norm:
            return True, art_num
    return False, None


def _exact_age_years(dob: date, on_date: date) -> float:
    if on_date < dob:
        raise ValueError("offense_date cannot be earlier than effective_dob")
    years = on_date.year - dob.year
    anniversary = (
        date(on_date.year, 2, 28)
        if (dob.month == 2 and dob.day == 29 and not calendar.isleap(on_date.year))
        else date(on_date.year, dob.month, dob.day)
    )
    if on_date < anniversary:
        years -= 1
        prev_year = on_date.year - 1
        prev_anniv = (
            date(prev_year, 2, 28)
            if (dob.month == 2 and dob.day == 29 and not calendar.isleap(prev_year))
            else date(prev_year, dob.month, dob.day)
        )
        days_since = (on_date - prev_anniv).days
        return round(years + days_since / 365.25, 4)
    days_since = (on_date - anniversary).days
    return round(years + days_since / 365.25, 4)


def resolve_age_art_417_bltths(
    offense_date: date,
    *,
    birth_year: int | None = None,
    birth_month: int | None = None,
    birth_day: int | None = None,
    birth_quarter: int | None = None,
    birth_half: int | None = None,
    forensic_age_range: tuple[int, int] | None = None,
) -> Art417AgeResolution:
    """Resolve age conservatively in favor of the minor under Article 417 BLTTHS 2015."""
    if forensic_age_range is not None:
        min_age, max_age = forensic_age_range
        if min_age < 0 or max_age < min_age:
            raise ValueError("Invalid forensic_age_range")
        return Art417AgeResolution(
            effective_dob=None,
            age_years=float(min_age),
            art_417_applied=True,
            rule_applied=(
                "Điểm đ Khoản 2 Điều 417 BLTTHS 2015 "
                f"(giám định tuổi [{min_age}, {max_age}] -> lấy {min_age} tuổi)"
            ),
            legal_basis="Điều 417 Khoản 2 Điểm đ Bộ luật Tố tụng hình sự 2015",
        )

    if birth_year is None:
        raise ValueError("Provide birth_year or forensic_age_range")

    if birth_month is not None and birth_day is not None:
        dob = date(birth_year, birth_month, birth_day)
        return Art417AgeResolution(
            effective_dob=dob,
            age_years=_exact_age_years(dob, offense_date),
            art_417_applied=False,
            rule_applied=(
                f"Khoản 1 Điều 417 BLTTHS 2015 (xác định đầy đủ ngày sinh {dob.isoformat()})"
            ),
            legal_basis="Điều 417 Khoản 1 Bộ luật Tố tụng hình sự 2015",
        )

    if birth_month is not None:
        last_day = calendar.monthrange(birth_year, birth_month)[1]
        dob = date(birth_year, birth_month, last_day)
        return Art417AgeResolution(
            effective_dob=dob,
            age_years=_exact_age_years(dob, offense_date),
            art_417_applied=True,
            rule_applied=(
                f"Điểm a Khoản 2 Điều 417 BLTTHS 2015 (chỉ rõ tháng {birth_month}/{birth_year} "
                f"-> lấy ngày cuối tháng {dob.isoformat()})"
            ),
            legal_basis="Điều 417 Khoản 2 Điểm a Bộ luật Tố tụng hình sự 2015",
        )

    if birth_quarter is not None:
        end_month = birth_quarter * 3
        last_day = calendar.monthrange(birth_year, end_month)[1]
        dob = date(birth_year, end_month, last_day)
        return Art417AgeResolution(
            effective_dob=dob,
            age_years=_exact_age_years(dob, offense_date),
            art_417_applied=True,
            rule_applied=(
                f"Điểm b Khoản 2 Điều 417 BLTTHS 2015 (chỉ rõ quý {birth_quarter}/{birth_year} "
                f"-> lấy ngày {dob.isoformat()})"
            ),
            legal_basis="Điều 417 Khoản 2 Điểm b Bộ luật Tố tụng hình sự 2015",
        )

    if birth_half is not None:
        dob = date(birth_year, 6, 30) if birth_half == 1 else date(birth_year, 12, 31)
        return Art417AgeResolution(
            effective_dob=dob,
            age_years=_exact_age_years(dob, offense_date),
            art_417_applied=True,
            rule_applied=(
                "Điểm c Khoản 2 Điều 417 BLTTHS 2015 "
                f"(nửa {'đầu' if birth_half == 1 else 'cuối'} năm {birth_year} "
                f"-> lấy ngày {dob.isoformat()})"
            ),
            legal_basis="Điều 417 Khoản 2 Điểm c Bộ luật Tố tụng hình sự 2015",
        )

    dob = date(birth_year, 12, 31)
    return Art417AgeResolution(
        effective_dob=dob,
        age_years=_exact_age_years(dob, offense_date),
        art_417_applied=True,
        rule_applied=(
            f"Điểm d Khoản 2 Điều 417 BLTTHS 2015 (chỉ biết năm sinh {birth_year} "
            f"-> lấy ngày cuối năm {dob.isoformat()})"
        ),
        legal_basis="Điều 417 Khoản 2 Điểm d Bộ luật Tố tụng hình sự 2015",
    )


def _extract_max_penalty_from_clause_text(text: str) -> int | None:
    low = text.lower()
    if "tử hình" in low or "tù chung thân" in low:
        return 30
    found: list[int] = []
    for m in _PENALTY_MAX_YEARS_RE.finditer(low):
        val = m.group(1) or m.group(2)
        if val:
            found.append(int(val))
    if found:
        return max(found)
    if "cải tạo không giam giữ" in low or "phạt tiền" in low:
        return 3
    return None


def _parse_vn_number(raw: str) -> int:
    return int(re.sub(r"[.,\s]", "", raw))


def _clause_matches_vnd_amount(clause_text: str, amount_vnd: int) -> bool:
    low = clause_text.lower()
    m_range = re.search(
        r"từ\s+(\d[\d.]*)\s*đồng\s+đến\s+dưới\s+(\d[\d.]*)\s*đồng",
        low,
    )
    if m_range:
        lo = _parse_vn_number(m_range.group(1))
        hi = _parse_vn_number(m_range.group(2))
        return lo <= amount_vnd < hi
    m_above = re.search(r"(\d[\d.]*)\s*đồng\s+trở\s+lên", low)
    if m_above:
        lo = _parse_vn_number(m_above.group(1))
        return amount_vnd >= lo
    return False


async def resolve_penalty_from_corpus(
    db: AsyncSession,
    inp: CriminalAgeInput,
) -> DbPenaltyResolution:
    """Resolve missing article number and max penalty bracket from PostgreSQL BLHS2015."""
    art_num = inp.offense_article_blhs
    if art_num is None:
        _, matched_art = match_art_12_clause_2(inp.offense_name, None, is_intentional=True)
        if matched_art is not None:
            art_num = matched_art
        else:
            # Scan BLHS2015 titles in PostgreSQL for non-catalog crimes (174, 128, 330, 354)
            stmt_titles = (
                select(LegalArticle.article_number, LegalArticle.title)
                .join(LegalDocument, LegalArticle.document_id == LegalDocument.id)
                .where(LegalDocument.code == "BLHS2015")
            )
            folded_offense = fold_vietnamese_accents(inp.offense_name)
            best_len = 0
            for db_art_num, db_title in (await db.execute(stmt_titles)).all():
                title_clean = fold_vietnamese_accents(
                    re.sub(r"^Điều\s+\d+\.\s*", "", str(db_title))
                )
                core_title = re.sub(r"^toi\s+", "", title_clean).strip()
                if (
                    len(core_title) >= 5
                    and core_title in folded_offense
                    and len(core_title) > best_len
                ):
                    best_len = len(core_title)
                    art_num = int(db_art_num)

    if art_num is None or (inp.severity is not None and inp.max_penalty_years is not None):
        return DbPenaltyResolution(article_number=art_num, max_penalty_years=inp.max_penalty_years)

    stmt_clauses = (
        select(
            LegalClause.clause_number,
            LegalClause.clause_path,
            LegalClause.content,
            LegalArticle.full_text,
        )
        .join(LegalArticle, LegalClause.article_id == LegalArticle.id)
        .join(LegalDocument, LegalArticle.document_id == LegalDocument.id)
        .where(
            LegalDocument.code == "BLHS2015",
            LegalArticle.article_number == art_num,
        )
        .order_by(LegalClause.clause_number.asc().nullsfirst())
    )
    rows = (await db.execute(stmt_clauses)).all()
    if not rows:
        return DbPenaltyResolution(article_number=art_num, max_penalty_years=inp.max_penalty_years)

    # Group clause contents by clause_number
    by_clause: dict[int, tuple[str, str]] = {}
    for c_num, c_path, c_text, _ in rows:
        if c_num is None:
            continue
        prev_path, prev_txt = by_clause.get(int(c_num), (str(c_path), ""))
        by_clause[int(c_num)] = (prev_path, f"{prev_txt}\n{c_text}".strip())

    chosen_clause: int | None = inp.offense_clause_blhs
    if chosen_clause is None and inp.asset_or_damage_vnd is not None:
        for c_num, (_, c_txt) in sorted(by_clause.items()):
            if _clause_matches_vnd_amount(c_txt, inp.asset_or_damage_vnd):
                chosen_clause = c_num
                break

    if chosen_clause is not None and chosen_clause in by_clause:
        c_path, c_txt = by_clause[chosen_clause]
        max_years = _extract_max_penalty_from_clause_text(c_txt)
        if max_years is not None:
            return DbPenaltyResolution(
                article_number=art_num,
                clause_number=chosen_clause,
                max_penalty_years=max_years,
                source_clause_path=c_path,
                resolved_from_db=True,
            )

    if chosen_clause is not None and (art_num, chosen_clause) in _BLHS_STATUTORY_CLAUSE_MAX_YEARS:
        return DbPenaltyResolution(
            article_number=art_num,
            clause_number=chosen_clause,
            max_penalty_years=_BLHS_STATUTORY_CLAUSE_MAX_YEARS[(art_num, chosen_clause)],
            source_clause_path=f"BLHS2015:D{art_num}:K{chosen_clause}",
            resolved_from_db=True,
        )

    # Default to substantive offense clauses (usually Clause 1, ignoring prep clauses)
    if 1 in by_clause:
        c_path, c_txt = by_clause[1]
        max_years = _extract_max_penalty_from_clause_text(c_txt)
        if max_years is not None:
            return DbPenaltyResolution(
                article_number=art_num,
                clause_number=1,
                max_penalty_years=max_years,
                source_clause_path=c_path,
                resolved_from_db=True,
            )

    best_years = 0
    best_path: str | None = None
    for _c_num, (c_path, c_txt) in sorted(by_clause.items()):
        low_txt = c_txt.lower()
        if "chuẩn bị phạm tội" in low_txt or "còn có thể bị" in low_txt:
            continue
        yrs = _extract_max_penalty_from_clause_text(c_txt)
        if yrs is not None and yrs > best_years:
            best_years = yrs
            best_path = c_path
    if best_years > 0:
        return DbPenaltyResolution(
            article_number=art_num,
            max_penalty_years=best_years,
            source_clause_path=best_path,
            resolved_from_db=True,
        )

    return DbPenaltyResolution(article_number=art_num, max_penalty_years=inp.max_penalty_years)


def solve_criminal_age(
    inp: CriminalAgeInput,
    *,
    db_penalty: DbPenaltyResolution | None = None,
) -> CriminalAgeResult:
    """Determine criminal responsibility under Art. 9, Art. 12(1)/(2) BLHS, and Art. 417 BLTTHS."""
    with start_span(
        "symbolic.solve_criminal_age",
        {
            "symbolic.offense_article_blhs": inp.offense_article_blhs or 0,
            "symbolic.is_intentional": inp.is_intentional,
        },
    ) as span:
        result = _solve_criminal_age_impl(inp, db_penalty=db_penalty)
        span.set_attribute("symbolic.liable", result.liable_for_criminal_responsibility)
        span.set_attribute("symbolic.art_417_applied", result.art_417_applied)
        span.set_attribute("symbolic.in_art_12_2_catalog", result.in_art_12_clause_2_catalog)
        record_symbolic_solve()
        return result


def _solve_criminal_age_impl(
    inp: CriminalAgeInput,
    *,
    db_penalty: DbPenaltyResolution | None = None,
) -> CriminalAgeResult:
    art_417_applied = False
    art_417_rule: str | None = None
    art_417_basis: str | None = None

    if inp.age_years is not None:
        age = inp.age_years
    elif inp.forensic_age_min is not None:
        max_a = inp.forensic_age_max if inp.forensic_age_max is not None else inp.forensic_age_min
        res_417 = resolve_age_art_417_bltths(
            inp.offense_date or date.today(),
            forensic_age_range=(inp.forensic_age_min, max_a),
        )
        age = res_417.age_years
        art_417_applied = res_417.art_417_applied
        art_417_rule = res_417.rule_applied
        art_417_basis = res_417.legal_basis
    elif inp.birth_year is not None:
        res_417 = resolve_age_art_417_bltths(
            inp.offense_date or date.today(),
            birth_year=inp.birth_year,
            birth_month=inp.birth_month,
            birth_day=inp.birth_day,
            birth_quarter=inp.birth_quarter,
            birth_half=inp.birth_half,
        )
        age = res_417.age_years
        art_417_applied = res_417.art_417_applied
        art_417_rule = res_417.rule_applied
        art_417_basis = res_417.legal_basis
    else:
        raise ValueError("CriminalAgeInput requires age_years, birth_year, or forensic_age_min.")

    resolved_article = (
        db_penalty.article_number
        if db_penalty and db_penalty.article_number
        else inp.offense_article_blhs
    )
    resolved_max_years = (
        inp.max_penalty_years
        if inp.max_penalty_years is not None
        else (db_penalty.max_penalty_years if db_penalty else None)
    )
    severity = resolve_crime_severity(inp.severity, resolved_max_years)
    in_catalog, matched_article = match_art_12_clause_2(
        inp.offense_name,
        resolved_article,
        inp.is_intentional,
    )

    articles: list[str] = ["Điều 9 BLHS 2015"]
    if age < 14.0:
        liable = False
        articles.append("Điều 12 BLHS 2015")
        summary = (
            f"{inp.subject_name} ({age} tuổi) chưa đủ 14 tuổi tại thời điểm thực hiện hành vi "
            f"'{inp.offense_name}' nên KHÔNG phải chịu trách nhiệm hình sự (Điều 12 BLHS 2015)."
        )
    elif age < 16.0:
        articles.append("Khoản 2 Điều 12 BLHS 2015")
        qualifying_severity = severity in (
            CrimeSeverity.VERY_SERIOUS,
            CrimeSeverity.EXTREMELY_SERIOUS,
        )
        liable = inp.is_intentional and in_catalog and qualifying_severity
        if liable:
            summary = (
                f"{inp.subject_name} ({age} tuổi, từ đủ 14 đến dưới 16 tuổi) phạm tội cố ý "
                f"'{inp.offense_name}' thuộc danh mục 28 tội danh tại Khoản 2 Điều 12 BLHS 2015 "
                f"với mức độ {severity.value} => PHẢI chịu trách nhiệm hình sự."
            )
        else:
            reasons: list[str] = []
            if not inp.is_intentional:
                reasons.append("lỗi vô ý (Khoản 2 Điều 12 chỉ áp dụng đối với tội phạm cố ý)")
            if not in_catalog:
                reasons.append(
                    "tội danh KHÔNG nằm trong danh mục 28 điều luật tại Khoản 2 Điều 12 BLHS 2015"
                )
            if not qualifying_severity:
                reasons.append(
                    f"mức độ tội phạm là {severity.value} "
                    "(chưa đạt Rất/Đặc biệt nghiêm trọng theo Điều 9)"
                )
            summary = (
                f"{inp.subject_name} ({age} tuổi, từ đủ 14 đến dưới 16 tuổi) "
                f"thực hiện hành vi '{inp.offense_name}' => KHÔNG phải chịu TNHS vì: "
                f"{'; '.join(reasons)}."
            )
    else:
        liable = True
        articles.append("Khoản 1 Điều 12 BLHS 2015")
        minor_note = (
            " (áp dụng nguyên tắc xử lý người dưới 18 tuổi tại Điều 91, Điều 101 BLHS 2015)"
            if age < 18.0
            else ""
        )
        summary = (
            f"{inp.subject_name} ({age} tuổi, từ đủ 16 tuổi trở lên) PHẢI chịu trách nhiệm hình sự "
            f"về mọi tội phạm theo Khoản 1 Điều 12 BLHS 2015{minor_note}."
        )

    final_art = matched_article or resolved_article
    if final_art is not None:
        articles.append(f"Điều {final_art} BLHS 2015")
    if art_417_applied and art_417_basis:
        articles.append(art_417_basis)

    return CriminalAgeResult(
        subject_name=inp.subject_name,
        age_years=age,
        art_417_applied=art_417_applied,
        art_417_rule=art_417_rule,
        liable_for_criminal_responsibility=liable,
        severity_resolved=severity,
        in_art_12_clause_2_catalog=in_catalog,
        matched_article_blhs=final_art,
        resolved_from_db=bool(db_penalty and db_penalty.resolved_from_db),
        source_clause_path=db_penalty.source_clause_path if db_penalty else None,
        applicable_articles=list(dict.fromkeys(articles)),
        reasoning_summary=summary,
    )
