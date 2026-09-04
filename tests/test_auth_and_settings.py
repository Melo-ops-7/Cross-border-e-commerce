"""Automated tests for Backend Auth, Registration, Admin RBAC Governance & Clean System Settings."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from ecom_agent.api.app import create_app


def _make_auth_client() -> TestClient:
    app = create_app(live_erp_default=False, require_auth=True, auth_db_path=":memory:")
    return TestClient(app)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_unauthenticated_blocked_and_public_endpoints_accessible():
    client = _make_auth_client()

    # Public routes must work without token
    assert client.get("/api/health").status_code == 200
    demo_resp = client.get("/api/auth/demo-accounts")
    assert demo_resp.status_code == 200
    accounts = demo_resp.json()["accounts"]
    assert len(accounts) == 11
    usernames = {a["username"] for a in accounts}
    assert "admin" in usernames
    assert {"director", "pm_manager", "finance", "planner", "buyer", "ads_lead", "ops_manager", "cs_agent", "compliance", "viewer"} <= usernames

    # Protected routes must enforce 401
    for path in ("/api/overview", "/api/settings/status", "/api/supply-chain/runs", "/api/auth/me", "/api/auth/users"):
        r = client.get(path)
        assert r.status_code == 401, f"Expected 401 for {path}, got {r.status_code}"


def test_register_viewer_rbac_and_admin_permission_grant_flow():
    client = _make_auth_client()

    # 1. Self-register a new account -> defaults to viewer
    reg = client.post(
        "/api/auth/register",
        json={"username": "new_ops", "password": "Password123", "display_name": "新同事小李"},
    )
    assert reg.status_code == 200
    reg_body = reg.json()
    new_token = reg_body["token"]
    new_user = reg_body["user"]
    assert new_user["role"] == "viewer"
    assert new_user["sc_role"] == "viewer"
    assert new_user["is_admin"] is False
    assert new_user["can_manage_users"] is False

    # Duplicate username rejected with 409
    dup = client.post(
        "/api/auth/register",
        json={"username": "new_ops", "password": "Password123", "display_name": "重复账号"},
    )
    assert dup.status_code == 409

    # 2. Newly registered viewer can read overview & settings status, but CANNOT spoof role or mutate
    assert client.get("/api/overview", headers=_bearer(new_token)).status_code == 200
    assert client.get("/api/settings/status", headers=_bearer(new_token)).status_code == 200

    # Attempt to spoof role='planner' on PO creation must still be blocked with 403!
    spoof_po = client.post(
        "/api/supply-chain/po/create",
        headers=_bearer(new_token),
        json={
            "sku_key": "store-A_T恤_白_M",
            "supplier_id": "SUP-B",
            "qty": 240,
            "unit_price": 11.0,
            "idempotency_key": "spoof-po-1",
            "role": "planner",
        },
    )
    assert spoof_po.status_code == 403
    assert client.get("/api/auth/users", headers=_bearer(new_token)).status_code == 403
    assert client.post("/api/control-plane/autonomy", headers=_bearer(new_token), json={"autonomy_level": "auto"}).status_code == 403
    assert client.post("/api/service/knowledge/publish", headers=_bearer(new_token), json={"version": "v9.0"}).status_code == 403
    assert client.get("/api/erp/endpoints", headers=_bearer(new_token)).status_code == 403

    # 3. Super Admin logs in and grants permissions to new_ops
    admin_login = client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123"})
    assert admin_login.status_code == 200
    admin_token = admin_login.json()["token"]
    assert admin_login.json()["user"]["is_admin"] is True

    users_resp = client.get("/api/auth/users", headers=_bearer(admin_token))
    assert users_resp.status_code == 200
    assert len(users_resp.json()["users"]) == 12

    grant = client.put(
        f"/api/auth/users/{new_user['id']}/permissions",
        headers=_bearer(admin_token),
        json={
            "role": "buyer",
            "extra_permissions": ["supply_chain_plan", "approve_procurement", "approve_finance"],
            "is_active": True,
            "display_name": "新同事小李",
        },
    )
    assert grant.status_code == 200
    updated_u = grant.json()["user"]
    assert updated_u["role"] == "buyer"
    assert updated_u["sc_role"] == "planner"  # Elevated by supply_chain_plan!
    assert "采购经理" in updated_u["approver_names"]
    assert "财务" in updated_u["approver_names"]

    # 4. Now new_ops can create a PO, approve it using granted '采购经理' permission, and execute it!
    po_res = client.post(
        "/api/supply-chain/po/create",
        headers=_bearer(new_token),
        json={
            "sku_key": "store-A_T恤_白_M",
            "supplier_id": "SUP-B",
            "qty": 240,
            "unit_price": 11.0,
            "idempotency_key": "granted-po-1",
            "order_date": "2026-09-16",
        },
    )
    assert po_res.status_code == 200
    po_data = po_res.json()
    assert po_data["status"] == "pending_approval"
    apr_id = po_data["approval_id"]
    assert apr_id

    apr_res = client.post(
        f"/api/control-plane/approvals/{apr_id}/action",
        headers=_bearer(new_token),
        json={"action": "approve", "approver": "buyer"},
    )
    assert apr_res.status_code == 200
    assert apr_res.json()["state"] == "APPROVED"

    exec_res = client.post(
        f"/api/supply-chain/po/{po_data['po_id']}/execute",
        headers=_bearer(new_token),
        json={},
    )
    assert exec_res.status_code == 200
    assert exec_res.json()["status"] == "confirmed"


def test_admin_can_override_any_multilevel_approval_and_protects_last_admin():
    client = _make_auth_client()
    admin_login = client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123"})
    admin_token = admin_login.json()["token"]
    admin_id = admin_login.json()["user"]["id"]

    # Create a high-risk multi-level approval ticket via control plane (> 500,000 CNY -> requires 采购经理 + 财务 + 负责人)
    route_res = client.post(
        "/api/control-plane/route",
        headers=_bearer(admin_token),
        json={
            "action_type": "create_purchase_order",
            "object_ref": "BIG-SKU-001",
            "amount": 600000.0,
            "currency": "CNY",
            "idempotency_key": "high-risk-admin-test",
        },
    )
    assert route_res.status_code == 200
    apr_id = route_res.json()["approval_id"]
    assert len(route_res.json()["required_approvers"]) == 3

    # Super Admin approves directly in one click regardless of 3-approver chain!
    apr_res = client.post(
        f"/api/control-plane/approvals/{apr_id}/action",
        headers=_bearer(admin_token),
        json={"action": "approve", "approver": "超级管理员"},
    )
    assert apr_res.status_code == 200
    assert apr_res.json()["state"] == "APPROVED"

    # Cannot demote or disable the only active admin
    demote = client.put(
        f"/api/auth/users/{admin_id}/permissions",
        headers=_bearer(admin_token),
        json={"role": "viewer", "extra_permissions": [], "is_active": True},
    )
    assert demote.status_code == 400

    # Cannot delete built-in demo account
    users = client.get("/api/auth/users", headers=_bearer(admin_token)).json()["users"]
    viewer_builtin = next(u for u in users if u["username"] == "viewer")
    del_builtin = client.delete(f"/api/auth/users/{viewer_builtin['id']}", headers=_bearer(admin_token))
    assert del_builtin.status_code == 400

    # Register & delete custom user; confirm token immediately invalidated
    reg = client.post("/api/auth/register", json={"username": "temp_user", "password": "Password123", "display_name": "临时账号"})
    temp_token = reg.json()["token"]
    temp_id = reg.json()["user"]["id"]
    assert client.get("/api/auth/me", headers=_bearer(temp_token)).status_code == 200

    del_custom = client.delete(f"/api/auth/users/{temp_id}", headers=_bearer(admin_token))
    assert del_custom.status_code == 200
    assert client.get("/api/auth/me", headers=_bearer(temp_token)).status_code == 401

    # Logout invalidates admin token
    assert client.post("/api/auth/logout", headers=_bearer(admin_token)).status_code == 200
    assert client.get("/api/auth/me", headers=_bearer(admin_token)).status_code == 401


def test_settings_status_and_frontend_clean_of_dev_and_infra_leaks():
    client = _make_auth_client()
    token = client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123"}).json()["token"]

    st = client.get("/api/settings/status", headers=_bearer(token))
    assert st.status_code == 200
    raw = st.text.lower()
    for forbidden in ("47.107.76.124", "/api/v1/", "deepseek", "searchapi", "serpapi"):
        assert forbidden not in raw, f"Settings status leaked forbidden token: {forbidden}"

    fe_root = Path(__file__).resolve().parents[1] / "frontend"
    index_html = (fe_root / "index.html").read_text(encoding="utf-8")
    assert "ERP 接口管理" not in index_html
    assert "系统设置" in index_html
    assert "top-identity-select" not in index_html
    assert "btn-toggle-erp" not in index_html
    assert "auth-gate" in index_html

    for rel in (
        "js/views_settings.js",
        "js/views_research.js",
        "js/views_profit.js",
        "js/views_ads.js",
        "js/views_service.js",
        "js/main.js",
        "js/supply_chain/tab_replenishment.js",
        "js/supply_chain/tab_procurement.js",
        "js/supply_chain/tab_execution.js",
        "js/supply_chain/tab_arrivals.js",
        "js/supply_chain/tab_workflow.js",
        "js/supply_chain/tab_control_plane.js",
    ):
        txt = (fe_root / rel).read_text(encoding="utf-8")
        for forbidden in ("47.107.76.124", "领星实时只读", "本地模拟入单", "teacher-admin-key", "常用演示订单"):
            assert forbidden not in txt, f"{rel} still contains dev/demo text: {forbidden}"
