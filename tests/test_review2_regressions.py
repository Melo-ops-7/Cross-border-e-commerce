from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
import sys
import threading
from typing import Any

from fastapi.testclient import TestClient

from ecom_agent.api.app import PlatformContainer, create_app
from ecom_agent.contexts.product_research.application.orchestrator import ResearchOrchestrator
from ecom_agent.contexts.product_research.domain.models import BaseResearchTool
from ecom_agent.contexts.product_research.infrastructure.crawlers import AmazonSearchCrawler, GoogleTrendsProvider
from ecom_agent.contexts.profit_reconciliation.domain.profit_bridge import FXQuote, calculate_profit_bridge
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


def _ok_payload(items: list[dict[str, Any]], total: int | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {"items": items, "total": len(items) if total is None else total}
    if extra:
        data.update(extra)
    return {"mode": "live_erp", "status_code": 200, "data": data}


# =============================================================================
# Review 2 P0-1: Quote ordering invariance & final supplier price budget recheck
# =============================================================================
def test_r2_p0_1_budget_order_independent_and_final_supplier_recheck() -> None:
    valid_quote = {
        "sku": "BUD-SKU-1",
        "supplier_code": "SUP-VALID",
        "supplier_name": "有效工厂",
        "unit_price": 100.0,
        "lead_days": 10,
        "minimum_quantity": 10,
        "enabled": True,
        "status": "effective",
    }
    expired_cheap_quote = {
        "sku": "BUD-SKU-1",
        "supplier_code": "SUP-EXPIRED",
        "supplier_name": "过期低价厂",
        "unit_price": 1.0,
        "lead_days": 10,
        "minimum_quantity": 10,
        "enabled": False,
        "status": "expired",
    }

    for quotes_order in ([valid_quote, expired_cheap_quote], [expired_cheap_quote, valid_quote]):
        def make_handler(q_list: list[dict[str, Any]]):
            def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
                if path == "/api/v1/replenishment":
                    return _ok_payload([
                        {
                            "sku": "BUD-SKU-1",
                            "store_name": "US-A",
                            "daily_sales": 10,
                            "local_available": 0,
                            "fba_available": 0,
                            "inbound": 0,
                            "lead_days": 21,
                            "safety_days": 7,  # target = 280 -> 280 * 100 = 28,000 > 10,000
                            "moq": 10,
                        }
                    ])
                if path == "/api/v1/products":
                    return _ok_payload([{"sku": "BUD-SKU-1", "name": "高价品", "default_carton_qty": 10, "cost": 1.0}])
                if path == "/api/v1/suppliers":
                    return _ok_payload([
                        {"supplier_code": "SUP-VALID", "name": "有效工厂", "status_text": "启用"},
                        {"supplier_code": "SUP-EXPIRED", "name": "过期低价厂", "status_text": "启用"},
                    ])
                if path == "/api/v1/supplier-quotes":
                    return _ok_payload(q_list)
                return _ok_payload([])
            return handler

        orch = SupplyChainOrchestrator(store=InMemorySupplyChainStore(preload_defaults=False), erp=MockERPAdapter(valid_suppliers=set()))
        bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(make_handler(quotes_order)), llm=DummyLLM())
        bridge.sync_into_supply_chain(orch)
        run = orch.run_workflow("US-A::BUD-SKU-1", as_of=date(2026, 9, 16), idempotency_key="wf-bud-order", role="planner")
        assert run.status == "STOPPED"
        assert run.stop_reason == "budget_conflict"
        assert run.purchase_order is None
        assert len(orch.control_plane.approvals.list_tickets()) == 0

    # Even if replenishment stage used an artificially low estimated unit_cost (¥1 -> ¥280 <= ¥10,000),
    # Step 2.5 MUST re-verify budget at the selected supplier's final price (¥100 -> ¥28,000 > ¥10,000)!
    direct_store = InMemorySupplyChainStore(preload_defaults=False)
    direct_store.sales["SKU-RECHECK"] = [SalesWindow(30, 300, 0, False)]  # 10/day
    direct_store.inventory["SKU-RECHECK"] = InventorySnapshot("SKU-RECHECK", on_hand=0, fba=0)
    direct_store.shipments["SKU-RECHECK"] = []
    direct_store.rules["SKU-RECHECK"] = ReplenishmentRule(
        sku_key="SKU-RECHECK", lead_time_days=21, safety_days=7, moq=10, carton=10, unit_cost=Decimal("1"), budget=Decimal("10000")
    )
    direct_store.suppliers["SKU-RECHECK"] = [
        Supplier("SUP-REAL", "实价供应商", Decimal("100"), lead_time_days=10, moq=10, compliance="ok")
    ]
    orch2 = SupplyChainOrchestrator(store=direct_store, erp=MockERPAdapter(valid_suppliers={"SUP-REAL"}))
    run2 = orch2.run_workflow("SKU-RECHECK", as_of=date(2026, 9, 16), idempotency_key="wf-recheck-1", role="planner")
    assert run2.status == "STOPPED"
    assert run2.checkpoint_stage == "budget_recheck"
    assert run2.stop_reason == "budget_conflict"
    assert run2.purchase_order is None
    assert len(orch2.control_plane.approvals.list_tickets()) == 0


