"""Supply Chain Application Services: Replenishment, Procurement, Execution, E2E Workflow & Explainer.

Enforces:
- Control Plane as single write gateway
- Approval state machine & checkpoint resume
- RBAC (planner / buyer / viewer)
- Arrival tracking
- Read-only LLM Explainer (NEVER recalculates numbers)
"""

from __future__ import annotations

from dataclasses import replace as dc_replace
from datetime import date, timedelta
from decimal import Decimal
import threading
from typing import Any, Callable, Optional
import uuid

from ecom_agent.control_plane import (
    ActionIntent,
    ApprovalState,
    ControlPlane,
    DecisionOutcome,
    InvalidApprovalTransition,
)
from ecom_agent.contexts.supply_chain.domain.models import (
    ArrivalTracking,
    ProcurementPlan,
    PurchaseOrder,
    ReplenishmentDecision,
    SupplyChainRun,
    UserRole,
    assert_permission,
)
from ecom_agent.contexts.supply_chain.domain.procurement import plan_procurement
from ecom_agent.contexts.supply_chain.domain.replenishment import compute_replenishment
from ecom_agent.contexts.supply_chain.infrastructure.repositories import (
    InMemorySupplyChainStore,
    MockERPAdapter,
    build_golden_cases,
)
from ecom_agent.shared.llm import LLMClient
from ecom_agent.shared.money import round_money, to_decimal


class SupplyChainExplainer:
    """FR-041: Translates deterministic outputs to natural language; NEVER alters numbers."""

    def __init__(self, llm: Optional[LLMClient] = None) -> None:
        self.llm = llm or LLMClient()

    def explain_replenishment(self, decision: ReplenishmentDecision) -> str:
        if decision.status == "stop":
            fallback = (
                f"【补货决策已停止】SKU「{decision.sku_key}」在观察日 {decision.as_of.isoformat()} 触发停止条件 "
                f"`{decision.stop_reason}`：{decision.stop_message} 系统遵循“遇阻即停、绝不硬凑”原则，请人工核实数据后再处理。"
            )
        else:
            c = decision.calculation
            inv = decision.inventory_facts
            assert c is not None and inv is not None
            route_cn = {"auto": "自动执行", "approval": "需单人审批", "multi_approval": "需双人审批"}.get(
                decision.approval_route or "", decision.approval_route or "-"
            )
            fallback = (
                f"SKU「{decision.sku_key}」当前日均销量 {c.daily_avg} 件，覆盖交期与安全库存后的目标库存为 {c.target_qty} 件"
                f"（目标到仓日 {c.target_arrival_date.isoformat()}）。当前可售供应合计 {inv.on_hand + inv.fba + c.effective_in_transit} 件"
                f"（现存 {inv.on_hand} + FBA {inv.fba} + 有效在途 {c.effective_in_transit}；预留 {inv.reserved} 与不可用 {inv.unavailable} 不冲抵缺口），"
                f"净缺口 {c.net_gap} 件。结合起订量与箱规向上取整后，建议采购 {c.suggested_qty} 件，预计货值 {c.cargo_value_cny} CNY，"
                f"审批方式：{route_cn}。"
            )
        text, _ = self.llm.complete(
            system_prompt="你是供应链决策解释员。仅将给定确定性数字转述为通俗中文，绝对禁止改动任何数值或重新计算。",
            user_prompt=fallback,
            temperature=0.2,
            fallback_text=fallback,
        )
        return text

    def explain_run(self, run: SupplyChainRun) -> str:
        if run.status == "COMPLETED" and run.replenishment and run.procurement and run.purchase_order and run.arrival:
            rec_sup = run.procurement.recommended_supplier
            fallback = (
                f"本次供应链运行（{run.run_id}）已完成闭环：SKU「{run.sku_key}」建议补货 "
                f"{run.replenishment.calculation.suggested_qty if run.replenishment.calculation else 0} 件，"
                f"{run.procurement.recommendation_reason} "
                f"ERP 采购单 {run.purchase_order.erp_receipt.po_number if run.purchase_order.erp_receipt else run.purchase_order.po_id} 已确认，"
                f"预计到货日 {run.arrival.eta.isoformat()}（当前状态：{run.arrival.status}）。"
            )
        elif run.status == "PENDING_APPROVAL" and run.purchase_order:
            fallback = (
                f"供应链运行（{run.run_id}）已在检查点暂停等待人工审批：采购单草稿 {run.purchase_order.po_id}"
                f"（数量 {run.purchase_order.qty} 件，金额 {run.purchase_order.total} CNY，审批单 {run.purchase_order.approval_id}），"
                "尚未写入 ERP。待审批通过后可由 planner 执行 resume 续跑。"
            )
        else:
            fallback = f"供应链运行（{run.run_id}）状态为 {run.status}，阶段 `{run.checkpoint_stage}`，原因：{run.stop_reason or '请查看详情'}。"
        text, _ = self.llm.complete(
            system_prompt="你是供应链控制塔解释员，仅忠实总结以下确定性执行结果，禁止篡改数字或状态。",
            user_prompt=fallback,
            temperature=0.2,
            fallback_text=fallback,
        )
        return text


