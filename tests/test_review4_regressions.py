"""Review #4 Regression Tests (True API & Frontend E2E — Zero Manual Sync Shortcuts).

Covers:
- P0-1: Post-approval PO execution & workflow resume actively re-fetch fresh authoritative ERP data
        (quote deletion, supplier 503, MOQ hike, quote price hike ¥20->¥200, workflow resume after deletion).
- P0-2: Backend removes default unit_price=11.0 (HTTP 422 when omitted) + strict authoritative quote price parity
        + Frontend tab_execution.js strictly binds (sku, supplier) -> exact quote price on render & change.
- P0-3: Full supply chain pagination beyond 100 rows (105 rows, SKU #101) + strict 3-way budget governance
        (incomplete sync blocked, deleted/missing budget rule blocked, unset budget blocked unless explicit allow_unlimited_budget).
- P1-1: Malformed non-numeric FX ('N/A', 'NaN', '-5') & malformed numeric fields isolate ONLY the bad order (HTTP 200, never 500).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import subprocess
from typing import Any

from fastapi.testclient import TestClient

from ecom_agent.api.app import create_app
from ecom_agent.contexts.supply_chain.application.orchestrator import SupplyChainOrchestrator
from ecom_agent.contexts.supply_chain.domain.models import ReplenishmentRule, Supplier


class CountingLiveERPClient:
    """Mock live ERP client with cache-clear & read call counting to verify fresh authoritative reads."""

    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.read_calls: int = 0
        self.clear_cache_calls: int = 0
        self.history: list[tuple[str, dict[str, Any]]] = []

    def clear_cache(self) -> None:
        self.clear_cache_calls += 1

    def fetch_live_batch(self, requests_list: list[tuple[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for idx, (path, params) in enumerate(requests_list):
            self.read_calls += 1
            self.history.append((path, dict(params)))
            out[f"{path}|{idx}"] = self._handler(path, params)
        return out


def _ok_payload(items: list[dict[str, Any]], total: int | None = None) -> dict[str, Any]:
    return {
        "mode": "live_erp",
        "status_code": 200,
        "data": {"items": items, "total": len(items) if total is None else total},
    }


def _approve_ticket_via_api(client: TestClient, approval_id: str) -> None:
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
# Review 4 P0-1: Post-approval execute & resume actively refresh ERP & block all 5 mutations
# =============================================================================
def test_r4_p0_1_post_approval_execute_and_resume_live_refresh_all_5_mutations() -> None:
    def _build_env() -> tuple[TestClient, Any, CountingLiveERPClient, dict[str, Any]]:
        erp_state: dict[str, Any] = {
            "sup_status": 200,
            "rep_items": [
                {
                    "sku": "LIVE-EXEC-SKU",
                    "store_id": "S1",
                    "store_name": "US-S1",
                    "daily_sales": 5,
                    "local_available": 0,
                    "fba_available": 0,
                    "inbound": 0,
                    "lead_days": 10,
                    "safety_days": 4,  # target = 70
                    "moq": 50,
                }
            ],
            "quotes": [
                {
                    "sku": "LIVE-EXEC-SKU",
                    "supplier_code": "SUP-1",
                    "supplier_name": "核心工厂1",
                    "unit_price": 20.0,
                    "lead_days": 7,
                    "minimum_quantity": 50,
                    "enabled": True,
                    "status": "effective",
                }
            ],
        }

        def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
            if path == "/api/v1/replenishment":
                return _ok_payload(erp_state["rep_items"])
            if path == "/api/v1/products":
                return _ok_payload([{"sku": "LIVE-EXEC-SKU", "default_carton_qty": 10, "cost": 20.0}])
            if path == "/api/v1/suppliers":
                if erp_state["sup_status"] != 200:
                    return {"mode": "live_erp", "status_code": erp_state["sup_status"], "error": "Upstream 503", "data": {}}
                return _ok_payload([{"supplier_code": "SUP-1", "name": "核心工厂1", "status_text": "启用"}])
            if path == "/api/v1/supplier-quotes":
                return _ok_payload(erp_state["quotes"])
            return _ok_payload([])

        app = create_app(live_erp_default=True)
        fake_erp = CountingLiveERPClient(handler)
        app.state.container.erp = fake_erp
        return TestClient(app), app.state.container, fake_erp, erp_state

    # Case (a)~(d): Manual PO create -> approve -> mutate ERP (NO manual sync!) -> direct execute MUST read ERP & reject
    mutation_cases = [
        ("delete_quote", lambda st: st["quotes"].clear(), "有效报价"),
        ("suppliers_503", lambda st: st.__setitem__("sup_status", 503), "供应商主数据"),
        ("moq_hike_50_to_500", lambda st: st["quotes"][0].__setitem__("minimum_quantity", 500), "起订量"),
        ("price_hike_20_to_200", lambda st: st["quotes"][0].__setitem__("unit_price", 200.0), "price_changed"),
    ]
    for case_name, mutate_fn, expected_msg in mutation_cases:
        client, container, fake_erp, erp_state = _build_env()
        create_res = client.post(
            "/api/supply-chain/po/create",
            json={
                "sku_key": "S1::LIVE-EXEC-SKU",
                "supplier_id": "SUP-1",
                "qty": 70,
                "unit_price": 20.0,
                "idempotency_key": f"r4-p01-{case_name}",
                "role": "planner",
            },
        )
        assert create_res.status_code == 200, case_name
        po = create_res.json()
        assert po["status"] == "pending_approval", case_name
        _approve_ticket_via_api(client, po["approval_id"])

        # Mutate ERP WITHOUT calling any sync helper!
        mutate_fn(erp_state)
        reads_before = fake_erp.read_calls
        clears_before = fake_erp.clear_cache_calls

        exec_res = client.post(
            f"/api/supply-chain/po/{po['po_id']}/execute",
            json={"actor": "planner", "role": "planner"},
        )
        assert exec_res.status_code == 200, case_name
        exec_po = exec_res.json()
        assert fake_erp.read_calls > reads_before, f"{case_name}: execution MUST actively read ERP!"
        assert fake_erp.clear_cache_calls > clears_before, f"{case_name}: execution MUST bypass ERP cache!"
        assert exec_po["status"] == "rejected", f"{case_name}: expected rejected, got {exec_po}"
        assert expected_msg in exec_po["erp_receipt"]["message"], f"{case_name}: {exec_po['erp_receipt']['message']}"
        assert container.control_plane.approvals.get(po["approval_id"]).state.value == "APPROVED", case_name
        assert len(container.supply_chain.erp.orders) == 0, case_name

    # Case (e): Workflow run -> approve -> ERP deletes quote (NO manual sync!) -> direct resume MUST read ERP & FAIL
    client_wf, container_wf, fake_erp_wf, erp_state_wf = _build_env()
    wf_res = client_wf.post(
        "/api/supply-chain/workflow/run",
        json={"sku_key": "S1::LIVE-EXEC-SKU", "as_of": "2026-09-16", "idempotency_key": "r4-p01-wf", "role": "planner"},
    )
    assert wf_res.status_code == 200
    wf = wf_res.json()
    assert wf["status"] == "PENDING_APPROVAL"
    apr_id = wf["purchase_order"]["approval_id"]
    _approve_ticket_via_api(client_wf, apr_id)

    erp_state_wf["quotes"].clear()
    wf_reads_before = fake_erp_wf.read_calls
    resume_res = client_wf.post(
        f"/api/supply-chain/workflow/{wf['run_id']}/resume",
        json={"as_of": "2026-09-16", "role": "planner"},
    )
    assert resume_res.status_code == 200
    resumed = resume_res.json()
    assert fake_erp_wf.read_calls > wf_reads_before
    assert resumed["status"] == "FAILED"
    assert resumed["status"] != "COMPLETED"
    assert container_wf.control_plane.approvals.get(apr_id).state.value == "APPROVED"
    assert len(container_wf.supply_chain.erp.orders) == 0

    # Case (f): Positive control — unchanged valid ERP state executes cleanly after fresh refresh
    client_ok, container_ok, fake_erp_ok, _ = _build_env()
    c_ok = client_ok.post(
        "/api/supply-chain/po/create",
        json={
            "sku_key": "S1::LIVE-EXEC-SKU",
            "supplier_id": "SUP-1",
            "qty": 70,
            "unit_price": 20.0,
            "idempotency_key": "r4-p01-ok",
            "role": "planner",
        },
    ).json()
    _approve_ticket_via_api(client_ok, c_ok["approval_id"])
    ok_reads_before = fake_erp_ok.read_calls
    exec_ok = client_ok.post(
        f"/api/supply-chain/po/{c_ok['po_id']}/execute",
        json={"actor": "planner", "role": "planner"},
    ).json()
    assert fake_erp_ok.read_calls > ok_reads_before
    assert exec_ok["status"] == "confirmed"
    assert container_ok.control_plane.approvals.get(c_ok["approval_id"]).state.value == "EXECUTED"


# =============================================================================
# Review 4 P0-2: No ¥11 backend default + strict quote parity + frontend supplier-price binding
# =============================================================================
def test_r4_p0_2_no_default_price_strict_quote_parity_and_frontend_supplier_binding() -> None:
    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/replenishment":
            return _ok_payload([
                {
                    "sku": "PRICE-SKU",
                    "store_id": "S1",
                    "store_name": "US-S1",
                    "daily_sales": 10,
                    "local_available": 0,
                    "fba_available": 0,
                    "inbound": 0,
                    "lead_days": 14,
                    "safety_days": 6,
                    "moq": 10,
                }
            ])
        if path == "/api/v1/products":
            return _ok_payload([{"sku": "PRICE-SKU", "default_carton_qty": 10, "cost": 20.0}])
        if path == "/api/v1/suppliers":
            # Deliberately list SUP-B (¥100) BEFORE SUP-A (¥20)
            return _ok_payload([
                {"supplier_code": "SUP-B", "name": "高价快反厂B", "status_text": "启用"},
                {"supplier_code": "SUP-A", "name": "低价工厂A", "status_text": "启用"},
            ])
        if path == "/api/v1/supplier-quotes":
            return _ok_payload([
                {"sku": "PRICE-SKU", "supplier_code": "SUP-A", "supplier_name": "低价工厂A", "unit_price": 20.0, "lead_days": 14, "minimum_quantity": 10, "enabled": True, "status": "effective"},
                {"sku": "PRICE-SKU", "supplier_code": "SUP-B", "supplier_name": "高价快反厂B", "unit_price": 100.0, "lead_days": 7, "minimum_quantity": 10, "enabled": True, "status": "effective"},
            ])
        return _ok_payload([])

    app = create_app(live_erp_default=True)
    app.state.container.erp = CountingLiveERPClient(handler)
    client = TestClient(app)

    # 1. Omitting unit_price MUST return HTTP 422 (NO hidden ¥11 default!)
    r_omit_price = client.post(
        "/api/supply-chain/po/create",
        json={"sku_key": "S1::PRICE-SKU", "supplier_id": "SUP-A", "qty": 600, "idempotency_key": "r4-omit-p", "role": "planner"},
    )
    assert r_omit_price.status_code == 422

    # Omitting qty MUST also return HTTP 422
    r_omit_qty = client.post(
        "/api/supply-chain/po/create",
        json={"sku_key": "S1::PRICE-SKU", "supplier_id": "SUP-A", "unit_price": 20.0, "idempotency_key": "r4-omit-q", "role": "planner"},
    )
    assert r_omit_qty.status_code == 422

    # 2. Submitting Sup A's ¥20 for Sup B (authoritative quote ¥100) MUST be rejected!
    r_mismatch = client.post(
        "/api/supply-chain/po/create",
        json={
            "sku_key": "S1::PRICE-SKU",
            "supplier_id": "SUP-B",
            "qty": 200,
            "unit_price": 20.0,
            "idempotency_key": "r4-mismatch-b",
            "role": "planner",
        },
    )
    assert r_mismatch.status_code == 200
    assert r_mismatch.json()["status"] == "rejected"
    assert "price_mismatch" in r_mismatch.json()["erp_receipt"]["message"]

    # 3. Submitting Sup B's true ¥100 × 200 = ¥20,000 > ¥10,000 budget MUST trigger budget_conflict!
    r_true_b = client.post(
        "/api/supply-chain/po/create",
        json={
            "sku_key": "S1::PRICE-SKU",
            "supplier_id": "SUP-B",
            "qty": 200,
            "unit_price": 100.0,
            "idempotency_key": "r4-true-b",
            "role": "planner",
        },
    )
    assert r_true_b.status_code == 200
    assert r_true_b.json()["status"] == "rejected"
    assert "budget_conflict" in r_true_b.json()["erp_receipt"]["message"]
    assert len(app.state.container.control_plane.approvals.list_tickets()) == 0

    # 4. Frontend tab_execution.js E2E via Node: Sup B listed first in suppliers, quotes A=¥20 / B=¥100
    shared_js = Path(__file__).resolve().parents[1] / "frontend" / "js" / "supply_chain" / "shared.js"
    exec_js = Path(__file__).resolve().parents[1] / "frontend" / "js" / "supply_chain" / "tab_execution.js"
    node_script = f"""
