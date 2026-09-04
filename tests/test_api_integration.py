"""Integration tests for FastAPI REST endpoints, Data Lab & Light-Theme Static Frontend."""

from fastapi.testclient import TestClient

from ecom_agent.api.app import create_app


def test_api_end_to_end_and_frontend():
    app = create_app()
    client = TestClient(app)

    # Light-theme HTML & CSS served cleanly
    idx = client.get("/")
    assert idx.status_code == 200
    assert "智航跨境 ERP" in idx.text

    css = client.get("/static/styles.css")
    assert css.status_code == 200
    assert "--bg-canvas: #f4f7fb" in css.text

    # Health & Overview
    assert client.get("/api/health").status_code == 200
    ov = client.get("/api/overview").json()
    assert ov["kpis"]["supply_chain_golden_pass"] == "8/8"
    assert len(ov["opensource_evaluation"]) == 4

    # Module 1: Research
    res = client.post("/api/research/run", json={"user_input": "亚马逊美国站宠物饮水机做一次完整选品调研"}).json()
    assert res["mode"] == "full_pipeline" and len(res["stages"]) == 9

    # Module 2: Supply Chain + RBAC 403
    assert client.post("/api/supply-chain/workflow/run", json={"sku_key": "store-A_T恤_白_M", "role": "viewer"}).status_code == 403
    wf = client.post("/api/supply-chain/workflow/run", json={"sku_key": "store-A_T恤_白_M", "role": "planner", "idempotency_key": "int-1"}).json()
    assert wf["status"] == "PENDING_APPROVAL"

    # Module 3: Profit
    pb = client.post("/api/profit/bridge", json={}).json()
    assert pb["contribution_profit"] == 300.0 and pb["contribution_rate_pct"] == 35.29

    # Module 4: Ads
    ads = client.get("/api/ads/funnel").json()
    assert ads["weighted_vs_row_mean_demo"]["groups"][0]["weighted_metrics"]["acos_pct"] == 14.71

    # Module 5 & Data Lab (client role ignored!)
    kb = client.post(
        "/data-lab/knowledge/search",
        json={"query": "paid_cents", "role": "teacher"},
        headers={"X-API-Key": "student-demo-key"},
    ).json()
    assert kb["resolved_role"] == "student"
    assert all(h["role"] == "student" for h in kb["hits"])

    # Lingxing 26 ERP endpoints
    erp = client.get("/api/erp/endpoints").json()
    assert erp["total"] == 26
    probe = client.post("/api/erp/probe", json={"path": "/api/v1/products", "live": False}).json()
    assert probe["status_code"] == 200
