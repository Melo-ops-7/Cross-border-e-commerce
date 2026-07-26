"""Application Service for Module 3: Profit & Reconciliation Agent."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional

from ecom_agent.contexts.profit_reconciliation.domain.profit_bridge import (
    FXQuote,
    aggregate_multi_sku_margin,
    calculate_profit_bridge,
    evaluate_refund_cogs_reversal,
    run_sensitivity_analysis,
    sanitize_financial_explanation,
)
from ecom_agent.contexts.profit_reconciliation.domain.reconciliation import (
    reconcile_settlements,
    restate_month_end,
)


def default_reconciliation_fixture() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Golden settlement reconciliation dataset covering row expansion, missing fee rate & large-impact ranking."""
    orders = [
        {
            "record_id": "ORD-REC-001",
            "order_no": "ORD-2026-8801",
            "transaction_type": "order_settlement",
            "currency": "USD",
            "period": "2026-09",
            "expected_cents": 85000,
            "fee_rate_version": "AMZ-US-2026Q3-V2",
            "sign_semantics": "收款为正 / 扣费为负",
        },
        {
            "record_id": "ORD-REC-002",
            "order_no": "ORD-2026-8802",
            "transaction_type": "fba_fee",
            "currency": "USD",
            "period": "2026-09",
            "expected_cents": -12000,
            "fee_rate_version": "",  # Missing fee rate version -> MUST mark discrepancy only (ACC-031/041)
            "sign_semantics": "收款为正 / 扣费为负",
        },
        {
            "record_id": "ORD-REC-003",
            "order_no": "ORD-2026-8803",
            "transaction_type": "referral_fee",
            "currency": "USD",
            "period": "2026-09",
            "expected_cents": -45000,
            "fee_rate_version": "AMZ-US-2026Q3-V2",
            "sign_semantics": "收款为正 / 扣费为负",
        },
        {
            "record_id": "ORD-REC-004",
            "order_no": "ORD-2026-8804",
            "transaction_type": "order_settlement",
            "currency": "USD",
            "period": "2026-09",
            "expected_cents": 50000,
            "fee_rate_version": "AMZ-US-2026Q3-V2",
            "sign_semantics": "收款为正 / 扣费为负",
        },
    ]
    settlements = [
        # ORD-2026-8801 settled in TWO installments (row expansion test: 50000 + 35000 = 85000 -> matched!)
        {"record_id": "SET-101A", "order_no": "ORD-2026-8801", "transaction_type": "order_settlement", "currency": "USD", "period": "2026-09", "actual_cents": 50000},
        {"record_id": "SET-101B", "order_no": "ORD-2026-8801", "transaction_type": "order_settlement", "currency": "USD", "period": "2026-09", "actual_cents": 35000},
        # ORD-2026-8802 has FBA fee diff of -35 USD AND missing fee_rate_version
        {"record_id": "SET-102", "order_no": "ORD-2026-8802", "transaction_type": "fba_fee", "currency": "USD", "period": "2026-09", "actual_cents": -15500},
        # ORD-2026-8803 has large -1200 USD diff WITH fee rate version (should rank #1 by impact!)
        {"record_id": "SET-103", "order_no": "ORD-2026-8803", "transaction_type": "referral_fee", "currency": "USD", "period": "2026-09", "actual_cents": -165000},
        # ORD-2026-8804 settled 49900 (-1 USD small diff)
        {"record_id": "SET-104", "order_no": "ORD-2026-8804", "transaction_type": "order_settlement", "currency": "USD", "period": "2026-09", "actual_cents": 49900},
    ]
    return orders, settlements


