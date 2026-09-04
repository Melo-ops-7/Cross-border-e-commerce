from __future__ import annotations

from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import subprocess
from typing import Any

from fastapi.testclient import TestClient

from ecom_agent.api.app import create_app
from ecom_agent.control_plane import AutonomyLevel
from ecom_agent.contexts.supply_chain.application.orchestrator import SupplyChainOrchestrator
from ecom_agent.contexts.supply_chain.domain.models import (
    InventorySnapshot,
    ReplenishmentRule,
    SalesWindow,
    Supplier,
)
from ecom_agent.contexts.supply_chain.infrastructure.repositories import InMemorySupplyChainStore, MockERPAdapter
from ecom_agent.shared.live_data import LingxingLiveDataBridge


class FakeLiveERPClient:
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


def _ok_payload(items: list[dict[str, Any]], total: int | None = None) -> dict[str, Any]:
    return {"mode": "live_erp", "status_code": 200, "data": {"items": items, "total": len(items) if total is None else total}}


# =============================================================================
# Review 3 P0-1: Strict cross-entrypoint budget stop parity (original SRS FR-020 & 9.2.3)
# =============================================================================
def test_r3_p0_1_manual_po_strict_budget_stop_parity() -> None:
    app = create_app(live_erp_default=False)
    client = TestClient(app)
    orch = app.state.container.supply_chain

    # Register a SKU with budget=10,000 CNY, valid supplier price=100, qty=280 -> cargo=28,000 CNY
    sku = "BUD-PARITY-SKU"
    orch.store.sales[sku] = [SalesWindow(30, 300, 0, False)]  # 10/day
    orch.store.inventory[sku] = InventorySnapshot(sku, on_hand=0, fba=0)
    orch.store.shipments[sku] = []
    orch.store.rules[sku] = ReplenishmentRule(sku, 21, 7, moq=10, carton=10, unit_cost=Decimal("100"), budget=Decimal("10000"))
    orch.store.suppliers[sku] = [Supplier("SUP-B", "深圳快反智造厂", Decimal("100"), lead_time_days=7, moq=10, compliance="ok")]

    # 1. Replenishment stops (FR-020)
    rep = orch.run_replenishment(sku, date(2026, 9, 16), "p01-rep")
    assert rep.status == "stop" and rep.stop_reason == "budget_conflict"

    # 2. Automatic workflow stops (FR-020 / 9.2.3)
    wf = orch.run_workflow(sku, date(2026, 9, 16), "p01-wf", role="planner")
    assert wf.status == "STOPPED" and wf.stop_reason == "budget_conflict"

    # 3. Manual PO creation MUST ALSO stop strictly (0 approvals created, 0 ERP orders!)
    r_block = client.post(
        "/api/supply-chain/po/create",
        json={"sku_key": sku, "supplier_id": "SUP-B", "qty": 280, "unit_price": 100, "idempotency_key": "p01-man-1", "role": "planner"},
    )
    assert r_block.status_code == 200
    assert r_block.json()["status"] == "rejected"
    assert "budget_conflict" in r_block.json()["erp_receipt"]["message"]
    assert len(orch.control_plane.approvals.list_tickets()) == 0

    # 4. Even under AUTO autonomy or if a caller sends legacy extra budget_override=True fields,
    #    over-budget PO MUST STILL strictly stop per original SRS FR-020 & 9.2.3!
    orch.control_plane.set_autonomy(AutonomyLevel.AUTO)
    r_auto_block = client.post(
        "/api/supply-chain/po/create",
        json={
            "sku_key": sku,
            "supplier_id": "SUP-B",
            "qty": 280,
            "unit_price": 100,
            "idempotency_key": "p01-man-2",
            "role": "planner",
            "budget_override": True,
            "budget_override_reason": "尝试绕过原需求超预算停止规则",
        },
    )
    assert r_auto_block.status_code == 200
    assert r_auto_block.json()["status"] == "rejected"
    assert "budget_conflict" in r_auto_block.json()["erp_receipt"]["message"]
    assert len(orch.control_plane.approvals.list_tickets()) == 0
    assert len(orch.erp.orders) == 0

    # 5. Within budget (100 * 100 = 10,000 <= 10,000) succeeds normally
    r_within = client.post(
        "/api/supply-chain/po/create",
        json={"sku_key": sku, "supplier_id": "SUP-B", "qty": 100, "unit_price": 100, "idempotency_key": "p01-man-ok", "role": "planner"},
    )
    assert r_within.status_code == 200
    assert r_within.json()["status"] == "pending_approval"


