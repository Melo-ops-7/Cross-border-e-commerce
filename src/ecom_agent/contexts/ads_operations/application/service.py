"""Application Service for Module 4: Ads & Operations Agent."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional

from ecom_agent.control_plane import ActionIntent, ControlPlane
from ecom_agent.contexts.ads_operations.domain.ads_engine import (
    AdTrafficFact,
    advise_by_business_model,
    aggregate_ad_facts,
    audit_data_quality,
    build_inventory_ads_joint_card,
    calculate_breakeven_budget_cap,
    compute_funnel_metrics,
    design_single_variable_experiment,
    diagnose_funnel,
    review_search_term_boundary,
)


def default_ad_facts() -> list[AdTrafficFact]:
    """Golden ad facts covering classroom baseline, weighted vs row-mean trap, 7d/14d, USD/CNY, auto & zero-denom."""
    return [
        # Row 1: Exact classroom baseline (10000/200/20/$100/$800 -> CTR 2%, CPC 0.50, CVR 10%, ACOS 12.5%, ROAS 8)
        AdTrafficFact(
            fact_id="AF-001", business_date="2026-09-15", campaign_id="CMP-US-CORE", store_id="US-Main",
            sku="TEE-RD-S", keyword_text="cotton t-shirt men", match_type="EXACT", search_term="cotton t-shirt men red",
            placement="Top of Search", currency="USD", attribution_window_days=7,
            impressions=10000, clicks=200, attributed_orders=20, spend_cents=10000, attributed_sales_cents=80000,
            is_brand_term=False,
        ),
        # Row 2: Paired with Row 1 -> $100+$25=$125, $800+$50=$850 -> weighted ACOS 14.71% (NOT row mean 31.25%!)
        AdTrafficFact(
            fact_id="AF-002", business_date="2026-09-15", campaign_id="CMP-US-CORE", store_id="US-Main",
            sku="TEE-RD-S", keyword_text=None, match_type="AUTO", search_term="petlibro alternative tee",
            placement="Product Pages", currency="USD", attribution_window_days=7,
            impressions=2500, clicks=25, attributed_orders=2, spend_cents=2500, attributed_sales_cents=5000,
            is_brand_term=False,
        ),
        # Row 3: 14-day attribution window (MUST be separated from 7d!)
        AdTrafficFact(
            fact_id="AF-003", business_date="2026-09-15", campaign_id="CMP-US-BRAND", store_id="US-Main",
            sku="TEE-RD-S", keyword_text="ourbrand t-shirt", match_type="EXACT", search_term="ourbrand cotton tee",
            placement="Top of Search", currency="USD", attribution_window_days=14,
            impressions=4000, clicks=120, attributed_orders=18, spend_cents=3600, attributed_sales_cents=36000,
            is_brand_term=True,
        ),
        # Row 4: CNY currency (MUST be separated from USD!)
        AdTrafficFact(
            fact_id="AF-004", business_date="2026-09-15", campaign_id="CMP-CN-TEST", store_id="CN-Test",
            sku="TEE-RD-S", keyword_text="纯棉T恤", match_type="PHRASE", search_term="纯棉短袖T恤男",
            placement="Rest of Search", currency="CNY", attribution_window_days=7,
            impressions=5000, clicks=80, attributed_orders=4, spend_cents=16000, attributed_sales_cents=64000,
            is_brand_term=False,
        ),
        # Row 5: Zero attributed sales (zero denominator -> acos_pct must be None!)
        AdTrafficFact(
            fact_id="AF-005", business_date="2026-09-15", campaign_id="CMP-US-NEW", store_id="US-Main",
            sku="TEE-RD-S", keyword_text="cheap summer top", match_type="BROAD", search_term="cheap beach top",
            placement="Rest of Search", currency="USD", attribution_window_days=7,
            impressions=600, clicks=8, attributed_orders=0, spend_cents=800, attributed_sales_cents=0,
            is_brand_term=False,
        ),
        # Row 6: Missing attribution window -> MUST be blocked!
        AdTrafficFact(
            fact_id="AF-006", business_date="2026-09-15", campaign_id="CMP-US-BROKEN", store_id="US-Main",
            sku="TEE-RD-S", keyword_text="broken window kw", match_type="BROAD", search_term="broken term",
            placement="Product Pages", currency="USD", attribution_window_days=None,
            impressions=1200, clicks=15, attributed_orders=1, spend_cents=1500, attributed_sales_cents=4000,
            is_brand_term=False,
        ),
    ]


class AdsOperationsService:
    """Facade for Module 4 Ads & Operations Agent enforcing L2 suggestion-only boundary."""

    def __init__(self, control_plane: Optional[ControlPlane] = None) -> None:
        self.control_plane = control_plane or ControlPlane()
        self.facts: list[AdTrafficFact] = default_ad_facts()

    def funnel_overview(self, facts: Optional[list[AdTrafficFact]] = None, as_of: str = "2026-09-16") -> dict[str, Any]:
        dataset = facts if facts is not None else self.facts
        agg = aggregate_ad_facts(dataset, as_of=as_of)
        # Also provide the clean 2-row CMP-US-CORE contrast for ACC-034
        core_two = [f for f in dataset if f.fact_id in {"AF-001", "AF-002"}]
        core_agg = aggregate_ad_facts(core_two, as_of=as_of) if core_two else None
        # Brand vs Non-Brand split (FR-068)
        brand_rows = [f for f in dataset if f.is_brand_term and f.currency and f.attribution_window_days]
        non_brand_rows = [f for f in dataset if not f.is_brand_term and f.currency and f.attribution_window_days]
        brand_agg = aggregate_ad_facts(brand_rows, as_of=as_of) if brand_rows else {"groups": []}
        non_brand_agg = aggregate_ad_facts(non_brand_rows, as_of=as_of) if non_brand_rows else {"groups": []}
        quality = audit_data_quality(dataset)
        counterexample_facts = list(dataset) + [
            AdTrafficFact(
                fact_id="AF-LAG-DEMO", business_date="2026-09-15", campaign_id="CMP-US-CORE", store_id="US-Main",
                sku="TEE-RD-S", keyword_text="sync lag kw", match_type="EXACT", search_term="sync lag demo",
                placement="Top of Search", currency="USD", attribution_window_days=7,
                impressions=1800, clicks=40, attributed_orders=4, spend_cents=0, attributed_sales_cents=16000,
                is_brand_term=False,
            )
        ]
        counterexample_quality = audit_data_quality(
            counterexample_facts,
            expected_campaigns=["CMP-US-CORE", "CMP-US-BRAND", "CMP-US-HIGH-SPEND-MISSING"],
        )
        return {
            "aggregated": agg,
            "weighted_vs_row_mean_demo": core_agg,
            "brand_split": {
                "brand_row_count": len(brand_rows),
                "non_brand_row_count": len(non_brand_rows),
                "brand_groups": brand_agg.get("groups", []),
                "non_brand_groups": non_brand_agg.get("groups", []),
                "required_evidence": ["自然流量占比（Organic Share）", "老客复购率与品牌词搜索趋势", "类目核心非品牌词自然排名结构"],
                "note": "品牌词承接已有需求、非品牌词承担拉新探索，不可套用同一 ACOS 目标，也不可仅凭词名宣布纯增量（需补充自然流量、复购与搜索结构证据）。",
            },
            "data_quality": quality,
            "data_quality_counterexample": counterexample_quality,
        }

    def drilldown(
        self,
        dimension: str = "keywords",
        campaign_id: Optional[str] = "CMP-US-CORE",
        store_id: Optional[str] = "US-Main",
        sku: Optional[str] = "TEE-RD-S",
        attribution_window_days: Optional[int] = 7,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> dict[str, Any]:
        """FR-060 & FR-061: Dimension read preserving exact filters."""
        if dimension not in {"keywords", "search-terms", "placement"}:
            raise ValueError("dimension 仅支持 keywords / search-terms / placement")

        filtered = []
        for f in self.facts:
            if campaign_id and f.campaign_id != campaign_id:
                continue
            if store_id and f.store_id != store_id:
                continue
            if sku and f.sku != sku:
                continue
            if attribution_window_days is not None and f.attribution_window_days != attribution_window_days:
                continue
            if date_from and f.business_date < date_from:
                continue
            if date_to and f.business_date > date_to:
                continue
            filtered.append(f)

        rows = []
        for f in filtered:
            m = compute_funnel_metrics(f.impressions, f.clicks, f.attributed_orders, f.spend_cents, f.attributed_sales_cents)
            dim_value = f.keyword_text if dimension == "keywords" else (f.search_term if dimension == "search-terms" else f.placement)
            rows.append(
                {
                    "fact_id": f.fact_id,
                    "dimension": dimension,
                    "dimension_value": dim_value,  # None preserved for AUTO keywords!
                    "match_type": f.match_type,
                    "search_term": f.search_term,
                    "placement": f.placement,
                    "currency": f.currency,
                    "attribution_window_days": f.attribution_window_days,
                    "metrics": m,
                    "diagnostics": diagnose_funnel(m),
                    "search_term_boundary": review_search_term_boundary(f.search_term),
                }
            )

        return {
            "dimension": dimension,
            "preserved_filters": {
                "campaign_id": campaign_id,
                "store_id": store_id,
                "sku": sku,
                "attribution_window_days": attribution_window_days,
                "date_from": date_from,
                "date_to": date_to,
            },
            "row_count": len(rows),
            "rows": rows,
            "filter_integrity_note": "下钻已严格保持原筛选条件（店铺/活动/SKU/归因窗口），不跳转至全店历史明细。",
        }

    def joint_decision(
        self,
        campaign_id: str = "CMP-US-CORE",
        sku: str = "TEE-RD-S",
        current_acos_pct: float = 12.5,
        available_days: int = 5,
        replenish_eta_days: int = 18,
        pre_ad_margin_rate_pct: float = 30.0,
        attributed_sales_usd: float = 1000.0,
        business_model: str = "fine",
    ) -> dict[str, Any]:
        return {
            "breakeven": calculate_breakeven_budget_cap(pre_ad_margin_rate_pct, attributed_sales_usd),
            "joint_card": build_inventory_ads_joint_card(campaign_id, sku, current_acos_pct, available_days, replenish_eta_days),
            "business_model_advice": advise_by_business_model(business_model),
        }

    def create_experiment(
        self,
        target_object: str,
        primary_change: str,
        secondary_changes: Optional[list[str]] = None,
        date_window_days: int = 14,
        primary_metric: str = "归因 ACOS（7d 窗口）",
        guardrail_metric: str = "贡献利润率 >= 25% 且可售库存 >= 14 天",
        budget_cap_usd: float = 300.0,
        stop_line: str = "连续 3 天花费 > $100 且 7d ACOS > 35%，或可售库存 < 10 天",
        owner: str = "广告运营负责人",
        rollback_action: str = "立即恢复原竞价/预算并记录审计回退原因",
        interference_notes: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        return design_single_variable_experiment(
            target_object=target_object,
            primary_change=primary_change,
            secondary_changes=secondary_changes,
            date_window_days=date_window_days,
            primary_metric=primary_metric,
            guardrail_metric=guardrail_metric,
            budget_cap_usd=budget_cap_usd,
            stop_line=stop_line,
            owner=owner,
            rollback_action=rollback_action,
            interference_notes=interference_notes,
        )

    def check_search_term(
        self,
        search_term: str,
        known_competitor_brands: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """FR-069: Interactive search-term compliance & trademark boundary check."""
        return review_search_term_boundary(search_term, known_competitor_brands=known_competitor_brands)

    def request_ad_mutation(
        self,
        action_type: str,
        campaign_id: str,
        amount_usd: float,
        proposed_change: str,
        clicks: int = 10,
        orders: int = 0,
        attribution_window_days: Optional[int] = 7,
        actor: str = "ads_agent",
    ) -> dict[str, Any]:
        """FR-071 & FR-072 (ADS-003): NEVER auto-executes bid/budget/negative; blocks or routes to L2 approval."""
        if attribution_window_days is None:
            return {
                "executed": False,
                "blocked": True,
                "reason": "归因窗口缺失，禁止基于残缺归因数据发起调参建议。",
            }

        low_sample_note = ""
        if action_type == "add_negative_keyword" and clicks < 30 and orders == 0:
            low_sample_note = "低样本保护：零订单且点击少于 30，不能断言该搜索词无效；仅允许以预算控制为由提交人工审批暂停。"

        intent = ActionIntent(
            action_type=action_type,
            object_ref=campaign_id,
            amount=Decimal(str(amount_usd)),
            currency="USD",
            reversibility=True,
            actor=actor or "ads_agent",
            source_module="ads",
            metadata={"proposed_change": proposed_change},
        )
        decision = self.control_plane.route(intent)
        return {
            "executed": False,
            "blocked": True,
            "suggestion_only": True,
            "proposed_change": proposed_change,
            "low_sample_note": low_sample_note,
            "control_plane_decision": decision.to_dict(),
            "boundary_message": "广告调价、改预算与否定词变更仅生成待审批建议单，绝不直接修改外部广告账户。",
        }