# =============================================================================
# Review 2 P0-2: Atomic concurrency stress test (20 groups x 8 threads, aggressive switchinterval)
# =============================================================================
def test_r2_p0_2_concurrent_workflow_idempotency_stress_20x8() -> None:
    orch = SupplyChainOrchestrator()
    old_interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for grp in range(20):
            idem_key = f"stress-idem-{grp}"
            barrier = threading.Barrier(8)

            def _worker() -> str:
                barrier.wait()
                r = orch.run_workflow("store-A_T恤_白_M", as_of=date(2026, 9, 16), idempotency_key=idem_key, role="planner")
                return r.run_id

            with ThreadPoolExecutor(max_workers=8) as pool:
                run_ids = list(pool.map(lambda _: _worker(), range(8)))

            assert len(set(run_ids)) == 1, f"Group {grp} produced duplicate runs: {set(run_ids)}"

        assert len(orch.runs) == 20
        assert len(orch.purchase_orders) == 20
        assert len(orch.control_plane.approvals.list_tickets()) == 20
    finally:
        sys.setswitchinterval(old_interval)


# =============================================================================
# Review 2 P0-3: Multi-store same SKU isolation & live TEE-RD-S not shadowed by demo
# =============================================================================
def test_r2_p0_3_multi_store_same_sku_and_live_tee_rd_s() -> None:
    page_calls = {"count": 0}

    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/replenishment":
            if params.get("limit") == 10:
                page_calls["count"] += 1
                # Paginated call returns ONLY Store-Beta (needs 30)
                return _ok_payload(
                    [
                        {
                            "sku": "DUAL-SKU",
                            "store_id": "STORE-BETA",
                            "store_name": "US Store Beta",
                            "daily_sales": 2,
                            "local_available": 0,
                            "fba_available": 0,
                            "inbound": 0,
                            "lead_days": 10,
                            "safety_days": 5,  # target = 30
                            "moq": 10,
                        }
                    ],
                    total=2,
                )
            # Full sync returns BOTH Store-Alpha (280) and Store-Beta (30), plus TEE-RD-S (needs 0!)
            return _ok_payload(
                [
                    {
                        "sku": "DUAL-SKU",
                        "store_id": "STORE-ALPHA",
                        "store_name": "US Store Alpha",
                        "daily_sales": 10,
                        "local_available": 0,
                        "fba_available": 0,
                        "inbound": 0,
                        "lead_days": 21,
                        "safety_days": 7,  # target = 280
                        "moq": 10,
                    },
                    {
                        "sku": "DUAL-SKU",
                        "store_id": "STORE-BETA",
                        "store_name": "US Store Beta",
                        "daily_sales": 2,
                        "local_available": 0,
                        "fba_available": 0,
                        "inbound": 0,
                        "lead_days": 10,
                        "safety_days": 5,  # target = 30
                        "moq": 10,
                    },
                    {
                        "sku": "TEE-RD-S",
                        "store_id": "STORE-ALPHA",
                        "store_name": "US Store Alpha",
                        "daily_sales": 1,
                        "local_available": 500,
                        "fba_available": 0,
                        "inbound": 0,
                        "lead_days": 10,
                        "safety_days": 5,
                        "moq": 10,
                        "suggested_qty": 0,
                    },
                ]
            )
        if path == "/api/v1/products":
            return _ok_payload([
                {"sku": "DUAL-SKU", "default_carton_qty": 10, "cost": 10},
                {"sku": "TEE-RD-S", "default_carton_qty": 10, "cost": 20},
            ])
        return _ok_payload([])

    live_orch = SupplyChainOrchestrator(
        store=InMemorySupplyChainStore(preload_defaults=False),
        erp=MockERPAdapter(valid_suppliers=set()),
    )
    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(handler), llm=DummyLLM())
    bridge.sync_into_supply_chain(live_orch)

    # Initial check: Alpha=280, Beta=30, bare DUAL-SKU=280 (primary), TEE-RD-S=0 (NOT demo 72!)
    assert live_orch.run_replenishment("STORE-ALPHA::DUAL-SKU", date(2026, 9, 16), "k-a").calculation.suggested_qty == 280
    assert live_orch.run_replenishment("STORE-BETA::DUAL-SKU", date(2026, 9, 16), "k-b").calculation.suggested_qty == 30
    assert live_orch.run_replenishment("DUAL-SKU", date(2026, 9, 16), "k-bare-1").calculation.suggested_qty == 280
    assert live_orch.run_replenishment("TEE-RD-S", date(2026, 9, 16), "k-tee").calculation.suggested_qty == 0

    # Open replenishment pagination returning ONLY Store-Beta -> MUST NOT overwrite Store-Alpha or primary bare DUAL-SKU!
    bridge.supply_chain_replenishment_page(live_orch, page=1, page_size=10)
    assert page_calls["count"] == 1
    assert live_orch.run_replenishment("STORE-ALPHA::DUAL-SKU", date(2026, 9, 16), "k-a2").calculation.suggested_qty == 280
    assert live_orch.run_replenishment("DUAL-SKU", date(2026, 9, 16), "k-bare-2").calculation.suggested_qty == 280
    assert live_orch.run_replenishment("STORE-BETA::DUAL-SKU", date(2026, 9, 16), "k-b2").calculation.suggested_qty == 30