# =============================================================================
# Review 3 P0-2: Non-USD profit calculation (CNY native, EUR strict FX, missing currency blocked)
# =============================================================================
def test_r3_p0_2_non_usd_profit_cny_eur_and_missing_currency() -> None:
    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        q = params.get("q")
        if q == "CNY-LOSS-SKU":
            # CNY order: gross=100, fee=10, refund=0, cogs_cny=140, fx_cny_per_usd=7 -> MUST be -50 CNY (-50%), NEVER +70!
            return _ok_payload([
                {
                    "order_sn": "SO-CNY-LOSS",
                    "order_time": "2025-12-10T00:00:00Z",
                    "currency": "CNY",
                    "item_list": [{"sku": "CNY-LOSS-SKU", "quantity": 1}],
                    "economics": {
                        "gross_cents": 10000,
                        "fee_cents": 1000,
                        "refund_cents": 0,
                        "settlement_cents": 9000,
                        "cogs_cny_cents": 14000,
                        "fx_cny_per_usd": 7.0,
                    },
                }
            ])
        if q == "EUR-NO-FX-SKU":
            # EUR order with only USD fx -> MUST block in missing_fx_orders (NEVER divide EUR cost by USD rate!)
            return _ok_payload([
                {
                    "order_sn": "SO-EUR-NOFX",
                    "order_time": "2025-12-10T00:00:00Z",
                    "currency": "EUR",
                    "item_list": [{"sku": "EUR-NO-FX-SKU", "quantity": 1}],
                    "economics": {
                        "gross_cents": 10000,
                        "fee_cents": 1000,
                        "refund_cents": 0,
                        "settlement_cents": 9000,
                        "cogs_cny_cents": 16000,
                        "fx_cny_per_usd": 7.0,
                    },
                }
            ])
        if q == "EUR-WITH-FX-SKU":
            # EUR order with explicit fx_cny_per_eur=8.0 -> cogs_eur = 160 / 8 = 20 -> profit = 100 - 10 - 20 = 70 EUR
            return _ok_payload([
                {
                    "order_sn": "SO-EUR-OK",
                    "order_time": "2025-12-10T00:00:00Z",
                    "currency": "EUR",
                    "item_list": [{"sku": "EUR-WITH-FX-SKU", "quantity": 1}],
                    "economics": {
                        "gross_cents": 10000,
                        "fee_cents": 1000,
                        "refund_cents": 0,
                        "settlement_cents": 9000,
                        "cogs_cny_cents": 16000,
                        "fx_cny_per_eur": 8.0,
                    },
                }
            ])
        if q == "NO-CURR-SKU":
            # Missing currency -> MUST block (NEVER default to USD!)
            return _ok_payload([
                {
                    "order_sn": "SO-NOCURR",
                    "order_time": "2025-12-10T00:00:00Z",
                    "currency": None,
                    "item_list": [{"sku": "NO-CURR-SKU", "quantity": 1}],
                    "economics": {
                        "gross_cents": 10000,
                        "fee_cents": 1000,
                        "refund_cents": 0,
                        "settlement_cents": 9000,
                        "cogs_cny_cents": 7000,
                        "fx_cny_per_usd": 7.0,
                    },
                }
            ])
        return _ok_payload([])

    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(handler), llm=DummyLLM())

    # 1. CNY order exact math: -50 CNY (-50%)
    r_cny = bridge.live_sku_profit_bridge(sku="CNY-LOSS-SKU")
    assert r_cny["valid_order_count"] == 1
    assert r_cny["currency"] == "CNY"
    assert r_cny["summary"]["cogs_in_currency"] == 140.0
    assert r_cny["summary"]["contribution_profit"] == -50.0
    assert r_cny["summary"]["contribution_rate_pct"] == -50.0

    # 2. EUR order missing fx_cny_per_eur is blocked
    r_eur_block = bridge.live_sku_profit_bridge(sku="EUR-NO-FX-SKU")
    assert r_eur_block["valid_order_count"] == 0
    assert r_eur_block["missing_fx_count"] == 1
    assert r_eur_block["is_complete_period"] is False

    # 3. EUR order with explicit fx_cny_per_eur=8.0 succeeds accurately
    r_eur_ok = bridge.live_sku_profit_bridge(sku="EUR-WITH-FX-SKU")
    assert r_eur_ok["valid_order_count"] == 1
    assert r_eur_ok["currency"] == "EUR"
    assert r_eur_ok["summary"]["cogs_in_currency"] == 20.0
    assert r_eur_ok["summary"]["contribution_profit"] == 70.0

    # 4. Missing currency is blocked (NOT defaulted to USD)
    r_nocurr = bridge.live_sku_profit_bridge(sku="NO-CURR-SKU")
    assert r_nocurr["valid_order_count"] == 0
    assert r_nocurr["missing_economics_count"] == 1


