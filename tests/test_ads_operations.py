"""Tests for Module 4: Ads & Operations Agent (ACC-033 ~ ACC-036, ACC-042 ~ ACC-043)."""

from ecom_agent.contexts.ads_operations.application.service import AdsOperationsService
from ecom_agent.contexts.ads_operations.domain.ads_engine import compute_funnel_metrics


def test_classroom_funnel_metrics_and_zero_denominator_null():
    """ACC-033 & ACC-042: 10000/200/20/$100/$800 -> CTR 2%, CPC 0.5, CVR 10%, ACOS 12.5%, ROAS 8; zero denom -> None."""
    m = compute_funnel_metrics(10000, 200, 20, 10000, 80000)
    assert m["ctr_pct"] == 2.0
    assert m["cpc"] == 0.5
    assert m["cvr_pct"] == 10.0
    assert m["acos_pct"] == 12.5
    assert m["roas"] == 8.0

    zero_sales = compute_funnel_metrics(600, 8, 0, 800, 0)
    assert zero_sales["acos_pct"] is None
    assert "acos_pct" in zero_sales["null_fields"]

    zero_all = compute_funnel_metrics(0, 0, 0, 0, 0)
    assert zero_all["ctr_pct"] is None and zero_all["cpc"] is None and zero_all["roas"] is None


def test_weighted_acos_vs_row_mean_and_window_currency_separation():
    """ACC-034 & ACC-035: Two-row weighted ACOS = 14.71% (NOT 31.25%); 7d/14d & USD/CNY separated; missing blocked."""
    svc = AdsOperationsService()
    ov = svc.funnel_overview()
    demo_grp = ov["weighted_vs_row_mean_demo"]["groups"][0]
    assert demo_grp["weighted_metrics"]["acos_pct"] == 14.71
    assert demo_grp["wrong_row_mean_acos_pct"] == 31.25

    group_keys = {g["group_key"] for g in ov["aggregated"]["groups"]}
    assert "USD · 7d" in group_keys
    assert "USD · 14d" in group_keys
    assert "CNY · 7d" in group_keys
    assert ov["aggregated"]["blocked_count"] == 1  # AF-006 missing attribution_window_days


def test_drilldown_preserves_auto_null_and_filters():
    svc = AdsOperationsService()
    dd = svc.drilldown(dimension="keywords", campaign_id="CMP-US-CORE", attribution_window_days=7)
    assert dd["row_count"] == 2
    auto_row = next(r for r in dd["rows"] if r["match_type"] == "AUTO")
    assert auto_row["dimension_value"] is None  # FR-060: Never fill campaign name!


def test_single_variable_experiment_and_l2_boundary_block():
    """ACC-036 & ACC-043: Single-variable card passes, multi-variable rejected, direct mutation blocked."""
    svc = AdsOperationsService()
    ok_exp = svc.create_experiment("CMP-US-CORE", "仅下调核心词竞价 10%")
    assert ok_exp["status"] == "draft_for_approval"
    assert ok_exp["auto_execute"] is False
    assert ok_exp["stop_line"] and ok_exp["rollback_action"]

    bad_exp = svc.create_experiment("CMP-US-CORE", "降价 10%", secondary_changes=["更换主图", "预算翻倍"])
    assert bad_exp["status"] == "rejected_multi_variable"

    guard = svc.request_ad_mutation("update_ad_bid", "CMP-US-CORE", 300.0, "上调竞价至 $0.65")
    assert guard["executed"] is False
    assert guard["blocked"] is True
    assert guard["suggestion_only"] is True
