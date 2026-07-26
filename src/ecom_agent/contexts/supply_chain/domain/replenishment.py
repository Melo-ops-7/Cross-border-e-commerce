"""Pure deterministic replenishment calculation kernel (FR-019 ~ FR-023, Rules 9.2.1 & 9.2.3).

Zero LLM calls. 100% reproducible, auditable, stop-on-block behavior.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import math
from typing import Any, Optional

from ecom_agent.contexts.supply_chain.domain.models import (
    InTransitShipment,
    InventorySnapshot,
    ReplenishmentCalculation,
    ReplenishmentDecision,
    ReplenishmentRule,
    SalesWindow,
)
from ecom_agent.shared.money import round_money


def compute_replenishment(
    sku_key: str,
    as_of: date,
    idempotency_key: str,
    sales_windows: list[SalesWindow],
    inventory: Optional[InventorySnapshot],
    shipments: list[InTransitShipment],
    rule: Optional[ReplenishmentRule],
    existing_draft_qty: Optional[int] = None,
) -> ReplenishmentDecision:
    """Execute deterministic replenishment formula & all stop-condition checks."""
    # Stop Condition 1: Missing rule or invalid carton
    if rule is None:
        return ReplenishmentDecision(
            sku_key=sku_key,
            as_of=as_of,
            idempotency_key=idempotency_key,
            status="stop",
            stop_reason="missing_rule",
            stop_message=f"未找到 SKU {sku_key} 的补货规则，已停止计算。",
            inventory_facts=inventory,
        )

    if rule.carton <= 0:
        return ReplenishmentDecision(
            sku_key=sku_key,
            as_of=as_of,
            idempotency_key=idempotency_key,
            status="stop",
            stop_reason="invalid_carton",
            stop_message=f"箱规非法（carton={rule.carton} <= 0），无法向上取整箱数，已停止。",
            inventory_facts=inventory,
            rule=rule,
        )

    # Stop Condition 2: Missing sales (exclude promo peaks; pick longest valid natural window)
    natural_windows = [w for w in sales_windows if not w.is_promo and w.window_days > 0]
    if not natural_windows:
        return ReplenishmentDecision(
            sku_key=sku_key,
            as_of=as_of,
            idempotency_key=idempotency_key,
            status="stop",
            stop_reason="missing_sales",
            stop_message=f"SKU {sku_key} 缺少有效自然销售窗口，禁止臆测销量，已停止。",
            inventory_facts=inventory,
            rule=rule,
        )

    # Stop Condition 3: Missing or negative inventory
    if inventory is None or inventory.on_hand < 0 or inventory.fba < 0:
        return ReplenishmentDecision(
            sku_key=sku_key,
            as_of=as_of,
            idempotency_key=idempotency_key,
            status="stop",
            stop_reason="negative_inventory",
            stop_message=(
                f"库存异常（on_hand={inventory.on_hand if inventory else 'None'}, "
                f"fba={inventory.fba if inventory else 'None'}），存在负库存或缺失，已停止。"
            ),
            inventory_facts=inventory,
            rule=rule,
        )

    # Step 1: Daily average sales from longest natural window (net of cancellations)
    chosen_window = max(natural_windows, key=lambda w: w.window_days)
    daily_avg = (Decimal(chosen_window.net_qty) / Decimal(chosen_window.window_days)).quantize(Decimal("0.01"))

    # Step 2: Target arrival date & target stock
    target_arrival_date = as_of + timedelta(days=rule.lead_time_days)
    target_qty = round_money(daily_avg * Decimal(rule.lead_time_days + rule.safety_days))

    # Step 3: Effective in-transit deduction (FR-021: dedupe by shipment_id, confirmed only, ETA <= target_arrival_date)
    seen_ids: set[str] = set()
    effective_in_transit = 0
    ignored_shipments: list[dict[str, Any]] = []

    for sh in shipments:
        if sh.shipment_id in seen_ids:
            ignored_shipments.append(
                {**sh.to_dict(), "ignored_reason": "duplicate_shipment（按货件号去重，避免重复抵扣）"}
            )
            continue
        seen_ids.add(sh.shipment_id)
        if not sh.confirmed:
            ignored_shipments.append(
                {**sh.to_dict(), "ignored_reason": "unconfirmed（未确认货件不计入有效在途）"}
            )
            continue
        if sh.eta_available > target_arrival_date:
            ignored_shipments.append(
                {
                    **sh.to_dict(),
                    "ignored_reason": f"late_shipment（预计可售日 {sh.eta_available.isoformat()} 晚于目标到仓日 {target_arrival_date.isoformat()}）",
                }
            )
            continue
        effective_in_transit += max(0, sh.qty)

    # Step 4: Net gap (only deducts sellable on_hand + fba + effective_in_transit; excludes reserved/unavailable)
    sellable_supply = Decimal(inventory.on_hand + inventory.fba + effective_in_transit)
    net_gap = max(Decimal("0"), target_qty - sellable_supply)

    # Step 5: Suggested qty with MOQ floor and carton step ceiling
    if net_gap <= Decimal("0"):
        suggested_qty = 0
    else:
        raw_need = max(net_gap, Decimal(rule.moq))
        cartons = math.ceil(raw_need / Decimal(rule.carton))
        suggested_qty = int(cartons * rule.carton)

    cargo_value = round_money(Decimal(suggested_qty) * rule.unit_cost)

    calc = ReplenishmentCalculation(
        daily_avg=daily_avg,
        target_arrival_date=target_arrival_date,
        target_qty=target_qty,
        effective_in_transit=effective_in_transit,
        ignored_shipments=ignored_shipments,
        net_gap=net_gap,
        suggested_qty=suggested_qty,
        cargo_value_cny=cargo_value,
    )

    # Stop Condition 4: Idempotency conflict (FR-022)
    if existing_draft_qty is not None and existing_draft_qty != suggested_qty:
        return ReplenishmentDecision(
            sku_key=sku_key,
            as_of=as_of,
            idempotency_key=idempotency_key,
            status="stop",
            stop_reason="idempotency_conflict",
            stop_message=(
                f"幂等冲突：幂等键 {idempotency_key!r} 已存在草稿数量 {existing_draft_qty}，"
                f"与本次计算数量 {suggested_qty} 不一致，已停止。"
            ),
            calculation=calc,
            inventory_facts=inventory,
            rule=rule,
        )

    # Stop Condition 5: Budget completeness & conflict (FR-020: NEVER skip missing budget or reduce quantity silently!)
    if suggested_qty > 0 and rule.budget is None and not rule.allow_unlimited_budget:
        return ReplenishmentDecision(
            sku_key=sku_key,
            as_of=as_of,
            idempotency_key=idempotency_key,
            status="stop",
            stop_reason="missing_budget",
            stop_message=(
                f"预算规则缺失：SKU {sku_key} 未设置预算上限且未明确授权无预算限制，"
                "禁止绕过预算核验，已停止并交由人工补齐预算规则。"
            ),
            calculation=calc,
            inventory_facts=inventory,
            rule=rule,
        )
    if rule.budget is not None and cargo_value > rule.budget:
        return ReplenishmentDecision(
            sku_key=sku_key,
            as_of=as_of,
            idempotency_key=idempotency_key,
            status="stop",
            stop_reason="budget_conflict",
            stop_message=(
                f"预算冲突：建议采购货值 {cargo_value} CNY 超出预算上限 {rule.budget} CNY。"
                "规则要求严禁擅自减量，已停止并交由人工审批决策。"
            ),
            calculation=calc,
            inventory_facts=inventory,
            rule=rule,
        )

    # Approval route by cargo value (FR-023, Rule 9.2.4)
    if cargo_value < Decimal("10000"):
        route = "auto"
    elif cargo_value <= Decimal("500000"):
        route = "approval"
    else:
        route = "multi_approval"

    return ReplenishmentDecision(
        sku_key=sku_key,
        as_of=as_of,
        idempotency_key=idempotency_key,
        status="ok",
        approval_route=route,
        calculation=calc,
        inventory_facts=inventory,
        rule=rule,
    )