# =============================================================================
# Review 2 P0-4 & P1-11: Exact SKU, multi-SKU block, multi-currency isolation, missing refund, dedup pagination
# =============================================================================
def test_r2_p0_4_and_p1_11_profit_bridge_strict_guards() -> None:
    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        q = params.get("q")
        if q == "TEE-RD-S":
            # Only TEE-RD-SLIM exists -> MUST NOT match TEE-RD-S!
            return _ok_payload([
                {
                    "order_sn": "SO-SLIM",
                    "order_time": "2025-12-05T00:00:00Z",
                    "currency": "USD",
                    "item_list": [{"sku": "TEE-RD-SLIM", "quantity": 1}],
                    "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0, "cogs_cny_cents": 7000, "fx_cny_per_usd": 7.0},
                }
            ])
        if q in {"SKU-A", "SKU-B"}:
            # Multi-SKU order with order-level profit $70 -> MUST be isolated, NEVER $70 for both SKU-A and SKU-B!
            return _ok_payload([
                {
                    "order_sn": "SO-MULTI",
                    "order_time": "2025-12-06T00:00:00Z",
                    "currency": "USD",
                    "item_list": [{"sku": "SKU-A", "quantity": 1}, {"sku": "SKU-B", "quantity": 1}],
                    "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0, "cogs_cny_cents": 14000, "fx_cny_per_usd": 7.0},
                }
            ])
        if q == "MIX-CURR":
            return _ok_payload([
                {
                    "order_sn": "SO-USD-1",
                    "order_time": "2025-12-07T00:00:00Z",
                    "currency": "USD",
                    "item_list": [{"sku": "MIX-CURR", "quantity": 1}],
                    "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0, "cogs_cny_cents": 14000, "fx_cny_per_usd": 7.0},
                },
                {
                    "order_sn": "SO-EUR-1",
                    "order_time": "2025-12-08T00:00:00Z",
                    "currency": "EUR",
                    "item_list": [{"sku": "MIX-CURR", "quantity": 1}],
                    "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0, "settlement_cents": 9000, "cogs_cny_cents": 16000, "fx_cny_per_eur": 8.0},
                },
            ])
        if q == "NO-REFUND":
            return _ok_payload([
                {
                    "order_sn": "SO-NOREF",
                    "order_time": "2025-12-09T00:00:00Z",
                    "currency": "USD",
                    "item_list": [{"sku": "NO-REFUND", "quantity": 1}],
                    "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": None, "cogs_cny_cents": 7000, "fx_cny_per_usd": 7.0},
                }
            ])
        if q == "DUP-PAGE":
            # Page 1 and Page 2 return the EXACT same 100 orders (total=140)
            page_items = [
                {
                    "order_sn": f"SO-DUP-{i}",
                    "order_time": "2025-12-10T00:00:00Z",
                    "currency": "USD",
                    "item_list": [{"sku": "DUP-PAGE", "quantity": 1}],
                    "economics": {"gross_cents": 5000, "fee_cents": 500, "refund_cents": 0, "cogs_cny_cents": 7000, "fx_cny_per_usd": 7.0},
                }
                for i in range(100)
            ]
            return _ok_payload(page_items, total=140)
        if q == "PARTIAL-ECON":
            off = int(params.get("offset") or 0)
            cnt = 100 if off == 0 else 40
            items = []
            for j in range(cnt):
                idx = off + j
                has_fee = idx < 100
                items.append({
                    "order_sn": f"SO-PE-{idx}",
                    "order_time": "2025-12-10T00:00:00Z",
                    "currency": "USD",
                    "item_list": [{"sku": "PARTIAL-ECON", "quantity": 1}],
                    "economics": {"gross_cents": 5000, "fee_cents": 500 if has_fee else None, "refund_cents": 0, "cogs_cny_cents": 7000, "fx_cny_per_usd": 7.0},
                })
            return _ok_payload(items, total=140)
        return _ok_payload([])

    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(handler), llm=DummyLLM())

    # 1. Exact SKU match
    r_exact = bridge.live_sku_profit_bridge(sku="TEE-RD-S")
    assert r_exact["sampled_orders"] == 0 and r_exact["valid_order_count"] == 0

    # 2. Multi-SKU order never double-counted
    r_multi_a = bridge.live_sku_profit_bridge(sku="SKU-A")
    r_multi_b = bridge.live_sku_profit_bridge(sku="SKU-B")
    assert r_multi_a["valid_order_count"] == 0 and r_multi_a["unallocated_multi_sku_count"] == 1
    assert r_multi_b["valid_order_count"] == 0 and r_multi_b["unallocated_multi_sku_count"] == 1

    # 3. Multi-currency NEVER summed into 140 EUR/USD
    r_mix = bridge.live_sku_profit_bridge(sku="MIX-CURR")
    assert r_mix["mixed_currency_blocked"] is True
    assert r_mix["summary"]["contribution_profit"] is None
    grp_map = {g["currency"]: g["summary"]["contribution_profit"] for g in r_mix["currency_groups"]}
    assert grp_map == {"EUR": 70.0, "USD": 70.0}

    # 4. Missing refund_cents blocked (NEVER coerced to 0)
    r_noref = bridge.live_sku_profit_bridge(sku="NO-REFUND")
    assert r_noref["valid_order_count"] == 0 and r_noref["missing_economics_count"] == 1

    # 5. Duplicate pagination deduplicated & NOT marked complete
    r_dup = bridge.live_sku_profit_bridge(sku="DUP-PAGE")
    assert r_dup["fetched_unique_orders"] == 100
    assert r_dup["duplicate_rows_skipped"] == 100
    assert r_dup["fetch_complete"] is False
    assert r_dup["is_complete_period"] is False

    # 6. 140 fetched but 40 missing fee_cents -> fetch_complete=True, calculation_complete=False, is_complete_period=False!
    r_pe = bridge.live_sku_profit_bridge(sku="PARTIAL-ECON")
    assert r_pe["fetch_complete"] is True
    assert r_pe["valid_order_count"] == 100
    assert r_pe["missing_economics_count"] == 40
    assert r_pe["calculation_complete"] is False
    assert r_pe["is_complete_period"] is False