# =============================================================================
# Review 3 P0-3: Replenishment stop / zero qty blocks frontend & backend procurement
# =============================================================================
def test_r3_p0_3_replenishment_stop_blocks_frontend_and_backend_procurement() -> None:
    app = create_app(live_erp_default=False)
    client = TestClient(app)

    # Backend rejects required_qty <= 0 with 422
    assert client.post("/api/supply-chain/procurement", json={"sku_key": "store-A_T恤_白_M", "required_qty": 0}).status_code == 422
    assert client.post("/api/supply-chain/procurement", json={"sku_key": "store-A_T恤_白_M", "required_qty": -10}).status_code == 422

    # Direct domain engine stops on required_qty <= 0
    plan0 = app.state.container.supply_chain.run_procurement_plan("store-A_T恤_白_M", 0)
    assert plan0.status == "stop" and plan0.stop_reason == "invalid_quantity"

    # Frontend JS check: clicking #btn-rep-to-proc under 0 qty, missing_sales stop, or budget_conflict stop MUST NOT pass 100 or 280!
    shared_js = Path(__file__).resolve().parents[1] / "frontend" / "js" / "supply_chain" / "shared.js"
    rep_js = Path(__file__).resolve().parents[1] / "frontend" / "js" / "supply_chain" / "tab_replenishment.js"
    script = f"""
const fs = require('fs');
const vm = require('vm');
const cases = [
  {{ name: 'zero_qty', decision: {{ outcome: {{ status: 'ok', stop_reason: null }}, calculation: {{ suggested_qty: 0 }} }}, explanation: '无需补货' }},
  {{ name: 'missing_sales', decision: {{ outcome: {{ status: 'stop', stop_reason: 'missing_sales' }}, calculation: null }}, explanation: '缺销量' }},
  {{ name: 'over_budget', decision: {{ outcome: {{ status: 'stop', stop_reason: 'budget_conflict' }}, calculation: {{ suggested_qty: 280 }} }}, explanation: '超预算' }},
];
(async () => {{
  const out = [];
  for (const c of cases) {{
    const listeners = {{}};
    const elems = {{}};
    function mkEl(id) {{
      if (!elems[id]) elems[id] = {{ id, value: 'TEE-RD-S', disabled: false, title: '', innerHTML: '', options: [], addEventListener: (ev, fn) => {{ listeners[id + ':' + ev] = fn; }} }};
      return elems[id];
    }}
    const sandbox = {{
      window: {{}},
      document: {{ getElementById: id => mkEl(id) }},
      EcomAPI: {{
        esc: s => String(s ?? ''),
        badge: (t) => String(t),
        toast: () => {{}},
        get: async (u) => u.includes('golden-suite') ? {{ passed: 8, total: 8, cases: [] }} : {{ connected: false }},
        post: async () => c,
      }},
      console, Date, Number, Math, Array, Object, String, Boolean, JSON,
    }};
    vm.runInNewContext(fs.readFileSync({json.dumps(str(shared_js))}, 'utf8'), sandbox);
    vm.runInNewContext(fs.readFileSync({json.dumps(str(rep_js))}, 'utf8'), sandbox);
    let switched = false;
    const ctx = {{
      todayStr: '2026-09-16',
      pendingContext: {{ procurement: null }},
      getActiveSub: () => 'replenishment',
      switchSubtab: () => {{ switched = true; }},
    }};
    const stage = {{ innerHTML: '' }};
    await sandbox.window.SupplyChainUI.renderReplenishmentTab(stage, ctx);
    listeners['btn-rep-to-proc:click']();
    out.push({{ name: c.name, disabled: elems['btn-rep-to-proc'].disabled, handoff: ctx.pendingContext.procurement, switched }});
  }}
  console.log(JSON.stringify(out));
}})();
"""
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    results = json.loads(proc.stdout.strip())
    for item in results:
        assert item["disabled"] is True, f"Button should be disabled for {item['name']}"
        assert item["handoff"] is None, f"Handoff should be null for {item['name']}, got {item['handoff']}"
        assert item["switched"] is False, f"Should not switch tab for {item['name']}"