const fs = require('fs');
const vm = require('vm');
const liveSc = {{
  connected: true,
  live_skus: [{{ sku: 'PRICE-SKU', sku_key: 'S1::PRICE-SKU', store_name: 'US-S1', unit_cost: 20, agent_suggested_qty: 200, moq: 10 }}],
  suppliers: [
    {{ supplier_code: 'SUP-B', name: '高价快反厂B', status_text: '启用' }},
    {{ supplier_code: 'SUP-A', name: '低价工厂A', status_text: '启用' }},
    {{ supplier_code: 'SUP-NOQ', name: '无报价厂C', status_text: '启用' }},
  ],
  supplier_enabled_map: {{ 'SUP-B': true, 'SUP-A': true, 'SUP-NOQ': true }},
  quotes: [
    {{ sku: 'PRICE-SKU', supplier_code: 'SUP-A', supplier_name: '低价工厂A', unit_price: 20, minimum_quantity: 10, lead_days: 14, enabled: true, status: 'effective' }},
    {{ sku: 'PRICE-SKU', supplier_code: 'SUP-B', supplier_name: '高价快反厂B', unit_price: 100, minimum_quantity: 10, lead_days: 7, enabled: true, status: 'effective' }},
  ],
}};
(async () => {{
  async function runScenario(handoff) {{
    const listeners = {{}};
    const elems = {{}};
    function mkEl(id) {{
      if (!elems[id]) elems[id] = {{ id, value: '', checked: false, style: {{}}, innerHTML: '', addEventListener: (ev, fn) => {{ listeners[id + ':' + ev] = fn; }} }};
      return elems[id];
    }}
    const sandbox = {{
      window: {{}},
      document: {{ getElementById: id => mkEl(id) }},
      EcomAPI: {{
        esc: s => String(s ?? ''),
        badge: t => String(t),
        toast: () => {{}},
        get: async (url) => {{
          if (url === '/api/live/supply-chain') return liveSc;
          if (url === '/api/supply-chain/runs') return {{ runs: [], purchase_orders: [], erp_orders: [] }};
          if (url === '/api/control-plane/state') return {{ approvals: [] }};
          return {{ items: [], total: 0, page: 1, total_pages: 1 }};
        }},
        post: async () => ({{ status: 'pending_approval' }}),
      }},
      setTimeout: () => 0,
      clearTimeout: () => {{}},
      console, Date, Number, Math, Array, Object, String, Boolean, Set, JSON,
    }};
    vm.runInNewContext(fs.readFileSync({json.dumps(str(shared_js))}, 'utf8'), sandbox);
    vm.runInNewContext(fs.readFileSync({json.dumps(str(exec_js))}, 'utf8'), sandbox);
    const stage = {{ innerHTML: '', querySelectorAll: () => [] }};
    const ctx = {{ todayStr: '2026-09-16', pendingContext: {{ execution: handoff }}, switchSubtab: () => {{}}, getActiveSub: () => 'execution' }};
    await sandbox.window.SupplyChainUI.renderExecutionTab(stage, ctx);

    const initialSup = elems['po-sup'].value;
    const initialPrice = elems['po-price'].value;

    // Switch supplier to SUP-B -> price MUST update to 100
    elems['po-sup'].value = 'SUP-B';
    listeners['po-sup:change']({{ target: elems['po-sup'] }});
    const afterBPrice = elems['po-price'].value;

    // Switch supplier to SUP-A -> price MUST update to 20
    elems['po-sup'].value = 'SUP-A';
    listeners['po-sup:change']({{ target: elems['po-sup'] }});
    const afterAPrice = elems['po-price'].value;

    // Switch supplier to SUP-NOQ (no quote) -> price MUST clear to ''
    elems['po-sup'].value = 'SUP-NOQ';
    listeners['po-sup:change']({{ target: elems['po-sup'] }});
    const afterNoQPrice = elems['po-price'].value;

    return {{ initialSup, initialPrice, afterBPrice, afterAPrice, afterNoQPrice }};
  }}
  const s1 = await runScenario(null);
  const s2 = await runScenario({{ sku: 'S1::PRICE-SKU', supplier_id: 'SUP-B', qty: 200 }});
  console.log(JSON.stringify({{ s1, s2 }}));
}})();
"""
    proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=True)
    fe = json.loads(proc.stdout.strip())
    # Default render picks SUP-A with ¥20 (consistent pair!), NEVER SUP-B with ¥20!
    assert fe["s1"]["initialSup"] == "SUP-A" and fe["s1"]["initialPrice"] == "20"
    assert fe["s1"]["afterBPrice"] == "100"
    assert fe["s1"]["afterAPrice"] == "20"
    assert fe["s1"]["afterNoQPrice"] == ""
    # Handoff selecting SUP-B immediately binds ¥100 (NEVER ¥20!)
    assert fe["s2"]["initialSup"] == "SUP-B" and fe["s2"]["initialPrice"] == "100"


# =============================================================================
# Review 4 P0-3: 105-row supply chain pagination + missing budget rule & incomplete sync guards
# =============================================================================
def test_r4_p0_3_supply_chain_pagination_105_rows_missing_budget_and_incomplete_sync() -> None:
    all_105_rep = [
        {
            "sku": f"PAG-SKU-{i:03d}",
            "store_id": "ST1",
            "store_name": "US-Main",
            "daily_sales": 10,
            "local_available": 0,
            "fba_available": 0,
            "inbound": 0,
            "lead_days": 14,
            "safety_days": 6,
            "moq": 10,
        }
        for i in range(1, 106)  # PAG-SKU-101 is the 101st row!
    ]
    erp_mode = {"fail_page2": False, "delete_sku_101": False}

    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        off = int(params.get("offset") or 0)
        lim = int(params.get("limit") or 100)
        if path == "/api/v1/replenishment":
            if off >= 100 and erp_mode["fail_page2"]:
                return {"mode": "live_erp", "status_code": 503, "error": "Page 2 timeout", "data": {}}
            rows = [r for r in all_105_rep if not (erp_mode["delete_sku_101"] and r["sku"] == "PAG-SKU-101")]
            return _ok_payload(rows[off : off + lim], total=len(rows))
        if path == "/api/v1/products":
            return _ok_payload([{"sku": "PAG-SKU-101", "default_carton_qty": 10, "cost": 20.0}, {"sku": "PAG-SKU-001", "default_carton_qty": 10, "cost": 20.0}])
        if path == "/api/v1/suppliers":
            return _ok_payload([{"supplier_code": "SUP-1", "name": "分页工厂", "status_text": "启用"}])
        if path == "/api/v1/supplier-quotes":
            return _ok_payload([
                {"sku": "PAG-SKU-101", "supplier_code": "SUP-1", "supplier_name": "分页工厂", "unit_price": 20.0, "lead_days": 7, "minimum_quantity": 10, "enabled": True, "status": "effective"},
                {"sku": "PAG-SKU-001", "supplier_code": "SUP-1", "supplier_name": "分页工厂", "unit_price": 20.0, "lead_days": 7, "minimum_quantity": 10, "enabled": True, "status": "effective"},
            ])
        return _ok_payload([])

    app = create_app(live_erp_default=True)
    app.state.container.erp = CountingLiveERPClient(handler)
    client = TestClient(app)

    # 1. Row #101 (PAG-SKU-101): 600 * ¥20 = ¥12,000 > ¥10,000 default budget -> auto-paginated & intercepted!
    r_101 = client.post(
        "/api/supply-chain/po/create",
        json={"sku_key": "ST1::PAG-SKU-101", "supplier_id": "SUP-1", "qty": 600, "unit_price": 20.0, "idempotency_key": "r4-101", "role": "planner"},
    )
    assert r_101.status_code == 200
    assert r_101.json()["status"] == "rejected"
    assert "budget_conflict" in r_101.json()["erp_receipt"]["message"]

    # 2. ERP deletes replenishment record for PAG-SKU-101 while keeping supplier quote -> MUST reject (missing_budget_rule)!
    erp_mode["delete_sku_101"] = True
    r_del = client.post(
        "/api/supply-chain/po/create",
        json={"sku_key": "ST1::PAG-SKU-101", "supplier_id": "SUP-1", "qty": 600, "unit_price": 20.0, "idempotency_key": "r4-101-del", "role": "planner"},
    )
    assert r_del.status_code == 200
    assert r_del.json()["status"] == "rejected"
    assert "missing_budget_rule" in r_del.json()["erp_receipt"]["message"]

    # 3. Incomplete pagination (page 2 returns 503) -> MUST fail-closed even for page-1 SKU!
    erp_mode["delete_sku_101"] = False
    erp_mode["fail_page2"] = True
    r_trunc = client.post(
        "/api/supply-chain/po/create",
        json={"sku_key": "ST1::PAG-SKU-001", "supplier_id": "SUP-1", "qty": 100, "unit_price": 20.0, "idempotency_key": "r4-trunc", "role": "planner"},
    )
    assert r_trunc.status_code == 200
    assert r_trunc.json()["status"] == "rejected"
    assert "同步不完整" in r_trunc.json()["erp_receipt"]["message"]
    assert len(app.state.container.control_plane.approvals.list_tickets()) == 0

    # 4. Explicit allow_unlimited_budget=True vs unset budget=None (allow_unlimited_budget=False)
    orch = SupplyChainOrchestrator()
    orch.store.suppliers["UNLIM-SKU"] = [Supplier("SUP-B", "深圳快反智造厂", Decimal("20"), lead_time_days=7, moq=10, compliance="ok")]
    orch.store.rules["UNLIM-SKU"] = ReplenishmentRule(
        sku_key="UNLIM-SKU", lead_time_days=10, safety_days=5, moq=10, carton=10, unit_cost=Decimal("20"), budget=None, allow_unlimited_budget=False
    )
    po_unset = orch.create_purchase_order("UNLIM-SKU", "SUP-B", 600, Decimal("20"), "k-unset-bud", date(2026, 9, 16))
    assert po_unset.status == "rejected"
    assert "missing_budget_limit" in po_unset.erp_receipt.message

    orch.store.rules["UNLIM-SKU"] = ReplenishmentRule(
        sku_key="UNLIM-SKU", lead_time_days=10, safety_days=5, moq=10, carton=10, unit_cost=Decimal("20"), budget=None, allow_unlimited_budget=True
    )
    po_unlim = orch.create_purchase_order("UNLIM-SKU", "SUP-B", 600, Decimal("20"), "k-unlim-bud", date(2026, 9, 16))
    assert po_unlim.status == "pending_approval"


# =============================================================================
# Review 4 P1-1: Malformed FX ('N/A', 'NaN', '-5') & malformed numeric fields -> HTTP 200 isolated
# =============================================================================
def test_r4_p1_1_malformed_fx_and_numeric_fields_isolated_never_http_500() -> None:
    fx_box: dict[str, Any] = {"val": 8.0}

    def handler(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/v1/sales-orders":
            return _ok_payload([
                {
                    "order_sn": "SO-EUR-GOOD",
                    "order_time": "2025-12-10T00:00:00Z",
                    "currency": "EUR",
                    "transaction_type": "sale",
                    "item_list": [{"sku": "EUR-FX-MIX", "quantity": 1}],
                    "economics": {
                        "gross_cents": 10000,
                        "fee_cents": 1000,
                        "refund_cents": 0,
                        "settlement_cents": 9000,
                        "cogs_cny_cents": 16000,
                        "fx_cny_per_eur": 8.0,
                    },
                },
                {
                    "order_sn": "SO-EUR-SECOND",
                    "order_time": "2025-12-11T00:00:00Z",
                    "currency": "EUR",
                    "transaction_type": "sale",
                    "item_list": [{"sku": "EUR-FX-MIX", "quantity": 1}],
                    "economics": {
                        "gross_cents": 10000,
                        "fee_cents": 1000,
                        "refund_cents": 0,
                        "settlement_cents": 9000,
                        "cogs_cny_cents": 16000,
                        "fx_cny_per_eur": fx_box["val"],
                    },
                },
            ])
        if path == "/api/v1/accounts-receivable":
            sn = params.get("order_sn")
            if sn == "SO-EUR-SECOND":
                return _ok_payload([
                    {"order_sn": sn, "due_amount": "N/A", "currency": "EUR", "period": "2025-12", "transaction_type": "sale", "recorded_paid": None, "balance": None, "evidence_status": "verified"}
                ])
            return _ok_payload([
                {"order_sn": sn, "due_amount": 100.0, "currency": "EUR", "period": "2025-12", "transaction_type": "sale", "recorded_paid": 100.0, "balance": 0.0, "evidence_status": "verified"}
            ])
        return _ok_payload([])

    app = create_app(live_erp_default=True)
    app.state.container.erp = CountingLiveERPClient(handler)
    client = TestClient(app)

    # Normal 8.0 -> HTTP 200, 2 valid orders
    fx_box["val"] = 8.0
    r_ok = client.get("/api/live/profit/sku-bridge?sku=EUR-FX-MIX&date_from=2025-12-01&date_to=2025-12-31")
    assert r_ok.status_code == 200
    assert r_ok.json()["valid_order_count"] == 2
    assert r_ok.json()["missing_fx_count"] == 0

    # Malformed / missing values: None, "", "N/A", "NaN", "-5" -> ALL HTTP 200, 1 valid + 1 isolated!
    for bad_fx in (None, "", "N/A", "NaN", "-5"):
        fx_box["val"] = bad_fx
        r_bad = client.get("/api/live/profit/sku-bridge?sku=EUR-FX-MIX&date_from=2025-12-01&date_to=2025-12-31")
        assert r_bad.status_code == 200, f"bad_fx={bad_fx!r} crashed with HTTP {r_bad.status_code}"
        body = r_bad.json()
        assert body["valid_order_count"] == 1, f"bad_fx={bad_fx!r}"
        assert body["missing_fx_count"] == 1, f"bad_fx={bad_fx!r}"
        assert body["missing_fx_orders"][0]["order_sn"] == "SO-EUR-SECOND"
        assert body["summary"]["contribution_profit"] == 70.0
        assert body["calculation_complete"] is False

    # Reconcile endpoint with due_amount="N/A" -> MUST return HTTP 200 & isolate as hypothesis (never 500!)
    r_rec = client.get("/api/live/profit/reconcile?sku=EUR-FX-MIX&date_from=2025-12-01&date_to=2025-12-31")
    assert r_rec.status_code == 200
    by_sn = {row["order_sn"]: row for row in r_rec.json()["main_rows"]}
    assert by_sn["SO-EUR-GOOD"]["category"] == "confirmed"
    assert by_sn["SO-EUR-SECOND"]["category"] == "hypothesis"
    assert by_sn["SO-EUR-SECOND"]["actual_due"] is None