# =============================================================================
# Review 2 P0-5: Strict 4-key reconciliation (missing currency/period/tx_type OR mismatch -> hypothesis)
# =============================================================================
def test_r2_p0_5_reconcile_strict_four_key_completeness() -> None:
    orders = [
        {"order_sn": sn, "order_time": "2025-12-10T00:00:00Z", "currency": "USD", "transaction_type": "sale",
         "status_text": "已完成", "payment_status": "已支付",
         "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0}}
        for sn in ("SO-NO-CURR", "SO-NO-PERIOD", "SO-TX-REFUND", "SO-ALL-MISSING", "SO-ALL-4-OK")
    ]
    ar_map = {
        "SO-NO-CURR": [{"order_sn": "SO-NO-CURR", "due_amount": 100.0, "currency": None, "period": "2025-12", "transaction_type": "sale", "recorded_paid": 100.0, "balance": 0.0, "evidence_status": "verified"}],
        "SO-NO-PERIOD": [{"order_sn": "SO-NO-PERIOD", "due_amount": 100.0, "currency": "USD", "period": None, "transaction_type": "sale", "recorded_paid": 100.0, "balance": 0.0, "evidence_status": "verified"}],
        "SO-TX-REFUND": [{"order_sn": "SO-TX-REFUND", "due_amount": 100.0, "currency": "USD", "period": "2025-12", "transaction_type": "refund", "recorded_paid": 100.0, "balance": 0.0, "evidence_status": "verified"}],
        "SO-ALL-MISSING": [{"order_sn": "SO-ALL-MISSING", "due_amount": 100.0, "recorded_paid": 100.0, "balance": 0.0, "evidence_status": "verified"}],
        "SO-ALL-4-OK": [{"order_sn": "SO-ALL-4-OK", "due_amount": 100.0, "currency": "USD", "period": "2025-12", "transaction_type": "sale", "recorded_paid": 100.0, "balance": 0.0, "evidence_status": "verified"}],
    }

    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/sales-orders":
            return _ok_payload(orders)
        if path == "/api/v1/accounts-receivable":
            return _ok_payload(ar_map.get(params.get("order_sn", ""), []))
        return _ok_payload([])

    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(handler), llm=DummyLLM())
    res = bridge.live_settlement_reconcile(sku="ANY", date_from="2025-12-01", date_to="2025-12-31")
    by_sn = {r["order_sn"]: r for r in res["main_rows"]}

    assert by_sn["SO-NO-CURR"]["category"] == "hypothesis"
    assert by_sn["SO-NO-PERIOD"]["category"] == "hypothesis"
    assert by_sn["SO-TX-REFUND"]["category"] == "hypothesis"
    assert by_sn["SO-ALL-MISSING"]["category"] == "hypothesis"
    assert by_sn["SO-ALL-4-OK"]["category"] == "confirmed"


