"""Next-Gen Civil Code 2015 Inheritance Solver (Pure Fractions + Hamilton Rounding).

Implements:
  - Art. 612 / 615 / 658: Net estate (joint/separate assets & debts, funeral priority)
  - Art. 620 / 621 / 622: Disclaimed, unworthy, and state escheat when no heirs exist
  - Art. 626 / 643 / 646 / 650 / 659: Wills, ineffective bequests, and intestate remainder
  - Art. 644: Compulsory 2/3 share (ONLY cited/applied when a valid will creates a deficit)
  - Art. 651: Intestate succession across Orders 1, 2, and 3 (never divides by zero)
  - Art. 652: Representation inheritance (Thua ke the vi)
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from copy import deepcopy
from fractions import Fraction

from app.core.telemetry import record_symbolic_solve, start_span
from app.modules.symbolic.schemas import (
    MAX_HEIR_TREE_DEPTH,
    HeirNode,
    HeirRelation,
    HeirShareAllocation,
    HeirStatus,
    InheritanceCaseState,
    InheritanceSolverResult,
    PatchOperation,
    PatchOpType,
)

_FIRST_ORDER_RELATIONS = frozenset(
    {
        HeirRelation.SPOUSE,
        HeirRelation.CHILD,
        HeirRelation.FATHER,
        HeirRelation.MOTHER,
    }
)
_SECOND_ORDER_RELATIONS = frozenset(
    {
        HeirRelation.PATERNAL_GRANDFATHER,
        HeirRelation.PATERNAL_GRANDMOTHER,
        HeirRelation.MATERNAL_GRANDFATHER,
        HeirRelation.MATERNAL_GRANDMOTHER,
        HeirRelation.SIBLING,
        HeirRelation.GRANDCHILD_DIRECT,
    }
)
_THIRD_ORDER_RELATIONS = frozenset(
    {
        HeirRelation.GREAT_GRANDPARENT,
        HeirRelation.UNCLE_AUNT,
        HeirRelation.NEPHEW_NIECE,
    }
)


def _round_half_up_fraction(value: Fraction) -> int:
    """Round non-negative Fraction to nearest integer (half-up) without floats."""
    if value <= 0:
        return 0
    return (value.numerator * 2 + value.denominator) // (2 * value.denominator)


def hamilton_allocate_vnd(shares: dict[str, Fraction], total_vnd: int) -> dict[str, int]:
    """Allocate integer VND using Largest Remainder (Hamilton) method in pure Fractions."""
    if total_vnd < 0:
        raise ValueError("total_vnd must be non-negative")
    if not shares or total_vnd == 0:
        return {k: 0 for k in shares}

    total_weight = sum(shares.values(), Fraction(0, 1))
    if total_weight <= 0:
        return {k: 0 for k in shares}

    floors: dict[str, int] = {}
    remainders: list[tuple[Fraction, str]] = []
    for heir_id, weight in shares.items():
        if weight <= 0:
            floors[heir_id] = 0
            remainders.append((Fraction(0, 1), heir_id))
            continue
        exact = (weight / total_weight) * total_vnd
        fl = math.floor(exact)
        floors[heir_id] = fl
        remainders.append((exact - fl, heir_id))

    leftover = total_vnd - sum(floors.values())
    remainders.sort(key=lambda item: (-item[0], item[1]))
    for i in range(leftover):
        _, heir_id = remainders[i]
        floors[heir_id] += 1

    if sum(floors.values()) != total_vnd:
        raise AssertionError("Hamilton conservation invariant violated")
    return floors


def _find_heir_recursive(
    nodes: list[HeirNode],
    target_id: str,
    depth: int = 1,
) -> tuple[HeirNode | None, int]:
    for node in nodes:
        if node.id == target_id:
            return node, depth
        found, found_depth = _find_heir_recursive(node.children, target_id, depth + 1)
        if found is not None:
            return found, found_depth
    return None, depth


def _collect_all_heir_ids(nodes: Sequence[HeirNode]) -> set[str]:
    ids: set[str] = set()
    for n in nodes:
        ids.add(n.id)
        ids.update(_collect_all_heir_ids(n.children))
    return ids


def _remove_heir_recursive(nodes: list[HeirNode], target_id: str) -> bool:
    for idx, node in enumerate(nodes):
        if node.id == target_id:
            del nodes[idx]
            return True
        if _remove_heir_recursive(node.children, target_id):
            return True
    return False


def apply_patches(
    state: InheritanceCaseState,
    patches: Sequence[PatchOperation],
) -> InheritanceCaseState:
    """Apply deterministic What-If PatchOperations safely using explicit model_fields checks."""
    data = deepcopy(state.model_dump())
    mutated = InheritanceCaseState.model_validate(data)

    for patch in patches:
        if patch.op == PatchOpType.SET_FIELD:
            if not patch.field:
                raise ValueError("SET_FIELD requires 'field'")
            if patch.target_id:
                node, _ = _find_heir_recursive(mutated.heirs, patch.target_id)
                if node is None:
                    raise ValueError(f"Heir '{patch.target_id}' not found")
                if patch.field not in HeirNode.model_fields:
                    raise ValueError(f"Unknown or forbidden HeirNode field '{patch.field}'")
                setattr(node, patch.field, patch.value)
            else:
                if patch.field not in InheritanceCaseState.model_fields:
                    raise ValueError(
                        f"Unknown or forbidden InheritanceCaseState field '{patch.field}'"
                    )
                setattr(mutated, patch.field, patch.value)

        elif patch.op == PatchOpType.UPDATE_HEIR_STATUS:
            if not patch.target_id:
                raise ValueError("UPDATE_HEIR_STATUS requires 'target_id'")
            node, _ = _find_heir_recursive(mutated.heirs, patch.target_id)
            if node is None:
                raise ValueError(f"Heir '{patch.target_id}' not found")
            node.status = HeirStatus(patch.value)

        elif patch.op == PatchOpType.ADD_HEIR:
            new_node = HeirNode.model_validate(patch.value)
            existing_ids = _collect_all_heir_ids(mutated.heirs)
            if new_node.id in existing_ids:
                raise ValueError(f"Duplicate heir id '{new_node.id}'")
            if patch.target_id:
                parent, parent_depth = _find_heir_recursive(mutated.heirs, patch.target_id)
                if parent is None:
                    raise ValueError(f"Parent heir '{patch.target_id}' not found")
                if parent_depth >= MAX_HEIR_TREE_DEPTH:
                    raise ValueError(f"Heir tree depth cannot exceed {MAX_HEIR_TREE_DEPTH} levels.")
                parent.children.append(new_node)
            else:
                mutated.heirs.append(new_node)

        elif patch.op == PatchOpType.REMOVE_HEIR:
            if not patch.target_id:
                raise ValueError("REMOVE_HEIR requires 'target_id'")
            if not _remove_heir_recursive(mutated.heirs, patch.target_id):
                raise ValueError(f"Heir '{patch.target_id}' not found")

    return InheritanceCaseState.model_validate(mutated.model_dump())


def _collect_representation_leaves(node: HeirNode) -> list[HeirNode]:
    """Recursively collect living descendants eligible under Art. 652 BLDS 2015."""
    leaves: list[HeirNode] = []
    for child in node.children:
        if child.status == HeirStatus.ALIVE:
            leaves.append(child)
        elif child.status == HeirStatus.PREDECEASED:
            leaves.extend(_collect_representation_leaves(child))
    return leaves


def _is_art_644_forced_heir(node: HeirNode) -> bool:
    """Check eligibility under Art. 644 BLDS 2015 (forced 2/3 share)."""
    if node.status in (HeirStatus.UNWORTHY_621, HeirStatus.DISCLAIMED_620, HeirStatus.PREDECEASED):
        return False
    if node.relation in (HeirRelation.SPOUSE, HeirRelation.FATHER, HeirRelation.MOTHER):
        return True
    if node.relation == HeirRelation.CHILD:
        is_minor = node.is_minor or (node.age is not None and node.age < 18)
        return is_minor or node.is_incapable_of_work
    return False


def _flatten_all_nodes(nodes: Sequence[HeirNode]) -> list[HeirNode]:
    result: list[HeirNode] = []
    for n in nodes:
        result.append(n)
        result.extend(_flatten_all_nodes(n.children))
    return result


def _collect_intestate_order_branches(
    *,
    heirs: Sequence[HeirNode],
    relations: frozenset[HeirRelation],
    order_num: int,
    legal_basis_map: dict[str, list[str]],
    allow_representation: bool,
) -> tuple[list[tuple[str, list[str]]], bool, bool, bool]:
    """Collect statutory branches for a given inheritance order (1, 2, or 3)."""
    branches: list[tuple[str, list[str]]] = []
    rep_used = False
    has_620 = False
    has_621 = False

    order_clause = {1: "a", 2: "b", 3: "c"}[order_num]
    order_label = {1: "thứ nhất", 2: "thứ hai", 3: "thứ ba"}[order_num]

    for h in heirs:
        if h.relation not in relations:
            continue
        if h.status == HeirStatus.DISCLAIMED_620:
            has_620 = True
            legal_basis_map[h.id].append("Điều 620 BLDS 2015 (Từ chối nhận di sản)")
            continue
        if h.status == HeirStatus.UNWORTHY_621:
            has_621 = True
            legal_basis_map[h.id].append("Điều 621 BLDS 2015 (Không được quyền hưởng di sản)")
            continue

        if h.status == HeirStatus.ALIVE:
            branches.append((h.id, [h.id]))
            legal_basis_map[h.id].append(
                f"Điều 651(1)({order_clause}) BLDS 2015 (Hàng thừa kế {order_label})"
            )
        elif h.status == HeirStatus.DISINHERITED:
            branches.append((h.id, []))
            legal_basis_map[h.id].append("Bị truất quyền hưởng di sản theo di chúc")
        elif (
            allow_representation
            and h.status == HeirStatus.PREDECEASED
            and h.relation == HeirRelation.CHILD
        ):
            leaves = _collect_representation_leaves(h)
            if leaves:
                rep_used = True
                branches.append((h.id, [lf.id for lf in leaves]))
                legal_basis_map[h.id].append("Chết trước/cùng thời điểm (phát sinh thừa kế thế vị)")
                for lf in leaves:
                    legal_basis_map[lf.id].append(
                        f"Điều 652 BLDS 2015 (Thừa kế thế vị phần của {h.name})"
                    )
            else:
                legal_basis_map[h.id].append("Chết trước/cùng thời điểm (không có người thế vị)")
        elif h.status == HeirStatus.PREDECEASED:
            legal_basis_map[h.id].append("Chết trước/cùng thời điểm người để lại di sản")

    return branches, rep_used, has_620, has_621


def solve_inheritance(state: InheritanceCaseState) -> InheritanceSolverResult:
    """Solve CIVIL_INHERIT deterministically using exact Fractions and Hamilton rounding."""
    with start_span(
        "symbolic.solve_inheritance",
        {
            "symbolic.heirs_count": len(state.heirs),
            "symbolic.has_valid_will": state.has_valid_will,
        },
    ) as span:
        result = _solve_inheritance_impl(state)
        span.set_attribute("symbolic.net_estate_vnd", result.net_estate_vnd)
        span.set_attribute("symbolic.art_644_applied", result.art_644_applied)
        span.set_attribute("symbolic.conservation_verified", result.conservation_verified)
        record_symbolic_solve()
        return result


def _solve_inheritance_impl(state: InheritanceCaseState) -> InheritanceSolverResult:
    net_fraction = state.compute_net_estate_fraction()
    net_estate_vnd = _round_half_up_fraction(net_fraction)
    estate = Fraction(net_estate_vnd, 1)

    steps: list[str] = []
    citations: list[str] = ["Điều 612 BLDS 2015", "Điều 615 BLDS 2015", "Điều 658 BLDS 2015"]

    if state.spouse_name is not None:
        joint_net = state.tai_san_chung_vnd - state.no_chung_vo_chong_vnd
        joint_half = Fraction(joint_net, 2)
        joint_expr = f"1/2 * ({state.tai_san_chung_vnd:,} - {state.no_chung_vo_chong_vnd:,})"
        joint_note = (
            f"{joint_expr} = {float(joint_half):,.0f} đ"
            if joint_half.denominator == 1
            else f"{joint_expr} = {joint_half}"
        )
        if state.no_chung_vo_chong_vnd > state.tai_san_chung_vnd:
            joint_note += " (nợ chung vượt tài sản chung -> trừ 1/2 phần vượt vào tài sản riêng)"
    else:
        joint_note = (
            f"({state.tai_san_chung_vnd:,} - {state.no_chung_vo_chong_vnd:,}) "
            "(độc thân/ly hôn, không chia đôi tài sản chung)"
        )
    steps.append(
        f"Bước 1 (Xác định di sản ròng): Phần từ tài sản chung [{joint_note}] "
        f"+ Tài sản riêng {state.tai_san_rieng_vnd:,} đ - Nợ riêng {state.no_rieng_vnd:,} đ "
        f"- Mai táng {state.chi_phi_mai_tang_vnd:,} đ => Di sản ròng E = {net_estate_vnd:,} đ."
    )

    all_nodes = _flatten_all_nodes(state.heirs)
    node_by_id: dict[str, HeirNode] = {n.id: n for n in all_nodes}
    legal_basis_map: dict[str, list[str]] = {n.id: [] for n in all_nodes}

    # Check flags across all heirs for 620 / 621
    for n in all_nodes:
        if n.status == HeirStatus.DISCLAIMED_620:
            citations.append("Điều 620 BLDS 2015")
        elif n.status == HeirStatus.UNWORTHY_621:
            citations.append("Điều 621 BLDS 2015")

    # Step 2: Statutory inheritance order cascade (Order 1 -> Order 2 -> Order 3)
    order1_branches, rep_used, has_620_1, has_621_1 = _collect_intestate_order_branches(
        heirs=state.heirs,
        relations=_FIRST_ORDER_RELATIONS,
        order_num=1,
        legal_basis_map=legal_basis_map,
        allow_representation=True,
    )
    active_branches = order1_branches
    order_used: int | None = 1 if order1_branches else None
    has_620 = has_620_1
    has_621 = has_621_1

    if not active_branches:
        order2_branches, _, has_620_2, has_621_2 = _collect_intestate_order_branches(
            heirs=state.heirs,
            relations=_SECOND_ORDER_RELATIONS,
            order_num=2,
            legal_basis_map=legal_basis_map,
            allow_representation=False,
        )
        has_620 = has_620 or has_620_2
        has_621 = has_621 or has_621_2
        if order2_branches:
            active_branches = order2_branches
            order_used = 2

    if not active_branches:
        order3_branches, _, has_620_3, has_621_3 = _collect_intestate_order_branches(
            heirs=state.heirs,
            relations=_THIRD_ORDER_RELATIONS,
            order_num=3,
            legal_basis_map=legal_basis_map,
            allow_representation=False,
        )
        has_620 = has_620 or has_620_3
        has_621 = has_621 or has_621_3
        if order3_branches:
            active_branches = order3_branches
            order_used = 3

    if has_620:
        citations.append("Điều 620 BLDS 2015")
    if has_621:
        citations.append("Điều 621 BLDS 2015")
    if active_branches:
        citations.append("Điều 651 BLDS 2015")
    if rep_used:
        citations.append("Điều 652 BLDS 2015")

    n_order1 = len(order1_branches)
    n_active = len(active_branches)
    if order_used == 1:
        order_desc = f"Hàng thừa kế thứ nhất gồm N = {n_active} suất"
    elif order_used in (2, 3):
        order_desc = (
            f"Hàng thừa kế thứ nhất không còn người hưởng nên chuyển sang "
            f"hàng thừa kế thứ {order_used} (Điều 651) gồm N = {n_active} suất"
        )
    else:
        order_desc = "Không còn người thừa kế theo pháp luật ở cả 3 hàng (N = 0)"

    steps.append(
        f"Bước 2 (Xác định hàng thừa kế theo pháp luật): {order_desc} "
        f"(thế vị Điều 652: {'Có' if rep_used else 'Không'})."
    )

    # Zero-estate fast path
    if net_estate_vnd == 0:
        zero_allocations = [
            HeirShareAllocation(
                heir_id=n.id,
                heir_name=n.name,
                relation=n.relation,
                exact_fraction="0",
                amount_vnd=0,
                forced_heir_644_topup_vnd=0,
                legal_basis=legal_basis_map[n.id] or ["Di sản ròng bằng 0"],
            )
            for n in state.heirs
        ]
        steps.append("Bước 3-5: Di sản ròng bằng 0 đ nên không phát sinh phân chia tài sản.")
        return InheritanceSolverResult(
            net_estate_vnd=0,
            intestate_order_used=order_used,
            art_644_applied=False,
            state_escheat_622_vnd=0,
            allocations=zero_allocations,
            conservation_verified=True,
            steps=steps,
            citations=list(dict.fromkeys(citations)),
        )

    # Step 3: Will & Ineffective Bequest Handling (Art. 626, 643, 646, 650, 659)
    will_shares: dict[str, Fraction] = {n.id: Fraction(0, 1) for n in all_nodes}
    intestate_shares: dict[str, Fraction] = {n.id: Fraction(0, 1) for n in all_nodes}
    ineffective_will_found = False

    if state.has_valid_will:
        citations.append("Điều 626 BLDS 2015")
        citations.append("Điều 659 BLDS 2015")
        raw_will: dict[str, Fraction] = {}
        for n in all_nodes:
            has_bequest = (n.will_share_fraction is not None) or (
                n.will_amount_vnd is not None and n.will_amount_vnd > 0
            )
            if not has_bequest:
                continue
            if n.status != HeirStatus.ALIVE:
                ineffective_will_found = True
                citations.append("Điều 643 BLDS 2015")
                legal_basis_map[n.id].append(
                    "Điều 643 BLDS 2015 (Phần di chúc không có hiệu lực do "
                    "người hưởng chết trước/từ chối/không được quyền hưởng)"
                )
                continue

            amt = Fraction(0, 1)
            if n.will_share_fraction is not None:
                amt += Fraction(n.will_share_fraction) * estate
            if n.will_amount_vnd is not None:
                amt += Fraction(n.will_amount_vnd, 1)
            if amt > 0:
                raw_will[n.id] = amt
                if n.is_di_tang_646:
                    citations.append("Điều 646 BLDS 2015")
                    legal_basis_map[n.id].append("Điều 646 BLDS 2015 (Người được di tặng)")
                else:
                    legal_basis_map[n.id].append("Điều 659 BLDS 2015 (Hưởng theo di chúc)")

        total_raw_will = sum(raw_will.values(), Fraction(0, 1))
        if total_raw_will > estate and total_raw_will > 0:
            scale = estate / total_raw_will
            for hid, amt in raw_will.items():
                will_shares[hid] = amt * scale
        else:
            for hid, amt in raw_will.items():
                will_shares[hid] = amt

        total_will_used = sum(will_shares.values(), Fraction(0, 1))
        remainder = max(Fraction(0, 1), estate - total_will_used)
        if remainder > 0:
            citations.append("Điều 650 BLDS 2015")
        ineff_note = (
            " (bao gồm phần di chúc vô hiệu theo Điều 643 chuyển sang chia theo pháp luật)"
            if ineffective_will_found
            else ""
        )
        steps.append(
            f"Bước 3 (Phân chia theo di chúc): Tổng phần di chúc có hiệu lực = "
            f"{_round_half_up_fraction(total_will_used):,} đ; Phần di sản chia theo pháp luật "
            f"(Điều 650) = {_round_half_up_fraction(remainder):,} đ{ineff_note}."
        )
    else:
        remainder = estate
        citations.append("Điều 650 BLDS 2015")
        steps.append(
            "Bước 3 (Di chúc): Không có di chúc hợp pháp — "
            "toàn bộ di sản chia theo pháp luật (Điều 650)."
        )

    state_escheat_frac = Fraction(0, 1)
    if remainder > 0:
        receiving_branches = [(bid, leaves) for bid, leaves in active_branches if leaves]
        if receiving_branches:
            citations.append("Điều 660 BLDS 2015")
            branch_share = remainder / len(receiving_branches)
            for _, leaves in receiving_branches:
                per_leaf = branch_share / len(leaves)
                for lid in leaves:
                    intestate_shares[lid] += per_leaf
        else:
            state_escheat_frac = remainder
            citations.append("Điều 622 BLDS 2015")
            steps.append(
                f"Lưu ý Điều 622 BLDS 2015: Không còn người thừa kế thuộc 3 hàng nên phần còn lại "
                f"{_round_half_up_fraction(state_escheat_frac):,} đ thuộc về Nhà nước."
            )

    pre_644: dict[str, Fraction] = {
        nid: will_shares[nid] + intestate_shares[nid] for nid in node_by_id
    }

    # Step 4: Forced Heirs (Art. 644) — ONLY applied when a valid will creates a deficit
    topup_frac: dict[str, Fraction] = {nid: Fraction(0, 1) for nid in node_by_id}
    final_shares: dict[str, Fraction] = dict(pre_644)
    art_644_applied = False

    if state.has_valid_will and n_order1 > 0:
        one_intestate_share = estate / n_order1
        minimum_644 = Fraction(2, 3) * one_intestate_share
        forced_heirs = [h for h in state.heirs if _is_art_644_forced_heir(h)]

        deficits: dict[str, Fraction] = {}
        for fh in forced_heirs:
            if pre_644[fh.id] < minimum_644:
                deficits[fh.id] = minimum_644 - pre_644[fh.id]

        total_deficit = sum(deficits.values(), Fraction(0, 1))
        if total_deficit > 0:
            art_644_applied = True
            citations.append("Điều 644 BLDS 2015")

            # Deduct proportionally from surplus of testamentary beneficiaries above their own floor
            donor_surplus: dict[str, Fraction] = {}
            for nid, w_amt in will_shares.items():
                if w_amt <= 0 or nid in deficits:
                    continue
                node = node_by_id[nid]
                floor = minimum_644 if _is_art_644_forced_heir(node) else Fraction(0, 1)
                surplus = max(Fraction(0, 1), final_shares[nid] - floor)
                if surplus > 0:
                    donor_surplus[nid] = surplus

            total_surplus = sum(donor_surplus.values(), Fraction(0, 1))
            if total_surplus > 0:
                take_total = min(total_deficit, total_surplus)
                for nid, surp in donor_surplus.items():
                    final_shares[nid] -= take_total * (surp / total_surplus)

            remaining_deficit = total_deficit - min(total_deficit, total_surplus)
            if remaining_deficit > 0:
                extra_surplus: dict[str, Fraction] = {}
                for nid, amt in final_shares.items():
                    if nid in deficits or amt <= 0:
                        continue
                    node = node_by_id[nid]
                    floor = minimum_644 if _is_art_644_forced_heir(node) else Fraction(0, 1)
                    surp = max(Fraction(0, 1), amt - floor)
                    if surp > 0:
                        extra_surplus[nid] = surp
                tot_extra = sum(extra_surplus.values(), Fraction(0, 1))
                if tot_extra > 0:
                    take_extra = min(remaining_deficit, tot_extra)
                    for nid, surp in extra_surplus.items():
                        final_shares[nid] -= take_extra * (surp / tot_extra)

            for fh_id, df in deficits.items():
                final_shares[fh_id] += df
                topup_frac[fh_id] = df
                legal_basis_map[fh_id].append("Điều 644 BLDS 2015 (Kỷ phần bắt buộc 2/3 suất)")

            steps.append(
                f"Bước 4 (Kỷ phần bắt buộc Điều 644 BLDS 2015): 1 suất theo luật = "
                f"{_round_half_up_fraction(one_intestate_share):,} đ => Ngưỡng 2/3 = "
                f"{_round_half_up_fraction(minimum_644):,} đ. Tổng bù trích cho "
                f"{len(deficits)} người = {_round_half_up_fraction(total_deficit):,} đ."
            )
        else:
            steps.append(
                "Bước 4 (Kiểm tra quyền lợi theo di chúc): Không có người thừa kế nào "
                "bị xâm phạm suất tối thiểu theo quy định pháp luật."
            )
    else:
        steps.append(
            "Bước 4 (Xác nhận phương thức chia): Áp dụng phân chia thuần theo pháp luật, "
            "không phát sinh khấu trừ theo di chúc."
        )

    # Step 5: Hamilton pure-Fraction rounding (including state escheat bucket if any)
    positive_shares: dict[str, Fraction] = {
        nid: frac for nid, frac in final_shares.items() if frac > 0
    }
    if state_escheat_frac > 0:
        positive_shares["__STATE_622__"] = state_escheat_frac

    vnd_alloc = hamilton_allocate_vnd(positive_shares, net_estate_vnd)
    state_escheat_vnd = vnd_alloc.get("__STATE_622__", 0)

    emit_ids: list[str] = []
    seen_emit: set[str] = set()
    for h in state.heirs:
        if h.status == HeirStatus.PREDECEASED and h.relation == HeirRelation.CHILD:
            rep_leaves = _collect_representation_leaves(h)
            if rep_leaves:
                for lf in rep_leaves:
                    if lf.id not in seen_emit:
                        emit_ids.append(lf.id)
                        seen_emit.add(lf.id)
                continue
        if h.id not in seen_emit:
            emit_ids.append(h.id)
            seen_emit.add(h.id)

    for nid in positive_shares:
        if nid != "__STATE_622__" and nid not in seen_emit:
            emit_ids.append(nid)
            seen_emit.add(nid)

    allocations: list[HeirShareAllocation] = []
    for nid in emit_ids:
        node = node_by_id[nid]
        share_frac = final_shares.get(nid, Fraction(0, 1))
        rel_frac = (share_frac / estate) if estate > 0 else Fraction(0, 1)
        exact_frac_str = (
            "0"
            if rel_frac == 0
            else (
                str(rel_frac.numerator)
                if rel_frac.denominator == 1
                else f"{rel_frac.numerator}/{rel_frac.denominator}"
            )
        )
        amount = vnd_alloc.get(nid, 0)
        topup_vnd = _round_half_up_fraction(topup_frac.get(nid, Fraction(0, 1)))
        allocations.append(
            HeirShareAllocation(
                heir_id=node.id,
                heir_name=node.name,
                relation=node.relation,
                exact_fraction=exact_frac_str,
                amount_vnd=amount,
                forced_heir_644_topup_vnd=topup_vnd,
                legal_basis=list(dict.fromkeys(legal_basis_map[nid])),
            )
        )

    total_allocated = sum(a.amount_vnd for a in allocations) + state_escheat_vnd
    conservation_ok = total_allocated == net_estate_vnd
    steps.append(
        f"Bước 5 (Tổng kết & Làm tròn Hamilton): Tổng phân bổ = "
        f"{total_allocated:,} đ / {net_estate_vnd:,} đ "
        f"(Bảo toàn di sản: {'ĐẠT' if conservation_ok else 'LỖI'})."
    )

    return InheritanceSolverResult(
        net_estate_vnd=net_estate_vnd,
        intestate_order_used=order_used,
        art_644_applied=art_644_applied,
        state_escheat_622_vnd=state_escheat_vnd,
        allocations=allocations,
        conservation_verified=conservation_ok,
        steps=steps,
        citations=list(dict.fromkeys(citations)),
    )
