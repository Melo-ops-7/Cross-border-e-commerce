"""Deterministic supplier compliance filter & weighted scoring (FR-024 ~ FR-026, Rule 9.2.2)."""

from __future__ import annotations

from typing import Any

from ecom_agent.contexts.supply_chain.domain.models import (
    ProcurementPlan,
    Supplier,
    SupplierScore,
)


def plan_procurement(sku_key: str, required_qty: int, candidates: list[Supplier]) -> ProcurementPlan:
    """Hard compliance / valid-price / MOQ filter + 40/30/20/10 weighted scoring + explainable rationale."""
    if required_qty <= 0:
        return ProcurementPlan(
            sku_key=sku_key,
            required_qty=required_qty,
            status="stop",
            excluded_suppliers=[],
            stop_reason="invalid_quantity",
            recommendation_reason=f"需求采购数量非法（required_qty={required_qty} <= 0），补货停止或需求为 0 时禁止进入供应商比价。",
        )

    compliant: list[Supplier] = []
    excluded: list[dict[str, Any]] = []

    # Layer 1: Compliance, positive price, and MOQ hard filters
    for sup in candidates:
        if sup.compliance.lower() != "ok":
            excluded.append(
                {
                    "supplier_id": sup.supplier_id,
                    "name": sup.name,
                    "compliance": sup.compliance,
                    "reason": f"合规硬过滤剔除（compliance={sup.compliance!r} != 'ok'）",
                }
            )
        elif float(sup.price) <= 0:
            excluded.append(
                {
                    "supplier_id": sup.supplier_id,
                    "name": sup.name,
                    "compliance": "invalid_price",
                    "reason": f"报价单价无效（price={sup.price} <= 0），禁止进入比价",
                }
            )
        elif required_qty < sup.moq:
            excluded.append(
                {
                    "supplier_id": sup.supplier_id,
                    "name": sup.name,
                    "compliance": "moq_not_met",
                    "reason": f"未达供应商最低起订量（需求 {required_qty} 件 < MOQ {sup.moq} 件）",
                }
            )
        else:
            compliant.append(sup)

    if not compliant:
        stop_code = (
            "moq_not_met"
            if excluded and all(e["compliance"] == "moq_not_met" for e in excluded)
            else "no_compliant_supplier"
        )
        return ProcurementPlan(
            sku_key=sku_key,
            required_qty=required_qty,
            status="stop",
            excluded_suppliers=excluded,
            stop_reason=stop_code,
            recommendation_reason=(
                f"所有合规供应商均不满足最低起订量要求（当前需求 {required_qty} 件），已停止采购并交人工复核。"
                if stop_code == "moq_not_met"
                else "无合规供应商（no_compliant_supplier），已停止采购计划并交人工寻源。"
            ),
        )

    # Layer 2: Normalized weighted scoring (Price 40% / Lead Time 30% / Quality 20% / MOQ 10%)
    min_price = min(float(s.price) for s in compliant)
    min_lead = min(s.lead_time_days for s in compliant)
    min_moq = min(s.moq for s in compliant)

    scored: list[SupplierScore] = []
    for sup in compliant:
        price_score = round((min_price / float(sup.price)) * 100.0, 2) if float(sup.price) > 0 else 0.0
        lead_score = round((min_lead / sup.lead_time_days) * 100.0, 2) if sup.lead_time_days > 0 else 0.0
        quality_score = 60.0 if sup.quality_note.strip() else 100.0
        moq_score = round((min_moq / sup.moq) * 100.0, 2) if sup.moq > 0 else 0.0
        total = round(
            price_score * 0.40 + lead_score * 0.30 + quality_score * 0.20 + moq_score * 0.10,
            2,
        )
        scored.append(
            SupplierScore(
                supplier=sup,
                price_score=price_score,
                lead_time_score=lead_score,
                quality_score=quality_score,
                moq_score=moq_score,
                total_score=total,
            )
        )

    scored.sort(key=lambda x: x.total_score, reverse=True)
    winner = scored[0]

    # FR-026: Explain trade-off explicitly when winner is pricier but faster
    reason = f"推荐供应商 {winner.supplier.supplier_id}（{winner.supplier.name}），综合得分 {winner.total_score:.2f}。"
    if len(scored) >= 2:
        runner_up = scored[1]
        price_diff = float(winner.supplier.price - runner_up.supplier.price)
        lead_saved = runner_up.supplier.lead_time_days - winner.supplier.lead_time_days
        if price_diff > 0 and lead_saved > 0:
            reason += (
                f" 相比次优 {runner_up.supplier.supplier_id}，单价虽高 {price_diff:g} 元，"
                f"但交期缩短 {lead_saved} 天，显著降低缺货风险，综合成本与履约保障更优。"
            )
        else:
            reason += (
                f" 在价格（{winner.price_score}）、交期（{winner.lead_time_score}）、"
                f"质量（{winner.quality_score}）与 MOQ（{winner.moq_score}）综合加权下排名第一。"
            )

    return ProcurementPlan(
        sku_key=sku_key,
        required_qty=required_qty,
        status="ok",
        recommended_supplier=winner.supplier,
        ranked_suppliers=scored,
        excluded_suppliers=excluded,
        recommendation_reason=reason,
    )