# =============================================================================
# Review 2 P0-6 & P1-7: Service unsupported citation blocks draft, safety precedes order lookup, dynamic delivery days
# =============================================================================
def test_r2_p0_6_and_p1_7_service_citation_block_safety_first_and_dynamic_days() -> None:
    app = create_app(live_erp_default=False)
    svc = app.state.container._demo_service

    # 1. German/EU EUR order -> no EU return policy exists, only ALL-region ERP dictionary -> MUST block draft!
    svc.orders_fact_store["SO-DE-EUR-1"] = {
        "order_no": "SO-DE-EUR-1",
        "site": "EU",
        "sku": "MISC-DE-1",
        "product_name": "德站商品",
        "category": "general",
        "qty": 1,
        "amount": "59.00",
        "currency": "EUR",
        "order_date": "2026-09-01",
        "delivered_date": "2026-09-04",
        "fulfillment_status": "已签收",
        "refund_receipt": None,
    }
    de_out = svc.generate_service_draft(
        order_no="SO-DE-EUR-1",
        customer_message="我想申请退货，怎么办理退款？",
        as_of="2026-09-16",
        api_key="cs-agent-demo-key",
    )
    assert de_out["status"] == "escalate_human"
    assert de_out["draft_text"] == ""
    assert "美国站" not in de_out["draft_text"]
    if de_out["citations"]:
        assert all(c["supported"] is False for c in de_out["citations"])

    # 2. Unknown order complaining about smoking charger -> MUST trigger safety_escalation BEFORE order check!
    unknown_safety = svc.generate_service_draft(
        order_no="ORD-UNKNOWN-404",
        customer_message="刚买的充电器插上几分钟就冒烟发热了！",
        as_of="2026-09-16",
        api_key="cs-agent-demo-key",
    )
    assert unknown_safety["status"] == "safety_escalation"

    # 3. Dynamic delivery days on 2026-12-26 for order delivered 2026-09-04 (113 days, NOT hardcoded 12 days!)
    late_out = svc.generate_service_draft(
        order_no="ORD-2026-8801",
        customer_message="这件衣服 M 码偏小，想退货",
        as_of="2026-12-26",
        api_key="cs-agent-demo-key",
    )
    assert late_out["order_facts"]["days_since_delivery"] == 113
    assert "113 天" in late_out["order_facts"]["fulfillment_status"]
    assert "12 天" not in late_out["order_facts"]["fulfillment_status"]