class ProfitReconciliationService:
    """Facade exposing all Module 3 profit, FX, multi-SKU, reconciliation & restatement capabilities."""

    def profit_bridge(
        self,
        gross_sales: float = 1000.0,
        discount: float = 50.0,
        refund: float = 100.0,
        cogs_cny: Optional[float] = 1400.0,
        cogs_usd: Optional[float] = None,
        fx_rate: Optional[float] = 7.0,
        fx_source: str = "ECB_HISTORICAL",
        fx_date: str = "2026-09-15",
        platform_fee: Optional[float] = 120.0,
        fulfillment_fee: Optional[float] = 80.0,
        ad_fee: Optional[float] = 150.0,
        as_of: str = "2026-09-16",
    ) -> dict[str, Any]:
        fx = FXQuote(rate=Decimal(str(fx_rate)) if fx_rate is not None else None, fx_source=fx_source, fx_date=fx_date) if cogs_cny is not None else None
        return calculate_profit_bridge(
            gross_sales=gross_sales,
            discount=discount,
            refund=refund,
            cogs_cny=cogs_cny,
            cogs_usd=cogs_usd,
            fx_quote=fx,
            platform_fee=platform_fee,
            fulfillment_fee=fulfillment_fee,
            ad_fee=ad_fee,
            as_of=as_of,
        )

    def fx_impact_comparison(self, cogs_cny: float = 1400.0, base_rate: float = 7.0, new_rate: float = 6.5) -> dict[str, Any]:
        """FR-044 golden demo: 7 -> 6.5 changes 1400 CNY from 200.00 USD to 215.38 USD (-15.38 USD profit)."""
        base = self.profit_bridge(cogs_cny=cogs_cny, fx_rate=base_rate)
        shifted = self.profit_bridge(cogs_cny=cogs_cny, fx_rate=new_rate, fx_source="PBOC_SCENARIO")
        diff_cogs = round(shifted["cogs_usd"] - base["cogs_usd"], 2)
        diff_profit = round(shifted["contribution_profit"] - base["contribution_profit"], 2)
        return {
            "cogs_cny": cogs_cny,
            "base_rate": base_rate,
            "new_rate": new_rate,
            "base_cogs_usd": base["cogs_usd"],
            "new_cogs_usd": shifted["cogs_usd"],
            "cogs_delta_usd": diff_cogs,
            "base_profit_usd": base["contribution_profit"],
            "new_profit_usd": shifted["contribution_profit"],
            "profit_delta_usd": diff_profit,
            "history_isolation_note": "独立未来汇率配置仅用于新情景测算，绝不改写历史已入账订单保存的历史汇率。",
        }

    def multi_sku_aggregate(self, skus: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        rows = skus if skus is not None else [
            {"sku": "SKU-A", "net_sales": 100, "contribution_profit": 10, "currency": "USD"},
            {"sku": "SKU-B", "net_sales": 1000, "contribution_profit": 900, "currency": "USD"},
        ]
        return aggregate_multi_sku_margin(rows)

    def reconcile(
        self,
        order_records: Optional[list[dict[str, Any]]] = None,
        settlement_records: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        if order_records is None or settlement_records is None:
            order_records, settlement_records = default_reconciliation_fixture()
        return reconcile_settlements(order_records, settlement_records)

    def sensitivity(self, delta: float = 50.0, fx_rate: float = 7.0) -> dict[str, Any]:
        base_params = {
            "gross_sales": Decimal("1000"),
            "discount": Decimal("50"),
            "refund": Decimal("100"),
            "cogs_cny": Decimal("1400"),
            "fx_quote": FXQuote(rate=Decimal(str(fx_rate)), fx_source="ECB_HISTORICAL", fx_date="2026-09-15"),
            "platform_fee": Decimal("120"),
            "fulfillment_fee": Decimal("80"),
            "ad_fee": Decimal("150"),
        }
        return run_sensitivity_analysis(base_params, delta=Decimal(str(delta)))

    def refund_cogs_check(
        self,
        refund_type: str = "sellable",
        has_inspection_record: bool = False,
        has_disposal_record: bool = False,
        unit_cogs_usd: float = 20.0,
    ) -> dict[str, Any]:
        return evaluate_refund_cogs_reversal(refund_type, has_inspection_record, has_disposal_record, unit_cogs_usd)

    def month_end_restatement(
        self,
        prior_profit: float = 300.0,
        late_refund_delta: float = -45.0,
        fee_adjustment_delta: float = -12.5,
    ) -> dict[str, Any]:
        return restate_month_end(
            prior_snapshot={
                "business_period": "2026-09",
                "caliber_version": "profit-caliber-v1",
                "as_of_date": "2026-09-30",
                "contribution_profit": prior_profit,
            },
            adjustments=[
                {"type": "late_refund", "amount_delta": late_refund_delta, "note": "跨期退款入账（2026-10-03 回刷）"},
                {"type": "storage_fee_adj", "amount_delta": fee_adjustment_delta, "note": "月末仓储调整费用"},
            ],
            new_as_of="2026-10-05",
            new_caliber_version="profit-caliber-v1.1",
        )

    def guard_explanation(self, text: str) -> dict[str, Any]:
        return sanitize_financial_explanation(text)
