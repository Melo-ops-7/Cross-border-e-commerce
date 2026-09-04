from __future__ import annotations

import json
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from ecom_agent.api.app import PlatformContainer, create_app
from ecom_agent.contexts.product_research.application.orchestrator import ResearchOrchestrator
from ecom_agent.contexts.service_compliance.domain.knowledge import verify_citation_entailment
from ecom_agent.contexts.supply_chain.application.orchestrator import SupplyChainOrchestrator
from ecom_agent.contexts.supply_chain.infrastructure.repositories import MockERPAdapter
from ecom_agent.shared.live_data import LingxingLiveDataBridge


class FakeLiveERPClient:
    """Deterministic stub for LingxingERPClient.fetch_live_batch."""

    def __init__(self, handler: Any) -> None:
        self._handler = handler

    def fetch_live_batch(self, requests_list: list[tuple[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for idx, (path, params) in enumerate(requests_list):
            out[f"{path}|{idx}"] = self._handler(path, params)
        return out


class DummyLLM:
    is_configured = False

    def complete(self, system_prompt: str, user_prompt: str, temperature: float = 0.2, fallback_text: str = "") -> tuple[str, str]:
        return fallback_text, "offline_template"


def _ok_payload(items: list[dict[str, Any]], total: int | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {"items": items, "total": len(items) if total is None else total}
    if extra:
        data.update(extra)
    return {"mode": "live_erp", "status_code": 200, "data": data}


# =============================================================================
# P0-1 & P0-2: Supply Chain ERP adapter budget, carton=0, missing sales, quotes, inbound
# =============================================================================
def test_p0_1_and_p0_2_supply_chain_erp_budget_carton_missing_sales_and_no_fake_quotes() -> None:
    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/replenishment":
            return _ok_payload(
                [
                    {
                        "recommendation_no": "REC-BUDGET",
                        "sku": "ERP-SKU-OVERBUDGET",
                        "store_name": "US Store",
                        "daily_sales": 20,  # 20 * (20 + 8) = 560 * 50 = 28,000 CNY > 10,000 default budget
                        "local_available": 0,
                        "fba_available": 0,
                        "inbound": 100,  # unverified aggregate inbound -> confirmed=False
                        "lead_days": 20,
                        "safety_days": 8,
                        "suggested_qty": 560,
                    },
                    {
                        "recommendation_no": "REC-CARTON0",
                        "sku": "ERP-SKU-CARTON0",
                        "store_name": "US Store",
                        "daily_sales": 5,
                        "local_available": 0,
                        "fba_available": 0,
                        "inbound": 0,
                        "lead_days": 10,
                        "safety_days": 5,
                        "suggested_qty": 75,
                    },
                    {
                        "recommendation_no": "REC-NOSALES",
                        "sku": "ERP-SKU-NOSALES",
                        "store_name": "US Store",
                        "daily_sales": None,
                        "local_available": 10,
                        "fba_available": 0,
                        "inbound": 0,
                        "lead_days": 10,
                        "safety_days": 5,
                        "suggested_qty": None,
                    },
                ]
            )
        if path == "/api/v1/products":
            return _ok_payload(
                [
                    {"sku": "ERP-SKU-OVERBUDGET", "name": "高货值商品", "default_carton_qty": 10, "default_moq": 10, "purchase_cost": 50},
                    {"sku": "ERP-SKU-CARTON0", "name": "零箱规商品", "default_carton_qty": 0, "default_moq": 10, "purchase_cost": 20},
                    {"sku": "ERP-SKU-NOSALES", "name": "缺销量商品", "default_carton_qty": 12, "default_moq": 10, "purchase_cost": 20},
                ]
            )
        if path == "/api/v1/suppliers":
            return _ok_payload([{"supplier_code": "LX-SUP-1", "name": "真实领星工厂", "status_text": "启用", "level": "A"}])
        if path == "/api/v1/supplier-quotes":
            # Intentionally return NO quotes for these 3 SKUs to verify zero fabricated 95%/100%/108% quotes
            return _ok_payload([])
        return {"mode": "live_erp", "status_code": 404, "data": {}}

    orch = SupplyChainOrchestrator()
    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(handler), llm=DummyLLM())
    live = bridge.sync_into_supply_chain(orch)
    assert live["connected"] is True

    # P0-1: default budget MUST be 10,000 CNY (NOT 500,000), cargo 28,000 CNY -> budget_conflict
    rule_budget = orch.store.get_rule("ERP-SKU-OVERBUDGET")
    assert rule_budget is not None
    assert rule_budget.budget == Decimal("10000")
    dec_budget = orch.run_replenishment("ERP-SKU-OVERBUDGET", as_of=date(2026, 9, 16), idempotency_key="p0-1-budget")
    assert dec_budget.status == "stop"
    assert dec_budget.stop_reason == "budget_conflict"

    # Unverified aggregate inbound must be confirmed=False (excluded from effective in-transit)
    ships = orch.store.get_in_transit("ERP-SKU-OVERBUDGET", as_of=date(2026, 9, 16))
    assert len(ships) == 1 and ships[0].confirmed is False

    # P0-2a: carton == 0 MUST stop with invalid_carton (NEVER silently coerced to 1)
    dec_carton = orch.run_replenishment("ERP-SKU-CARTON0", as_of=date(2026, 9, 16), idempotency_key="p0-2-carton")
    assert dec_carton.status == "stop"
    assert dec_carton.stop_reason == "invalid_carton"

    # P0-2b: daily_sales == None MUST stop with missing_sales (NEVER filled with 0)
    dec_sales = orch.run_replenishment("ERP-SKU-NOSALES", as_of=date(2026, 9, 16), idempotency_key="p0-2-sales")
    assert dec_sales.status == "stop"
    assert dec_sales.stop_reason == "missing_sales"

    # No synthetic 95%/100%/108% fallback supplier quotes
    assert orch.store.list_suppliers("ERP-SKU-OVERBUDGET") == []
    proc = orch.run_procurement_plan("ERP-SKU-OVERBUDGET", required_qty=100)
    assert proc.status == "stop"
    assert proc.stop_reason == "no_compliant_supplier"


# =============================================================================
# P0-3 & P0-4 & Supply Chain Idempotency / Unknown SKU
# =============================================================================
def test_p0_3_workflow_resume_succeeds_after_po_page_execution() -> None:
    app = create_app()
    client = TestClient(app)

    # 1. Start workflow (enters PENDING_APPROVAL)
    run_res = client.post(
        "/api/supply-chain/workflow/run",
        json={"sku_key": "store-A_T恤_白_M", "as_of": "2026-09-16", "idempotency_key": "wf-p03-1", "role": "planner"},
    )
    assert run_res.status_code == 200
    run_data = run_res.json()
    assert run_data["status"] == "PENDING_APPROVAL"
    run_id = run_data["run_id"]
    po_id = run_data["purchase_order"]["po_id"]
    apr_id = run_data["purchase_order"]["approval_id"]

    # 2. Approve ticket with all required approvers
    cp_before = client.get("/api/control-plane/state").json()
    ticket = next(t for t in cp_before["approvals"] if t["approval_id"] == apr_id)
    for approver in ticket["required_approvers"]:
        apr_res = client.post(
            f"/api/control-plane/approvals/{apr_id}/action",
            json={"action": "approve", "approver": approver},
        )
        assert apr_res.status_code == 200
    assert apr_res.json()["state"] == "APPROVED"

    # 3. Execute PO on PO Execution page FIRST
    exec_res = client.post(
        f"/api/supply-chain/po/{po_id}/execute",
        json={"actor": "计划员", "role": "planner"},
    )
    assert exec_res.status_code == 200
    assert exec_res.json()["status"] == "confirmed"

    # 4. Return to Workflow page and click Resume -> MUST return 200 COMPLETED (NOT HTTP 500!)
    resume_res = client.post(
        f"/api/supply-chain/workflow/{run_id}/resume",
        json={"role": "planner", "as_of": "2026-09-16"},
    )
    assert resume_res.status_code == 200
    resumed = resume_res.json()
    assert resumed["status"] == "COMPLETED"
    assert resumed["arrival"] is not None
    assert resumed["purchase_order"]["status"] == "confirmed"


def test_p0_4_erp_rejection_keeps_approval_approved_not_executed() -> None:
    app = create_app()
    client = TestClient(app)

    # Create valid PO with compliant supplier SUP-B, approve it, then simulate ERP rejecting supplier at write-time
    po_res = client.post(
        "/api/supply-chain/po/create",
        json={
            "sku_key": "store-A_T恤_白_M",
            "supplier_id": "SUP-B",
            "qty": 120,
            "unit_price": 11,
            "idempotency_key": "po-p04-reject",
            "order_date": "2026-09-16",
            "actor": "计划员",
            "role": "planner",
        },
    )
    assert po_res.status_code == 200
    po = po_res.json()
    assert po["status"] == "pending_approval"
    po_id = po["po_id"]
    apr_id = po["approval_id"]

    # Approve ticket with all required approvers
    cp_before = client.get("/api/control-plane/state").json()
    ticket_before = next(t for t in cp_before["approvals"] if t["approval_id"] == apr_id)
    for approver in ticket_before["required_approvers"]:
        apr_res = client.post(
            f"/api/control-plane/approvals/{apr_id}/action",
            json={"action": "approve", "approver": approver},
        )
        assert apr_res.status_code == 200
    assert apr_res.json()["state"] == "APPROVED"

    # Simulate ERP master removing SUP-B right before ERP write -> ERP rejects!
    app.state.container.supply_chain.erp.supplier_master.discard("SUP-B")

    # Execute PO -> ERP rejects supplier
    exec_res = client.post(
        f"/api/supply-chain/po/{po_id}/execute",
        json={"actor": "计划员", "role": "planner"},
    )
    assert exec_res.status_code == 200
    exec_po = exec_res.json()
    assert exec_po["status"] == "rejected"
    assert exec_po["erp_receipt"]["status"] == "rejected"

    # Approval ticket MUST remain APPROVED, NEVER EXECUTED!
    cp_state = client.get("/api/control-plane/state").json()
    ticket = next(t for t in cp_state["approvals"] if t["approval_id"] == apr_id)
    assert ticket["state"] == "APPROVED"


def test_supply_chain_workflow_po_erp_idempotency_and_unknown_sku() -> None:
    orch = SupplyChainOrchestrator()

    # Unknown SKU MUST NOT fall back to SUP-B
    unknown_proc = orch.run_procurement_plan("SKU-NON-EXISTENT-999", required_qty=100)
    assert unknown_proc.status == "stop"
    assert unknown_proc.stop_reason == "no_compliant_supplier"
    assert unknown_proc.recommended_supplier is None

    # Repeated workflow with same idempotency_key returns same run & single approval ticket
    r1 = orch.run_workflow("store-A_T恤_白_M", as_of=date(2026, 9, 16), idempotency_key="wf-idem-001", role="planner")
    r2 = orch.run_workflow("store-A_T恤_白_M", as_of=date(2026, 9, 16), idempotency_key="wf-idem-001", role="planner")
    assert r1.run_id == r2.run_id
    assert r1.purchase_order is not None and r2.purchase_order is not None
    assert r1.purchase_order.approval_id == r2.purchase_order.approval_id
    assert len(orch.control_plane.approvals.list_tickets()) == 1

    # MockERPAdapter: same idempotency key with changed qty 240 -> 480 MUST reject!
    erp = MockERPAdapter()
    ok1 = erp.create_purchase_order("SKU-1", "SUP-B", 240, Decimal("11"), "erp-idem-conflict")
    assert ok1.status == "confirmed"
    replay = erp.create_purchase_order("SKU-1", "SUP-B", 240, Decimal("11"), "erp-idem-conflict")
    assert replay.status == "confirmed" and replay.idempotent_replay is True and replay.po_number == ok1.po_number
    conflict = erp.create_purchase_order("SKU-1", "SUP-B", 480, Decimal("11"), "erp-idem-conflict")
    assert conflict.status == "rejected"
    assert "冲突" in conflict.message

    # create_purchase_order: same idempotency_key with changed qty MUST reject without creating new approval
    po1 = orch.create_purchase_order("store-A_T恤_白_M", "SUP-B", 240, Decimal("11"), "po-idem-diff", date(2026, 9, 16))
    po_cnt_before = len(orch.control_plane.approvals.list_tickets())
    po2 = orch.create_purchase_order("store-A_T恤_白_M", "SUP-B", 480, Decimal("11"), "po-idem-diff", date(2026, 9, 16))
    assert po1.status == "pending_approval"
    assert po2.status == "rejected"
    assert len(orch.control_plane.approvals.list_tickets()) == po_cnt_before


# =============================================================================
# P0-5: Profit bridge blocks missing fee / cogs and unmatched SKU queries
# =============================================================================
def test_p0_5_live_profit_bridge_blocks_missing_costs_and_unmatched_sku() -> None:
    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/sales-orders":
            return _ok_payload(
                [
                    {
                        "order_sn": "SO-MISSING-ECON",
                        "order_time": "2025-12-10T10:00:00Z",
                        "currency": "USD",
                        "amount": 100.0,
                        "status_text": "已完成",
                        "payment_status": "已支付",
                        "item_list": [{"sku": "SKU-TEST-1", "quantity": 1}],
                        "economics": {
                            "gross_cents": 10000,
                            "fee_cents": None,
                            "refund_cents": 0,
                            "cogs_cny_cents": None,
                            "fx_cny_per_usd": 7.2,
                        },
                    }
                ]
            )
        return {"mode": "live_erp", "status_code": 404, "data": {}}

    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(handler), llm=DummyLLM())

    # 1. Missing fee_cents & cogs_cny_cents MUST be blocked (NEVER $100 profit / 100% margin)
    res = bridge.live_sku_profit_bridge(sku="SKU-TEST-1", date_from="2025-12-01", date_to="2025-12-31")
    assert res["connected"] is True
    assert res["valid_order_count"] == 0
    assert res["missing_economics_count"] == 1
    assert res["summary"]["contribution_profit"] == 0.0
    assert res["summary"]["contribution_rate_pct"] is None

    # 2. Unmatched SKU query MUST NOT silently count unrelated orders returned by API
    res_unmatched = bridge.live_sku_profit_bridge(sku="SKU-DOES-NOT-MATCH", date_from="2025-12-01", date_to="2025-12-31")
    assert res_unmatched["sampled_orders"] == 0
    assert res_unmatched["valid_order_count"] == 0
    assert res_unmatched["missing_economics_count"] == 0


# =============================================================================
# P0-6: Reconciliation 4-key matching (currency, period), null due_amount, multi-AR
# =============================================================================
def test_p0_6_live_reconcile_currency_period_null_due_and_multi_ar() -> None:
    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/sales-orders":
            return _ok_payload(
                [
                    {
                        "order_sn": "SO-USD-EUR",
                        "order_time": "2025-12-10T10:00:00Z",
                        "currency": "USD",
                        "status_text": "已完成",
                        "payment_status": "已支付",
                        "economics": {"gross_cents": 10000, "fee_cents": 1500, "refund_cents": 0},
                    },
                    {
                        "order_sn": "SO-PERIOD-DIFF",
                        "order_time": "2025-12-10T10:00:00Z",
                        "currency": "USD",
                        "status_text": "已完成",
                        "payment_status": "已支付",
                        "economics": {"gross_cents": 10000, "fee_cents": 1500, "refund_cents": 0},
                    },
                    {
                        "order_sn": "SO-NULL-DUE",
                        "order_time": "2025-12-11T10:00:00Z",
                        "currency": "USD",
                        "status_text": "已完成",
                        "payment_status": "已支付",
                        "economics": {"gross_cents": 5000, "fee_cents": 500, "refund_cents": 0},
                    },
                    {
                        "order_sn": "SO-MULTI-AR",
                        "order_time": "2025-12-12T10:00:00Z",
                        "currency": "USD",
                        "status_text": "已完成",
                        "payment_status": "已支付",
                        "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0},
                    },
                ]
            )
        if path == "/api/v1/accounts-receivable":
            sn = params.get("order_sn")
            if sn == "SO-USD-EUR":
                return _ok_payload(
                    [
                        {
                            "ar_id": "AR-1",
                            "order_sn": "SO-USD-EUR",
                            "due_amount": 100.0,
                            "currency": "EUR",  # Mismatched currency!
                            "period": "2025-12",
                            "recorded_paid": 100.0,
                            "balance": 0.0,
                            "evidence_status": "verified",
                        }
                    ]
                )
            if sn == "SO-PERIOD-DIFF":
                return _ok_payload(
                    [
                        {
                            "ar_id": "AR-1B",
                            "order_sn": "SO-PERIOD-DIFF",
                            "due_amount": 100.0,
                            "currency": "USD",
                            "period": "2025-11",  # Mismatched period!
                            "recorded_paid": 100.0,
                            "balance": 0.0,
                            "evidence_status": "verified",
                        }
                    ]
                )
            if sn == "SO-NULL-DUE":
                return _ok_payload(
                    [
                        {
                            "ar_id": "AR-2",
                            "order_sn": "SO-NULL-DUE",
                            "due_amount": None,  # Null due_amount -> MUST NOT throw TypeError / HTTP 500!
                            "currency": "USD",
                            "period": "2025-12",
                            "recorded_paid": None,
                            "balance": None,
                            "evidence_status": "legacy_unverified",
                        }
                    ]
                )
            if sn == "SO-MULTI-AR":
                return _ok_payload(
                    [
                        {
                            "ar_id": "AR-3A",
                            "order_sn": "SO-MULTI-AR",
                            "due_amount": 50.0,
                            "currency": "USD",
                            "period": "2025-12",
                            "recorded_paid": 50.0,
                            "balance": 0.0,
                            "evidence_status": "verified",
                        },
                        {
                            "ar_id": "AR-3B",
                            "order_sn": "SO-MULTI-AR",
                            "due_amount": 50.0,
                            "currency": "USD",
                            "period": "2025-12",
                            "recorded_paid": 50.0,
                            "balance": 0.0,
                            "evidence_status": "verified",
                        },
                    ]
                )
        return _ok_payload([])

    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(handler), llm=DummyLLM())
    res = bridge.live_settlement_reconcile(sku="ANY", date_from="2025-12-01", date_to="2025-12-31")
    assert res["connected"] is True
    by_sn = {r["order_sn"]: r for r in res["main_rows"]}

    # 1. Currency mismatch AND period mismatch MUST NEVER be confirmed
    assert by_sn["SO-USD-EUR"]["category"] == "hypothesis"
    assert "币种" in by_sn["SO-USD-EUR"]["finding"]
    assert by_sn["SO-PERIOD-DIFF"]["category"] == "hypothesis"
    assert "账期" in by_sn["SO-PERIOD-DIFF"]["finding"]

    # 2. Null due_amount MUST NOT raise TypeError/500 and MUST stay hypothesis
    assert by_sn["SO-NULL-DUE"]["diff"] is None
    assert by_sn["SO-NULL-DUE"]["actual_due"] is None
    assert by_sn["SO-NULL-DUE"]["category"] == "hypothesis"

    # 3. Multi-AR row expansion MUST NEVER be confirmed from ar0
    assert len(res["row_expansion"]) == 1
    assert by_sn["SO-MULTI-AR"]["category"] == "hypothesis"
    assert "行膨胀" in by_sn["SO-MULTI-AR"]["finding"]


# =============================================================================
# P0-7: Service safety escalation on ERP orders, fire variants, expired rules, citation entailment
# =============================================================================
def test_p0_7_service_safety_escalation_erp_order_expired_rules_and_entailment() -> None:
    app = create_app()
    container: PlatformContainer = app.state.container

    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/sales-orders":
            return _ok_payload(
                [
                    {
                        "order_sn": "SO-ERP-3C-001",
                        "store_name": "DE Berlin Store",
                        "currency": "EUR",
                        "amount": 49.99,
                        "order_time": "2026-09-01T08:00:00Z",
                        "delivered_at": None,
                        "status_text": "已发货",
                        "item_list": [{"sku": "MISC-9001", "product_name": "日用百货", "quantity": 2}],
                    }
                ]
            )
        return _ok_payload([])

    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(handler), llm=DummyLLM())
    svc = container._live_service
    bridge.sync_into_service(svc)

    # Check ERP order facts were NOT blindly hardcoded to US / qty=1 / delivered=order_date
    synced = svc.orders_fact_store["SO-ERP-3C-001"]
    assert synced["site"] == "EU"
    assert synced["category"] == "general"
    assert synced["qty"] == 2
    assert synced["delivered_date"] != synced["order_date"]

    # Safety escalation MUST trigger on ERP orders & fire/English variants
    for msg in ("充电器发热冒烟了", "充电器着火了", "It caught fire while charging"):
        out = svc.generate_service_draft(
            order_no="SO-ERP-3C-001",
            customer_message=msg,
            as_of="2026-09-16",
            api_key="cs-agent-demo-key",
        )
        assert out["status"] == "safety_escalation", f"Expected safety_escalation for: {msg}"

    # Expired rules on 2028-09-16 MUST escalate to human, NEVER generate "30天内可退货"
    expired_out = svc.generate_service_draft(
        order_no="ORD-2026-8801",
        customer_message="这件衣服想退货，怎么办理？",
        as_of="2028-09-16",
        api_key="cs-agent-demo-key",
    )
    assert expired_out["status"] == "escalate_human"
    assert expired_out["draft_text"] == ""
    assert "30" not in expired_out["draft_text"]

    # Citation entailment rejects unsupported numeric day claims & unrelated text
    rule_chunks = svc.retriever.chunks
    policy_chunk = next(c for c in rule_chunks if c.topic == "us_return_policy" and c.region == "US")
    hit_dict = policy_chunk.to_hit(1.0, "hybrid")
    ent_bad_days = verify_citation_entailment("本店铺支持90天内无理由退货。", policy_chunk.source, policy_chunk.section, [hit_dict])
    assert ent_bad_days["supported"] is False
    ent_unrelated = verify_citation_entailment("今天天气真好，适合户外露营。", policy_chunk.source, policy_chunk.section, [hit_dict])
    assert ent_unrelated["supported"] is False