# =============================================================================
# Review 2 P0-7: Product Research real crawl failure & profit exception MUST defer
# =============================================================================
def test_r2_p0_7_research_real_crawl_failure_and_profit_exception_defer(monkeypatch: Any) -> None:
    from ecom_agent.shared.config import settings

    for env_key in ("SEARCHAPI_API_KEY", "SEARCHAPI_KEY", "SERPAPI_API_KEY", "SERPAPI_KEY"):
        monkeypatch.setenv(env_key, "")
    monkeypatch.setattr(settings, "searchapi_api_key", "")
    monkeypatch.setattr(settings, "serpapi_api_key", "")
    monkeypatch.setattr(AmazonSearchCrawler, "search", lambda self, kw, mp, limit=16: [])
    monkeypatch.setattr(GoogleTrendsProvider, "fetch_live", lambda self, kw, mp, tf="12m": None)

    agent = ResearchOrchestrator()
    res_crawl_fail = agent.run_pipeline(
        "宠物饮水机",
        "US",
        params={"live": True, "bypass_cache": True},
    )
    assert res_crawl_fail["stage_outputs"]["trend"]["confidence"] == "Low"
    assert res_crawl_fail["stage_outputs"]["trend"]["data"] == []
    score1 = res_crawl_fail["stage_outputs"]["score"]
    assert score1["insufficient_evidence"] is True
    assert score1["recommendation"] == "defer"
    assert score1["grade"] == "D"

    # Profit tool throws exception -> MUST defer, NEVER assume default 31% profit margin!
    class BrokenProfitTool(BaseResearchTool):
        name = "profit"
        description = "broken profit"

        def execute(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> dict[str, Any]:
            raise RuntimeError("profit engine crashed")

    agent2 = ResearchOrchestrator()
    agent2.tools["profit"] = BrokenProfitTool()
    res_profit_fail = agent2.run_pipeline("宠物饮水机", "US", params={"live": False, "bypass_cache": True})
    score2 = res_profit_fail["stage_outputs"]["score"]
    assert score2["insufficient_evidence"] is True
    assert score2["recommendation"] == "defer"
    assert score2["grade"] == "D"
    assert score2["score_breakdown"]["profit"] == 0.0


# =============================================================================
# Review 2 P1-1 ~ P1-4: Negative PO, disabled supplier, missing price, stale quote cleanup
# =============================================================================
def test_r2_p1_negative_po_disabled_supplier_missing_price_and_stale_quotes() -> None:
    app = create_app(live_erp_default=False)
    client = TestClient(app)

    # P1-1: Negative unit_price blocked at API (422), Orchestrator (rejected, 0 approvals), and MockERPAdapter!
    r_neg = client.post(
        "/api/supply-chain/po/create",
        json={"sku_key": "store-A_T恤_白_M", "supplier_id": "SUP-B", "qty": 240, "unit_price": -10, "idempotency_key": "neg-1", "role": "planner"},
    )
    assert r_neg.status_code == 422

    orch = SupplyChainOrchestrator()
    po_neg = orch.create_purchase_order("store-A_T恤_白_M", "SUP-B", 240, Decimal("-10"), "neg-direct")
    assert po_neg.status == "rejected"
    assert len(orch.control_plane.approvals.list_tickets()) == 0
    erp_neg = MockERPAdapter().create_purchase_order("SKU-1", "SUP-B", 240, Decimal("-10"), "erp-neg")
    assert erp_neg.status == "rejected"

    # P1-2 & P1-3 & P1-4: Disabled supplier, missing unit_price, and quote removal cleanup
    quotes_state = {
        "items": [
            {"sku": "Q-SKU-1", "supplier_code": "SUP-DISABLED", "supplier_name": "禁用厂", "unit_price": 10.0, "lead_days": 7, "minimum_quantity": 10, "enabled": True, "status": "effective"},
            {"sku": "Q-SKU-2", "supplier_code": "SUP-NOPRICE", "supplier_name": "缺价厂", "unit_price": None, "lead_days": 7, "minimum_quantity": 10, "enabled": True, "status": "effective"},
            {"sku": "Q-SKU-3", "supplier_code": "SUP-OK", "supplier_name": "正常厂", "unit_price": 15.0, "lead_days": 7, "minimum_quantity": 10, "enabled": True, "status": "effective"},
        ]
    }

    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/suppliers":
            return _ok_payload([
                {"supplier_code": "SUP-DISABLED", "name": "禁用厂", "status_text": "停用"},
                {"supplier_code": "SUP-NOPRICE", "name": "缺价厂", "status_text": "启用"},
                {"supplier_code": "SUP-OK", "name": "正常厂", "status_text": "启用"},
            ])
        if path == "/api/v1/supplier-quotes":
            return _ok_payload(quotes_state["items"])
        return _ok_payload([])

    live_orch = SupplyChainOrchestrator(store=InMemorySupplyChainStore(preload_defaults=False), erp=MockERPAdapter(valid_suppliers=set()))
    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(handler), llm=DummyLLM())
    bridge.sync_into_supply_chain(live_orch)

    # Disabled supplier excluded & NOT in supplier_master
    assert "SUP-DISABLED" not in live_orch.erp.supplier_master
    p1 = live_orch.run_procurement_plan("Q-SKU-1", 100)
    assert p1.status == "stop" and p1.stop_reason == "no_compliant_supplier"

    # Missing price excluded (NEVER fabricated ¥35!)
    p2 = live_orch.run_procurement_plan("Q-SKU-2", 100)
    assert p2.status == "stop" and p2.stop_reason == "no_compliant_supplier"

    # Active quote works, then when removed from ERP & re-synced -> cleaned up!
    p3_before = live_orch.run_procurement_plan("Q-SKU-3", 100)
    assert p3_before.status == "ok" and p3_before.recommended_supplier.supplier_id == "SUP-OK"

    quotes_state["items"] = []
    bridge.sync_into_supply_chain(live_orch)
    p3_after = live_orch.run_procurement_plan("Q-SKU-3", 100)
    assert p3_after.status == "stop" and p3_after.stop_reason == "no_compliant_supplier"


