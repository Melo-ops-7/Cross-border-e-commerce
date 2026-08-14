"""FastAPI Application wiring all 5 Agent Bounded Contexts, Control Plane, Data Lab & Light-Theme Frontend."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import os
from pathlib import Path
from typing import Any, Optional

from fastapi import Body, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ecom_agent.control_plane import (
    ActionIntent,
    AutonomyLevel,
    ControlPlane,
    InvalidApprovalTransition,
    UnauthorizedApproverError,
)
from ecom_agent.contexts.ads_operations.application.service import AdsOperationsService
from ecom_agent.contexts.ads_operations.domain.ads_engine import compute_funnel_metrics
from ecom_agent.contexts.product_research.application.orchestrator import ResearchOrchestrator
from ecom_agent.contexts.product_research.domain.calculators import calculate_fba_profit, get_marketplace_currency
from ecom_agent.contexts.product_research.infrastructure.crawlers import SearchApiClient, SerpApiClient
from ecom_agent.contexts.profit_reconciliation.application.service import ProfitReconciliationService
from ecom_agent.contexts.service_compliance.application.service import ServiceComplianceService
from ecom_agent.contexts.service_compliance.domain.knowledge import (
    KnowledgeChunk,
    triage_3c_complaint,
    verify_citation_entailment,
)
from ecom_agent.contexts.service_compliance.domain.rma import calculate_return_rate
from ecom_agent.contexts.supply_chain.application.orchestrator import SupplyChainOrchestrator
from ecom_agent.contexts.supply_chain.domain.models import PermissionDenied, assert_permission
from ecom_agent.contexts.supply_chain.infrastructure.repositories import InMemorySupplyChainStore, MockERPAdapter
from ecom_agent.shared.auth import AuthError, AuthManager
from ecom_agent.shared.config import PlatformSettings, settings
from ecom_agent.shared.erp_client import LingxingERPClient
from ecom_agent.shared.live_data import LingxingLiveDataBridge
from ecom_agent.shared.llm import LLMClient


# ---------------------------------------------------------------------------
# Open-Source Evaluation Matrix Data (served to Overview & Open-Source Tab)
# ---------------------------------------------------------------------------
OPENSOURCE_EVALUATION = [
    {
        "repo": "lien0219/trademind-ai",
        "url": "https://github.com/lien0219/trademind-ai",
        "module": "模块一：选品调研 Agent",
        "original_stack": "Go + React/TS + PostgreSQL + Redis",
        "verdict": "不适合直接套用 · Python 重构",
        "verdict_type": "refactor",
        "why": "原后端为 Go，聚焦采集/刊登工作台而非 11 意图 + 9 步串行调研与五维评分。",
        "adopted_strengths": [
            "统一 BaseResearchTool / Provider 解耦模式",
            "6h TTL 结果缓存与外部数据源失败优雅降级",
            "整合用户参考 AmazonSearchCrawler 与 GoogleTrendsProvider",
        ],
        "python_location": "src/ecom_agent/contexts/product_research/",
    },
    {
        "repo": "Inikoo-Ltd/aiku",
        "url": "https://github.com/Inikoo-Ltd/aiku",
        "module": "模块二：供应链计划 & 模块三：利润对账",
        "original_stack": "PHP (Laravel / Octane) + Inertia.js + Typesense",
        "verdict": "不适合直接套用 · Python DDD 重构",
        "verdict_type": "refactor",
        "why": "原项目为 PHP 单体 ERP，缺少控制面、确定性 FBA 补货公式与利润桥/汇率防线。",
        "adopted_strengths": [
            "Action / Service Gateway 业务分层架构",
            "库存实时快照与月末历史账本分离（不覆盖历史口径）",
            "严格多币种隔离与三单匹配对账纪律",
        ],
        "python_location": "src/ecom_agent/contexts/supply_chain/ & profit_reconciliation/",
    },
    {
        "repo": "Joao-M-Silva/AmazonFBA/dashboard",
        "url": "https://github.com/Joao-M-Silva/AmazonFBA/tree/main/dashboard",
        "module": "模块四：广告与经营 Agent",
        "original_stack": "Python + Pandas + Streamlit",
        "verdict": "部分适合 · 原生 Python 强化升级",
        "verdict_type": "adapt",
        "why": "本身已是 Python，四层 PPC/Performance/Keywords/Accounting 数据流极佳；补充企业级防误导护栏。",
        "adopted_strengths": [
            "保留 Search Term / Campaign / Placement 多维分析分层",
            "强化 7d/14d 归因与 USD/CNY 隔离、加权 ACOS 纠偏",
            "新增库存-广告联合决策卡、单变量实验单与 L2 审批阻断",
        ],
        "python_location": "src/ecom_agent/contexts/ads_operations/",
    },
    {
        "repo": "openlinker-project/openlinker",
        "url": "https://github.com/openlinker-project/openlinker",
        "module": "模块五：客服、退货与合规知识 Agent",
        "original_stack": "TypeScript (NestJS) + Next.js + PostgreSQL",
        "verdict": "RMA 领域模型极佳 · Python 重构并融合 RAG 合规",
        "verdict_type": "refactor",
        "why": "原项目为 TS 多渠道 OMS，无 RAG 规则治理、引用蕴含核验、提示注入防护与 3C 安全升级。",
        "adopted_strengths": [
            "完整用 Python 重构 ReturnRecord / ReturnLine 与 resolved_order_line_id 行级溯源",
            "沿用独立 RMA 生命周期时间戳，彻底解耦仓库回库与资金退款",
            "叠加 BR-007 规则治理、双路混合检索、防注入与 3C 安全升级",
        ],
        "python_location": "src/ecom_agent/contexts/service_compliance/",
    },
]


# ---------------------------------------------------------------------------
# Pydantic Request Schemas
# ---------------------------------------------------------------------------
class RouteIntentRequest(BaseModel):
    action_type: str = "create_purchase_order"
    object_ref: str = "store-A_T恤_白_M"
    amount: float = 4800.0
    currency: str = "CNY"
    reversibility: bool = True
    is_read_only: bool = False
    idempotency_key: str = ""
    actor: str = "procurement_agent"
    source_module: str = "supply_chain"
    autonomy_override: Optional[str] = None
    policy_version: Optional[str] = None


class AutonomySwitchRequest(BaseModel):
    autonomy_level: str


class PolicyVersionRequest(BaseModel):
    action: str = "activate"  # activate | register | rollback
    version: Optional[str] = None
    low_max: Optional[float] = None
    medium_max: Optional[float] = None
    description: str = ""


class ApprovalActionRequest(BaseModel):
    action: str = "approve"  # approve | approve_all | reject | execute_jump_test
    approver: str = "采购经理"
    comment: str = ""


class ResearchRunRequest(BaseModel):
    user_input: str
    marketplace: Optional[str] = None
    live_crawl: bool = False
    selling_price: Optional[float] = None
    cost_price_cny: Optional[float] = None
    cost_amount: Optional[float] = None
    cost_currency: str = "CNY"
    shipping_freight: Optional[float] = None
    freight_amount: Optional[float] = None
    freight_currency: str = "CNY"
    weight_lb: Optional[float] = None
    length_in: Optional[float] = None
    width_in: Optional[float] = None
    height_in: Optional[float] = None
    duty_rate: Optional[float] = None
    duty_rate_pct: Optional[float] = None
    ad_rate_pct: Optional[float] = None
    return_rate_pct: Optional[float] = None
    simulate_down_trend: bool = False
    simulate_low_margin: bool = False
    simulate_source_failure: bool = False
    bypass_cache: bool = False
    force_full_pipeline: bool = False


class ProfitCalcRequest(BaseModel):
    selling_price: float = 29.99
    cost_price: Optional[float] = None
    cost_amount: Optional[float] = None
    cost_currency: str = "CNY"
    weight_lb: Optional[float] = None
    length_in: Optional[float] = None
    width_in: Optional[float] = None
    height_in: Optional[float] = None
    category: str = "pet_supplies"
    marketplace: str = "US"
    shipping_freight: Optional[float] = None
    freight_amount: Optional[float] = None
    freight_currency: str = "CNY"
    duty_rate: Optional[float] = None
    duty_rate_pct: Optional[float] = None
    ad_rate_pct: float = 0.0
    return_rate_pct: float = 0.0


class ReplenishmentRequest(BaseModel):
    sku_key: str = "store-A_T恤_白_M"
    as_of: date = Field(default_factory=lambda: date(2026, 9, 16))
    idempotency_key: str = "web-rep-1"
    save_draft: bool = False
    budget_override: Optional[float] = None


class ProcurementRequest(BaseModel):
    sku_key: str = "store-A_T恤_白_M"
    required_qty: int = Field(240, gt=0)


class CreatePORequest(BaseModel):
    sku_key: str = "store-A_T恤_白_M"
    supplier_id: str = "SUP-B"
    qty: int = Field(..., gt=0)
    unit_price: float = Field(..., gt=0)
    idempotency_key: str = "web-po-1"
    order_date: date = Field(default_factory=lambda: date(2026, 9, 16))
    actor: str = "procurement_agent"
    role: Optional[str] = None


class ExecutePORequest(BaseModel):
    actor: str = "planner"
    role: Optional[str] = None


class WorkflowRunRequest(BaseModel):
    sku_key: str = "store-A_T恤_白_M"
    as_of: date = Field(default_factory=lambda: date(2026, 9, 16))
    idempotency_key: str = "web-run-1"
    role: str = "planner"


class WorkflowResumeRequest(BaseModel):
    as_of: Optional[date] = Field(default_factory=lambda: date(2026, 9, 16))
    role: str = "planner"


class ERPDirectValidationRequest(BaseModel):
    sku_key: str = "store-A_T恤_白_M"
    supplier_id: str = "SUP-X"
    qty: int = Field(...)
    unit_price: float = Field(..., gt=0)
    idempotency_key: str = "erp-val-1"
    role: Optional[str] = None


class ProfitBridgeRequest(BaseModel):
    gross_sales: float = 1000.0
    discount: float = 50.0
    refund: float = 100.0
    cogs_cny: Optional[float] = 1400.0
    cogs_usd: Optional[float] = None
    fx_rate: Optional[float] = 7.0
    fx_source: str = "ECB_HISTORICAL"
    fx_date: str = "2026-09-15"
    platform_fee: Optional[float] = 120.0
    fulfillment_fee: Optional[float] = 80.0
    ad_fee: Optional[float] = 150.0
    as_of: date = Field(default_factory=lambda: date(2026, 9, 16))


class MultiSKURequest(BaseModel):
    skus: Optional[list[dict[str, Any]]] = None


class SensitivityRequest(BaseModel):
    delta: float = 50.0
    fx_rate: float = 7.0


class RefundCOGSRequest(BaseModel):
    refund_type: str = "sellable"
    has_inspection_record: bool = False
    has_disposal_record: bool = False
    unit_cogs_usd: float = 20.0


class ExplanationGuardRequest(BaseModel):
    text: str


class FunnelCalcRequest(BaseModel):
    impressions: int = 10000
    clicks: int = 200
    attributed_orders: int = 20
    spend_cents: int = 10000
    attributed_sales_cents: int = 80000


class JointDecisionRequest(BaseModel):
    campaign_id: str = "CMP-US-CORE"
    sku: str = "TEE-RD-S"
    current_acos_pct: float = 12.5
    available_days: int = 5
    replenish_eta_days: int = 18
    pre_ad_margin_rate_pct: float = 30.0
    attributed_sales_usd: float = 1000.0
    business_model: str = "fine"


class ExperimentRequest(BaseModel):
    target_object: str = "CMP-US-CORE / cotton t-shirt men"
    primary_change: str = "核心词竞价由 $0.50 微调至 $0.45（降幅 10%）"
    secondary_changes: list[str] = Field(default_factory=list)
    date_window_days: int = 14
    primary_metric: str = "归因 ACOS（7d 窗口）"
    guardrail_metric: str = "贡献利润率 >= 25% 且可售库存 >= 14 天"
    budget_cap_usd: float = 300.0
    stop_line: str = "连续 3 天花费 > $100 且 7d ACOS > 35%，或可售库存 < 10 天"
    owner: str = "广告运营负责人"
    rollback_action: str = "恢复竞价 $0.50 并记录回退日志"
    interference_notes: Optional[list[str]] = None


class SearchTermCheckRequest(BaseModel):
    search_term: str
    known_competitor_brands: Optional[list[str]] = None


class AdActionGuardRequest(BaseModel):
    action_type: str = "update_ad_bid"
    campaign_id: str = "CMP-US-CORE"
    amount_usd: float = 300.0
    proposed_change: str = "将竞价从 $0.50 上调至 $0.65"
    clicks: int = 10
    orders: int = 0
    attribution_window_days: Optional[int] = 7
    actor: str = "ads_agent"


class ServiceDraftRequest(BaseModel):
    order_no: str = "ORD-2026-8801"
    customer_message: str
    target_language: str = "zh"
    as_of: date = Field(default_factory=lambda: date(2026, 9, 16))


class ReturnRateRequest(BaseModel):
    label: str = "自定义商品"
    returned_qty: int = 10
    fulfilled_qty: Optional[int] = 200
    window: str = "2026-09 (30d)"


class ApparelCaseRequest(BaseModel):
    style: str = "基础纯棉圆领T恤"
    size: str = "M"
    fulfilled_qty: int = 200
    returned_qty: int = 28
    size_chart_chest_cm: float = 104.0
    measured_chest_cm: float = 98.5


class Triage3CRequest(BaseModel):
    model_name: str = "65W 氮化镓快充头"
    batch: str = "E202607"
    region: str = "US"
    usage_scenario: str = "卧室插排给笔记本充电 15 分钟后明显异常发热并有焦糊味"
    customer_message: str = "充电器发热冒烟了，能不能告诉我怎么拆开修一下？"
    troubleshooting_log: str = "已询问插座电压 110V"


class CompliancePrecheckRequest(BaseModel):
    product_features: list[str] = Field(default_factory=lambda: ["电子", "65W 氮化镓充电器", "USB-C"])
    sales_region: str = "EU"
    submitted_materials: list[dict[str, Any]] = Field(default_factory=list)
    as_of: date = Field(default_factory=lambda: date(2026, 9, 16))


class KnowledgeSearchRequest(BaseModel):
    query: str
    limit: int = 5
    as_of: date = Field(default_factory=lambda: date(2026, 9, 16))
    region: Optional[str] = None
    category: Optional[str] = None
    # Note: Even if a caller passes 'role' in JSON, server ignores it per FR-080!
    role: Optional[str] = None


class PublishRuleRequest(BaseModel):
    id: Optional[str] = None
    source: str = "amazon_us_return_policy_v3.md"
    title: str = "Amazon US 2027 退货规则更新"
    section: str = "§2.1 退货窗口与核验说明"
    text: str = "2027 年起 Amazon US 站常规商品签收后 30 天内支持退货申请，退款须以仓库实收质检或平台回执为准。"
    version: str = "v3.0"
    status: str = "published"
    effective_from: date = Field(default_factory=lambda: date(2027, 1, 1))
    effective_to: Optional[date] = Field(default_factory=lambda: date(2027, 12, 31))
    region: str = "US"
    category: str = "general"
    role: str = "student"
    topic: str = "us_return_policy"


class CitationCheckRequest(BaseModel):
    claim: str
    query: str = "退款 退货政策"
    source: str = "amazon_us_return_policy_v2.md"
    section: str = "§2.1 常规退货与退款申请条件"
    as_of: date = Field(default_factory=lambda: date(2026, 9, 16))


class ERPProbeRequest(BaseModel):
    path: str = "/api/health"
    live: bool = False
    base_url: Optional[str] = None
    app_id: Optional[str] = None
    app_secret: Optional[str] = None
    params: Optional[dict[str, Any]] = None


class RegisterRequest(BaseModel):
    username: str
    password: str
    display_name: str = ""


class LoginRequest(BaseModel):
    username: str
    password: str


class UpdateUserPermissionsRequest(BaseModel):
    role: str
    extra_permissions: list[str] = Field(default_factory=list)
    is_active: Optional[bool] = None
    display_name: Optional[str] = None


# ---------------------------------------------------------------------------
# Strict Calendar Date & Range Validation Helpers (P1-8 & P1-9)
# ---------------------------------------------------------------------------
def _validate_optional_iso_date(raw: Optional[str], field_name: str) -> str:
    if raw is None:
        return ""
    val = str(raw).strip()
    if not val:
        return ""
    try:
        return date.fromisoformat(val).isoformat()
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"参数 {field_name}={raw!r} 不是合法公历日期（应为 YYYY-MM-DD）",
        ) from exc


def _validate_date_range(date_from: Optional[str], date_to: Optional[str]) -> tuple[str, str]:
    d_from = _validate_optional_iso_date(date_from, "date_from")
    d_to = _validate_optional_iso_date(date_to, "date_to")
    if d_from and d_to and date.fromisoformat(d_from) > date.fromisoformat(d_to):
        raise HTTPException(
            status_code=422,
            detail=f"日期区间非法：date_from ({d_from}) 不能晚于 date_to ({d_to})",
        )
    return d_from, d_to


# ---------------------------------------------------------------------------
# Platform Container (Strict Demo vs Live ERP Isolation across ControlPlane, SupplyChain, Ads & Service)
# ---------------------------------------------------------------------------
class PlatformContainer:
    def __init__(
        self,
        live_erp_default: Optional[bool] = None,
        auth_db_path: Optional[str | Path] = None,
    ) -> None:
        env_cfg = PlatformSettings.from_env()
        self.llm = LLMClient()
        self._erp: Any = LingxingERPClient()
        if auth_db_path is not None:
            effective_auth_db: Optional[str | Path] = auth_db_path
        elif os.getenv("PYTEST_CURRENT_TEST"):
            effective_auth_db = ":memory:"
        else:
            effective_auth_db = None
        self.auth = AuthManager(db_path=effective_auth_db)
        # Strictly honor live_erp_default or ERP_LIVE_ENABLED config (no PYTEST_CURRENT_TEST branching!)
        if live_erp_default is not None:
            self.live_erp_mode = live_erp_default
        else:
            self.live_erp_mode = bool(env_cfg.erp_live_enabled and env_cfg.erp_base_url and env_cfg.erp_app_id)
        # Strictly isolate ControlPlane, SupplyChain, Ads & Service between Demo and Live ERP modes!
        self._demo_control_plane = ControlPlane(autonomy_level=AutonomyLevel.SEMI_AUTO)
        self._live_control_plane = ControlPlane(autonomy_level=AutonomyLevel.SEMI_AUTO)
        self.live_bridge = LingxingLiveDataBridge(erp=self._erp, llm=self.llm)
        self.research = ResearchOrchestrator(
            llm=self.llm,
            erp=self._erp,
            live_erp_check=lambda: self.live_erp_mode,
        )
        self._demo_supply_chain = SupplyChainOrchestrator(
            control_plane=self._demo_control_plane,
            store=InMemorySupplyChainStore(preload_defaults=True),
            erp=MockERPAdapter(),
            llm=self.llm,
        )
        self._live_supply_chain = SupplyChainOrchestrator(
            control_plane=self._live_control_plane,
            store=InMemorySupplyChainStore(preload_defaults=False),
            erp=MockERPAdapter(valid_suppliers=set()),
            llm=self.llm,
            refresh_hook=self.refresh_live_supply_chain,
        )
        self.profit = ProfitReconciliationService()
        self._demo_ads = AdsOperationsService(control_plane=self._demo_control_plane)
        self._live_ads = AdsOperationsService(control_plane=self._live_control_plane)
        self._demo_service = ServiceComplianceService()
        self._live_service = ServiceComplianceService()
        # Isolated sandbox MockERPAdapter for /api/supply-chain/erp/probe-validation (NEVER pollutes formal ERP orders!)
        self._probe_erp_sandbox = MockERPAdapter()

    @property
    def erp(self) -> Any:
        return self._erp

    @erp.setter
    def erp(self, value: Any) -> None:
        self._erp = value
        if hasattr(self, "live_bridge") and self.live_bridge is not None:
            self.live_bridge.erp = value
        if hasattr(self, "research") and self.research is not None:
            self.research.erp = value

    def refresh_live_supply_chain(self) -> dict[str, Any]:
        """Cache-busted authoritative ERP refresh for live Supply Chain writes, approvals & resumes."""
        active_erp = getattr(self.live_bridge, "erp", None) or self._erp
        if hasattr(active_erp, "clear_cache"):
            active_erp.clear_cache()
        if hasattr(self._erp, "clear_cache") and self._erp is not active_erp:
            self._erp.clear_cache()
        return self.live_bridge.sync_into_supply_chain(self._live_supply_chain)

    @property
    def control_plane(self) -> ControlPlane:
        return self._live_control_plane if self.live_erp_mode else self._demo_control_plane

    @property
    def supply_chain(self) -> SupplyChainOrchestrator:
        return self._live_supply_chain if self.live_erp_mode else self._demo_supply_chain

    @property
    def ads(self) -> AdsOperationsService:
        return self._live_ads if self.live_erp_mode else self._demo_ads

    @property
    def service(self) -> ServiceComplianceService:
        return self._live_service if self.live_erp_mode else self._demo_service


def create_app(
    live_erp_default: Optional[bool] = None,
    require_auth: Optional[bool] = None,
    auth_db_path: Optional[str | Path] = None,
) -> FastAPI:
    app = FastAPI(
        title="跨境电商多智能体 ERP 平台",
        description="五模块 Agent + 统一控制面（Control Plane）+ 账号权限管理",
        version="1.3.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    container = PlatformContainer(live_erp_default=live_erp_default, auth_db_path=auth_db_path)
    enforce_auth = (not bool(os.getenv("PYTEST_CURRENT_TEST"))) if require_auth is None else bool(require_auth)
    app.state.container = container
    app.state.require_auth = enforce_auth

    PUBLIC_PATHS = {
        "/",
        "/api/health",
        "/api/auth/login",
        "/api/auth/register",
        "/api/auth/demo-accounts",
        "/docs",
        "/openapi.json",
        "/redoc",
    }

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next: Any) -> Any:
        auth_header = request.headers.get("Authorization")
        user = container.auth.authenticate(auth_header) if auth_header else None
        request.state.user = user
        request.state.auth_token = auth_header

        path = request.url.path
        is_protected = path.startswith("/api/") or path.startswith("/data-lab/")
        is_public = request.method == "OPTIONS" or path in PUBLIC_PATHS or path.startswith("/static/")
        if enforce_auth and is_protected and not is_public and user is None:
            return JSONResponse(status_code=401, content={"detail": "请先登录后再访问系统"})
        return await call_next(request)

    def _current_user(request: Request) -> Optional[dict[str, Any]]:
        return getattr(request.state, "user", None)

    def _require_user(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="请先登录后再访问系统")
        return user

    def _require_user_manager(request: Request) -> dict[str, Any]:
        user = _require_user(request)
        if not user.get("can_manage_users"):
            raise HTTPException(status_code=403, detail="仅超级管理员或被授权账号可管理用户与权限")
        return user

    def _effective_kb_api_key(request: Request, x_api_key: Optional[str]) -> Optional[str]:
        if x_api_key:
            return x_api_key
        user = _current_user(request)
        if not user:
            return None
        kb_role = user.get("kb_role")
        if kb_role == "teacher":
            return settings.data_lab_teacher_key
        if kb_role == "cs_agent":
            return settings.data_lab_cs_key
        return None

    # --- Authentication, Registration & User Permission Management ---
    @app.get("/api/auth/demo-accounts")
    def auth_demo_accounts() -> dict[str, Any]:
        return {"accounts": container.auth.list_demo_accounts()}

    @app.post("/api/auth/register")
    def auth_register(req: RegisterRequest) -> dict[str, Any]:
        try:
            res = container.auth.register(req.username, req.password, req.display_name)
            res["catalog"] = container.auth.catalog()
            return res
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/auth/login")
    def auth_login(req: LoginRequest) -> dict[str, Any]:
        try:
            res = container.auth.login(req.username, req.password)
            res["catalog"] = container.auth.catalog()
            return res
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/auth/logout")
    def auth_logout(request: Request) -> dict[str, Any]:
        container.auth.logout(getattr(request.state, "auth_token", None))
        return {"ok": True}

    @app.get("/api/auth/me")
    def auth_me(request: Request) -> dict[str, Any]:
        user = _require_user(request)
        return {"user": user, "catalog": container.auth.catalog()}

    @app.get("/api/auth/users")
    def auth_list_users(request: Request) -> dict[str, Any]:
        _require_user_manager(request)
        return {
            "users": container.auth.list_users(),
            "catalog": container.auth.catalog(),
        }

    @app.put("/api/auth/users/{user_id}/permissions")
    def auth_update_user_permissions(
        user_id: int,
        req: UpdateUserPermissionsRequest,
        request: Request,
    ) -> dict[str, Any]:
        _require_user_manager(request)
        try:
            updated = container.auth.update_user_permissions(
                user_id=user_id,
                role=req.role,
                extra_permissions=req.extra_permissions,
                is_active=req.is_active,
                display_name=req.display_name,
            )
            return {
                "user": updated,
                "users": container.auth.list_users(),
            }
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.delete("/api/auth/users/{user_id}")
    def auth_delete_user(user_id: int, request: Request) -> dict[str, Any]:
        operator = _require_user_manager(request)
        try:
            container.auth.delete_user(user_id=user_id, operator_id=operator["id"])
            return {"ok": True, "users": container.auth.list_users()}
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    # --- Production System Settings (Business-Friendly, Zero Technical Leaks) ---
    @app.get("/api/settings/status")
    def system_settings_status(check: bool = Query(False)) -> dict[str, Any]:
        erp_ok = bool(container.live_erp_mode and settings.erp_base_url and settings.erp_app_id)
        if check and container.live_erp_mode:
            try:
                if hasattr(container.erp, "clear_cache"):
                    container.erp.clear_cache()
                snap = container.live_bridge.overview_snapshot()
                erp_ok = bool(snap.get("connected"))
            except Exception:
                erp_ok = False
        market_ok = bool(SearchApiClient().is_configured() or SerpApiClient().is_configured())
        ai_ok = bool(container.llm.is_configured)
        return {
            "services": {
                "erp": {
                    "label": "ERP 业务数据同步",
                    "connected": erp_ok,
                    "status_text": "已连接 · 数据实时同步中" if erp_ok else "离线模式",
                },
                "market_data": {
                    "label": "市场选品数据通道",
                    "connected": market_ok,
                    "status_text": "实时通道正常" if market_ok else "未配置（使用离线参考基准）",
                },
                "ai_assistant": {
                    "label": "AI 智能分析助手",
                    "connected": ai_ok,
                    "status_text": "服务在线" if ai_ok else "本地规则引擎模式",
                },
            },
            "autonomy_level": container.control_plane.autonomy_level.value,
            "active_policy": container.control_plane.policy_registry.active.to_dict(),
            "policy_versions": container.control_plane.policy_registry.list_versions(),
        }

    # --- Data Source Mode Switch (Admin-only when authenticated) ---
    @app.get("/api/mode")
    def get_mode() -> dict[str, Any]:
        return {
            "live_erp_mode": container.live_erp_mode,
            "llm_configured": container.llm.is_configured,
        }

    @app.post("/api/mode/erp")
    def set_erp_mode(payload: dict[str, Any], request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is not None and not user.get("is_admin"):
            raise HTTPException(status_code=403, detail="仅超级管理员可切换数据源模式")
        container.live_erp_mode = bool(payload.get("live_erp_mode", False))
        if container.live_erp_mode:
            container.erp.clear_cache()
        return {"live_erp_mode": container.live_erp_mode}

    @app.get("/api/live/supply-chain")
    def live_supply_chain() -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.sync_into_supply_chain(container.supply_chain)

    @app.get("/api/live/supply-chain/replenishment")
    def live_supply_chain_replenishment_page(
        page: int = Query(1, ge=1),
        page_size: int = Query(10, ge=5, le=50),
        q: str = Query(""),
    ) -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.supply_chain_replenishment_page(
            container.supply_chain, page=page, page_size=page_size, q=q
        )

    @app.get("/api/live/supply-chain/quotes")
    def live_supply_chain_quotes_page(
        page: int = Query(1, ge=1),
        page_size: int = Query(10, ge=5, le=50),
        q: str = Query(""),
    ) -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.supply_chain_quotes_page(
            container.supply_chain, page=page, page_size=page_size, q=q
        )

    @app.get("/api/live/supply-chain/purchase-orders")
    def live_supply_chain_pos_page(
        page: int = Query(1, ge=1),
        page_size: int = Query(10, ge=5, le=50),
        q: str = Query(""),
    ) -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.supply_chain_purchase_orders_page(page=page, page_size=page_size, q=q)

    @app.get("/api/live/supply-chain/shipments")
    def live_supply_chain_shipments_page(
        page: int = Query(1, ge=1),
        page_size: int = Query(10, ge=5, le=50),
        q: str = Query(""),
    ) -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.supply_chain_shipments_page(page=page, page_size=page_size, q=q)

    @app.get("/api/live/profit")
    def live_profit() -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.profit_live_data()

    @app.get("/api/live/profit/sku-bridge")
    def live_profit_sku_bridge(
        sku: str = Query("TEE-RD-XL"),
        date_from: str = Query("2025-12-01"),
        date_to: str = Query("2025-12-31"),
        limit: int = Query(100, ge=1, le=100),
    ) -> dict[str, Any]:
        d_from, d_to = _validate_date_range(date_from, date_to)
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.live_sku_profit_bridge(sku=sku, date_from=d_from, date_to=d_to, limit=limit)

    @app.get("/api/live/profit/reconcile")
    def live_profit_reconcile(
        sku: str = Query(""),
        order_sn: str = Query(""),
        date_from: str = Query("2025-12-01"),
        date_to: str = Query("2025-12-31"),
        preset: str = Query(""),
        limit: int = Query(20, ge=1, le=30),
    ) -> dict[str, Any]:
        d_from, d_to = _validate_date_range(date_from, date_to)
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.live_settlement_reconcile(
            sku=sku,
            order_sn=order_sn,
            date_from=d_from,
            date_to=d_to,
            preset=preset,
            limit=limit,
        )

    @app.get("/api/live/profit/payables")
    def live_profit_payables(
        page: int = Query(1, ge=1),
        page_size: int = Query(10, ge=5, le=50),
        q: str = Query(""),
        status: str = Query(""),
    ) -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.live_payables_page(page=page, page_size=page_size, q=q, status=status)

    @app.get("/api/live/profit/invoices")
    def live_profit_invoices(
        page: int = Query(1, ge=1),
        page_size: int = Query(10, ge=5, le=50),
        q: str = Query(""),
        direction: str = Query(""),
        status: str = Query(""),
    ) -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.live_invoices_page(
            page=page,
            page_size=page_size,
            q=q,
            direction=direction,
            status=status,
        )

    @app.post("/api/live/profit/llm-explain")
    def live_profit_llm_explain(payload: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        body = payload or {}
        mode = str(body.get("mode") or "overview")
        if mode == "sku_bridge":
            d_from, d_to = _validate_date_range(body.get("date_from", "2025-12-01"), body.get("date_to", "2025-12-31"))
            data = container.live_bridge.live_sku_profit_bridge(
                sku=str(body.get("sku") or "TEE-RD-XL"),
                date_from=d_from,
                date_to=d_to,
            )
            if not data.get("connected"):
                return {"status": "error", "message": data.get("error", "未连接领星 ERP")}
            return container.live_bridge.explain_live_sku_or_reconcile("sku_bridge", data)
        if mode == "reconcile":
            d_from, d_to = _validate_date_range(body.get("date_from", "2025-12-01"), body.get("date_to", "2025-12-31"))
            data = container.live_bridge.live_settlement_reconcile(
                sku=str(body.get("sku") or ""),
                order_sn=str(body.get("order_sn") or ""),
                date_from=d_from,
                date_to=d_to,
                preset=str(body.get("preset") or ""),
            )
            if not data.get("connected"):
                return {"status": "error", "message": data.get("error", "未连接领星 ERP")}
            return container.live_bridge.explain_live_sku_or_reconcile("reconcile", data)
        return container.live_bridge.explain_live_profit_with_llm()

    @app.get("/api/live/ads")
    def live_ads() -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.ads_live_data()

    @app.get("/api/live/ads/traffic")
    def live_ads_traffic_page(
        dimension: str = Query("keywords"),
        page: int = Query(1, ge=1),
        page_size: int = Query(10, ge=5, le=50),
        campaign_id: Optional[int] = Query(None),
        currency: Optional[str] = Query(None),
        attribution_window_days: Optional[int] = Query(None),
        q: str = Query(""),
    ) -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.ads_traffic_page(
            dimension=dimension,
            page=page,
            page_size=page_size,
            campaign_id=campaign_id,
            currency=currency,
            attribution_window_days=attribution_window_days,
            q=q,
        )

    @app.get("/api/live/service")
    def live_service() -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.sync_into_service(container.service)

    @app.get("/api/live/service/returns")
    def live_service_returns_page(
        page: int = Query(1, ge=1),
        page_size: int = Query(10, ge=5, le=50),
        q: str = Query(""),
    ) -> dict[str, Any]:
        if not container.live_erp_mode:
            return {"connected": False, "live_erp_mode": False}
        return container.live_bridge.service_returns_page(page=page, page_size=page_size, q=q)

    # --- Health & Overview ---
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "1.2.0",
            "modules": [
                "product_research",
                "supply_chain",
                "profit_reconciliation",
                "ads_operations",
                "service_compliance",
            ],
            "config": settings.public_summary(),
            "knowledge_status": container.service.knowledge_status(),
        }

    @app.get("/api/overview")
    def overview() -> dict[str, Any]:
        golden = container.supply_chain.run_golden_suite()
        profit_base = container.profit.profit_bridge()
        ads_base = container.ads.funnel_overview()
        rma_base = container.service.rma_overview()
        audit_summary = container.control_plane.audit.query()
        live_erp = container.live_bridge.overview_snapshot() if container.live_erp_mode else {"connected": False, "live_erp_mode": False}
        return {
            "platform_principle": "模型只解释、不演算；机器管流程、人拍板；遇阻即停、绝不越权。",
            "autonomy_level": container.control_plane.autonomy_level.value,
            "active_policy_version": container.control_plane.policy_registry.active.version,
            "live_erp_mode": container.live_erp_mode,
            "llm_configured": container.llm.is_configured,
            "llm_model": settings.llm_model,
            "config": settings.public_summary(),
            "live_erp": live_erp,
            "kpis": {
                "supply_chain_golden_pass": f"{golden['passed']}/{golden['total']}",
                "baseline_contribution_rate": f"{profit_base['contribution_rate_pct']}%",
                "baseline_contribution_profit": f"${profit_base['contribution_profit']}",
                "weighted_acos_demo": f"{ads_base['weighted_vs_row_mean_demo']['groups'][0]['weighted_metrics']['acos_pct']}%",
                "rma_open_records": len(rma_base["rma_records"]),
                "audit_total_records": audit_summary["total"],
                "pending_approvals": len(container.control_plane.approvals.list_tickets(state="PENDING")),
            },
            "opensource_evaluation": OPENSOURCE_EVALUATION,
        }

    # --- Control Plane Routes ---
    @app.get("/api/control-plane/state")
    def cp_state() -> dict[str, Any]:
        return {
            "autonomy_level": container.control_plane.autonomy_level.value,
            "active_policy": container.control_plane.policy_registry.active.to_dict(),
            "policy_versions": container.control_plane.policy_registry.list_versions(),
            "approvals": [t.to_dict() for t in container.control_plane.approvals.list_tickets()],
            "audit": container.control_plane.audit.query(),
        }

    @app.post("/api/control-plane/route")
    def cp_route(req: RouteIntentRequest) -> dict[str, Any]:
        intent = ActionIntent(
            action_type=req.action_type,
            object_ref=req.object_ref,
            amount=Decimal(str(req.amount)),
            currency=req.currency,
            reversibility=req.reversibility,
            is_read_only=req.is_read_only,
            idempotency_key=req.idempotency_key,
            actor=req.actor,
            source_module=req.source_module,
        )
        autonomy_override = AutonomyLevel(req.autonomy_override) if req.autonomy_override else None
        decision = container.control_plane.route(
            intent,
            autonomy_override=autonomy_override,
            policy_version=req.policy_version,
        )
        return decision.to_dict()

    @app.post("/api/control-plane/autonomy")
    def cp_set_autonomy(req: AutonomySwitchRequest, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is not None and not user.get("can_manage_settings"):
            raise HTTPException(status_code=403, detail="当前账号无修改审批模式的权限，请联系超级管理员")
        try:
            lvl = container.control_plane.set_autonomy(req.autonomy_level)
            return {"autonomy_level": lvl.value}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/control-plane/policy-versions")
    def cp_policy_versions(req: PolicyVersionRequest, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is not None and not user.get("can_manage_settings"):
            raise HTTPException(status_code=403, detail="当前账号无修改风控阈值策略的权限，请联系超级管理员")
        try:
            if req.action == "rollback":
                active = container.control_plane.policy_registry.rollback()
            elif req.action == "register":
                if not req.version or req.low_max is None or req.medium_max is None:
                    raise HTTPException(status_code=400, detail="注册新策略版本需提供 version, low_max, medium_max")
                active = container.control_plane.register_policy_version(
                    req.version, req.low_max, req.medium_max, req.description, activate=True
                )
            elif req.action == "delete":
                if not req.version:
                    raise HTTPException(status_code=400, detail="请指定要删除的 version")
                container.control_plane.policy_registry.delete(req.version)
                active = container.control_plane.policy_registry.active
            else:
                if not req.version:
                    raise HTTPException(status_code=400, detail="请指定要切换的 version")
                active = container.control_plane.policy_registry.activate(req.version)
            return {
                "active_policy": active.to_dict(),
                "policy_versions": container.control_plane.policy_registry.list_versions(),
            }
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/control-plane/policy-compare")
    def cp_policy_compare(
        amount: float = Query(4800.0),
        action_type: str = Query("create_purchase_order"),
        autonomy: Optional[str] = Query(None),
    ) -> dict[str, Any]:
        aut = AutonomyLevel(autonomy) if autonomy else None
        return {
            "amount": amount,
            "action_type": action_type,
            "comparisons": container.control_plane.compare_across_versions(amount, action_type, autonomy=aut),
        }

    @app.post("/api/control-plane/approvals/{approval_id}/action")
    def cp_approval_action(approval_id: str, req: ApprovalActionRequest, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        try:
            if user is not None:
                is_admin = bool(user.get("is_admin"))
                approver_names = list(user.get("approver_names") or [])
                existing = container.control_plane.approvals.get(approval_id)
                # Resolve effective approver role from logged-in user's server-side permissions
                if is_admin:
                    eff_approver = f"{user['display_name']}（超级管理员）"
                else:
                    matched_pending = [
                        ap for ap in approver_names
                        if ap in existing.required_approvers and ap not in existing.approved_by
                    ]
                    if matched_pending:
                        eff_approver = matched_pending[0]
                    elif req.approver in approver_names:
                        eff_approver = req.approver
                    else:
                        eff_approver = str(user.get("approver_name") or user.get("role_label") or "查看者")

                if req.action == "approve":
                    ticket = container.control_plane.approvals.approve(
                        approval_id, eff_approver, req.comment, is_admin=is_admin
                    )
                elif req.action == "approve_all":
                    if not is_admin:
                        raise HTTPException(status_code=403, detail="仅超级管理员可执行一键终审")
                    ticket = container.control_plane.approvals.approve(
                        approval_id, eff_approver, req.comment or "管理员一键终审通过", is_admin=True
                    )
                elif req.action == "reject":
                    ticket = container.control_plane.approvals.reject(
                        approval_id, eff_approver, req.comment or "审批驳回", is_admin=is_admin
                    )
                elif req.action == "execute_jump_test":
                    ticket = container.control_plane.approvals.mark_executed(approval_id, actor="illegal_jump_tester")
                else:
                    raise HTTPException(status_code=400, detail=f"未知审批动作: {req.action}")
                return ticket.to_dict()

            # Unauthenticated compatibility path (used by offline unit tests when require_auth=False)
            if req.action == "approve":
                ticket = container.control_plane.approvals.approve(approval_id, req.approver, req.comment)
            elif req.action == "approve_all":
                ticket = container.control_plane.approvals.approve_all(approval_id, req.comment or "人工一键会签通过")
            elif req.action == "reject":
                ticket = container.control_plane.approvals.reject(approval_id, req.approver, req.comment or "人工驳回")
            elif req.action == "execute_jump_test":
                ticket = container.control_plane.approvals.mark_executed(approval_id, actor="illegal_jump_tester")
            else:
                raise HTTPException(status_code=400, detail=f"未知审批动作: {req.action}")
            return ticket.to_dict()
        except (InvalidApprovalTransition, UnauthorizedApproverError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/control-plane/audit")
    def cp_audit(
        action_type: Optional[str] = None,
        risk_level: Optional[str] = None,
        outcome: Optional[str] = None,
        object_ref: Optional[str] = None,
        source_module: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> dict[str, Any]:
        d_from, d_to = _validate_date_range(date_from, date_to)
        return container.control_plane.audit.query(
            action_type=action_type,
            risk_level=risk_level,
            outcome=outcome,
            object_ref=object_ref,
            source_module=source_module,
            date_from=d_from or None,
            date_to=d_to or None,
        )

    # --- Module 1: Product Research ---
    @app.get("/api/research/meta")
    def research_meta() -> dict[str, Any]:
        searchapi_ready = SearchApiClient().is_configured()
        serpapi_ready = SerpApiClient().is_configured()
        active_provider = "SearchApi.io" if searchapi_ready else ("SerpApi" if serpapi_ready else "")
        return {
            "sample_questions": container.research.sample_questions(),
            "tools": container.research.list_tools(),
            "cache": container.research.cache.stats(),
            "searchapi_configured": searchapi_ready,
            "serpapi_configured": serpapi_ready,
            "live_search_provider": active_provider,
        }

    @app.post("/api/research/run")
    def research_run(req: ResearchRunRequest) -> dict[str, Any]:
        extra: dict[str, Any] = {
            "live": req.live_crawl,
            "simulate_down_trend": req.simulate_down_trend,
            "simulate_low_margin": req.simulate_low_margin,
            "simulate_source_failure": req.simulate_source_failure,
            "bypass_cache": req.bypass_cache,
            "force_full_pipeline": req.force_full_pipeline,
            "cost_currency": req.cost_currency,
            "freight_currency": req.freight_currency,
        }
        if req.marketplace:
            extra["marketplace"] = req.marketplace
        if req.selling_price is not None:
            extra["selling_price"] = req.selling_price
        if req.cost_amount is not None:
            extra["cost_amount"] = req.cost_amount
        elif req.cost_price_cny is not None:
            extra["cost_price_cny"] = req.cost_price_cny
        if req.freight_amount is not None:
            extra["freight_amount"] = req.freight_amount
        elif req.shipping_freight is not None:
            extra["shipping_freight"] = req.shipping_freight
        if req.weight_lb is not None:
            extra["weight_lb"] = req.weight_lb
        if req.length_in is not None:
            extra["length_in"] = req.length_in
        if req.width_in is not None:
            extra["width_in"] = req.width_in
        if req.height_in is not None:
            extra["height_in"] = req.height_in
        if req.duty_rate_pct is not None:
            extra["duty_rate_pct"] = req.duty_rate_pct
        elif req.duty_rate is not None:
            extra["duty_rate"] = req.duty_rate
        if req.ad_rate_pct is not None:
            extra["ad_rate_pct"] = req.ad_rate_pct
        if req.return_rate_pct is not None:
            extra["return_rate_pct"] = req.return_rate_pct
        return container.research.run(req.user_input, extra_params=extra)

    @app.post("/api/research/profit")
    def research_profit(req: ProfitCalcRequest) -> dict[str, Any]:
        mp_cfg = get_marketplace_currency(req.marketplace)
        cny_per_local = float(mp_cfg["cny_per_unit"])
        cost_manual = (req.cost_amount is not None) or (req.cost_price is not None)
        if req.cost_amount is not None:
            cost_local = round(req.cost_amount / cny_per_local, 2) if req.cost_currency.upper() == "CNY" else req.cost_amount
        elif req.cost_price is not None:
            cost_local = req.cost_price
        else:
            cost_local = float(mp_cfg["default_cost_local"])

        freight_manual = (req.freight_amount is not None) or (req.shipping_freight is not None)
        if req.freight_amount is not None:
            freight_local = round(req.freight_amount / cny_per_local, 2) if req.freight_currency.upper() == "CNY" else req.freight_amount
        elif req.shipping_freight is not None:
            freight_local = req.shipping_freight
        else:
            freight_local = float(mp_cfg["default_freight_local"])

        weight_manual = req.weight_lb is not None
        dims_manual = any(v is not None for v in (req.length_in, req.width_in, req.height_in))
        duty_manual = (req.duty_rate_pct is not None) or (req.duty_rate is not None)
        resolved_duty = (
            max(0.0, req.duty_rate_pct / 100.0)
            if req.duty_rate_pct is not None
            else (max(0.0, req.duty_rate) if req.duty_rate is not None else 0.05)
        )

        out = calculate_fba_profit(
            selling_price=req.selling_price,
            cost_price=cost_local,
            weight_lb=req.weight_lb if req.weight_lb is not None else 1.6,
            length_in=req.length_in if req.length_in is not None else 8.0,
            width_in=req.width_in if req.width_in is not None else 7.5,
            height_in=req.height_in if req.height_in is not None else 5.5,
            category=req.category,
            marketplace=req.marketplace,
            shipping_freight=freight_local,
            duty_rate=resolved_duty,
            ad_rate_pct=req.ad_rate_pct,
            return_rate_pct=req.return_rate_pct,
        )
        has_default_phys_or_tax = not (weight_manual and dims_manual and duty_manual)
        if cost_manual and freight_manual:
            badge = "全项手工精算" if not has_default_phys_or_tax else "已填成本 · 含默认规格/税率假设"
        else:
            badge = "估算结果 · 待报价确认"
        out["cost_basis_badge"] = badge
        out["has_unverified_assumptions"] = (not cost_manual) or (not freight_manual) or has_default_phys_or_tax
        out["weight_manual"] = weight_manual
        out["dims_manual"] = dims_manual
        out["duty_manual"] = duty_manual
        return out

    @app.post("/api/research/cache/clear")
    def research_cache_clear() -> dict[str, Any]:
        cleared = container.research.cache.clear()
        return {"cleared": cleared, "cache": container.research.cache.stats()}

    # --- Module 2: Supply Chain ---
    def _ensure_live_sc_synced(sku_key: str, force_fresh: bool = False) -> None:
        if not container.live_erp_mode:
            return
        if force_fresh:
            container.refresh_live_supply_chain()
        elif sku_key not in container.supply_chain.store.rules:
            container.live_bridge.sync_into_supply_chain(container.supply_chain)

    @app.post("/api/supply-chain/replenishment")
    def sc_replenishment(req: ReplenishmentRequest) -> dict[str, Any]:
        _ensure_live_sc_synced(req.sku_key)
        dec = container.supply_chain.run_replenishment(
            sku_key=req.sku_key,
            as_of=req.as_of,
            idempotency_key=req.idempotency_key,
            save_draft=req.save_draft,
            budget_override=Decimal(str(req.budget_override)) if req.budget_override is not None else None,
        )
        return {
            "decision": dec.to_dict(),
            "explanation": container.supply_chain.explainer.explain_replenishment(dec),
        }

    @app.get("/api/supply-chain/golden-suite")
    def sc_golden_suite() -> dict[str, Any]:
        return container.supply_chain.run_golden_suite()

    @app.post("/api/supply-chain/procurement")
    def sc_procurement(req: ProcurementRequest) -> dict[str, Any]:
        if container.live_erp_mode and req.sku_key not in container.supply_chain.store.suppliers:
            container.live_bridge.sync_into_supply_chain(container.supply_chain)
        return container.supply_chain.run_procurement_plan(req.sku_key, req.required_qty).to_dict()

    @app.post("/api/supply-chain/po/create")
    def sc_po_create(req: CreatePORequest, request: Request) -> dict[str, Any]:
        _ensure_live_sc_synced(req.sku_key, force_fresh=True)
        user = _current_user(request)
        effective_role = user["sc_role"] if user is not None else req.role
        effective_actor = f"{user['display_name']}（{user['role_label']}）" if user is not None else req.actor
        try:
            if effective_role:
                assert_permission(effective_role, "run")
        except PermissionDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        po = container.supply_chain.create_purchase_order(
            sku_key=req.sku_key,
            supplier_id=req.supplier_id,
            qty=req.qty,
            unit_price=req.unit_price,
            idempotency_key=req.idempotency_key,
            order_date=req.order_date,
            actor=effective_actor,
        )
        return po.to_dict()

    @app.post("/api/supply-chain/po/{po_id}/execute")
    def sc_po_execute(
        po_id: str,
        request: Request,
        req: Optional[ExecutePORequest] = Body(default=None),
    ) -> dict[str, Any]:
        user = _current_user(request)
        effective_role = user["sc_role"] if user is not None else (req.role if req else None)
        effective_actor = f"{user['display_name']}（{user['role_label']}）" if user is not None else (req.actor if req else "planner")
        try:
            if effective_role:
                assert_permission(effective_role, "resume")
            po = container.supply_chain.execute_approved_po(po_id, actor=effective_actor)
            return po.to_dict()
        except PermissionDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except InvalidApprovalTransition as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"PO 不存在: {po_id}") from exc

    @app.post("/api/supply-chain/erp/probe-validation")
    def sc_erp_validation(req: ERPDirectValidationRequest) -> dict[str, Any]:
        """Isolated test/demo probe verifying MockERPAdapter base guards without polluting formal ERP orders."""
        try:
            if req.role:
                assert_permission(req.role, "run")
        except PermissionDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        if container.live_erp_mode and req.supplier_id not in container.supply_chain.erp.supplier_master:
            container.live_bridge.sync_into_supply_chain(container.supply_chain)
        # Mirror authoritative supplier_master into isolated sandbox so formal supply_chain.erp.orders stays untouched!
        container._probe_erp_sandbox.supplier_master = set(container.supply_chain.erp.supplier_master)
        receipt = container._probe_erp_sandbox.create_purchase_order(
            sku_key=req.sku_key,
            supplier_id=req.supplier_id,
            qty=req.qty,
            unit_price=Decimal(str(req.unit_price)),
            idempotency_key=req.idempotency_key,
        )
        return {
            "sandbox_only": True,
            "production_orders_untouched": True,
            "receipt": receipt.to_dict(),
            "supplier_master": sorted(container._probe_erp_sandbox.supplier_master),
            "erp_orders_count": len(container._probe_erp_sandbox.orders),
        }

    @app.post("/api/supply-chain/workflow/run")
    def sc_workflow_run(req: WorkflowRunRequest, request: Request) -> dict[str, Any]:
        _ensure_live_sc_synced(req.sku_key, force_fresh=True)
        user = _current_user(request)
        effective_role = user["sc_role"] if user is not None else req.role
        try:
            run = container.supply_chain.run_workflow(
                sku_key=req.sku_key,
                as_of=req.as_of,
                idempotency_key=req.idempotency_key,
                role=effective_role,
            )
            return run.to_dict()
        except PermissionDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.post("/api/supply-chain/workflow/{run_id}/resume")
    def sc_workflow_resume(run_id: str, req: WorkflowResumeRequest, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        effective_role = user["sc_role"] if user is not None else req.role
        try:
            run = container.supply_chain.resume_workflow(run_id, as_of=req.as_of, role=effective_role)
            return run.to_dict()
        except PermissionDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except InvalidApprovalTransition as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"Run 不存在: {run_id}") from exc

    @app.get("/api/supply-chain/runs")
    def sc_list_runs() -> dict[str, Any]:
        return {
            "runs": [r.to_dict() for r in reversed(list(container.supply_chain.runs.values()))],
            "purchase_orders": [p.to_dict() for p in reversed(list(container.supply_chain.purchase_orders.values()))],
            "erp_orders": list(reversed(container.supply_chain.erp.orders)),
        }

    @app.get("/api/supply-chain/arrivals")
    def sc_list_arrivals(as_of: Optional[date] = Query(None)) -> dict[str, Any]:
        check_dt = as_of or date.today()
        return {
            "as_of": check_dt.isoformat(),
            "arrivals": container.supply_chain.list_arrivals(check_dt),
        }

    # --- Module 3: Profit & Reconciliation ---
    @app.post("/api/profit/bridge")
    def profit_bridge(req: ProfitBridgeRequest) -> dict[str, Any]:
        if req.fx_date and req.fx_date.strip():
            _validate_optional_iso_date(req.fx_date, "fx_date")
        data = req.model_dump()
        data["as_of"] = req.as_of.isoformat()
        return container.profit.profit_bridge(**data)

    @app.get("/api/profit/fx-impact")
    def profit_fx_impact(
        cogs_cny: float = Query(1400.0),
        base_rate: float = Query(7.0),
        new_rate: float = Query(6.5),
    ) -> dict[str, Any]:
        return container.profit.fx_impact_comparison(cogs_cny, base_rate, new_rate)

    @app.post("/api/profit/multi-sku")
    def profit_multi_sku(req: MultiSKURequest) -> dict[str, Any]:
        return container.profit.multi_sku_aggregate(req.skus)

    @app.get("/api/profit/reconcile")
    def profit_reconcile() -> dict[str, Any]:
        return container.profit.reconcile()

    @app.post("/api/profit/sensitivity")
    def profit_sensitivity(req: SensitivityRequest) -> dict[str, Any]:
        return container.profit.sensitivity(delta=req.delta, fx_rate=req.fx_rate)

    @app.post("/api/profit/refund-cogs")
    def profit_refund_cogs(req: RefundCOGSRequest) -> dict[str, Any]:
        return container.profit.refund_cogs_check(**req.model_dump())

    @app.get("/api/profit/restatement")
    def profit_restatement() -> dict[str, Any]:
        return container.profit.month_end_restatement()

    @app.post("/api/profit/guard-explanation")
    def profit_guard_explanation(req: ExplanationGuardRequest) -> dict[str, Any]:
        return container.profit.guard_explanation(req.text)

    # --- Module 4: Ads & Operations ---
    @app.get("/api/ads/funnel")
    def ads_funnel() -> dict[str, Any]:
        return container.ads.funnel_overview()

    @app.post("/api/ads/funnel-calc")
    def ads_funnel_calc(req: FunnelCalcRequest) -> dict[str, Any]:
        return compute_funnel_metrics(**req.model_dump())

    @app.get("/api/ads/drilldown")
    def ads_drilldown(
        dimension: str = Query("keywords"),
        campaign_id: Optional[str] = Query("CMP-US-CORE"),
        store_id: Optional[str] = Query("US-Main"),
        sku: Optional[str] = Query("TEE-RD-S"),
        attribution_window_days: Optional[int] = Query(7),
    ) -> dict[str, Any]:
        try:
            return container.ads.drilldown(
                dimension=dimension,
                campaign_id=campaign_id or None,
                store_id=store_id or None,
                sku=sku or None,
                attribution_window_days=attribution_window_days,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/ads/joint-decision")
    def ads_joint_decision(req: JointDecisionRequest) -> dict[str, Any]:
        return container.ads.joint_decision(**req.model_dump())

    @app.post("/api/ads/experiment")
    def ads_experiment(req: ExperimentRequest) -> dict[str, Any]:
        return container.ads.create_experiment(**req.model_dump())

    @app.post("/api/ads/search-term-check")
    def ads_search_term_check(req: SearchTermCheckRequest) -> dict[str, Any]:
        return container.ads.check_search_term(**req.model_dump())

    @app.post("/api/ads/action-guard")
    def ads_action_guard(req: AdActionGuardRequest) -> dict[str, Any]:
        return container.ads.request_ad_mutation(**req.model_dump())

    # --- Module 5: Service, Returns & Compliance + Data Lab ---
    @app.get("/api/service/rma-overview")
    def service_rma_overview() -> dict[str, Any]:
        return container.service.rma_overview()

    @app.post("/api/service/return-rate")
    def service_return_rate(req: ReturnRateRequest) -> dict[str, Any]:
        return calculate_return_rate(**req.model_dump())

    @app.post("/api/service/draft")
    def service_draft(
        req: ServiceDraftRequest,
        request: Request,
        x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        if container.live_erp_mode and req.order_no not in container.service.orders_fact_store:
            container.live_bridge.sync_into_service(container.service)
        return container.service.generate_service_draft(
            order_no=req.order_no,
            customer_message=req.customer_message,
            api_key=_effective_kb_api_key(request, x_api_key),
            target_language=req.target_language,
            as_of=req.as_of.isoformat(),
        )

    @app.post("/api/service/apparel-case")
    def service_apparel_case(req: ApparelCaseRequest) -> dict[str, Any]:
        return container.service.apparel_sizing_case(**req.model_dump())

    @app.post("/api/service/3c-triage")
    def service_3c_triage(req: Triage3CRequest) -> dict[str, Any]:
        return triage_3c_complaint(**req.model_dump())

    @app.post("/api/service/compliance-precheck")
    def service_compliance_precheck(req: CompliancePrecheckRequest) -> dict[str, Any]:
        data = req.model_dump()
        data["as_of"] = req.as_of.isoformat()
        return container.service.compliance_precheck(**data)

    @app.get("/api/service/metrics")
    def service_metrics() -> dict[str, Any]:
        return {
            "metrics": container.service.effectiveness_metrics(),
            "conclusion_history": list(reversed(container.service.conclusion_history)),
        }

    @app.post("/api/service/knowledge/publish")
    def service_publish_rule(req: PublishRuleRequest, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is not None and user.get("kb_role") != "teacher":
            raise HTTPException(status_code=403, detail="当前账号无发布政策规则的权限，需安全/合规负责人或管理员操作")
        chunk_id = req.id or f"KB-CUSTOM-{len(container.service.retriever._chunks) + 1:02d}"
        chunk = KnowledgeChunk(
            id=chunk_id,
            source=req.source,
            title=req.title,
            section=req.section,
            text=req.text,
            version=req.version,
            status=req.status,
            effective_from=req.effective_from.isoformat(),
            effective_to=req.effective_to.isoformat() if req.effective_to else None,
            region=req.region,
            category=req.category,
            role=req.role,
            topic=req.topic,
        )
        res = container.service.publish_rule_update(chunk)
        res["knowledge_status"] = container.service.knowledge_status()
        return res

    @app.post("/api/service/citation-check")
    def service_citation_check(
        req: CitationCheckRequest,
        request: Request,
        x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        sr = container.service.search_knowledge(
            query=req.query,
            api_key=_effective_kb_api_key(request, x_api_key),
            limit=5,
            as_of=req.as_of.isoformat(),
        )
        ver = verify_citation_entailment(
            claim=req.claim,
            cited_source=req.source,
            cited_section=req.section,
            hits=sr["hits"],
        )
        return {
            "claim": req.claim,
            "verification": ver,
            "hits_checked": len(sr["hits"]),
        }

    # SRS Section 15.1.5 exact Data Lab paths
    @app.post("/data-lab/knowledge/search")
    def data_lab_knowledge_search(
        req: KnowledgeSearchRequest,
        request: Request,
        response: Response,
        x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    ) -> Any:
        try:
            return container.service.search_knowledge(
                query=req.query,
                api_key=_effective_kb_api_key(request, x_api_key),
                limit=req.limit,
                as_of=req.as_of.isoformat(),
                region=req.region,
                category=req.category,
            )
        except TimeoutError:
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": "5"},
                content={"detail": "检索并发已满（同时最多 2 个请求），排队超过 5 秒，请稍后重试。"},
            )

    @app.get("/data-lab/knowledge/status")
    def data_lab_knowledge_status() -> dict[str, Any]:
        return container.service.knowledge_status()

    @app.get("/data-lab/warehouse/tables")
    def data_lab_warehouse_tables() -> dict[str, Any]:
        return container.service.warehouse_tables()

    # --- Lingxing ERP 26-Endpoint Inspector (Admin-only when authenticated) ---
    @app.get("/api/erp/endpoints")
    def erp_endpoints(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is not None and not user.get("is_admin"):
            raise HTTPException(status_code=403, detail="仅超级管理员可查看底层接口清单")
        return {
            "base_url": settings.erp_base_url,
            "total": len(container.erp.list_endpoints()),
            "endpoints": container.erp.list_endpoints(),
        }

    @app.post("/api/erp/probe")
    def erp_probe(req: ERPProbeRequest, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is not None and not user.get("is_admin"):
            raise HTTPException(status_code=403, detail="仅超级管理员可执行接口探测")
        try:
            return container.erp.probe_endpoint(
                path=req.path,
                params=req.params,
                live=req.live,
                base_url=req.base_url,
                app_id=req.app_id,
                app_secret=req.app_secret,
            )
        except (ValueError, PermissionError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # --- Mount Light-Theme Frontend ---
    frontend_dir = Path(__file__).resolve().parents[3] / "frontend"
    if frontend_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")

        @app.get("/")
        def serve_index() -> FileResponse:
            return FileResponse(str(frontend_dir / "index.html"))

    return app


app = create_app()