# =============================================================================
# P0-8: Ads live aggregation separates currency and attribution window
# =============================================================================
def test_p0_8_ads_live_campaign_aggregation_never_mixes_currency_or_window() -> None:
    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/ad-report":
            return _ok_payload([], extra={"metrics": []})
        if path == "/api/v1/ad-traffic":
            return _ok_payload(
                [
                    {
                        "campaign_id": 7001,
                        "campaign_name": "CrossBorder Camp",
                        "keyword_text": "shirt",
                        "currency": "USD",
                        "attribution_window_days": 7,
                        "impressions": 1000,
                        "clicks": 100,
                        "attributed_orders": 10,
                        "spend_cents": 1000,          # $10
                        "attributed_sales_cents": 10000,  # $100 -> ACOS 10%
                    },
                    {
                        "campaign_id": 7001,
                        "campaign_name": "CrossBorder Camp",
                        "keyword_text": "shirt cn",
                        "currency": "CNY",
                        "attribution_window_days": 14,
                        "impressions": 1000,
                        "clicks": 100,
                        "attributed_orders": 10,
                        "spend_cents": 9000,          # ¥90
                        "attributed_sales_cents": 10000,  # ¥100 -> ACOS 90%
                    },
                ]
            )
        if path == "/api/v1/replenishment":
            return _ok_payload([])
        return _ok_payload([])

    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(handler), llm=DummyLLM())
    res = bridge.ads_live_data(limit=20)
    assert res["connected"] is True
    camps = res["live_campaigns"]
    assert len(camps) == 2
    acos_by_key = {c["group_key"]: c["acos_pct"] for c in camps}
    assert acos_by_key == {"USD · 7d": 10.0, "CNY · 14d": 90.0}