# =============================================================================
# Review 2 P1-5, P1-8, P1-9, P1-10: Ads 3-key drilldown, date & fx_date 422, ControlPlane isolation
# =============================================================================
def test_r2_p1_ads_drilldown_dates_fx_and_control_plane_isolation() -> None:
    # P1-5: Ads drilldown filters by campaign_id + currency + attribution_window_days
    def ads_handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/ad-traffic":
            return _ok_payload([
                {"campaign_id": 7001, "campaign_name": "Camp", "keyword_text": "kw_usd", "currency": "USD", "attribution_window_days": 7, "impressions": 100, "clicks": 10, "attributed_orders": 1, "spend_cents": 1000, "attributed_sales_cents": 10000},
                {"campaign_id": 7001, "campaign_name": "Camp", "keyword_text": "kw_cny", "currency": "CNY", "attribution_window_days": 14, "impressions": 100, "clicks": 10, "attributed_orders": 1, "spend_cents": 9000, "attributed_sales_cents": 10000},
            ])
        return _ok_payload([])

    bridge = LingxingLiveDataBridge(erp=FakeLiveERPClient(ads_handler), llm=DummyLLM())
    drill = bridge.ads_traffic_page(dimension="keywords", campaign_id=7001, currency="CNY", attribution_window_days=14)
    assert drill["total"] == 1
    assert drill["items"][0]["dimension_value"] == "kw_cny"
    assert drill["items"][0]["currency"] == "CNY"
    assert drill["items"][0]["attribution_window_days"] == 14

    # P1-9: Direct FXQuote & ProfitBridge reject invalid fx_date="2026-02-30"
    bad_fx = FXQuote(rate=Decimal("7.0"), fx_source="ECB", fx_date="2026-02-30")
    assert bad_fx.validate() is not None
    pb_bad = calculate_profit_bridge(fx_quote=bad_fx)
    assert pb_bad["status"] == "stop"

    # P1-8: API date & range validation across profit, reconcile, audit, and fx_date
    app = create_app(live_erp_default=False)
    client = TestClient(app)

    assert client.get("/api/live/profit/sku-bridge?sku=TEE-RD-XL&date_from=2026-02-30&date_to=2026-03-01").status_code == 422
    assert client.get("/api/live/profit/reconcile?date_from=2026-02-30&date_to=2026-03-01").status_code == 422
    assert client.get("/api/control-plane/audit?date_from=2026-02-30").status_code == 422
    assert client.get("/api/control-plane/audit?date_from=2026-09-20&date_to=2026-09-10").status_code == 422
    assert client.post("/api/profit/bridge", json={"fx_date": "2026-02-30"}).status_code == 422

    # P1-10: ControlPlane isolation between Live ERP mode and Demo mode
    container: PlatformContainer = app.state.container
    container.live_erp_mode = True
    container.supply_chain.erp.supplier_master.add("SUP-LIVE")
    container.supply_chain.store.rules["LIVE-SKU"] = ReplenishmentRule(
        sku_key="LIVE-SKU", lead_time_days=10, safety_days=7, moq=50, carton=10, unit_cost=Decimal("20"), budget=Decimal("10000")
    )
    container.supply_chain.store.suppliers["LIVE-SKU"] = [
        Supplier("SUP-LIVE", "实时工厂", Decimal("20"), lead_time_days=10, moq=50, compliance="ok")
    ]
    live_po = container.supply_chain.create_purchase_order(
        "LIVE-SKU", "SUP-LIVE", 100, Decimal("20"), "live-iso-1", date(2026, 9, 16)
    )
    assert live_po.approval_id is not None
    assert len(client.get("/api/control-plane/state").json()["approvals"]) == 1

    # Switch back to Demo mode -> ZERO live approvals or live POs leak!
    container.live_erp_mode = False
    assert len(client.get("/api/control-plane/state").json()["approvals"]) == 0
    assert len(client.get("/api/supply-chain/runs").json()["purchase_orders"]) == 0