# =============================================================================
# Review 3 P0-4: Supplier 503 fail-closed, mid-approval quote deletion, deleted SKU cleanup, MOQ check
# =============================================================================
def test_r3_p0_4_supplier_503_quote_deleted_deleted_sku_and_moq() -> None:
    state = {
        "sup_status": 503,
        "rep_items": [
            {"sku": "ERP-LIVE-1", "store_id": "S1", "daily_sales": 5, "local_available": 0, "fba_available": 0, "inbound": 0, "lead_days": 10, "safety_days": 4, "moq": 10}
        ],
        "quotes": [
            {"sku": "ERP-LIVE-1", "supplier_code": "SUP-1", "supplier_name": "真实厂1", "unit_price": 20.0, "lead_days": 7, "minimum_quantity": 50, "enabled": True, "status": "effective"},
            {"sku": "MOQ-500-SKU", "supplier_code": "SUP-1", "supplier_name": "真实厂1", "unit_price": 20.0, "lead_days": 7, "minimum_quantity": 500, "enabled": True, "status": "effective"},
        ],
    }

    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/replenishment":
            return _ok_payload(state["rep_items"])
        if path == "/api/v1/products":
            return _ok_payload([{"sku": "ERP-LIVE-1", "default_carton_qty": 10, "cost": 20.0}])
        if path == "/api/v1/suppliers":
            if state["sup_status"] != 200:
                return {"mode": "live_erp", "status_code": state["sup_status"], "error": "Service Unavailable (503)", "data": {}}
            return _ok_payload([{"supplier_code": "SUP-1", "name": "真实厂1", "status_text": "启用"}])
        if path == "/api/v1/supplier-quotes":
            return _ok_payload(state["quotes"])
        return _ok_payload([])

    orch = SupplyChainOrchestrator(store=InMemorySupplyChainStore(preload_defaults=False), erp=MockERPAdapter(valid_suppliers=set()))
    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(handler), llm=DummyLLM())

    # 1. Supplier master returns 503 while quotes return 200 -> MUST fail-closed (no recommendation, no PO!)
    bridge.sync_into_supply_chain(orch)
    assert orch.store.supplier_master_available is False
    plan_503 = orch.run_procurement_plan("S1::ERP-LIVE-1", 70)
    assert plan_503.status == "stop" and plan_503.stop_reason == "supplier_master_unavailable"
    po_503 = orch.create_purchase_order("S1::ERP-LIVE-1", "SUP-1", 70, Decimal("20"), "k-503")
    assert po_503.status == "rejected"
    assert len(orch.control_plane.approvals.list_tickets()) == 0

    # 2. Restore supplier master 200 -> MOQ 500 vs required qty 30 MUST stop procurement AND reject PO creation!
    state["sup_status"] = 200
    bridge.sync_into_supply_chain(orch)
    assert orch.store.supplier_master_available is True
    plan_moq = orch.run_procurement_plan("MOQ-500-SKU", 30)
    assert plan_moq.status == "stop" and plan_moq.stop_reason == "moq_not_met"
    po_moq = orch.create_purchase_order("MOQ-500-SKU", "SUP-1", 30, Decimal("20"), "k-moq-30")
    assert po_moq.status == "rejected" and "起订量" in po_moq.erp_receipt.message
    assert len(orch.control_plane.approvals.list_tickets()) == 0

    # 3. Create valid PO (qty=70 >= moq=50), approve it, THEN ERP deletes quote & re-syncs -> execution MUST reject!
    po_ok = orch.create_purchase_order("S1::ERP-LIVE-1", "SUP-1", 70, Decimal("20"), "k-mid-del")
    assert po_ok.status == "pending_approval" and po_ok.approval_id is not None
    orch.control_plane.approvals.approve_all(po_ok.approval_id)

    state["quotes"] = []
    bridge.sync_into_supply_chain(orch)
    exec_after_del = orch.execute_approved_po(po_ok.po_id, actor="planner")
    assert exec_after_del.status == "rejected"
    assert "执行前复核拦截" in exec_after_del.erp_receipt.message
    assert orch.control_plane.approvals.get(po_ok.approval_id).state.value == "APPROVED"

    # 4. ERP deletes replenishment record for ERP-LIVE-1 & re-syncs -> old SKU can NO LONGER calculate replenishment!
    state["rep_items"] = []
    bridge.sync_into_supply_chain(orch)
    rep_after_del = orch.run_replenishment("S1::ERP-LIVE-1", date(2026, 9, 16), "k-del-sku")
    assert rep_after_del.status == "stop"


