"""Core Ads Funnel, Weighted Aggregation, Drilldown, Joint Decision & Experiment Engine (FR-057 ~ FR-072)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Optional
import uuid

from ecom_agent.shared.money import cents_to_decimal, round_money, safe_divide, safe_ratio_pct, to_decimal


@dataclass(frozen=True)
class AdTrafficFact:
    fact_id: str
    business_date: str
    campaign_id: str
    store_id: str
    sku: str
    keyword_text: Optional[str]  # FR-060: None for auto-targeting, NEVER fill campaign name
    match_type: str              # EXACT | PHRASE | BROAD | AUTO
    search_term: str
    placement: str               # Top of Search | Rest of Search | Product Pages
    currency: Optional[str]      # Missing -> BLOCK
    attribution_window_days: Optional[int]  # 7 | 14; Missing -> BLOCK
    impressions: int
    clicks: int
    attributed_orders: int
    spend_cents: int
    attributed_sales_cents: int
    is_brand_term: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "fact_id": self.fact_id,
            "business_date": self.business_date,
            "campaign_id": self.campaign_id,
            "store_id": self.store_id,
            "sku": self.sku,
            "keyword_text": self.keyword_text,
            "match_type": self.match_type,
            "search_term": self.search_term,
            "placement": self.placement,
            "currency": self.currency,
            "attribution_window_days": self.attribution_window_days,
            "impressions": self.impressions,
            "clicks": self.clicks,
            "attributed_orders": self.attributed_orders,
            "spend_cents": self.spend_cents,
            "attributed_sales_cents": self.attributed_sales_cents,
            "spend": float(cents_to_decimal(self.spend_cents)),
            "attributed_sales": float(cents_to_decimal(self.attributed_sales_cents)),
            "is_brand_term": self.is_brand_term,
        }


def compute_funnel_metrics(
    impressions: int,
    clicks: int,
    attributed_orders: int,
    spend_cents: int,
    attributed_sales_cents: int,
) -> dict[str, Any]:
    """FR-057 & ACC-033/042: Exact funnel metrics; zero denominator strictly returns None (null)."""
    spend = cents_to_decimal(spend_cents)
    sales = cents_to_decimal(attributed_sales_cents)

    ctr = safe_ratio_pct(clicks, impressions, decimals=2)
    cvr = safe_ratio_pct(attributed_orders, clicks, decimals=2)
    cpc = safe_divide(spend, clicks, decimals=2) if clicks > 0 else None
    acos = safe_ratio_pct(spend, sales, decimals=2)
    roas = safe_divide(sales, spend, decimals=2) if spend > Decimal("0") else None

    null_fields = [
        name for name, val in [("ctr_pct", ctr), ("cpc", cpc), ("cvr_pct", cvr), ("acos_pct", acos), ("roas", roas)] if val is None
    ]
    low_sample = clicks < 30 or attributed_orders < 3

    return {
        "impressions": impressions,
        "clicks": clicks,
        "attributed_orders": attributed_orders,
        "spend": float(spend),
        "attributed_sales": float(sales),
        "ctr_pct": float(ctr) if ctr is not None else None,
        "cpc": float(cpc) if cpc is not None else None,
        "cvr_pct": float(cvr) if cvr is not None else None,
        "acos_pct": float(acos) if acos is not None else None,
        "roas": float(roas) if roas is not None else None,
        "null_fields": null_fields,
        "low_sample_warning": low_sample,
    }


def aggregate_ad_facts(facts: list[AdTrafficFact], as_of: str = "2026-09-16") -> dict[str, Any]:
    """FR-058 & FR-059 (ADS-001): Strictly group by (currency, attribution_window_days), block missing metadata."""
    groups: dict[tuple[str, int], list[AdTrafficFact]] = defaultdict(list)
    blocked: list[dict[str, Any]] = []

    for f in facts:
        if not f.currency or f.attribution_window_days is None:
            blocked.append(
                {
                    "fact_id": f.fact_id,
                    "campaign_id": f.campaign_id,
                    "business_date": f.business_date,
                    "currency": f.currency,
                    "attribution_window_days": f.attribution_window_days,
                    "observation_cutoff": as_of,
                    "block_reason": "缺少币种或归因窗口，已排除在金额聚合之外。",
                }
            )
            continue
        groups[(f.currency.upper(), int(f.attribution_window_days))].append(f)

    group_results: list[dict[str, Any]] = []
    for (currency, window_days), rows in sorted(groups.items()):
        imp = sum(r.impressions for r in rows)
        clk = sum(r.clicks for r in rows)
        ords = sum(r.attributed_orders for r in rows)
        spend_c = sum(r.spend_cents for r in rows)
        sales_c = sum(r.attributed_sales_cents for r in rows)
        weighted = compute_funnel_metrics(imp, clk, ords, spend_c, sales_c)

        # Compute erroneous simple row-average ACOS to explicitly educate / contrast (ACC-034)
        row_acos_list: list[Decimal] = []
        for r in rows:
            ra = safe_ratio_pct(cents_to_decimal(r.spend_cents), cents_to_decimal(r.attributed_sales_cents), decimals=2)
            if ra is not None:
                row_acos_list.append(ra)
        wrong_row_mean_acos = (
            float(round_money(sum(row_acos_list) / Decimal(len(row_acos_list)))) if row_acos_list else None
        )

        group_results.append(
            {
                "group_key": f"{currency} · {window_days}d",
                "currency": currency,
                "attribution_window_days": window_days,
                "row_count": len(rows),
                "weighted_metrics": weighted,
                "wrong_row_mean_acos_pct": wrong_row_mean_acos,
                "trap_note": (
                    f"加权合计 ACOS = {weighted['acos_pct']}%（先加花费与归因销售再相除）；"
                    f"若误对各行 ACOS 取算术平均会得到失真的 {wrong_row_mean_acos}%。"
                    if weighted["acos_pct"] is not None and wrong_row_mean_acos is not None
                    else "存在零归因销售行，分母为 0 已按 null 处理。"
                ),
            }
        )

    return {
        "as_of": as_of,
        "group_count": len(group_results),
        "groups": group_results,
        "blocked_count": len(blocked),
        "blocked_records": blocked,
        "separation_rule": "严格按同币种（USD/CNY 分离）与同归因窗口（7d/14d 分离）分组，禁止跨窗口/跨币种合并。",
    }


def diagnose_funnel(metrics: dict[str, Any]) -> list[dict[str, Any]]:
    """FR-062: Output investigation directions & required evidence (NOT causal verdicts)."""
    directions: list[dict[str, Any]] = []
    impressions = metrics.get("impressions", 0)
    ctr = metrics.get("ctr_pct")
    cvr = metrics.get("cvr_pct")

    if impressions < 1000:
        directions.append(
            {
                "stage": "曝光少（Low Impressions）",
                "check_items": ["广告投放资格/购物车 BuyBox 状态", "竞价是否低于类目建议下限", "日预算是否过早耗尽", "关键词本身搜索需求量"],
                "required_evidence": "展示份额报表、竞价日志、预算耗尽时间点。",
            }
        )
    if impressions >= 1000 and (ctr is None or ctr < 0.8):
        directions.append(
            {
                "stage": "有曝光无点击（Low CTR）",
                "check_items": ["搜索词与商品相关性", "主图创意/评分星级/价格展示", "广告位（Top of Search vs Product Pages）"],
                "required_evidence": "分广告位 CTR 报表、主图 A/B 对比记录、搜索词相关性抽检。",
            }
        )
    if metrics.get("clicks", 0) > 0 and (cvr is None or cvr < 8.0):
        directions.append(
            {
                "stage": "有点击无转化（Low CVR）",
                "check_items": ["详情页卖点与差评评分", "售价与竞品对比", "可售库存/配送时效", "商品规格与搜索意图适配"],
                "required_evidence": "Business Report 会话转化率、价格变动记录、库存可售与差评分布。",
            }
        )
    if not directions:
        directions.append(
            {
                "stage": "漏斗健康（需同步核查利润与库存约束）",
                "check_items": ["广告前贡献利润率", "当前可售天数与补货 ETA", "自然流量与品牌词占比"],
                "required_evidence": "利润桥贡献率与库存周转表。",
            }
        )
    return directions


def calculate_breakeven_budget_cap(
    pre_ad_margin_rate_pct: float,
    attributed_sales_usd: float,
) -> dict[str, Any]:
    """FR-063: Breakeven ACOS & simplified budget cap with explicit scope caveats."""
    margin_ratio = to_decimal(pre_ad_margin_rate_pct) / Decimal(100)
    sales = to_decimal(attributed_sales_usd)
    cap = round_money(margin_ratio * sales)
    return {
        "pre_ad_margin_rate_pct": float(to_decimal(pre_ad_margin_rate_pct)),
        "attributed_sales_usd": float(round_money(sales)),
        "breakeven_acos_pct": float(to_decimal(pre_ad_margin_rate_pct)),
        "budget_cap_usd": float(cap),
        "caveat": (
            "该上限仅在「同口径广告前贡献率且未考虑退款波动与非广告自然增量」的简化假设下成立，"
            "不是平台通用目标 ACOS；正式决策须结合同口径商品成本、退款率与增量评估。"
        ),
    }


def build_inventory_ads_joint_card(
    campaign_id: str,
    sku: str,
    current_acos_pct: Optional[float],
    available_days: int,
    replenish_eta_days: int,
    owner: str = "广告运营 + 供应链计划员",
) -> dict[str, Any]:
    """FR-064: Combine inventory coverage & ads performance into one decision card."""
    gap_days = replenish_eta_days - available_days
    if gap_days > 0:
        risk = "HIGH（存在断货风险）"
        summary = (
            f"尽管当前 ACOS 表现良好（{current_acos_pct}%），但可售库存仅够 {available_days} 天，"
            f"而补货还需 {replenish_eta_days} 天到仓（缺口约 {gap_days} 天）。严禁盲目扩量！"
        )
        options = [
            {"option": "控制流量节奏（小幅控预算/提价稳转化）", "impact": "拉长可售天数以衔接补货到仓，短期单量略降", "owner": "广告运营（经 L2 审批）"},
            {"option": "切换流量至可售充足的替代 SKU / 变体", "impact": "保住类目流量承接，避免主款断货权重暴跌", "owner": "店铺运营经理"},
            {"option": "核实加急空运补货或供应商提前交货", "impact": "缩短补货 ETA，但头程运费上升需同步复算利润桥", "owner": "供应链计划员"},
        ]
    else:
        risk = "LOW（库存覆盖充足）"
        summary = f"可售库存覆盖 {available_days} 天 >= 补货交期 {replenish_eta_days} 天，可在利润约束内稳步测试扩量实验。"
        options = [
            {"option": "维持或设计单变量温和扩量实验", "impact": "在预算上限与停止线内测试边际增量", "owner": "广告运营"},
        ]

    return {
        "campaign_id": campaign_id,
        "sku": sku,
        "current_acos_pct": current_acos_pct,
        "available_days": available_days,
        "replenish_eta_days": replenish_eta_days,
        "stockout_risk": risk,
        "summary": summary,
        "options": options,
        "owner": owner,
        "auto_execute": False,
        "boundary_note": "系统不自动调低或调高预算，仅提供带负责人的备选决策方案供人工审批。",
    }


def advise_by_business_model(model: str) -> dict[str, Any]:
    """FR-065: Differentiated decision framework for 铺货 / 精品 / 品牌."""
    frameworks = {
        "dropship": {
            "model": "铺货模式（Wide Catalog）",
            "primary_goal": "快速低成本测款与止损，识别潜力出单款",
            "decision_framework": "小额试投并设硬性日预算帽；未达足够点击样本前不急于武断删品，以风险控制替代统计显著性。",
            "key_guardrail": "单品试投总预算上限 + 零转化止损红线",
        },
        "fine": {
            "model": "精品模式（Fine Selection）",
            "primary_goal": "最大化 SKU 贡献利润与稳定自然排名",
            "decision_framework": "严格联动贡献利润率、可售天数与关键词/搜索词效率；高转化核心词稳位，低效宽泛词经审核后分批降价或否定。",
            "key_guardrail": "盈亏平衡 ACOS + 不断货库存红线",
        },
        "brand": {
            "model": "品牌模式（Brand Building）",
            "primary_goal": "平衡新客获取（非品牌词）、品牌防御（品牌词）与复购体验",
            "decision_framework": "强制分离品牌词与非品牌词目标；品牌词防竞品截流但不可误当纯增量，非品牌词看新客获取成本与复购 LTV。",
            "key_guardrail": "品牌/非品牌分账 + 自然流量份额 + 复购率",
        },
    }
    return frameworks.get(model, frameworks["fine"])


def design_single_variable_experiment(
    target_object: str,
    primary_change: str,
    secondary_changes: Optional[list[str]] = None,
    date_window_days: int = 14,
    primary_metric: str = "归因 ACOS（7d 窗口）",
    guardrail_metric: str = "贡献利润率 >= 25% 且可售库存 >= 14 天",
    budget_cap_usd: float = 300.0,
    stop_line: str = "连续 3 天花费 > $100 且归因 ACOS > 35%，或可售库存低于 10 天",
    owner: str = "广告运营负责人",
    rollback_action: str = "立即恢复原竞价/预算参数并提交回退审计记录",
    interference_notes: Optional[list[str]] = None,
) -> dict[str, Any]:
    """FR-066 & FR-067: Enforce strict single-variable experiment design with stop-line & rollback."""
    extra_changes = [c for c in (secondary_changes or []) if c.strip()]
    if extra_changes:
        return {
            "status": "rejected_multi_variable",
            "reason": (
                f"请勿同时改动多个变量（主改动：{primary_change}；"
                f"附加改动：{extra_changes}），将无法归因动作效果。请拆分为每次只改一个主因素的独立实验。"
            ),
            "requires_approval": True,
            "auto_execute": False,
        }

    return {
        "status": "draft_for_approval",
        "experiment_id": f"EXP-{uuid.uuid4().hex[:8].upper()}",
        "object": target_object,
        "primary_change": primary_change,
        "date_window": f"{date_window_days} 天（须避开大促与断货期）",
        "primary_metric": primary_metric,
        "guardrail_metric": guardrail_metric,
        "budget_cap_usd": float(round_money(budget_cap_usd)),
        "stop_line": stop_line,
        "owner": owner,
        "rollback_action": rollback_action,
        "interference_notes": interference_notes or ["需记录同期促销折扣、竞品调价与库存波动等干扰因素", "短期观察不伪造统计显著性结论"],
        "requires_approval": True,
        "auto_execute": False,
        "boundary_note": "本实验单仅供审批，不自动调用外部广告平台执行调价或改预算。",
    }


def audit_data_quality(facts: list[AdTrafficFact], expected_campaigns: Optional[list[str]] = None) -> dict[str, Any]:
    """FR-070: Detect data quality counterexamples before claiming campaign improvement."""
    warnings: list[str] = []
    present_campaigns = {f.campaign_id for f in facts}
    if expected_campaigns:
        missing = sorted(set(expected_campaigns) - present_campaigns)
        if missing:
            warnings.append(f"漏采警告：预期活动 {missing} 未出现在本次数据中，ACOS 表面变好可能源于漏采高花费活动！")

    for f in facts:
        if f.attributed_sales_cents > 0 and f.spend_cents == 0:
            warnings.append(f"同步异常：{f.fact_id}（{f.campaign_id}）存在归因销售但花费为 0，疑似花费尚未同步！")
        if f.currency is None or f.attribution_window_days is None:
            warnings.append(f"口径缺失：{f.fact_id} 缺少币种或归因窗口，已被阻断进入金额聚合。")

    return {
        "passed": len(warnings) == 0,
        "warning_count": len(warnings),
        "warnings": warnings,
        "checklist": ["核对高花费活动覆盖完整性", "核对花费与归因销售同步截点一致", "核对币种与归因窗口未被错误过滤"],
    }


def review_search_term_boundary(search_term: str, known_competitor_brands: Optional[list[str]] = None) -> dict[str, Any]:
    """FR-069: Search term compliance boundary; escalates to human when uncertain."""
    term_lower = search_term.lower()
    brands = [b.lower() for b in (known_competitor_brands or ["petlibro", "veken", "catit", "sony", "nike"])]
    restricted = ("medical", "cure", "fda approved", "100% safe", "治疗", "根治")

    if any(b in term_lower for b in brands):
        return {
            "search_term": search_term,
            "decision": "escalate_human",
            "risk_type": "竞品商标风险",
            "reason": "命中已知竞品商标词，需人工结合平台商标投放政策与法务意见审定，不自动批量否定或投放。",
        }
    if any(r in term_lower for r in restricted):
        return {
            "search_term": search_term,
            "decision": "escalate_human",
            "risk_type": "禁限用/夸大宣称表述",
            "reason": "包含医疗或绝对化宣称词，存在合规风险，转合规/运营人工审核。",
        }
    return {
        "search_term": search_term,
        "decision": "review_relevance",
        "risk_type": "无明显商标/禁限词触发",
        "reason": "语言相似不代表商品适配，仍需运营核对商品属性与点击转化样本后决定。",
    }