class SupplyChainOrchestrator:
    """End-to-End Supply Chain Planning Agent coordinating Control Plane, ERP & Checkpoints."""

    def __init__(
        self,
        control_plane: Optional[ControlPlane] = None,
        store: Optional[InMemorySupplyChainStore] = None,
        erp: Optional[MockERPAdapter] = None,
        llm: Optional[LLMClient] = None,
        refresh_hook: Optional[Callable[[], dict[str, Any]]] = None,
    ) -> None:
        self.control_plane = control_plane or ControlPlane()
        self.store = store or InMemorySupplyChainStore()
        self.erp = erp or MockERPAdapter()
        self.explainer = SupplyChainExplainer(llm=llm)
        self.refresh_hook = refresh_hook
        self.purchase_orders: dict[str, PurchaseOrder] = {}
        self._po_by_idempotency_key: dict[str, str] = {}
        self.runs: dict[str, SupplyChainRun] = {}
        self._run_by_idempotency_key: dict[str, str] = {}
        self._lock = threading.RLock()

    def _refresh_authoritative_data(self) -> Optional[str]:
        """Pull fresh authoritative ERP snapshot before execution/resume (fail-closed on failure)."""
        if self.refresh_hook is None:
            return None
        try:
            res = self.refresh_hook()
        except Exception as exc:
            self.store.supplier_master_available = False
            self.store.supplier_master_error = str(exc)
            self.store.quotes_sync_complete = False
            self.store.quotes_sync_error = str(exc)
            self.store.replenishment_sync_complete = False
            self.store.replenishment_sync_error = str(exc)
            return f"ERP 权威数据同步异常：{exc}"
        if isinstance(res, dict) and not res.get("connected", False):
            err = str(res.get("error") or "远端 ERP 暂不可达")
            self.store.supplier_master_available = False
            self.store.supplier_master_error = err
            self.store.quotes_sync_complete = False
            self.store.quotes_sync_error = err
            self.store.replenishment_sync_complete = False
            self.store.replenishment_sync_error = err
            return err
        return None

    # Stage 1: Replenishment Decision
    def run_replenishment(
        self,
        sku_key: str,
        as_of: date,
        idempotency_key: str,
        save_draft: bool = True,
        budget_override: Optional[Decimal] = None,
    ) -> ReplenishmentDecision:
        rule = self.store.get_rule(sku_key)
        if rule is not None and budget_override is not None:
            rule = dc_replace(rule, budget=budget_override)
        decision = compute_replenishment(
            sku_key=sku_key,
            as_of=as_of,
            idempotency_key=idempotency_key,
            sales_windows=self.store.get_sales_windows(sku_key, as_of),
            inventory=self.store.get_inventory(sku_key, as_of),
            shipments=self.store.get_in_transit(sku_key, as_of),
            rule=rule,
            existing_draft_qty=self.store.get_draft_qty(idempotency_key),
        )
        if save_draft and decision.status == "ok":
            self.store.save_draft(decision)
        return decision

    def run_golden_suite(self) -> dict[str, Any]:
        """Run all 8 golden regression cases + TEE-RD-S ERP case."""
        cases = build_golden_cases()
        results: list[dict[str, Any]] = []
        passed = 0
        for case in cases:
            dec = compute_replenishment(
                sku_key=case["sku_key"],
                as_of=case["as_of"],
                idempotency_key=f"golden-{case['case_id']}",
                sales_windows=case["sales"],
                inventory=case["inventory"],
                shipments=case["shipments"],
                rule=case["rule"],
                existing_draft_qty=case.get("existing_draft_qty"),
            )
            actual_qty = dec.calculation.suggested_qty if dec.calculation else None
            ok = (
                dec.status == case["expected_status"]
                and dec.stop_reason == case["expected_stop_reason"]
                and (case["expected_suggested_qty"] is None or actual_qty == case["expected_suggested_qty"])
            )
            if ok:
                passed += 1
            results.append(
                {
                    "case_id": case["case_id"],
                    "title": case["title"],
                    "passed": ok,
                    "expected_status": case["expected_status"],
                    "actual_status": dec.status,
                    "expected_stop_reason": case["expected_stop_reason"],
                    "actual_stop_reason": dec.stop_reason,
                    "expected_qty": case["expected_suggested_qty"],
                    "actual_qty": actual_qty,
                    "decision": dec.to_dict(),
                }
            )
        return {"total": len(cases), "passed": passed, "all_passed": passed == len(cases), "cases": results}

    # Stage 2: Procurement Planning
    def run_procurement_plan(self, sku_key: str, required_qty: int) -> ProcurementPlan:
        if not self.store.supplier_master_available:
            from ecom_agent.contexts.supply_chain.domain.models import ProcurementPlan as _PP
            return _PP(
                sku_key=sku_key,
                required_qty=required_qty,
                status="stop",
                stop_reason="supplier_master_unavailable",
                recommendation_reason=(
                    f"上游供应商主数据接口异常（{self.store.supplier_master_error or '服务不可用'}），"
                    "按 fail-closed 原则已暂停选商推荐，请人工核查主数据后再继续。"
                ),
            )
        if not self.store.quotes_sync_complete:
            from ecom_agent.contexts.supply_chain.domain.models import ProcurementPlan as _PP
            return _PP(
                sku_key=sku_key,
                required_qty=required_qty,
                status="stop",
                stop_reason="quotes_sync_incomplete",
                recommendation_reason=(
                    f"上游供应商报价分页同步不完整（{self.store.quotes_sync_error or '分页拉取失败'}），"
                    "按 fail-closed 原则已暂停选商推荐，禁止基于残缺报价决策。"
                ),
            )
        candidates = self.store.list_suppliers(sku_key)
        return plan_procurement(sku_key, required_qty, candidates)

    # Unified Purchase Order Compliance Validator (shared across workflow, manual create & PO execute!)
    def _validate_po_compliance(
        self,
        sku_key: str,
        supplier_id: str,
        qty: int,
        unit_price: Decimal,
        stage: str = "create",
    ) -> Optional[str]:
        """Validate positive amounts, supplier master health, complete quotes sync, active quote, exact quote price parity, MOQ, sync completeness & strict SRS budget stop (FR-020 / 9.2.3)."""
        total = round_money(Decimal(qty) * unit_price)
        if qty <= 0 or unit_price <= Decimal("0") or total <= Decimal("0"):
            return f"非法采购金额/数量拦截：数量({qty})、单价({unit_price})与总额({total})均必须大于 0。"

        if not self.store.supplier_master_available:
            return (
                f"上游供应商主数据不可用（{self.store.supplier_master_error or '接口异常'}），"
                "按 fail-closed 原则暂停采购建单与下发，请人工核查。"
            )

        if not self.store.quotes_sync_complete:
            return (
                f"供应商报价同步不完整（quotes_sync_incomplete：{self.store.quotes_sync_error or '分页未拉全或上游异常'}），"
                "无法确认当前 SKU 与供应商的最新权威报价，按 fail-closed 原则暂停采购建单与下发。"
            )

        # Re-verify authoritative quote, supplier compliance, exact quote price parity, and MOQ
        candidates = self.store.list_suppliers(sku_key)
        matching_sups = [s for s in candidates if s.supplier_id == supplier_id]
        compliant_sups = [s for s in matching_sups if s.compliance.lower() == "ok"]
        matched_sup = compliant_sups[0] if compliant_sups else (matching_sups[0] if matching_sups else None)
        if matched_sup is None:
            return (
                f"供应商报价核验失败：SKU「{sku_key}」当前不存在供应商 {supplier_id!r} 的有效报价（可能已被移除或未维护），禁止建单或执行。"
            )
        if matched_sup.compliance.lower() != "ok":
            return (
                f"供应商合规校验失败：供应商 {supplier_id!r} 状态异常（compliance={matched_sup.compliance!r}），禁止建单或执行。"
            )
        if matched_sup.price <= Decimal("0"):
            return f"供应商报价单价异常（price={matched_sup.price} <= 0），禁止建单或执行。"
        if qty < matched_sup.moq:
            return (
                f"未达最低起订量拦截：采购数量 {qty} 件低于供应商 {supplier_id!r} 最低起订量 MOQ {matched_sup.moq} 件，禁止建单或执行。"
            )

        # Strict authoritative quote price parity (blocks mispricing on create & price drift after approval!)
        submitted_price = round_money(unit_price)
        auth_price = round_money(matched_sup.price)
        if submitted_price != auth_price:
            if stage == "execute":
                return (
                    f"报价变更拦截（price_changed）：审批时单价为 ¥{submitted_price}，当前 ERP 权威报价已变更为 ¥{auth_price}，"
                    "禁止按旧价执行，请按最新权威报价重新核价并重新审批。"
                )
            return (
                f"报价不匹配拦截（price_mismatch）：提交单价 ¥{submitted_price} 与 SKU「{sku_key}」供应商 {supplier_id!r} "
                f"当前权威报价 ¥{auth_price} 不一致，禁止错配单价或绕过预算校验。"
            )

        # Unified 3-state budget validation strictly enforcing original SRS FR-020 / 9.2.3 (stop on over-budget, no bypass!):
        if not self.store.replenishment_sync_complete:
            return (
                f"补货与预算数据同步不完整（{self.store.replenishment_sync_error or '分页未拉全或上游异常'}），"
                "无法确认预算约束，按 fail-closed 原则暂停建单与执行。"
            )

        rule = self.store.get_rule(sku_key)
        if rule is None:
            return (
                f"缺失预算规则拦截（missing_budget_rule）：SKU「{sku_key}」缺失补货与预算规则"
                "（可能已被 ERP 删除或尚未同步），禁止在预算数据缺失时跳过预算校验，已暂停建单与执行。"
            )
        if rule.budget is None:
            if not rule.allow_unlimited_budget:
                return (
                    f"预算上限缺失拦截（missing_budget_limit）：SKU「{sku_key}」未配置预算上限且未明确标记允许无预算限制，"
                    "已暂停建单与执行，请补齐预算上限或显式授权无预算限制。"
                )
            return None

        if rule.budget <= Decimal("0"):
            return f"预算上限非法拦截（invalid_budget_limit）：SKU「{sku_key}」预算上限 ¥{rule.budget} 必须大于 0。"

        if total > rule.budget:
            return (
                f"超预算拦截（budget_conflict）：采购总货值 ¥{total} 超出 SKU 预算上限 ¥{rule.budget}。"
                "依据需求规则 FR-020 / 9.2.3「遇阻即停、不擅自减量、不提交超预算采购单」，已停止建单与执行。"
            )

        return None

    # Stage 3: Purchase Order Creation & Execution via Control Plane
    def create_purchase_order(
        self,
        sku_key: str,
        supplier_id: str,
        qty: int,
        unit_price: Decimal | float | int,
        idempotency_key: str,
        order_date: Optional[date] = None,
        actor: str = "procurement_agent",
        enforce_irreversible_approval: bool = True,
    ) -> PurchaseOrder:
        with self._lock:
            from ecom_agent.contexts.supply_chain.domain.models import ERPReceipt

            unit_dec = to_decimal(unit_price)
            total = round_money(Decimal(qty) * unit_dec)

            # Full atomic PO idempotency check BEFORE creating new POs/approvals
            if idempotency_key and idempotency_key in self._po_by_idempotency_key:
                existing = self.purchase_orders[self._po_by_idempotency_key[idempotency_key]]
                if (
                    existing.sku_key == sku_key
                    and existing.supplier_id == supplier_id
                    and existing.qty == qty
                    and existing.unit_price == unit_dec
                ):
                    return existing
                conflict_id = f"PO-CONFLICT-{uuid.uuid4().hex[:6].upper()}"
                return PurchaseOrder(
                    po_id=conflict_id,
                    sku_key=sku_key,
                    supplier_id=supplier_id,
                    qty=qty,
                    unit_price=unit_dec,
                    total=total,
                    idempotency_key=idempotency_key,
                    status="rejected",
                    approval_id=existing.approval_id,
                    erp_receipt=ERPReceipt(
                        po_number=None,
                        status="rejected",
                        message=(
                            f"幂等冲突：幂等键 {idempotency_key!r} 已存在采购单 {existing.po_id}"
                            f"（SKU={existing.sku_key}, 供应商={existing.supplier_id}, 数量={existing.qty}），"
                            f"禁止改参数重放（本次数量={qty}）。"
                        ),
                    ),
                    order_date=order_date or date.today(),
                )

            # Unified authoritative compliance gate (positive amounts + supplier master + quote + price parity + MOQ + strict SRS budget stop)
            val_err = self._validate_po_compliance(
                sku_key=sku_key,
                supplier_id=supplier_id,
                qty=qty,
                unit_price=unit_dec,
                stage="create",
            )
            if val_err is not None:
                bad_id = f"PO-BLOCKED-{uuid.uuid4().hex[:6].upper()}"
                return PurchaseOrder(
                    po_id=bad_id,
                    sku_key=sku_key,
                    supplier_id=supplier_id,
                    qty=qty,
                    unit_price=unit_dec,
                    total=total,
                    idempotency_key=idempotency_key,
                    status="rejected",
                    approval_id=None,
                    erp_receipt=ERPReceipt(po_number=None, status="rejected", message=val_err),
                    order_date=order_date or date.today(),
                )

            po_id = f"PO-DRAFT-{uuid.uuid4().hex[:6].upper()}"

            intent = ActionIntent(
                action_type="create_purchase_order",
                object_ref=f"{sku_key}:{supplier_id}",
                amount=total,
                currency="CNY",
                reversibility=False,  # FR-027: PO creation is irreversible
                idempotency_key=idempotency_key,
                actor=actor,
                source_module="supply_chain",
                metadata={"enforce_irreversible_approval": enforce_irreversible_approval},
            )
            decision = self.control_plane.route(intent)

            if decision.outcome == DecisionOutcome.DENY:
                po = PurchaseOrder(
                    po_id=po_id,
                    sku_key=sku_key,
                    supplier_id=supplier_id,
                    qty=qty,
                    unit_price=unit_dec,
                    total=total,
                    idempotency_key=idempotency_key,
                    status="denied",
                    approval_id=None,
                    order_date=order_date or date.today(),
                )
            elif decision.outcome in {DecisionOutcome.APPROVAL, DecisionOutcome.MULTI_APPROVAL}:
                po = PurchaseOrder(
                    po_id=po_id,
                    sku_key=sku_key,
                    supplier_id=supplier_id,
                    qty=qty,
                    unit_price=unit_dec,
                    total=total,
                    idempotency_key=idempotency_key,
                    status="pending_approval",
                    approval_id=decision.approval_id,
                    order_date=order_date or date.today(),
                )
            else:
                receipt = self.erp.create_purchase_order(sku_key, supplier_id, qty, unit_dec, idempotency_key)
                po = PurchaseOrder(
                    po_id=receipt.po_number or po_id,
                    sku_key=sku_key,
                    supplier_id=supplier_id,
                    qty=qty,
                    unit_price=unit_dec,
                    total=total,
                    idempotency_key=idempotency_key,
                    status="confirmed" if receipt.status == "confirmed" else "rejected",
                    erp_receipt=receipt,
                    order_date=order_date or date.today(),
                )

            self.purchase_orders[po.po_id] = po
            if idempotency_key and po.status != "denied":
                self._po_by_idempotency_key[idempotency_key] = po.po_id
            return po

    def execute_approved_po(self, po_id: str, actor: str = "planner") -> PurchaseOrder:
        """Write an approved PO into ERP: re-verify compliance (master/quote/MOQ/budget) & APPROVED -> write ERP -> mark EXECUTED ONLY on confirm."""
        with self._lock:
            from ecom_agent.contexts.supply_chain.domain.models import ERPReceipt

            po = self.purchase_orders[po_id]
            if po.status == "confirmed" and po.erp_receipt and po.erp_receipt.status == "confirmed":
                return po

            if po.approval_id:
                ticket = self.control_plane.approvals.get(po.approval_id)
                if ticket.state == ApprovalState.REJECTED:
                    po.status = "rejected"
                    return po
                if ticket.state != ApprovalState.APPROVED:
                    raise InvalidApprovalTransition(
                        f"非法状态迁移：禁止跳步执行！仅 APPROVED 可进入 EXECUTED，当前状态为 {ticket.state.value}"
                    )

            # Actively pull fresh authoritative ERP data right before ERP write (never trust stale in-memory cache!)
            refresh_err = self._refresh_authoritative_data()
            if refresh_err is not None:
                po.erp_receipt = ERPReceipt(
                    po_number=None,
                    status="rejected",
                    message=f"执行前复核拦截：实时刷新 ERP 权威数据失败（已暂停执行）：{refresh_err}",
                )
                po.status = "rejected"
                return po

            # Re-verify supplier master health, active quote, exact quote price parity, MOQ & budget right before ERP write
            # (catches mid-approval quote deletion, supplier disabling, 503 outage, MOQ hike, price rise, or budget removal!)
            val_err = self._validate_po_compliance(
                sku_key=po.sku_key,
                supplier_id=po.supplier_id,
                qty=po.qty,
                unit_price=po.unit_price,
                stage="execute",
            )
            if val_err is not None:
                po.erp_receipt = ERPReceipt(po_number=None, status="rejected", message=f"执行前复核拦截：{val_err}")
                po.status = "rejected"
                return po

            receipt = self.erp.create_purchase_order(
                sku_key=po.sku_key,
                supplier_id=po.supplier_id,
                qty=po.qty,
                unit_price=po.unit_price,
                idempotency_key=po.idempotency_key,
            )
            po.erp_receipt = receipt
            if receipt.status == "confirmed":
                if po.approval_id:
                    self.control_plane.approvals.mark_executed(po.approval_id, actor=actor)
                po.status = "confirmed"
            else:
                po.status = "rejected"
            return po

    # Stage 4: End-to-End Orchestration with Checkpoints, RBAC & Arrival Tracking
    def run_workflow(
        self,
        sku_key: str,
        as_of: date,
        idempotency_key: str,
        role: UserRole | str = UserRole.PLANNER,
    ) -> SupplyChainRun:
        assert_permission(role, "run")

        with self._lock:
            # Atomic workflow idempotency: same key + same (sku_key, as_of) returns existing run without duplicate approvals
            if idempotency_key and idempotency_key in self._run_by_idempotency_key:
                existing_run = self.runs[self._run_by_idempotency_key[idempotency_key]]
                if existing_run.sku_key == sku_key and existing_run.as_of == as_of:
                    return existing_run
                conflict_run = SupplyChainRun(
                    run_id=f"RUN-{uuid.uuid4().hex[:8].upper()}",
                    sku_key=sku_key,
                    as_of=as_of,
                    idempotency_key=idempotency_key,
                    actor_role=str(role.value if isinstance(role, UserRole) else role),
                    status="STOPPED",
                    checkpoint_stage="idempotency_check",
                    stop_reason="idempotency_conflict",
                )
                conflict_run.explanation = (
                    f"幂等冲突：幂等键 {idempotency_key!r} 已绑定流程 {existing_run.run_id}"
                    f"（SKU={existing_run.sku_key}，日期={existing_run.as_of.isoformat()}），禁止复用至不同 SKU/日期。"
                )
                return conflict_run

            run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"

            # Step 1: Replenishment
            rep = self.run_replenishment(sku_key, as_of, idempotency_key=idempotency_key)
            if rep.status != "ok" or rep.calculation is None or rep.calculation.suggested_qty == 0:
                run = SupplyChainRun(
                    run_id=run_id,
                    sku_key=sku_key,
                    as_of=as_of,
                    idempotency_key=idempotency_key,
                    actor_role=str(role.value if isinstance(role, UserRole) else role),
                    status="STOPPED" if rep.status == "stop" else "COMPLETED",
                    checkpoint_stage="replenishment",
                    replenishment=rep,
                    stop_reason=rep.stop_reason or ("no_replenishment_needed" if rep.status == "ok" else None),
                )
                run.explanation = self.explainer.explain_run(run)
                self.runs[run_id] = run
                if idempotency_key:
                    self._run_by_idempotency_key[idempotency_key] = run_id
                return run

            # Step 2: Procurement Planning
            plan = self.run_procurement_plan(sku_key, rep.calculation.suggested_qty)
            if plan.status != "ok" or plan.recommended_supplier is None:
                run = SupplyChainRun(
                    run_id=run_id,
                    sku_key=sku_key,
                    as_of=as_of,
                    idempotency_key=idempotency_key,
                    actor_role=str(role.value if isinstance(role, UserRole) else role),
                    status="STOPPED",
                    checkpoint_stage="procurement",
                    replenishment=rep,
                    procurement=plan,
                    stop_reason=plan.stop_reason,
                )
                run.explanation = self.explainer.explain_run(run)
                self.runs[run_id] = run
                if idempotency_key:
                    self._run_by_idempotency_key[idempotency_key] = run_id
                return run

            # Step 2.5: Authoritative Final Budget Re-check at Selected Supplier Price (FR-023 / P0-1)
            sup = plan.recommended_supplier
            final_total = round_money(Decimal(rep.calculation.suggested_qty) * sup.price)
            active_rule = self.store.get_rule(sku_key) or rep.rule
            if active_rule is not None and active_rule.budget is not None and active_rule.budget > Decimal("0") and final_total > active_rule.budget:
                run = SupplyChainRun(
                    run_id=run_id,
                    sku_key=sku_key,
                    as_of=as_of,
                    idempotency_key=idempotency_key,
                    actor_role=str(role.value if isinstance(role, UserRole) else role),
                    status="STOPPED",
                    checkpoint_stage="budget_recheck",
                    replenishment=rep,
                    procurement=plan,
                    stop_reason="budget_conflict",
                )
                run.explanation = (
                    f"最终选商预算复核拦截：按推荐供应商 {sup.supplier_id}（单价 ¥{sup.price}）采购 "
                    f"{rep.calculation.suggested_qty} 件的最终货值为 ¥{final_total}，超出预算上限 ¥{active_rule.budget}。"
                    "依据遇阻即停原则（禁止擅自减量或放行超预算采购），流程已停止并等待人工调整预算或寻源。"
                )
                self.runs[run_id] = run
                if idempotency_key:
                    self._run_by_idempotency_key[idempotency_key] = run_id
                return run

            # Step 3: PO Creation via Control Plane
            po = self.create_purchase_order(
                sku_key=sku_key,
                supplier_id=sup.supplier_id,
                qty=rep.calculation.suggested_qty,
                unit_price=sup.price,
                idempotency_key=f"po-{idempotency_key}",
                order_date=as_of,
                actor=str(role.value if isinstance(role, UserRole) else role),
            )

            if po.status == "pending_approval":
                run = SupplyChainRun(
                    run_id=run_id,
                    sku_key=sku_key,
                    as_of=as_of,
                    idempotency_key=idempotency_key,
                    actor_role=str(role.value if isinstance(role, UserRole) else role),
                    status="PENDING_APPROVAL",
                    checkpoint_stage="awaiting_approval",
                    replenishment=rep,
                    procurement=plan,
                    purchase_order=po,
                )
                run.explanation = self.explainer.explain_run(run)
                self.runs[run_id] = run
                if idempotency_key:
                    self._run_by_idempotency_key[idempotency_key] = run_id
                return run

            if po.status in {"denied", "rejected", "failed"}:
                run = SupplyChainRun(
                    run_id=run_id,
                    sku_key=sku_key,
                    as_of=as_of,
                    idempotency_key=idempotency_key,
                    actor_role=str(role.value if isinstance(role, UserRole) else role),
                    status="FAILED" if po.status != "denied" else "STOPPED",
                    checkpoint_stage="purchase_execution",
                    replenishment=rep,
                    procurement=plan,
                    purchase_order=po,
                    stop_reason=po.erp_receipt.message if po.erp_receipt else "control_plane_denied",
                )
                run.explanation = self.explainer.explain_run(run)
                self.runs[run_id] = run
                if idempotency_key:
                    self._run_by_idempotency_key[idempotency_key] = run_id
                return run

            # Confirmed directly -> track arrival
            arrival = self._track_arrival(po, sup.lead_time_days, as_of)
            run = SupplyChainRun(
                run_id=run_id,
                sku_key=sku_key,
                as_of=as_of,
                idempotency_key=idempotency_key,
                actor_role=str(role.value if isinstance(role, UserRole) else role),
                status="COMPLETED",
                checkpoint_stage="arrival_tracked",
                replenishment=rep,
                procurement=plan,
                purchase_order=po,
                arrival=arrival,
            )
            run.explanation = self.explainer.explain_run(run)
            self.runs[run_id] = run
            if idempotency_key:
                self._run_by_idempotency_key[idempotency_key] = run_id
            return run

    def resume_workflow(
        self,
        run_id: str,
        as_of: Optional[date] = None,
        role: UserRole | str = UserRole.PLANNER,
    ) -> SupplyChainRun:
        """FR-035 & FR-036: Resume a checkpointed run after approval (planner only!)."""
        assert_permission(role, "resume")
        with self._lock:
            run = self.runs[run_id]
            if run.status != "PENDING_APPROVAL" or run.purchase_order is None or run.procurement is None:
                return run

            po = run.purchase_order
            # If PO was already executed externally (e.g. from PO Execution tab), seamlessly reconcile workflow!
            if po.status != "confirmed":
                if po.approval_id:
                    ticket = self.control_plane.approvals.get(po.approval_id)
                    if ticket.state == ApprovalState.PENDING:
                        run.explanation = self.explainer.explain_run(run)
                        return run
                    if ticket.state == ApprovalState.REJECTED:
                        po.status = "rejected"
                        run.status = "REJECTED"
                        run.checkpoint_stage = "approval_rejected"
                        run.stop_reason = ticket.rejection_reason
                        run.explanation = self.explainer.explain_run(run)
                        return run

                # Approved -> write ERP and track arrival
                self.execute_approved_po(po.po_id, actor=str(role.value if isinstance(role, UserRole) else role))
                if po.status != "confirmed":
                    run.status = "FAILED"
                    run.checkpoint_stage = "erp_rejected"
                    run.stop_reason = po.erp_receipt.message if po.erp_receipt else "erp_write_failed"
                    run.explanation = self.explainer.explain_run(run)
                    return run

            lead_days = run.procurement.recommended_supplier.lead_time_days if run.procurement.recommended_supplier else 7
            check_date = as_of or run.as_of
            run.arrival = self._track_arrival(po, lead_days, check_date)
            run.status = "COMPLETED"
            run.checkpoint_stage = "arrival_tracked"
            run.explanation = self.explainer.explain_run(run)
            return run

    def list_arrivals(self, as_of: date) -> list[dict[str, Any]]:
        """FR-037: Evaluate arrival status (scheduled vs arrived) at observation date as_of for all confirmed local POs."""
        records: list[dict[str, Any]] = []
        seen_po: set[str] = set()
        for po in reversed(list(self.purchase_orders.values())):
            if po.status != "confirmed":
                continue
            po_num = po.erp_receipt.po_number if po.erp_receipt and po.erp_receipt.po_number else po.po_id
            if po_num in seen_po:
                continue
            seen_po.add(po_num)
            # Lookup supplier lead time from store if available, else rule lead_time_days, else 10
            lead_days = 10
            for sup in self.store.list_suppliers(po.sku_key):
                if sup.supplier_id == po.supplier_id:
                    lead_days = sup.lead_time_days
                    break
            else:
                rule = self.store.get_rule(po.sku_key)
                if rule is not None:
                    lead_days = rule.lead_time_days
            track = self._track_arrival(po, lead_days, as_of)
            records.append(
                {
                    **track.to_dict(),
                    "qty": po.qty,
                    "total": float(po.total),
                }
            )
        return records

    @staticmethod
    def _track_arrival(po: PurchaseOrder, lead_time_days: int, as_of: date) -> ArrivalTracking:
        order_dt = po.order_date or as_of
        eta = order_dt + timedelta(days=lead_time_days)
        status = "arrived" if as_of >= eta else "scheduled"
        return ArrivalTracking(
            po_number=po.erp_receipt.po_number if po.erp_receipt and po.erp_receipt.po_number else po.po_id,
            sku_key=po.sku_key,
            supplier_id=po.supplier_id,
            order_date=order_dt,
            lead_time_days=lead_time_days,
            eta=eta,
            as_of=as_of,
            status=status,
        )