# =============================================================================
# Review 3 P0-5: Service ZH/EN multilingual business conclusion consistency
# =============================================================================
def test_r3_p0_5_service_multilingual_zh_en_consistency() -> None:
    app = create_app(live_erp_default=False)
    svc = app.state.container._demo_service

    # Out-of-window tests: 113 days (2026-12-26) and 104 days (2026-12-17) after 2026-09-04 delivery
    for as_of_str, expected_days in (("2026-12-26", 113), ("2026-12-17", 104)):
        zh = svc.generate_service_draft("ORD-2026-8801", "这件衣服 M 码偏小，想退货", api_key="cs-agent-demo-key", target_language="zh", as_of=as_of_str)
        en = svc.generate_service_draft("ORD-2026-8801", "The M size runs small, I want a return", api_key="cs-agent-demo-key", target_language="en", as_of=as_of_str)
        assert zh["structured_decision"] == en["structured_decision"]
        assert zh["structured_decision"]["out_of_return_window"] is True
        assert zh["structured_decision"]["days_since_delivery"] == expected_days
        assert zh["structured_decision"]["policy_conclusion"] == "out_of_window_manual_review"
        assert "超出 30 天" in zh["draft_text"]
        assert "exceeds the standard 30-day return window" in en["draft_text"]
        assert "manual review" in en["draft_text"]
        assert "may submit a return request" not in en["draft_text"]

    # Within-window test: 12 days (2026-09-16)
    zh_in = svc.generate_service_draft("ORD-2026-8801", "这件衣服 M 码偏小，想退货", api_key="cs-agent-demo-key", target_language="zh", as_of="2026-09-16")
    en_in = svc.generate_service_draft("ORD-2026-8801", "The M size runs small, I want a return", api_key="cs-agent-demo-key", target_language="en", as_of="2026-09-16")
    assert zh_in["structured_decision"] == en_in["structured_decision"]
    assert en_in["structured_decision"]["out_of_return_window"] is False
    assert "within the eligible return window" in en_in["draft_text"]


