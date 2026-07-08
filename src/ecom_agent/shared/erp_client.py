"""Lingxing-style Mock ERP 26-Endpoint Client Adapter.

Implements all 26 endpoints documented in docs/ERP接口测试记录.xlsx:
Base URL: https://47.107.76.124/lingxing-erp
Auth: POST /api/auth-server/oauth/access-token {appId, appSecret} -> Bearer token

Safety Rule (Excel Row 12):
- By default runs in offline/golden mode unless live mode is requested.
- Live probing strictly restricts to safe read-only GET endpoints + OAuth token
  retrieval so shared ERP data is never polluted.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import time
from typing import Any, Optional

import httpx

from ecom_agent.shared.config import PlatformSettings, settings as default_settings


@dataclass(frozen=True)
class ERPEndpointSpec:
    index: int
    category: str
    path: str
    method: str
    auth: str
    description: str
    module_mapping: str
    sample_query: dict[str, Any]


LINGXING_ENDPOINTS: list[ERPEndpointSpec] = [
    ERPEndpointSpec(1, "系统", "/api/health", "GET", "无", "健康检查，返回服务状态与版本", "全平台探活", {}),
    ERPEndpointSpec(2, "认证", "/api/auth-server/oauth/access-token", "POST", "Body账号", "本地认证获取 access-token", "鉴权换取 Bearer Token", {}),
    ERPEndpointSpec(3, "认证", "/api/v1/me", "GET", "Bearer", "当前管理员信息与权限范围", "租户与角色核验", {}),
    ERPEndpointSpec(4, "库存", "/api/v1/inventory", "GET", "Bearer", "查询库存（本地/FBA/海外仓）", "供应链 InventoryRepository (on_hand/fba/reserved)", {"inventory_scope": "local", "limit": 5}),
    ERPEndpointSpec(5, "库存", "/api/v1/stock/balances", "GET", "Bearer", "库存批次质量分类（可用/次品/不可用）", "供应链 InventorySnapshot (unavailable)", {"limit": 5}),
    ERPEndpointSpec(6, "库存", "/api/v1/stock/transfers", "GET", "Bearer", "调拨在途与接收状态", "供应链 InTransitRepository", {"limit": 5}),
    ERPEndpointSpec(7, "商品", "/api/v1/products", "GET", "Bearer", "产品主数据（成本/售价/MOQ/交期/箱规）", "供应链 RuleRepository", {"limit": 5}),
    ERPEndpointSpec(8, "供应商", "/api/v1/suppliers", "GET", "Bearer", "供应商主数据", "供应链 SupplierRepository", {"limit": 5}),
    ERPEndpointSpec(9, "供应商", "/api/v1/supplier-quotes", "GET", "Bearer", "供应商报价及版本历史", "供应链 Supplier 报价/MOQ/交期", {"limit": 5}),
    ERPEndpointSpec(10, "补货", "/api/v1/replenishment", "GET", "Bearer", "补货建议（含日均/在途/建议量）", "供应链口径对比参考", {"limit": 5}),
    ERPEndpointSpec(11, "销售", "/api/v1/sales-orders", "GET", "Bearer", "销售订单（含明细 item_list 与 economics）", "供应链销量窗口 + 利润经济字段 + 客服订单事实", {"limit": 5}),
    ERPEndpointSpec(12, "销售", "/api/v1/sales-report", "GET", "Bearer", "服务端销售与贡献利润汇总", "利润与对账口径穿透", {"kind": "profit", "granularity": "month"}),
    ERPEndpointSpec(13, "报表", "/api/v1/dashboard", "GET", "Bearer", "仪表盘（净销售/趋势/告警）", "控制塔总览看板", {}),
    ERPEndpointSpec(14, "物流", "/api/v1/shipments", "GET", "Bearer", "货件（含预计到达/已收）", "供应链 InTransit ETA", {"limit": 5}),
    ERPEndpointSpec(15, "采购", "/api/v1/purchase-orders", "GET", "Bearer", "采购单查询（含 custom_order_sn 幂等键）", "供应链 ERPPort 回读与幂等", {"limit": 5}),
    ERPEndpointSpec(16, "审批", "/api/v1/approvals", "GET", "Bearer", "审批单查询", "控制面审批链对接", {"limit": 5}),
    ERPEndpointSpec(17, "审计", "/api/v1/audit-logs", "GET", "Bearer", "审计日志查询", "控制面审计留痕", {"limit": 5}),
    ERPEndpointSpec(18, "财务", "/api/v1/exchange-rates", "GET", "Bearer", "汇率配置（未来生效汇率，不改历史单）", "利润与对账未来汇率配置", {"limit": 5}),
    ERPEndpointSpec(19, "财务", "/api/v1/exchange-rates/history", "GET", "Bearer", "订单历史汇率（按单保存，1 USD = rate CNY）", "利润与对账历史成本折算", {"limit": 5}),
    ERPEndpointSpec(20, "财务", "/api/v1/commercial-invoices", "GET", "Bearer", "商业发票（销售/采购）", "利润与对账发票三单匹配", {"limit": 5}),
    ERPEndpointSpec(21, "财务", "/api/v1/accounts-receivable", "GET", "Bearer", "应收账款", "利润与对账应收核对", {"limit": 5}),
    ERPEndpointSpec(22, "财务", "/api/v1/accounts-payable", "GET", "Bearer", "应付账款", "利润与对账应付核对", {"limit": 5}),
    ERPEndpointSpec(23, "广告", "/api/v1/ad-traffic", "GET", "Bearer", "广告日事实（keywords/search-terms/placement）", "广告与经营漏斗与下钻", {"limit": 5}),
    ERPEndpointSpec(24, "广告", "/api/v1/ad-report", "GET", "Bearer", "广告汇总报表（ACOS/ROAS）", "广告与经营月度汇总", {"granularity": "month"}),
    ERPEndpointSpec(25, "客服", "/api/v1/sales-returns", "GET", "Bearer", "退货单（RMA 各阶段）", "客服与退货 RMA 根因分析", {"limit": 5}),
    ERPEndpointSpec(26, "库存", "/api/v1/inventory-aging", "GET", "Bearer", "库存账龄分桶", "供应链库龄与滞销风险分析", {"limit": 5}),
]


class LingxingERPClient:
    """Safe HTTP client for Lingxing-style ERP with deterministic offline fallback."""

    def __init__(self, config: Optional[PlatformSettings] = None) -> None:
        self._config = config or default_settings
        self._access_token: Optional[str] = None
        self._cache: dict[str, tuple[float, Any]] = {}
        self._cache_ttl_sec: float = 60.0

    def fetch_live_cached(self, path: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Cached read-only live GET call to Lingxing ERP (60s TTL for snappy UI switching)."""
        cache_key = f"{path}|{sorted((params or {}).items())}"
        now = time.time()
        hit = self._cache.get(cache_key)
        if hit is not None and (now - hit[0]) < self._cache_ttl_sec:
            return hit[1]
        res = self.probe_endpoint(path, params=params, live=True)
        if res.get("status_code") == 200 and res.get("mode") == "live_erp":
            self._cache[cache_key] = (now, res)
        return res

    def fetch_live_batch(self, specs: list[tuple[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
        """Concurrently fetch multiple read-only Lingxing ERP endpoints after priming OAuth token once."""
        if not self._access_token:
            try:
                self.authenticate()
            except Exception:
                pass
        results: dict[str, dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=min(6, max(1, len(specs)))) as pool:
            futs = {
                f"{path}|{idx}": (path, pool.submit(self.fetch_live_cached, path, params))
                for idx, (path, params) in enumerate(specs)
            }
            for key, (path, fut) in futs.items():
                try:
                    results[key] = fut.result(timeout=15.0)
                except Exception as exc:
                    results[key] = {"mode": "live_erp_fallback", "status_code": 503, "endpoint": path, "error": str(exc)}
        return results

    def clear_cache(self) -> None:
        self._cache.clear()

    def list_endpoints(self) -> list[dict[str, Any]]:
        return [
            {
                "index": ep.index,
                "category": ep.category,
                "method": ep.method,
                "path": ep.path,
                "full_url": f"{self._config.erp_base_url}{ep.path}",
                "auth": ep.auth,
                "description": ep.description,
                "module_mapping": ep.module_mapping,
                "sample_query": ep.sample_query,
            }
            for ep in LINGXING_ENDPOINTS
        ]

    def authenticate(
        self,
        base_url: Optional[str] = None,
        app_id: Optional[str] = None,
        app_secret: Optional[str] = None,
    ) -> str:
        url = f"{(base_url or self._config.erp_base_url).rstrip('/')}/api/auth-server/oauth/access-token"
        payload = {
            "appId": app_id or self._config.erp_app_id,
            "appSecret": app_secret or self._config.erp_app_secret,
        }
        with httpx.Client(timeout=10.0, verify=False) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            body = resp.json()
            token = body.get("data", {}).get("access_token")
            if not token:
                raise RuntimeError("ERP 认证响应未返回 access_token")
            self._access_token = str(token)
            return self._access_token

    def probe_endpoint(
        self,
        path: str,
        params: Optional[dict[str, Any]] = None,
        live: bool = False,
        base_url: Optional[str] = None,
        app_id: Optional[str] = None,
        app_secret: Optional[str] = None,
    ) -> dict[str, Any]:
        """Probe any of the 26 documented endpoints (offline mock or safe live GET)."""
        spec = next((e for e in LINGXING_ENDPOINTS if e.path == path), None)
        if spec is None:
            raise ValueError(f"未在 26 接口白名单中找到路径: {path}")

        query = params if params is not None else dict(spec.sample_query)
        if not live:
            return {
                "mode": "offline_golden_stub",
                "status_code": 200,
                "endpoint": path,
                "method": spec.method,
                "description": spec.description,
                "data": self._mock_response(path),
            }

        target_base = (base_url or self._config.erp_base_url).rstrip("/")
        if spec.method != "GET" and path != "/api/auth-server/oauth/access-token":
            raise PermissionError("安全限制：线上 ERP 探针仅允许只读 GET 接口，禁止写操作污染共享数据。")

        try:
            headers: dict[str, str] = {}
            if spec.auth == "Bearer":
                token = self._access_token or self.authenticate(target_base, app_id, app_secret)
                headers["Authorization"] = f"Bearer {token}"
            with httpx.Client(timeout=12.0, verify=False) as client:
                if path == "/api/auth-server/oauth/access-token":
                    token = self.authenticate(target_base, app_id, app_secret)
                    return {
                        "mode": "live_erp",
                        "status_code": 200,
                        "endpoint": path,
                        "method": "POST",
                        "data": {"code": 0, "message": "ok", "data": {"token_type": "Bearer", "access_token_masked": token[:8] + "***"}},
                    }
                resp = client.get(f"{target_base}{path}", headers=headers, params=query)
                if resp.status_code == 401 and spec.auth == "Bearer":
                    token = self.authenticate(target_base, app_id, app_secret)
                    headers["Authorization"] = f"Bearer {token}"
                    resp = client.get(f"{target_base}{path}", headers=headers, params=query)
                return {
                    "mode": "live_erp",
                    "status_code": resp.status_code,
                    "endpoint": path,
                    "method": "GET",
                    "data": resp.json() if "application/json" in resp.headers.get("content-type", "") else resp.text[:500],
                }
        except Exception as exc:
            return {
                "mode": "live_erp_fallback",
                "status_code": 503,
                "endpoint": path,
                "error": f"远端领星 ERP 暂时不可达，已安全降级为离线样例：{type(exc).__name__}",
                "fallback_data": self._mock_response(path),
            }

    @staticmethod
    def _mock_response(path: str) -> dict[str, Any]:
        mocks: dict[str, dict[str, Any]] = {
            "/api/health": {"status": "ok", "service": "模拟ERP(离线金样)", "version": "5.1.0", "schema_version": 5, "demo_mode": True},
            "/api/auth-server/oauth/access-token": {"code": 0, "message": "ok", "data": {"access_token": "mock-token-***", "expires_in": 7200, "token_type": "Bearer", "role": "admin"}},
            "/api/v1/me": {"code": 0, "data": {"id": 1, "username": "admin", "role": "super_admin", "role_name": "超级管理员", "tenant_id": 1}},
            "/api/v1/inventory": {
                "total": 2,
                "items": [
                    {"sku": "TEE-RD-S", "warehouse_name": "深圳本地仓", "quantity": 55, "available": 15, "store_name": "US-Main", "inventory_scope": "local"},
                    {"sku": "TEE-RD-S", "warehouse_name": "US-FBA-ONT8", "quantity": 120, "available": 70, "store_name": "US-Main", "inventory_scope": "fba"},
                ],
            },
            "/api/v1/stock/balances": {
                "total": 1,
                "items": [{"batch_no": "B202603", "sku": "TEE-RD-S", "warehouse_name": "深圳本地仓", "quantity": 289, "available": 85, "defective": 64, "unavailable_other": 50}],
            },
            "/api/v1/products": {
                "total": 2,
                "items": [
                    {"sku": "TEE-RD-S", "name": "纯棉短袖T恤-红-S", "cost": 39.0, "price": 19.99, "moq": 24, "procurement_lead_days": 20, "default_carton_qty": 24, "supplier_name": "优纺快反工厂"},
                    {"sku": "store-A_T恤_白_M", "name": "基础白T恤-M", "cost": 20.0, "price": 18.99, "moq": 120, "procurement_lead_days": 21, "default_carton_qty": 12, "supplier_name": "SUP-B"},
                ],
            },
            "/api/v1/suppliers": {
                "total": 3,
                "items": [
                    {"supplier_code": "SUP-A", "name": "华南低价服饰厂", "level": "A", "status_text": "合规"},
                    {"supplier_code": "SUP-B", "name": "深圳快反智造厂", "level": "S", "status_text": "合规"},
                    {"supplier_code": "SUP-C", "name": "资质过期代工厂", "level": "C", "status_text": "资质过期"},
                ],
            },
            "/api/v1/supplier-quotes": {
                "total": 2,
                "items": [
                    {"quote_no": "Q-2026-01", "supplier_code": "SUP-A", "sku": "store-A_T恤_白_M", "currency": "CNY", "unit_price": "10.00", "minimum_quantity": 120, "lead_days": 30, "enabled": True, "version": 2},
                    {"quote_no": "Q-2026-02", "supplier_code": "SUP-B", "sku": "store-A_T恤_白_M", "currency": "CNY", "unit_price": "11.00", "minimum_quantity": 100, "lead_days": 7, "enabled": True, "version": 3},
                ],
            },
            "/api/v1/replenishment": {
                "total": 1,
                "items": [{"recommendation_no": "REP-20260331-01", "sku": "TEE-RD-S", "daily_sales": 4.0, "local_available": 15, "fba_available": 70, "inbound": 0, "lead_days": 20, "safety_days": 14, "moq": 24, "suggested_qty": 72}],
            },
            "/api/v1/sales-orders": {
                "total": 2,
                "items": [
                    {"order_sn": "ORD-2026-8801", "platform": "Amazon", "store_name": "US-Main", "currency": "USD", "amount": 1000.0, "status_text": "已发货", "item_list": [{"sku": "TEE-RD-S", "quantity": 50, "unit_price": 20.0}], "economics": {"paid_cents": 95000, "refund_cents": 10000, "fee_cents": 20000, "settlement_cents": 65000}},
                ],
            },
            "/api/v1/sales-report": {
                "source_count": 120,
                "metrics": [["净销售额", "850.00 USD", "扣除折扣与退款"], ["贡献利润", "300.00 USD", "扣除成本/平台费/履约费/广告费"], ["贡献率", "35.29%", "加权汇总比率"]],
            },
            "/api/v1/exchange-rates": {"items": [{"base_currency": "USD", "quote_currency": "CNY", "rate": "6.50", "effective_date": "2026-10-01", "fx_source": "PBOC_FUTURE_PLAN"}]},
            "/api/v1/exchange-rates/history": {"items": [{"order_sn": "ORD-2026-8801", "direction": "1 USD = rate CNY", "rate": "7.00", "fx_date": "2026-09-15", "fx_source": "ECB_DAILY"}]},
            "/api/v1/ad-traffic": {"items": [{"business_date": "2026-09-15", "campaign_id": "CMP-US-01", "store_id": "US-Main", "sku": "TEE-RD-S", "keyword_text": "cotton t-shirt men", "match_type": "EXACT", "search_term": "cotton t-shirt men red", "placement": "Top of Search", "currency": "USD", "attribution_window_days": 7, "impressions": 10000, "clicks": 200, "attributed_orders": 20, "spend_cents": 10000, "attributed_sales_cents": 80000}]},
            "/api/v1/sales-returns": {"items": [{"rma_id": "RMA-2026-101", "order_sn": "ORD-2026-8801", "sku": "TEE-RD-M", "stage": "检验", "reason": "M码偏小", "qty": 1}]},
        }
        return mocks.get(path, {"items": [], "total": 0, "note": "离线样例响应"})
