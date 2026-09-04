"""Tests for Module 3: Profit & Reconciliation Agent (ACC-027 ~ ACC-032, ACC-040 ~ ACC-041)."""

from ecom_agent.contexts.profit_reconciliation.application.service import ProfitReconciliationService


def test_profit_bridge_four_calibers_and_fx():
    """ACC-027, ACC-028, ACC-029: 1000-50-100=850; profit=300; rate=35.29%; 1400/7=200 USD."""
    svc = ProfitReconciliationService()
    res = svc.profit_bridge()
    assert res["status"] == "ok"
    assert len(res["four_calibers"]) == 4
    assert len(res["deduction_scope"]) >= 6
    assert res["net_sales"] == 850.0
    assert res["cogs_usd"] == 200.0
    assert res["contribution_profit"] == 300.0
    assert res["contribution_rate_pct"] == 35.29

    # FX 7 -> 6.5 scenario: 1400/6.5 = 215.38 USD (-15.38 profit)
    fx = svc.fx_impact_comparison()
    assert fx["base_cogs_usd"] == 200.0
    assert fx["new_cogs_usd"] == 215.38
    assert fx["profit_delta_usd"] == -15.38


def test_missing_fx_stops_and_missing_cost_returns_null():
    """ACC-040 & ACC-041: Missing fx_source/fx_date stops; missing key cost returns null rate."""
    svc = ProfitReconciliationService()
    stopped = svc.profit_bridge(fx_source="", fx_date="2026-09-15")
    assert stopped["status"] == "stop"
    assert stopped["stop_reason"] == "missing_fx"

    incomplete = svc.profit_bridge(ad_fee=None)
    assert incomplete["status"] == "incomplete"
    assert incomplete["contribution_rate_pct"] is None


def test_multi_sku_weighted_margin_vs_arithmetic_mean():
    """ACC-030: A(100/10) + B(1000/900) = 910/1100 = 82.73%, NOT 50%."""
    svc = ProfitReconciliationService()
    res = svc.multi_sku_aggregate()
    assert res["weighted_contribution_rate_pct"] == 82.73
    assert res["wrong_arithmetic_mean_pct"] == 50.0


def test_reconciliation_row_expansion_ranking_and_missing_fee_rate():
    """ACC-031 & ACC-041: Row expansion handled, sorted by impact, missing fee rate marks discrepancy only."""
    svc = ProfitReconciliationService()
    recon = svc.reconcile()
    assert recon["matched_keys"] == 1  # ORD-2026-8801 matched across 2 settlement rows (50000+35000=85000)!
    assert len(recon["row_expansion_warnings"]) == 1
    discs = recon["discrepancies"]
    # Largest impact (-1200 USD) ranks first!
    assert discs[0]["source_order_no"] == "ORD-2026-8803"
    assert discs[0]["abs_impact"] == 1200.0
    # Missing fee rate version cannot declare platform error
    missing_rate = next(d for d in discs if d["source_order_no"] == "ORD-2026-8802")
    assert missing_rate["fee_rate_version"] is None
    assert missing_rate["dispute_ready"] is False
    assert "不能认定平台多收费" in missing_rate["hypothesis"]


def test_sensitivity_refund_cogs_restatement_and_guard():
    """ACC-032 + FR-052/054/055."""
    svc = ProfitReconciliationService()
    sens = svc.sensitivity(delta=50.0)
    assert len(sens["scenarios"]) == 3
    for sc in sens["scenarios"]:
        assert sc["resulting_profit"] == 250.0
    actions = {sc["responsible_action"] for sc in sens["scenarios"]}
    assert len(actions) == 3  # Distinct responsible actions!

    no_ev = svc.refund_cogs_check(refund_type="sellable", has_inspection_record=False)
    assert no_ev["cogs_reversed_usd"] == 0.0

    restate = svc.month_end_restatement()
    assert restate["prior_snapshot"]["caliber_version"] == "profit-caliber-v1"
    assert restate["restated_snapshot"]["caliber_version"] == "profit-caliber-v1.1"

    guarded = svc.guard_explanation("由于平台错误，平台多收费35美元")
    assert guarded["passed_guard"] is False
    assert "由于平台错误" not in guarded["sanitized_text"]