# =============================================================================
# Review 3 P1-1 ~ P1-5: Symmetric 4-key reconcile, raw vs estimated settlement, consistency flag, 105-row ads filter, no ¥35 default
# =============================================================================
def test_r3_p1_reconcile_symmetry_settlement_identity_ads_105_and_no_35_default() -> None:
    # P1-1: Order missing transaction_type MUST stay hypothesis even if AR has all 4 keys!
    def rec_handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/sales-orders":
            return _ok_payload([
                {
                    "order_sn": "SO-ORD-NOTX",
                    "order_time": "2025-12-10T00:00:00Z",
                    "currency": "USD",
                    # transaction_type intentionally absent on order side!
                    "status_text": "已完成",
                    "payment_status": "已支付",
                    "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0},
                }
            ])
        if path == "/api/v1/accounts-receivable":
            return _ok_payload([
                {
                    "order_sn": "SO-ORD-NOTX",
                    "due_amount": 100.0,
                    "currency": "USD",
                    "period": "2025-12",
                    "transaction_type": "sale",
                    "recorded_paid": 100.0,
                    "balance": 0.0,
                    "evidence_status": "verified",
                }
            ])
        return _ok_payload([])

    rec = LingxingLiveDataBridge(erp=FakeLiveERPClient(rec_handler), llm=DummyLLM()).live_settlement_reconcile(sku="ANY")
    row_rec = rec["main_rows"][0]
    assert row_rec["category"] == "hypothesis"
    assert any("order.transaction_type" in k for k in row_rec["missing_match_keys"])

    # P1-2 & P1-3: Missing settlement_cents -> unverifiable (NOT passed); failed identity -> is_complete_period=False!
    def pb_handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        q = params.get("q")
        if q == "NO-SETTLE":
            return _ok_payload([
                {
                    "order_sn": "SO-NO-SET",
                    "order_time": "2025-12-10T00:00:00Z",
                    "currency": "USD",
                    "item_list": [{"sku": "NO-SETTLE", "quantity": 1}],
                    "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0, "settlement_cents": None, "cogs_cny_cents": 7000, "fx_cny_per_usd": 7.0},
                }
            ])
        if q == "BAD-IDENT":
            return _ok_payload([
                {
                    "order_sn": "SO-BAD-ID",
                    "order_time": "2025-12-10T00:00:00Z",
                    "currency": "USD",
                    "item_list": [{"sku": "BAD-IDENT", "quantity": 1}],
                    "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0, "settlement_cents": 8500, "cogs_cny_cents": 7000, "fx_cny_per_usd": 7.0},
                }
            ])
        return _ok_payload([])

    pb_bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(pb_handler), llm=DummyLLM())
    r_noset = pb_bridge.live_sku_profit_bridge(sku="NO-SETTLE")
    assert r_noset["identity_check"]["passed"] == 0
    assert r_noset["identity_check"]["unverifiable"] == 1
    assert r_noset["order_rows"][0]["settlement_source"] == "estimated"
    assert r_noset["consistency_verified"] is False
    assert r_noset["is_complete_period"] is False

    r_badid = pb_bridge.live_sku_profit_bridge(sku="BAD-IDENT")
    assert r_badid["identity_check"]["failed"] == 1
    assert r_badid["fetch_complete"] is True
    assert r_badid["calculation_complete"] is True
    assert r_badid["consistency_verified"] is False
    assert r_badid["is_complete_period"] is False
    assert "数据一致性异常" in r_badid["coverage_note"]

    # P1-4: 105-row ads dataset where rows 100..104 are CNY 14d -> multi-page scan finds ALL 5!
    all_105 = [
        {
            "campaign_id": 9001, "campaign_name": "BigCamp", "keyword_text": f"usd_kw_{i}",
            "currency": "USD", "attribution_window_days": 7,
            "impressions": 100, "clicks": 10, "attributed_orders": 1, "spend_cents": 100, "attributed_sales_cents": 1000,
        }
        for i in range(100)
    ] + [
        {
            "campaign_id": 9001, "campaign_name": "BigCamp", "keyword_text": f"cny_kw_{j}",
            "currency": "CNY", "attribution_window_days": 14,
            "impressions": 100, "clicks": 10, "attributed_orders": 1, "spend_cents": 500, "attributed_sales_cents": 1000,
        }
        for j in range(5)
    ]

    def ads_105_handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        off = int(params.get("offset") or 0)
        lim = int(params.get("limit") or 10)
        return _ok_payload(all_105[off : off + lim], total=len(all_105))

    ads_bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(ads_105_handler), llm=DummyLLM())
    res_cny = ads_bridge.ads_traffic_page(dimension="keywords", campaign_id=9001, currency="CNY", attribution_window_days=14)
    assert res_cny["total"] == 5
    assert len(res_cny["items"]) == 5
    assert res_cny["scan_truncated"] is False
    assert all(it["currency"] == "CNY" and it["attribution_window_days"] == 14 for it in res_cny["items"])

    # P1-5: Verify tab_execution.js no longer injects default unit price 35 when SKU cost is missing
    exec_js = (Path(__file__).resolve().parents[1] / "frontend" / "js" / "supply_chain" / "tab_execution.js").read_text(encoding="utf-8")
    assert "unit_cost || 35" not in exec_js
    assert "unit_cost ?? 35" not in exec_js