# =============================================================================
# Product Research: insufficient evidence defers decision + 6h frontend cache TTL
# =============================================================================
def test_product_research_insufficient_evidence_defers_decision() -> None:
    agent = ResearchOrchestrator()
    res = agent.run_pipeline(
        "宠物饮水机",
        "US",
        params={"simulate_source_failure": True, "live_crawl": False, "bypass_cache": True},
    )
    score = res["stage_outputs"]["score"]
    assert score["insufficient_evidence"] is True
    assert score["recommendation"] == "defer"
    assert score["grade"] == "D"
    assert "证据不足，暂缓决策" in score["advice"]


def test_frontend_research_no_cache_and_always_full_pipeline() -> None:
    js_path = Path(__file__).resolve().parents[1] / "frontend" / "js" / "views_research.js"
    src = js_path.read_text(encoding="utf-8")
    # User explicitly removed cache UI controls and non-full-pipeline scenario buttons
    assert "res-cache-badge" not in src
    assert "btn-clear-cache" not in src
    assert "res-recent-bar" not in src
    assert "sessionStorage" not in src
    assert "quick-q" not in src
    assert "force_full_pipeline: true" in src
    assert "bypass_cache: true" in src


# =============================================================================
# API Configuration, Demo/Live Isolation, and Strict Date Validation (422 vs 500)
# =============================================================================
def test_api_live_isolation_config_and_invalid_date_returns_422(monkeypatch: Any) -> None:
    monkeypatch.setenv("ERP_LIVE_ENABLED", "false")
    container = PlatformContainer()
    assert container.live_erp_mode is False

    # Mutate live repositories only, then verify demo mode does NOT leak them
    container._live_supply_chain.store.rules["LIVE-ONLY-SKU"] = container._demo_supply_chain.store.rules["TEE-RD-S"]
    assert container.supply_chain.store.get_rule("LIVE-ONLY-SKU") is None

    container.live_erp_mode = True
    assert container.supply_chain.store.get_rule("LIVE-ONLY-SKU") is not None

    container.live_erp_mode = False
    assert container.supply_chain.store.get_rule("LIVE-ONLY-SKU") is None

    # Invalid calendar dates MUST return HTTP 422 (NOT HTTP 500)
    app = create_app(live_erp_default=False)
    client = TestClient(app)

    r1 = client.post(
        "/api/supply-chain/replenishment",
        json={"sku_key": "TEE-RD-S", "as_of": "2026-02-30", "idempotency_key": "bad-dt-1"},
    )
    assert r1.status_code == 422

    r2 = client.post(
        "/api/service/draft",
        json={"order_no": "ORD-2026-8801", "customer_message": "退货", "as_of": "2026-02-30"},
    )
    assert r2.status_code == 422

    r3 = client.get("/api/supply-chain/arrivals?as_of=2026-02-30")
    assert r3.status_code == 422