def test_r2_concurrent_resume_and_randomized_quote_order_invariance() -> None:
    import random

    # 1. Concurrent resume_workflow (8 threads racing on same APPROVED run -> single ERP order, all return COMPLETED)
    orch = SupplyChainOrchestrator()
    run = orch.run_workflow("store-A_T恤_白_M", date(2026, 9, 16), "wf-race-resume", role="planner")
    assert run.status == "PENDING_APPROVAL" and run.purchase_order is not None and run.purchase_order.approval_id
    ticket = orch.control_plane.approvals.get(run.purchase_order.approval_id)
    for approver in list(ticket.required_approvers):
        orch.control_plane.approvals.approve(ticket.approval_id, approver)

    old_interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        barrier = threading.Barrier(8)

        def _resume() -> tuple[str, str | None]:
            barrier.wait()
            r = orch.resume_workflow(run.run_id, as_of=date(2026, 9, 16), role="planner")
            return r.status, (r.purchase_order.erp_receipt.po_number if r.purchase_order and r.purchase_order.erp_receipt else None)

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: _resume(), range(8)))

        assert all(st == "COMPLETED" for st, _ in results)
        assert len({po_no for _, po_no in results}) == 1
        assert len(orch.erp.orders) == 1
    finally:
        sys.setswitchinterval(old_interval)

    # 2. Shuffling quote return order across 10 random permutations produces IDENTICAL replenishment & procurement results
    base_quotes = [
        {"sku": "SHUF-SKU", "supplier_code": "S-EXP", "supplier_name": "过期超低价", "unit_price": 1.0, "lead_days": 5, "minimum_quantity": 10, "enabled": False, "status": "expired"},
        {"sku": "SHUF-SKU", "supplier_code": "S-DIS", "supplier_name": "禁用低价", "unit_price": 5.0, "lead_days": 5, "minimum_quantity": 10, "enabled": True, "status": "effective"},
        {"sku": "SHUF-SKU", "supplier_code": "S-A", "supplier_name": "有效A", "unit_price": 20.0, "lead_days": 14, "minimum_quantity": 10, "enabled": True, "status": "effective"},
        {"sku": "SHUF-SKU", "supplier_code": "S-B", "supplier_name": "有效B", "unit_price": 22.0, "lead_days": 7, "minimum_quantity": 10, "enabled": True, "status": "effective"},
        {"sku": "SHUF-SKU", "supplier_code": "S-NONE", "supplier_name": "缺价", "unit_price": None, "lead_days": 7, "minimum_quantity": 10, "enabled": True, "status": "effective"},
    ]
    rng = random.Random(20261226)
    seen_outcomes: set[tuple[Any, ...]] = set()
    for _ in range(10):
        shuffled = list(base_quotes)
        rng.shuffle(shuffled)

        def make_h(qs: list[dict[str, Any]]):
            def h(path: str, params: dict[str, Any]) -> dict[str, Any]:
                if path == "/api/v1/replenishment":
                    return _ok_payload([{"sku": "SHUF-SKU", "store_id": "ST1", "daily_sales": 5, "local_available": 0, "fba_available": 0, "inbound": 0, "lead_days": 10, "safety_days": 4, "moq": 10}])
                if path == "/api/v1/products":
                    return _ok_payload([{"sku": "SHUF-SKU", "default_carton_qty": 10, "cost": 2.0}])
                if path == "/api/v1/suppliers":
                    return _ok_payload([
                        {"supplier_code": "S-EXP", "name": "过期超低价", "status_text": "启用"},
                        {"supplier_code": "S-DIS", "name": "禁用低价", "status_text": "停用"},
                        {"supplier_code": "S-A", "name": "有效A", "status_text": "启用"},
                        {"supplier_code": "S-B", "name": "有效B", "status_text": "启用"},
                        {"supplier_code": "S-NONE", "name": "缺价", "status_text": "启用"},
                    ])
                if path == "/api/v1/supplier-quotes":
                    return _ok_payload(qs)
                return _ok_payload([])
            return h

        o = SupplyChainOrchestrator(store=InMemorySupplyChainStore(preload_defaults=False), erp=MockERPAdapter(valid_suppliers=set()))
        b = LingxingLiveDataBridge(erp=FakeLiveERPClient(make_h(shuffled)), llm=DummyLLM())
        b.sync_into_supply_chain(o)
        rep = o.run_replenishment("ST1::SHUF-SKU", date(2026, 9, 16), "shuf-rep")
        proc = o.run_procurement_plan("ST1::SHUF-SKU", rep.calculation.suggested_qty)
        seen_outcomes.add((
            rep.status,
            rep.calculation.suggested_qty,
            str(rep.calculation.cargo_value_cny),
            proc.recommended_supplier.supplier_id if proc.recommended_supplier else None,
        ))
    assert len(seen_outcomes) == 1

