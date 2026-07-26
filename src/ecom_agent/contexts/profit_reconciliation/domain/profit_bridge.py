"""Core Profit Bridge, Four Calibers, FX Guard, Multi-SKU Aggregate & Sensitivity (FR-042 ~ FR-056)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
import re
from typing import Any, Optional

from ecom_agent.shared.money import (
    cents_to_decimal,
    round_money,
    safe_ratio_pct,
    to_decimal,
)


FOUR_CALIBERS: list[dict[str, str]] = [
    {
        "caliber": "订单额（GMV / Gross Sales）",
        "definition": "买家下单标价总额，反映商品交易规模",
        "evidence_source": "平台订单表 / ERP sales-orders.amount",
        "not_equal_to": "不等同于净实收或银行到账金额",
    },
    {
        "caliber": "净实收（Net Received）",
        "definition": "收款 − 已退款（扣除促销折扣与实际退款）",
        "evidence_source": "订单经济字段 paid_cents − refund_cents",
        "not_equal_to": "尚未扣除商品采购成本、平台佣金、履约费与广告费",
    },
    {
        "caliber": "贡献利润（Contribution Profit）",
        "definition": "净销售 − 商品成本(USD) − 平台费 − 履约费 − 广告费",
        "evidence_source": "利润桥明细 + 历史订单保存汇率 + 费用账单",
        "not_equal_to": "非会计净利润（未扣团队薪酬、办公租金等固定管理费）",
    },
    {
        "caliber": "结算（Settlement）",
        "definition": "平台在结算周期内应付或实付至收款账户的金额",
        "evidence_source": "平台结算明细 Settlement Report（可能跨期/多次退款）",
        "not_equal_to": "不能用结算总额直接减当天订单额作为利润或差异",
    },
]


@dataclass(frozen=True)
class FXQuote:
    """Historical FX quote with fixed direction: 1 USD = rate CNY (FR-044, Rule 9.3.2)."""

    rate: Optional[Decimal]
    fx_source: str = ""
    fx_date: str = ""
    base_currency: str = "USD"
    quote_currency: str = "CNY"
    direction: str = "1 USD = rate CNY"

    def validate(self) -> Optional[str]:
        if self.rate is None or self.rate <= Decimal("0"):
            return "缺失或无效的历史汇率（rate），按规则停止计算，禁止默认按 1 或使用今日汇率。"
        if not self.fx_source.strip():
            return "缺失汇率来源（fx_source），按规则停止计算。"
        if not self.fx_date.strip():
            return "缺失汇率日期（fx_date），按规则停止计算。"
        try:
            date.fromisoformat(self.fx_date.strip()[:10])
        except ValueError:
            return f"汇率日期（fx_date={self.fx_date!r}）不是合法公历日期（YYYY-MM-DD），按规则停止计算。"
        return None

    def cny_to_usd(self, amount_cny: Decimal | int | float | str) -> Decimal:
        err = self.validate()
        if err:
            raise ValueError(err)
        assert self.rate is not None
        return round_money(to_decimal(amount_cny) / self.rate)


def build_deduction_scope_table(
    has_discount: bool = True,
    has_refund: bool = True,
    has_cogs: bool = True,
    has_platform_fee: bool = True,
    has_fulfillment_fee: bool = True,
    has_ad_fee: bool = True,
    has_head_freight: Optional[bool] = None,
    has_overhead: bool = False,
) -> list[dict[str, str]]:
    """FR-042: Mandatory deduction scope table tagging every item as 已扣 / 未扣 / 未知."""
    def _tag(flag: Optional[bool]) -> str:
        if flag is True:
            return "已扣"
        if flag is False:
            return "未扣"
        return "未知（不按 0 视为完整利润）"

    return [
        {"item": "促销折扣（Discount）", "status": _tag(has_discount)},
        {"item": "客户退款（Refund）", "status": _tag(has_refund)},
        {"item": "商品采购成本（COGS·按历史汇率折算）", "status": _tag(has_cogs)},
        {"item": "平台佣金（Platform Fee）", "status": _tag(has_platform_fee)},
        {"item": "FBA / 履约费（Fulfillment Fee）", "status": _tag(has_fulfillment_fee)},
        {"item": "站内广告费（Advertising Fee）", "status": _tag(has_ad_fee)},
        {"item": "头程物流与关税（Head Freight & Duty）", "status": _tag(has_head_freight)},
        {"item": "公司固定管理费（Overhead）", "status": _tag(has_overhead)},
    ]


def calculate_profit_bridge(
    gross_sales: Decimal | float | int | str = Decimal("1000"),
    discount: Decimal | float | int | str = Decimal("50"),
    refund: Decimal | float | int | str = Decimal("100"),
    cogs_cny: Optional[Decimal | float | int | str] = Decimal("1400"),
    cogs_usd: Optional[Decimal | float | int | str] = None,
    fx_quote: Optional[FXQuote] = None,
    platform_fee: Optional[Decimal | float | int | str] = Decimal("120"),
    fulfillment_fee: Optional[Decimal | float | int | str] = Decimal("80"),
    ad_fee: Optional[Decimal | float | int | str] = Decimal("150"),
    currency: str = "USD",
    as_of: str = "2026-09-16",
    caliber_version: str = "profit-caliber-v1",
) -> dict[str, Any]:
    """FR-043 & FR-044: Deterministic Decimal profit bridge with FX & missing-cost guards."""
    gross = to_decimal(gross_sales)
    disc = to_decimal(discount)
    ref = to_decimal(refund)

    # FX conversion when cost is provided in CNY
    resolved_cogs_usd: Optional[Decimal] = None
    fx_meta: Optional[dict[str, Any]] = None
    if cogs_usd is not None:
        resolved_cogs_usd = round_money(cogs_usd)
    elif cogs_cny is not None:
        if fx_quote is None:
            return {
                "status": "stop",
                "stop_reason": "missing_fx",
                "message": "缺失历史汇率对象（fx_source / fx_date / rate），已停止核算，不默认按 1 或今日汇率换算。",
                "four_calibers": FOUR_CALIBERS,
                "deduction_scope": build_deduction_scope_table(has_cogs=None),
            }
        fx_err = fx_quote.validate()
        if fx_err:
            return {
                "status": "stop",
                "stop_reason": "missing_fx",
                "message": fx_err,
                "four_calibers": FOUR_CALIBERS,
                "deduction_scope": build_deduction_scope_table(has_cogs=None),
            }
        resolved_cogs_usd = fx_quote.cny_to_usd(cogs_cny)
        fx_meta = {
            "direction": fx_quote.direction,
            "rate": float(fx_quote.rate) if fx_quote.rate is not None else None,
            "fx_date": fx_quote.fx_date,
            "fx_source": fx_quote.fx_source,
            "cogs_cny": float(round_money(cogs_cny)),
            "cogs_usd": float(resolved_cogs_usd),
        }

    net_sales = round_money(gross - disc - ref)
    missing_fields: list[str] = []
    if resolved_cogs_usd is None:
        missing_fields.append("cogs_usd")
    if platform_fee is None:
        missing_fields.append("platform_fee")
    if fulfillment_fee is None:
        missing_fields.append("fulfillment_fee")
    if ad_fee is None:
        missing_fields.append("ad_fee")

    deduction_scope = build_deduction_scope_table(
        has_discount=True,
        has_refund=True,
        has_cogs=(resolved_cogs_usd is not None),
        has_platform_fee=(platform_fee is not None),
        has_fulfillment_fee=(fulfillment_fee is not None),
        has_ad_fee=(ad_fee is not None),
        has_head_freight=None,
        has_overhead=False,
    )

    if missing_fields:
        return {
            "status": "incomplete",
            "stop_reason": "missing_key_costs",
            "message": f"关键成本/费用缺失（{', '.join(missing_fields)}），不把缺数据按 0 当作完整利润，贡献率返回 null。",
            "currency": currency,
            "as_of": as_of,
            "caliber_version": caliber_version,
            "net_sales": float(net_sales),
            "contribution_profit": None,
            "contribution_rate_pct": None,
            "missing_fields": missing_fields,
            "four_calibers": FOUR_CALIBERS,
            "deduction_scope": deduction_scope,
            "fx_metadata": fx_meta,
            "confidence": "Low",
        }

    assert resolved_cogs_usd is not None and platform_fee is not None and fulfillment_fee is not None and ad_fee is not None
    p_fee = round_money(platform_fee)
    f_fee = round_money(fulfillment_fee)
    a_fee = round_money(ad_fee)

    contribution_profit = round_money(net_sales - resolved_cogs_usd - p_fee - f_fee - a_fee)
    contribution_rate = safe_ratio_pct(contribution_profit, net_sales, decimals=2)

    bridge_steps = [
        {"label": "标价销售 (Gross)", "amount": float(round_money(gross)), "type": "start"},
        {"label": "促销折扣 (Discount)", "amount": float(-round_money(disc)), "type": "deduct"},
        {"label": "退款 (Refund)", "amount": float(-round_money(ref)), "type": "deduct"},
        {"label": "净销售 (Net Sales)", "amount": float(net_sales), "type": "subtotal"},
        {"label": "商品成本 (COGS USD)", "amount": float(-resolved_cogs_usd), "type": "deduct"},
        {"label": "平台费 (Platform Fee)", "amount": float(-p_fee), "type": "deduct"},
        {"label": "履约费 (Fulfillment Fee)", "amount": float(-f_fee), "type": "deduct"},
        {"label": "广告费 (Ad Fee)", "amount": float(-a_fee), "type": "deduct"},
        {"label": "贡献利润 (Contribution)", "amount": float(contribution_profit), "type": "total"},
    ]

    note = ""
    if contribution_rate is None:
        note = "净销售 <= 0，按规则不输出正常利润率（返回 null）。"

    return {
        "status": "ok",
        "currency": currency,
        "as_of": as_of,
        "caliber_version": caliber_version,
        "gross_sales": float(round_money(gross)),
        "discount": float(round_money(disc)),
        "refund": float(round_money(ref)),
        "net_sales": float(net_sales),
        "cogs_usd": float(resolved_cogs_usd),
        "platform_fee": float(p_fee),
        "fulfillment_fee": float(f_fee),
        "ad_fee": float(a_fee),
        "contribution_profit": float(contribution_profit),
        "contribution_rate_pct": float(contribution_rate) if contribution_rate is not None else None,
        "bridge_steps": bridge_steps,
        "fx_metadata": fx_meta,
        "four_calibers": FOUR_CALIBERS,
        "deduction_scope": deduction_scope,
        "confidence": "High" if contribution_rate is not None else "Low",
        "note": note,
    }


def aggregate_multi_sku_margin(sku_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """FR-046 & ACC-030: Sum amounts first, then divide; NEVER average SKU margin percentages."""
    if not sku_rows:
        return {"status": "stop", "message": "无 SKU 数据。", "weighted_contribution_rate_pct": None}

    currencies = {str(r.get("currency", "USD")).upper() for r in sku_rows}
    if len(currencies) > 1:
        return {
            "status": "stop",
            "stop_reason": "mixed_currencies",
            "message": f"检测到跨币种混算（{sorted(currencies)}），禁止不同币种直接合计利润率。",
            "weighted_contribution_rate_pct": None,
        }

    missing_cost_skus = [str(r.get("sku")) for r in sku_rows if r.get("cost_missing") or r.get("contribution_profit") is None]
    if missing_cost_skus:
        return {
            "status": "incomplete",
            "stop_reason": "missing_key_costs",
            "message": f"以下 SKU 关键成本缺失：{missing_cost_skus}，不把缺成本按 0 视为完整利润，合计贡献率返回 null。",
            "weighted_contribution_rate_pct": None,
            "missing_cost_skus": missing_cost_skus,
        }

    total_net_sales = Decimal("0")
    total_profit = Decimal("0")
    per_sku: list[dict[str, Any]] = []
    valid_rates: list[Decimal] = []

    for r in sku_rows:
        ns = to_decimal(r["net_sales"])
        cp = to_decimal(r["contribution_profit"])
        total_net_sales += ns
        total_profit += cp
        rate = safe_ratio_pct(cp, ns, decimals=2)
        if rate is not None:
            valid_rates.append(rate)
        per_sku.append(
            {
                "sku": r["sku"],
                "net_sales": float(round_money(ns)),
                "contribution_profit": float(round_money(cp)),
                "contribution_rate_pct": float(rate) if rate is not None else None,
            }
        )

    weighted_rate = safe_ratio_pct(total_profit, total_net_sales, decimals=2)
    wrong_row_mean = (
        round_money(sum(valid_rates) / Decimal(len(valid_rates))) if valid_rates else None
    )

    return {
        "status": "ok" if weighted_rate is not None else "invalid_denominator",
        "currency": next(iter(currencies)),
        "total_net_sales": float(round_money(total_net_sales)),
        "total_contribution_profit": float(round_money(total_profit)),
        "weighted_contribution_rate_pct": float(weighted_rate) if weighted_rate is not None else None,
        "wrong_arithmetic_mean_pct": float(wrong_row_mean) if wrong_row_mean is not None else None,
        "skus": per_sku,
        "explanation": (
            f"正确加权合计贡献率 = {round_money(total_profit)} ÷ {round_money(total_net_sales)} = "
            f"{weighted_rate}%（若误用各 SKU 利润率算术平均会得出错误的 {wrong_row_mean}%）。"
            if weighted_rate is not None
            else "合计净销售 <= 0，返回 null，不输出正常利润率。"
        ),
    }


def run_sensitivity_analysis(
    base_params: dict[str, Any],
    delta: Decimal | float | int = Decimal("50"),
) -> dict[str, Any]:
    """FR-053 & ACC-032: Single-factor sensitivity (refund / ads / cost +delta) with distinct actions."""
    delta_dec = to_decimal(delta)
    base = calculate_profit_bridge(**base_params)
    if base.get("status") != "ok":
        return {"status": "stop", "message": "基准利润桥未通过校验，无法运行敏感性分析。", "base": base}

    base_profit = to_decimal(base["contribution_profit"])
    scenarios_spec = [
        (
            "refund",
            "退款增加",
            {**base_params, "refund": to_decimal(base_params.get("refund", 100)) + delta_dec},
            "售后 / 品控 / 仓库处置团队：排查尺码/破损根因与退货检验处置记录（退款不自动冲回已核定商品成本）。",
        ),
        (
            "ad_fee",
            "广告费增加",
            {**base_params, "ad_fee": to_decimal(base_params.get("ad_fee", 150)) + delta_dec},
            "广告运营团队：按同归因窗口下钻关键词/搜索词/广告位，制定带预算上限与停止线的单变量实验。",
        ),
        (
            "cogs_usd",
            "商品成本增加",
            {**base_params, "cogs_cny": None, "cogs_usd": to_decimal(base["cogs_usd"]) + delta_dec},
            "采购 / 供应链团队：核对供应商报价版本、历史汇率波动与头程分摊，必要时启动替代供应商评估。",
        ),
    ]

    cases: list[dict[str, Any]] = []
    for factor, label, mod_params, action in scenarios_spec:
        res = calculate_profit_bridge(**mod_params)
        new_profit = to_decimal(res["contribution_profit"])
        cases.append(
            {
                "factor": factor,
                "label": f"{label} +{float(delta_dec):g} USD",
                "base_profit": float(base_profit),
                "resulting_profit": float(new_profit),
                "profit_delta": float(round_money(new_profit - base_profit)),
                "resulting_rate_pct": res["contribution_rate_pct"],
                "responsible_action": action,
            }
        )

    return {
        "status": "ok",
        "base_profit": float(base_profit),
        "base_rate_pct": base["contribution_rate_pct"],
        "delta": float(delta_dec),
        "scenarios": cases,
    }


def evaluate_refund_cogs_reversal(
    refund_type: str,
    has_inspection_record: bool,
    has_disposal_record: bool,
    unit_cogs_usd: float,
) -> dict[str, Any]:
    """FR-052: Refund COGS reversal requires inspection/disposal evidence; never auto-reverses."""
    if refund_type == "refund_only":
        return {
            "refund_type": refund_type,
            "cogs_reversed_usd": 0.0,
            "status": "no_reversal",
            "reason": "仅退款不退货：商品未退回仓库，已核定商品成本不冲回。",
        }
    if refund_type == "defective":
        return {
            "refund_type": refund_type,
            "cogs_reversed_usd": 0.0,
            "status": "scrap_loss_confirmed" if has_disposal_record else "evidence_required",
            "reason": (
                "残次退回已附库存报废/处置记录：不冲回可售成本，计入残次损耗。"
                if has_disposal_record
                else "残次退回缺少库存处置/质检记录，暂不冲回成本，请补齐检验与处置证据。"
            ),
        }
    # sellable return
    if has_inspection_record:
        return {
            "refund_type": refund_type,
            "cogs_reversed_usd": float(round_money(unit_cogs_usd)),
            "status": "reversible_with_evidence",
            "reason": "退回可售且已具备仓库质检合格回库记录，允许按原成本冲回。",
        }
    return {
        "refund_type": refund_type,
        "cogs_reversed_usd": 0.0,
        "status": "evidence_required",
        "reason": "虽标记退回可售，但缺少仓库质检回库凭证，暂不自动冲回成本。",
    }


_UNSUPPORTED_CAUSAL_PATTERNS: list[tuple[str, str]] = [
    (r"由于平台错误|因为平台算错了|平台多收(?:了)?费", "存在待核对差异（暂未取得适用费率版本证实平台多收费）"),
    (r"肯定是系统\s*bug|一定是系统故障", "差异原因尚待验证（需核对原始交易明细与费率档位）"),
    (r"绝对是运营失误|必然是物流丢件", "存在可检验假设（需进一步取证后由财务确认）"),
]


def sanitize_financial_explanation(raw_text: str) -> dict[str, Any]:
    """FR-055 & FR-056: Detect and replace unsupported causal claims with factual discrepancy language."""
    flagged: list[dict[str, str]] = []
    sanitized = raw_text
    for pattern, replacement in _UNSUPPORTED_CAUSAL_PATTERNS:
        matches = re.findall(pattern, sanitized)
        for m in matches:
            flagged.append({"original": m, "replaced_with": replacement})
        sanitized = re.sub(pattern, replacement, sanitized)

    return {
        "original_text": raw_text,
        "sanitized_text": sanitized,
        "flagged_claims": flagged,
        "passed_guard": len(flagged) == 0,
        "boundary_note": "工具负责核算差异与排序，模型仅提供可检验假设与取证清单；须财务人工确认后才构成业务结论。",
    }
