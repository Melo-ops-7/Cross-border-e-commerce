"""Review #5 Regression Tests.

Covers:
- P1-1: Supplier quotes pagination failure (105 quotes, page 2 returns 503) MUST fail-closed on
        procurement planning, manual PO creation, and post-approval PO execution.
- P1-2: Settlement reconciliation MUST NOT mark unknown/malformed refund_cents (None / 'N/A' / negative)
        or malformed AR cash fields (recorded_paid / balance / reversed_amount = 'N/A') as 'confirmed'.
- Low:  /api/supply-chain/erp/probe-validation removes ¥11 default (HTTP 422), enforces RBAC,
        and runs in an isolated sandbox without polluting formal supply_chain.erp.orders.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from ecom_agent.api.app import create_app


class MockLiveERP:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.clear_calls = 0

    def clear_cache(self) -> None:
        self.clear_calls += 1

    def fetch_live_batch(self, requests_list: list[tuple[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for idx, (path, params) in enumerate(requests_list):
            out[f"{path}|{idx}"] = self._handler(path, params)
        return out


def _ok_payload(items: list[dict[str, Any]], total: int | None = None) -> dict[str, Any]:
    return {
        "mode": "live_erp",
        "status_code": 200,
        "data": {"items": items, "total": len(items) if total is None else total},
    }


def _approve_all(client: TestClient, approval_id: str) -> None:
    state = client.get("/api/control-plane/state").json()
    ticket = next(t for t in state["approvals"] if t["approval_id"] == approval_id)
    for approver in ticket["required_approvers"]:
        res = client.post(
            f"/api/control-plane/approvals/{approval_id}/action",
            json={"action": "approve", "approver": approver},
        )
        assert res.status_code == 200
    assert res.json()["state"] == "APPROVED"


# =============================================================================
# Review 5 P1-1: Quotes pagination page 2 returns 503 -> blocks create, procurement & execute
# =============================================================================
def test_r5_p1_1_quotes_pagination_page2_503_blocks_create_procurement_and_execute() -> None:
    all_105_quotes = [
        {
            "sku": "Q-PAG-SKU",
            "supplier_code": "SUP-TARGET",
            "supplier_name": "目标厂",
            "unit_price": 20.0,
            "lead_days": 7,
            "minimum_quantity": 10,
            "enabled": True,
            "status": "effective",
        }
    ] + [
        {
            "sku": f"OTHER-SKU-{i}",
            "supplier_code": "SUP-TARGET",
            "supplier_name": "目标厂",
            "unit_price": 25.0,
            "lead_days": 7,
            "minimum_quantity": 10,
            "enabled": True,
            "status": "effective",
        }
        for i in range(104)
    ]
    mode = {"quotes_page2_503": True}

    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        off = int(params.get("offset") or 0)
        lim = int(params.get("limit") or 100)
        if path == "/api/v1/replenishment":
            return _ok_payload([
                {
                    "sku": "Q-PAG-SKU",
                    "store_id": "S1",
                    "store_name": "US-S1",
                    "daily_sales": 5,
                    "local_available": 0,
                    "fba_available": 0,
                    "inbound": 0,
                    "lead_days": 10,
                    "safety_days": 4,
                    "moq": 10,
                }
            ])
        if path == "/api/v1/products":
            return _ok_payload([{"sku": "Q-PAG-SKU", "default_carton_qty": 10, "cost": 20.0}])
        if path == "/api/v1/suppliers":
            return _ok_payload([{"supplier_code": "SUP-TARGET", "name": "目标厂", "status_text": "启用"}])
        if path == "/api/v1/supplier-quotes":
            if off >= 100 and mode["quotes_page2_503"]:
                return {"mode": "live_erp", "status_code": 503, "error": "Quotes page 2 503", "data": {}}
            return _ok_payload(all_105_quotes[off : off + lim], total=len(all_105_quotes))
        return _ok_payload([])

    app = create_app(live_erp_default=True)
    app.state.container.erp = MockLiveERP(handler)
    client = TestClient(app)

    # 1. Quotes page 2 fails with 503 -> PO creation MUST reject (0 approvals, 0 ERP orders!)
    r_create_fail = client.post(
        "/api/supply-chain/po/create",
        json={
            "sku_key": "S1::Q-PAG-SKU",
            "supplier_id": "SUP-TARGET",
            "qty": 70,
            "unit_price": 20.0,
            "idempotency_key": "r5-q503-create",
            "role": "planner",
        },
    )
    assert r_create_fail.status_code == 200
    assert r_create_fail.json()["status"] == "rejected"
    assert "quotes_sync_incomplete" in r_create_fail.json()["erp_receipt"]["message"]
    assert len(app.state.container.control_plane.approvals.list_tickets()) == 0

    # Procurement planning also fails closed
    r_proc_fail = client.post(
        "/api/supply-chain/procurement",
        json={"sku_key": "S1::Q-PAG-SKU", "required_qty": 70},
    )
    assert r_proc_fail.status_code == 200
    assert r_proc_fail.json()["status"] == "stop"
    assert r_proc_fail.json()["stop_reason"] == "quotes_sync_incomplete"

    # 2. Restore page 2 -> create PO & approve -> break page 2 again (503) -> direct execute MUST reject!
    mode["quotes_page2_503"] = False
    po = client.post(
        "/api/supply-chain/po/create",
        json={
            "sku_key": "S1::Q-PAG-SKU",
            "supplier_id": "SUP-TARGET",
            "qty": 70,
            "unit_price": 20.0,
            "idempotency_key": "r5-q503-exec",
            "role": "planner",
        },
    ).json()
    assert po["status"] == "pending_approval"
    _approve_all(client, po["approval_id"])

    mode["quotes_page2_503"] = True
    exec_blocked = client.post(
        f"/api/supply-chain/po/{po['po_id']}/execute",
        json={"actor": "planner", "role": "planner"},
    ).json()
    assert exec_blocked["status"] == "rejected"
    assert "quotes_sync_incomplete" in exec_blocked["erp_receipt"]["message"]
    assert app.state.container.control_plane.approvals.get(po["approval_id"]).state.value == "APPROVED"
    assert len(app.state.container.supply_chain.erp.orders) == 0

    # 3. Restore page 2 -> execute now succeeds cleanly!
    mode["quotes_page2_503"] = False
    exec_ok = client.post(
        f"/api/supply-chain/po/{po['po_id']}/execute",
        json={"actor": "planner", "role": "planner"},
    ).json()
    assert exec_ok["status"] == "confirmed"
    assert app.state.container.control_plane.approvals.get(po["approval_id"]).state.value == "EXECUTED"


# =============================================================================
# Review 5 P1-2: Reconcile blocks unknown/malformed refund & malformed AR cash fields
# =============================================================================
def test_r5_p1_2_reconcile_blocks_unknown_refund_and_malformed_ar_cash_fields() -> None:
    orders = [
        {
            "order_sn": "SO-REF-NA-CASH-NA",
            "order_time": "2025-12-10T00:00:00Z",
            "currency": "USD",
            "transaction_type": "sale",
            "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": "N/A"},
        },
        {
            "order_sn": "SO-REF-NULL",
            "order_time": "2025-12-10T00:00:00Z",
            "currency": "USD",
            "transaction_type": "sale",
            "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": None},
        },
        {
            "order_sn": "SO-CASH-NA",
            "order_time": "2025-12-10T00:00:00Z",
            "currency": "USD",
            "transaction_type": "sale",
            "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0},
        },
        {
            "order_sn": "SO-REV-NA",
            "order_time": "2025-12-10T00:00:00Z",
            "currency": "USD",
            "transaction_type": "sale",
            "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0},
        },
        {
            "order_sn": "SO-ALL-VALID",
            "order_time": "2025-12-10T00:00:00Z",
            "currency": "USD",
            "transaction_type": "sale",
            "economics": {"gross_cents": 10000, "fee_cents": 1000, "refund_cents": 0},
        },
    ]
    ar_map = {
        "SO-REF-NA-CASH-NA": [{"order_sn": "SO-REF-NA-CASH-NA", "due_amount": 100.0, "currency": "USD", "period": "2025-12", "transaction_type": "sale", "recorded_paid": "N/A", "balance": "N/A", "evidence_status": "verified"}],
        "SO-REF-NULL": [{"order_sn": "SO-REF-NULL", "due_amount": 100.0, "currency": "USD", "period": "2025-12", "transaction_type": "sale", "recorded_paid": 100.0, "balance": 0.0, "evidence_status": "verified"}],
        "SO-CASH-NA": [{"order_sn": "SO-CASH-NA", "due_amount": 100.0, "currency": "USD", "period": "2025-12", "transaction_type": "sale", "recorded_paid": "N/A", "balance": "N/A", "evidence_status": "verified"}],
        "SO-REV-NA": [{"order_sn": "SO-REV-NA", "due_amount": 100.0, "currency": "USD", "period": "2025-12", "transaction_type": "sale", "recorded_paid": 100.0, "balance": 0.0, "reversed_amount": "N/A", "evidence_status": "verified"}],
        "SO-ALL-VALID": [{"order_sn": "SO-ALL-VALID", "due_amount": 100.0, "currency": "USD", "period": "2025-12", "transaction_type": "sale", "recorded_paid": 100.0, "balance": 0.0, "evidence_status": "verified"}],
    }

    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/sales-orders":
            return _ok_payload(orders)
        if path == "/api/v1/accounts-receivable":
            return _ok_payload(ar_map.get(params.get("order_sn", ""), []))
        return _ok_payload([])

    app = create_app(live_erp_default=True)
    app.state.container.erp = MockLiveERP(handler)
    client = TestClient(app)

    res = client.get("/api/live/profit/reconcile?sku=ANY&date_from=2025-12-01&date_to=2025-12-31")
    assert res.status_code == 200
    by_sn = {r["order_sn"]: r for r in res.json()["main_rows"]}

    assert by_sn["SO-REF-NA-CASH-NA"]["category"] == "hypothesis"
    assert by_sn["SO-REF-NULL"]["category"] == "hypothesis"
    assert "退款" in by_sn["SO-REF-NULL"]["finding"]
    assert by_sn["SO-CASH-NA"]["category"] == "hypothesis"
    assert by_sn["SO-REV-NA"]["category"] == "hypothesis"
    assert by_sn["SO-ALL-VALID"]["category"] == "confirmed"


# =============================================================================
# Review 5 Low: /api/supply-chain/erp/probe-validation removes ¥11 default, enforces RBAC & isolates sandbox
# =============================================================================
def test_r5_low_probe_validation_no_default_price_rbac_and_sandbox_isolation() -> None:
    app = create_app(live_erp_default=False)
    client = TestClient(app)

    # Omitting unit_price -> HTTP 422 (NO hidden ¥11 default!)
    r_no_price = client.post(
        "/api/supply-chain/erp/probe-validation",
        json={"sku_key": "store-A_T恤_白_M", "supplier_id": "SUP-B", "qty": 100, "idempotency_key": "pr-1"},
    )
    assert r_no_price.status_code == 422

    # Viewer role -> HTTP 403
    r_viewer = client.post(
        "/api/supply-chain/erp/probe-validation",
        json={"sku_key": "store-A_T恤_白_M", "supplier_id": "SUP-B", "qty": 100, "unit_price": 11.0, "idempotency_key": "pr-2", "role": "viewer"},
    )
    assert r_viewer.status_code == 403

    # Valid sandbox probe succeeds in isolated sandbox WITHOUT polluting formal supply_chain.erp.orders!
    r_ok = client.post(
        "/api/supply-chain/erp/probe-validation",
        json={"sku_key": "store-A_T恤_白_M", "supplier_id": "SUP-B", "qty": 100, "unit_price": 11.0, "idempotency_key": "pr-3", "role": "planner"},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["sandbox_only"] is True
    assert body["production_orders_untouched"] is True
    assert body["receipt"]["status"] == "confirmed"
    assert len(app.state.container.supply_chain.erp.orders) == 0
    assert len(client.get("/api/supply-chain/runs").json()["erp_orders"]) == 0


# =============================================================================
# Research 2-Step Costing UX & Assumption Disclosure (Option B: ad/return blank by default)
# =============================================================================
def test_research_two_step_assumption_disclosure_and_weight_size_duty() -> None:
    app = create_app(live_erp_default=False)
    client = TestClient(app)

    # 1. Step 1 Screening: no cost/freight/ad/return/weight/size/duty provided
    r_screen = client.post(
        "/api/research/run",
        json={"user_input": "亚马逊美国站宠物饮水机做一次完整选品调研", "marketplace": "US", "live_crawl": False, "bypass_cache": True},
    )
    assert r_screen.status_code == 200
    body1 = r_screen.json()
    p1 = body1["stage_outputs"]["profit"]
    s1 = body1["stage_outputs"]["score"]
    assert p1["cost_basis_badge"] == "估算结果 · 待报价确认"
    assert p1["has_unverified_assumptions"] is True
    assert p1["ad_rate_pct"] == 0.0
    assert p1["return_rate_pct"] == 0.0
    assert s1["profit_is_estimated"] is True
    assert len(p1["assumptions_summary"]["items"]) == 6

    # 2. Cost + freight entered, weight/dimensions/duty left default -> discloses remaining default specs/tax!
    r_partial = client.post(
        "/api/research/run",
        json={
            "user_input": "亚马逊美国站宠物饮水机做一次完整选品调研",
            "marketplace": "US",
            "live_crawl": False,
            "selling_price": 32.0,
            "cost_amount": 50.0,
            "cost_currency": "CNY",
            "freight_amount": 18.0,
            "freight_currency": "CNY",
            "bypass_cache": True,
        },
    )
    assert r_partial.status_code == 200
    p2 = r_partial.json()["stage_outputs"]["profit"]
    assert p2["cost_basis_badge"] == "已填成本 · 含默认规格/税率假设"
    assert p2["has_unverified_assumptions"] is True

    # 3. Full manual costing including oversize weight/dimensions & 15% duty -> changes size_tier & marks 全项手工精算!
    r_full = client.post(
        "/api/research/run",
        json={
            "user_input": "亚马逊美国站宠物饮水机做一次完整选品调研",
            "marketplace": "US",
            "live_crawl": False,
            "selling_price": 32.0,
            "cost_amount": 50.0,
            "cost_currency": "CNY",
            "freight_amount": 18.0,
            "freight_currency": "CNY",
            "weight_lb": 22.0,
            "length_in": 20.0,
            "width_in": 16.0,
            "height_in": 10.0,
            "duty_rate_pct": 15.0,
            "ad_rate_pct": 10.0,
            "return_rate_pct": 4.0,
            "bypass_cache": True,
        },
    )
    assert r_full.status_code == 200
    p3 = r_full.json()["stage_outputs"]["profit"]
    assert p3["size_tier"] == "oversize"
    assert p3["duty_rate_pct"] == 15.0
    assert p3["cost_basis_badge"] == "全项手工精算"
    assert p3["has_unverified_assumptions"] is False
    assert p3["fba_fulfillment"] > p2["fba_fulfillment"]
    assert p3["import_duty"] > p2["import_duty"]


# =============================================================================
# Research SerpApi Integration (Amazon Search + Google Trends TIMESERIES)
# =============================================================================
def test_research_serpapi_amazon_and_trends_success_and_error_defer(monkeypatch: Any) -> None:
    from ecom_agent.contexts.product_research.infrastructure.crawlers import SerpApiClient
    from ecom_agent.shared.config import settings

    monkeypatch.setenv("SEARCHAPI_API_KEY", "")
    monkeypatch.setenv("SEARCHAPI_KEY", "")
    monkeypatch.setattr(settings, "searchapi_api_key", "")
    monkeypatch.setenv("SERPAPI_API_KEY", "test-serpapi-key-secret")

    calls: list[dict[str, Any]] = []
    mode = {"fail": False}

    def fake_get_json(self: SerpApiClient, params: dict[str, Any]) -> dict[str, Any] | None:
        calls.append(dict(params))
        if mode["fail"]:
            self.last_error = "SerpApi HTTP 401: Invalid API key"
            return None
        if params.get("engine") == "amazon":
            return {
                "organic_results": [
                    {
                        "asin": f"B0SERP000{i}",
                        "title": f"Brand{i} Stainless Steel Cat Water Fountain 2.5L Ultra Quiet",
                        "extracted_price": 27.99 + i * 2.0,
                        "price": f"${27.99 + i * 2.0:.2f}",
                        "rating": 4.6,
                        "reviews": 180 + i * 120,
                        "brand": f"Brand{i}",
                        "link_clean": f"https://www.amazon.com/dp/B0SERP000{i}",
                        "thumbnail": f"https://example.com/img{i}.jpg",
                    }
                    for i in range(1, 9)
                ]
            }
        if params.get("engine") == "google_trends":
            # 12 months (2025-01 ~ 2025-12) rising trend via Unix timestamps
            from datetime import datetime, timezone
            timeline = []
            for mo in range(1, 13):
                ts = int(datetime(2025, mo, 15, tzinfo=timezone.utc).timestamp())
                val = 48 + mo * 4
                timeline.append(
                    {
                        "date": f"2025-{mo:02d}-15",
                        "timestamp": str(ts),
                        "values": [{"query": params["q"], "value": str(val), "extracted_value": val}],
                    }
                )
            return {"interest_over_time": {"timeline_data": timeline}}
        if params.get("engine") == "amazon_product":
            asin = params.get("asin", "B0SRCH0008")
            return {
                "product": {"asin": asin, "title": f"Top Fountain {asin}", "rating": 4.5, "reviews": 12450},
                "ai_summary": {
                    "summary": "Customers like the stainless steel design, though some report pump buzzing after months.",
                    "aspects": [
                        {
                            "name": "Noise level",
                            "sentiment": "mixed",
                            "summary": "Quiet initially, but pump can buzz after 3-6 months.",
                            "mentions": 420,
                            "positive_mentions": 290,
                            "negative_mentions": 130,
                            "review_snippets": [
                                {
                                    "snippet": "Started making a loud buzzing sound after 4 months of continuous use.",
                                    "link": f"https://www.amazon.com/gp/customer-reviews/RTEST{asin}",
                                }
                            ],
                        },
                        {
                            "name": "Ease of cleaning",
                            "sentiment": "positive",
                            "summary": "Easy to disassemble and dishwasher safe.",
                            "mentions": 310,
                            "positive_mentions": 285,
                            "negative_mentions": 25,
                            "review_snippets": [
                                {
                                    "snippet": "Super easy to clean and stainless tray stays fresh.",
                                    "link": f"https://www.amazon.com/gp/customer-reviews/RCLEAN{asin}",
                                }
                            ],
                        },
                    ],
                },
            }
        return None

    monkeypatch.setattr(SerpApiClient, "_get_json", fake_get_json)

    app = create_app(live_erp_default=False)
    client = TestClient(app)

    # /api/research/meta reports serpapi_configured=True without exposing the key
    meta = client.get("/api/research/meta").json()
    assert meta["serpapi_configured"] is True
    assert "test-serpapi-key-secret" not in str(meta)

    # 1. Full 9-stage research with live_crawl=True routes cleanly to SerpApi!
    r_ok = client.post(
        "/api/research/run",
        json={"user_input": "亚马逊美国站宠物饮水机做一次完整选品调研", "marketplace": "US", "live_crawl": True, "bypass_cache": True},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert {"amazon", "google_trends"}.issubset({c["engine"] for c in calls})
    assert body["stage_outputs"]["market_overview"]["crawl_mode"] == "live"
    assert body["stage_outputs"]["market_overview"]["confidence"] == "High"
    assert "SerpApi" in body["stage_outputs"]["market_overview"]["source"]
    assert body["stage_outputs"]["trend"]["crawl_mode"] == "live"
    assert body["stage_outputs"]["trend"]["confidence"] == "High"
    assert body["stage_outputs"]["trend"]["direction"] == "up"
    assert "SerpApi" in body["stage_outputs"]["trend"]["source"]
    assert body["stage_outputs"]["score"]["insufficient_evidence"] is False
    assert body["stage_outputs"]["score"]["grade"] in {"A", "B"}

    # 2. When SerpApi returns error (invalid key / quota) -> fails closed to D-grade defer (never fabricates!)
    mode["fail"] = True
    r_fail = client.post(
        "/api/research/run",
        json={"user_input": "亚马逊美国站宠物饮水机做一次完整选品调研", "marketplace": "US", "live_crawl": True, "bypass_cache": True},
    )
    assert r_fail.status_code == 200
    bf = r_fail.json()
    assert bf["stage_outputs"]["market_overview"]["crawl_mode"] == "failed"
    assert bf["stage_outputs"]["trend"]["crawl_mode"] == "failed"
    assert bf["stage_outputs"]["score"]["insufficient_evidence"] is True
    assert bf["stage_outputs"]["score"]["grade"] == "D"
    assert bf["stage_outputs"]["score"]["recommendation"] == "defer"


# =============================================================================
# Research SearchApi.io Integration (Preferred: engine=amazon_search + google_trends time=)
# =============================================================================
def test_research_searchapi_amazon_and_trends_success_and_error_defer(monkeypatch: Any) -> None:
    from datetime import datetime, timezone
    from ecom_agent.contexts.product_research.infrastructure.crawlers import SearchApiClient
    from ecom_agent.shared.config import settings

    monkeypatch.setenv("SEARCHAPI_API_KEY", "test-searchapi-key-secret")
    monkeypatch.setenv("SERPAPI_API_KEY", "fallback-serpapi-key")
    monkeypatch.setattr(settings, "searchapi_api_key", "")

    calls: list[dict[str, Any]] = []
    mode = {"fail": False}

    def fake_get_json(self: SearchApiClient, params: dict[str, Any]) -> dict[str, Any] | None:
        calls.append(dict(params))
        if mode["fail"]:
            self.last_error = "SearchApi.io HTTP 401: Invalid API key"
            return None
        if params.get("engine") == "amazon_search":
            assert params.get("q") == "pet water fountain"
            assert params.get("amazon_domain") == "amazon.com"
            return {
                "organic_results": [
                    {
                        "position": i,
                        "asin": f"B0SRCH000{i}",
                        "title": f"Brand{i} Stainless Steel Cat Water Fountain 2.5L Ultra Quiet",
                        "price": f"${26.99 + i * 2.0:.2f}",
                        "extracted_price": 26.99 + i * 2.0,
                        "rating": 4.6,
                        "reviews": 190 + i * 110,
                        "recent_sales": "2K+ bought in past month",
                        "link": f"https://www.amazon.com/dp/B0SRCH000{i}",
                        "thumbnail": f"https://example.com/searchapi-img{i}.jpg",
                    }
                    for i in range(1, 9)
                ]
            }
        if params.get("engine") == "google_trends":
            assert params.get("data_type") == "TIMESERIES"
            assert params.get("time") == "today 12-m"
            assert params.get("geo") == "US"
            timeline = []
            for mo in range(1, 13):
                ts = int(datetime(2025, mo, 15, tzinfo=timezone.utc).timestamp())
                val = 45 + mo * 4
                timeline.append(
                    {
                        "date": f"2025-{mo:02d}-15",
                        "timestamp": str(ts),
                        "values": [{"query": params["q"], "value": str(val), "extracted_value": val}],
                    }
                )
            return {"interest_over_time": {"timeline_data": timeline}}
        if params.get("engine") == "amazon_product":
            asin = params.get("asin", "B0SRCH0008")
            return {
                "product": {"asin": asin, "title": f"Top Fountain {asin}", "rating": 4.5, "reviews": 12450},
                "ai_summary": {
                    "summary": "Customers like the stainless steel design, though some report pump buzzing after months.",
                    "aspects": [
                        {
                            "name": "Noise level",
                            "sentiment": "mixed",
                            "summary": "Quiet initially, but pump can buzz after 3-6 months.",
                            "mentions": 420,
                            "positive_mentions": 290,
                            "negative_mentions": 130,
                            "review_snippets": [
                                {
                                    "snippet": "Started making a loud buzzing sound after 4 months of continuous use.",
                                    "link": f"https://www.amazon.com/gp/customer-reviews/RTEST{asin}",
                                }
                            ],
                        },
                        {
                            "name": "Ease of cleaning",
                            "sentiment": "positive",
                            "summary": "Easy to disassemble and dishwasher safe.",
                            "mentions": 310,
                            "positive_mentions": 285,
                            "negative_mentions": 25,
                            "review_snippets": [
                                {
                                    "snippet": "Super easy to clean and stainless tray stays fresh.",
                                    "link": f"https://www.amazon.com/gp/customer-reviews/RCLEAN{asin}",
                                }
                            ],
                        },
                    ],
                },
            }
        return None

    monkeypatch.setattr(SearchApiClient, "_get_json", fake_get_json)

    app = create_app(live_erp_default=False)
    client = TestClient(app)

    meta = client.get("/api/research/meta").json()
    assert meta["searchapi_configured"] is True
    assert meta["live_search_provider"] == "SearchApi.io"
    assert "test-searchapi-key-secret" not in str(meta)

    r_ok = client.post(
        "/api/research/run",
        json={"user_input": "亚马逊美国站宠物饮水机做一次完整选品调研", "marketplace": "US", "live_crawl": True, "bypass_cache": True},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert {c["engine"] for c in calls} == {"amazon_search", "google_trends", "amazon_product"}
    prod_asins = [c["asin"] for c in calls if c["engine"] == "amazon_product"]
    # Top 2 highest-review ASINs (B0SRCH0008 and B0SRCH0007) selected!
    assert len(prod_asins) == 2
    assert set(prod_asins) == {"B0SRCH0008", "B0SRCH0007"}
    rev_stage = body["stage_outputs"]["review"]
    assert rev_stage["review_mode"] == "live_reviews"
    assert rev_stage["confidence"] == "High"
    assert rev_stage["total_reviews_analyzed"] == 24900
    assert len(rev_stage["review_snippets"]) >= 2
    assert "SearchApi.io" in rev_stage["source"]
    assert body["stage_outputs"]["market_overview"]["crawl_mode"] == "live"
    assert body["stage_outputs"]["market_overview"]["confidence"] == "High"
    assert "SearchApi.io" in body["stage_outputs"]["market_overview"]["source"]
    assert body["stage_outputs"]["trend"]["crawl_mode"] == "live"
    assert body["stage_outputs"]["trend"]["confidence"] == "High"
    assert body["stage_outputs"]["trend"]["direction"] == "up"
    assert "SearchApi.io" in body["stage_outputs"]["trend"]["source"]
    assert body["stage_outputs"]["score"]["insufficient_evidence"] is False
    assert body["stage_outputs"]["score"]["grade"] in {"A", "B"}

    mode["fail"] = True
    r_fail = client.post(
        "/api/research/run",
        json={"user_input": "亚马逊美国站宠物饮水机做一次完整选品调研", "marketplace": "US", "live_crawl": True, "bypass_cache": True},
    )
    assert r_fail.status_code == 200
    bf = r_fail.json()
    assert bf["stage_outputs"]["market_overview"]["crawl_mode"] == "failed"
    assert bf["stage_outputs"]["trend"]["crawl_mode"] == "failed"
    assert bf["stage_outputs"]["score"]["insufficient_evidence"] is True
    assert bf["stage_outputs"]["score"]["grade"] == "D"
    assert bf["stage_outputs"]["score"]["recommendation"] == "defer"


def test_research_force_full_pipeline_for_bare_keyword_and_single_topic_phrases() -> None:
    app = create_app(live_erp_default=False)
    client = TestClient(app)

    # Even bare keywords or phrases containing "趋势"/"利润" MUST run full 9-stage pipeline when force_full_pipeline=True
    for query in ("便携露营灯", "宠物饮水机趋势", "无线吸尘器毛利"):
        r = client.post(
            "/api/research/run",
            json={
                "user_input": query,
                "marketplace": "US",
                "live_crawl": False,
                "force_full_pipeline": True,
                "bypass_cache": True,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["mode"] == "full_pipeline"
        assert len(body["stages"]) == 9


def test_live_profit_payables_and_invoices_pagination_and_null_hygiene() -> None:
    app = create_app(live_erp_default=True)
    bridge = app.state.container.live_bridge

    from ecom_agent.shared.erp_client import LingxingERPClient

    assert hasattr(LingxingERPClient, "fetch_live_cached")

    class FakeFinanceERP:
        def fetch_live_cached(self, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
            p = params or {}
            if endpoint == "/api/v1/accounts-payable":
                rows = [
                    {
                        "id": 1,
                        "order_sn": "PO-001",
                        "counterparty": "广州锦禾服饰",
                        "order_status": "已确认",
                        "currency": "CNY",
                        "ordered_amount": "12000.00",
                        "due_amount": "12000.00",
                        "recorded_paid": "N/A",
                        "reversed_amount": "0.00",
                        "balance": None,
                        "evidence_status": "mismatch",
                        "voucher_ids": [],
                    },
                    {
                        "id": 2,
                        "order_sn": "PO-002",
                        "counterparty": "宁波澜禾织造",
                        "order_status": "待提交",
                        "currency": "CNY",
                        "ordered_amount": "8424.00",
                        "due_amount": "8424.00",
                        "recorded_paid": "0.00",
                        "reversed_amount": "0.00",
                        "balance": "8424.00",
                        "evidence_status": "verified",
                        "voucher_ids": [],
                    },
                ]
                off = int(p.get("offset", 0))
                lim = int(p.get("limit", 10))
                return {"mode": "live_erp", "status_code": 200, "data": {"total": len(rows), "items": rows[off : off + lim]}}
            if endpoint == "/api/v1/commercial-invoices":
                rows = [
                    {
                        "id": 11,
                        "invoice_no": "CI-S-001",
                        "direction": "sales",
                        "source_order_no": "SO-001",
                        "counterparty_name": "Alice",
                        "currency": "USD",
                        "issue_date": "2026-09-16",
                        "amount": "38.69",
                        "status": "confirmed",
                        "item_list": [{"sku": "DRS-RD-S", "description": "连衣裙"}],
                    },
                    {
                        "id": 12,
                        "invoice_no": "CI-P-002",
                        "direction": "purchase",
                        "source_order_no": "PO-001",
                        "counterparty_name": "广州锦禾服饰",
                        "currency": "CNY",
                        "issue_date": "2026-09-17",
                        "amount": "N/A",
                        "status": "draft",
                        "item_list": [],
                    },
                ]
                off = int(p.get("offset", 0))
                lim = int(p.get("limit", 10))
                return {"mode": "live_erp", "status_code": 200, "data": {"total": len(rows), "items": rows[off : off + lim]}}
            if endpoint == "/api/v1/exchange-rates":
                return {
                    "mode": "live_erp",
                    "status_code": 200,
                    "data": {"total": 1, "items": [{"base_currency": "USD", "quote_currency": "CNY", "effective_date": "2026-09-18", "rate": "7.12000000", "reason": "预算"}]},
                }
            return {"mode": "live_erp", "status_code": 404, "data": {}}

    bridge.erp = FakeFinanceERP()
    client = TestClient(app)

    # 1. Payables: "N/A" and None MUST stay None (never 0!) and filter works cleanly
    r_ap = client.get("/api/live/profit/payables?page=1&page_size=10&status=mismatch")
    assert r_ap.status_code == 200
    ap_body = r_ap.json()
    assert ap_body["connected"] is True
    assert ap_body["total"] == 1
    assert ap_body["items"][0]["order_sn"] == "PO-001"
    assert ap_body["items"][0]["recorded_paid"] is None
    assert ap_body["items"][0]["balance"] is None

    # 2. Invoices: direction filter + exchange_rates + malformed amount stays None
    r_inv = client.get("/api/live/profit/invoices?page=1&page_size=10&direction=purchase")
    assert r_inv.status_code == 200
    inv_body = r_inv.json()
    assert inv_body["connected"] is True
    assert inv_body["total"] == 1
    assert inv_body["items"][0]["invoice_no"] == "CI-P-002"
    assert inv_body["items"][0]["amount"] is None
    assert inv_body["exchange_rates"][0]["rate"] == 7.12


def test_control_plane_policy_version_delete_and_guards() -> None:
    app = create_app(live_erp_default=False)
    client = TestClient(app)

    # Register v3 (becomes active)
    r_reg = client.post(
        "/api/control-plane/policy-versions",
        json={"action": "register", "version": "v3", "low_max": 3000, "medium_max": 30000, "description": "旺季版"},
    )
    assert r_reg.status_code == 200
    assert r_reg.json()["active_policy"]["version"] == "v3"

    # Cannot delete currently active version v3
    r_del_active = client.post("/api/control-plane/policy-versions", json={"action": "delete", "version": "v3"})
    assert r_del_active.status_code == 400

    # Cannot delete built-in baseline v1 even when inactive
    r_del_v1 = client.post("/api/control-plane/policy-versions", json={"action": "delete", "version": "v1"})
    assert r_del_v1.status_code == 400

    # Switch back to v1 -> now v3 can be deleted cleanly
    r_act = client.post("/api/control-plane/policy-versions", json={"action": "activate", "version": "v1"})
    assert r_act.status_code == 200
    r_del = client.post("/api/control-plane/policy-versions", json={"action": "delete", "version": "v3"})
    assert r_del.status_code == 200
    versions = [v["version"] for v in r_del.json()["policy_versions"]]
    assert "v3" not in versions and "v1" in versions

    # Rollback after deleting v3 MUST NOT raise KeyError
    r_rb = client.post("/api/control-plane/policy-versions", json={"action": "rollback"})
    assert r_rb.status_code == 200







