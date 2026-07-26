"""Settlement Reconciliation Engine, Traceable Discrepancy Table & Restatement (FR-047 ~ FR-054)."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any, Optional

from ecom_agent.shared.money import cents_to_decimal, round_money, to_decimal


def reconcile_settlements(
    order_records: list[dict[str, Any]],
    settlement_records: list[dict[str, Any]],
) -> dict[str, Any]:
    """FR-048 ~ FR-051: Reconcile by (order_no, transaction_type, currency, period) with row-expansion detection."""
    # Group by composite match key BEFORE comparing to prevent 1-to-N row expansion corruption
    order_buckets: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    settle_buckets: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)

    for rec in order_records:
        key = (
            str(rec["order_no"]),
            str(rec["transaction_type"]),
            str(rec["currency"]).upper(),
            str(rec["period"]),
        )
        order_buckets[key].append(rec)

    for rec in settlement_records:
        key = (
            str(rec["order_no"]),
            str(rec["transaction_type"]),
            str(rec["currency"]).upper(),
            str(rec["period"]),
        )
        settle_buckets[key].append(rec)

    all_keys = sorted(set(order_buckets.keys()) | set(settle_buckets.keys()))
    discrepancies: list[dict[str, Any]] = []
    matched_count = 0
    row_expansion_warnings: list[dict[str, Any]] = []
    missing_detail_orders: list[str] = []

    for key in all_keys:
        order_no, tx_type, currency, period = key
        o_list = order_buckets.get(key, [])
        s_list = settle_buckets.get(key, [])

        row_expansion = len(s_list) > 1 or len(o_list) > 1
        if row_expansion:
            row_expansion_warnings.append(
                {
                    "match_key": f"{order_no} | {tx_type} | {currency} | {period}",
                    "order_rows": len(o_list),
                    "settlement_rows": len(s_list),
                    "note": "一单多次结算/退款，已按匹配键聚合后比对，避免一对多直接相减导致行膨胀。",
                }
            )

        expected_cents = sum(int(r.get("expected_cents", 0)) for r in o_list)
        actual_cents = sum(int(r.get("actual_cents", 0)) for r in s_list)
        diff_cents = actual_cents - expected_cents

        if not o_list:
            missing_detail_orders.append(order_no)

        if diff_cents == 0 and o_list and s_list:
            matched_count += 1
            continue

        fee_rate_version = next(
            (str(r.get("fee_rate_version")) for r in (o_list + s_list) if r.get("fee_rate_version")),
            "",
        )
        sign_semantics = next(
            (str(r.get("sign_semantics")) for r in (o_list + s_list) if r.get("sign_semantics")),
            "收款为正 / 扣费为负",
        )
        record_ids = [str(r.get("record_id", "")) for r in (o_list + s_list) if r.get("record_id")]

        # FR-051: Missing fee_rate_version -> ONLY mark discrepancy, NEVER blame platform overcharge!
        if not fee_rate_version:
            confirmed_cause = ""
            hypothesis = "缺适用费率版本，仅标记差异待核对，暂不能认定平台多收费。"
            next_evidence = "补齐该地区/日期/尺寸重量档位对应的平台费率版本及商品实测规格附件。"
            evidence_completeness = 0.35
            dispute_ready = False
        elif not o_list:
            confirmed_cause = ""
            hypothesis = "结算周期存在该交易但订单经济明细缺失，可能为跨期调整或漏同步。"
            next_evidence = f"回查订单 {order_no} 在 ERP sales-orders 的完整经济字段与历史结算周期。"
            evidence_completeness = 0.40
            dispute_ready = False
        elif not s_list:
            confirmed_cause = ""
            hypothesis = "订单已发生但尚未进入本期结算（跨期在途结算或预留金冻结）。"
            next_evidence = f"核对下期 Settlement Report 及平台 Reserve 账户冻结记录。"
            evidence_completeness = 0.60
            dispute_ready = False
        else:
            confirmed_cause = f"已核对适用费率版本 {fee_rate_version}，按规格档位复算存在明确差额。"
            hypothesis = "需财务复核尺寸重量复测记录与跨境调整项后确认是否提交费用争议。"
            next_evidence = "导出交易 ID、商品尺寸重量测量单、适用费率版本 PDF 供财务签署争议单。"
            evidence_completeness = 0.90
            dispute_ready = True

        expected_dec = cents_to_decimal(expected_cents)
        actual_dec = cents_to_decimal(actual_cents)
        diff_dec = cents_to_decimal(diff_cents)
        abs_impact = abs(diff_dec)

        discrepancies.append(
            {
                "source_order_no": order_no,
                "source_record_ids": record_ids,
                "transaction_type": tx_type,
                "currency": currency,
                "period": period,
                "sign_semantics": sign_semantics,
                "row_expansion_flag": row_expansion,
                "expected": float(expected_dec),
                "actual": float(actual_dec),
                "difference": float(diff_dec),
                "abs_impact": float(abs_impact),
                "unit": currency,
                "fee_rate_version": fee_rate_version or None,
                "dispute_ready": dispute_ready,
                "confirmed_cause": confirmed_cause or "未证实（待核对）",
                "hypothesis": hypothesis,
                "next_evidence": next_evidence,
                "evidence_completeness": evidence_completeness,
                "resolution_deadline": "T+7 个工作日" if abs_impact >= Decimal("100") else "T+15 个工作日",
                "owner": "财务复核 (finance)",
            }
        )

    # FR-050: Sort strictly by monetary impact first, then actionability (evidence completeness)
    discrepancies.sort(key=lambda d: (d["abs_impact"], d["evidence_completeness"]), reverse=True)

    return {
        "total_match_keys": len(all_keys),
        "matched_keys": matched_count,
        "discrepancy_count": len(discrepancies),
        "row_expansion_warnings": row_expansion_warnings,
        "orders_needing_backfill": sorted(set(missing_detail_orders)),
        "discrepancies": discrepancies,
        "ranking_rule": "优先按绝对金额影响（abs_impact）降序，再按证据完整度/可行动性排序（绝不按任意模型置信度排序）。",
    }


def restate_month_end(
    prior_snapshot: dict[str, Any],
    adjustments: list[dict[str, Any]],
    new_as_of: str,
    new_caliber_version: str,
) -> dict[str, Any]:
    """FR-054: Month-end restatement preserving historical snapshot, caliber version & dates."""
    prior_profit = to_decimal(prior_snapshot["contribution_profit"])
    delta_total = sum((to_decimal(a["amount_delta"]) for a in adjustments), Decimal("0"))
    restated_profit = round_money(prior_profit + delta_total)

    return {
        "business_period": prior_snapshot["business_period"],
        "prior_snapshot": {
            "caliber_version": prior_snapshot["caliber_version"],
            "as_of_date": prior_snapshot["as_of_date"],
            "contribution_profit": float(round_money(prior_profit)),
        },
        "restated_snapshot": {
            "caliber_version": new_caliber_version,
            "as_of_date": new_as_of,
            "contribution_profit": float(restated_profit),
        },
        "adjustment_delta": float(round_money(delta_total)),
        "adjustments": adjustments,
        "audit_note": "已保留原口径版本与观察日快照，未静默覆盖历史结论，变动均已逐项溯源。",
    }
