"""Profit & Reconciliation read-only live Lingxing ERP adapter.

Strict financial guardrails (FR-042 ~ FR-050):
- Exact SKU matching (never substring-match TEE-RD-S onto TEE-RD-SLIM).
- Multi-SKU orders without per-line economics are isolated (never double-counted per SKU).
- Multi-currency orders are grouped by currency (never summed across USD + EUR).
- Missing fee_cents / cogs_cny_cents / refund_cents are strictly blocked (never defaulted to 0).
- Paginated orders are deduplicated by order_sn; fetch completeness & valid-calculation completeness are reported separately.
- Settlement reconciliation enforces strict 4-key matching (order_sn + transaction_type + currency + period): any missing or mismatched key stays 'hypothesis'.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from ecom_agent.contexts.profit_reconciliation.domain.profit_bridge import (
    sanitize_financial_explanation,
)
from ecom_agent.shared.money import cents_to_decimal, round_money, safe_ratio_pct, to_decimal

SALE_TX_TOKENS = {"sale", "sales", "order", "sales_order", "sales-order", "sales-orders", "销售", "收款", "receivable"}
REFUND_TX_TOKENS = {"refund", "return", "sales_return", "sales-return", "sales-returns", "credit_note", "退款", "退货", "冲销"}


def _parse_decimal_safe(raw: Any) -> Optional[Decimal]:
    """Safely parse numeric value into finite Decimal; malformed strings like 'N/A' return None (never HTTP 500)."""
    if raw is None or isinstance(raw, bool):
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        d = Decimal(s)
    except (InvalidOperation, ValueError, TypeError):
        return None
    return d if d.is_finite() else None


def _parse_positive_decimal_safe(raw: Any) -> Optional[Decimal]:
    d = _parse_decimal_safe(raw)
    return d if (d is not None and d > Decimal("0")) else None


def _parse_int_safe(raw: Any) -> Optional[int]:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    d = _parse_decimal_safe(raw)
    if d is None or d != int(d):
        return None
    return int(d)


class ProfitLiveAdapterMixin:
    erp: Any
    llm: Any

    RECOMMENDED_PROFIT_SKUS: list[dict[str, Any]] = [
        {"sku": "TEE-RD-XL", "name": "红色圆领 T 恤 XL", "orders_hint": 756},
        {"sku": "DRS-BK-M", "name": "黑色连衣裙 M", "orders_hint": 726},
        {"sku": "SKT-BK-M", "name": "黑色针织短裙 M", "orders_hint": 725},
        {"sku": "JKT-BK-L", "name": "黑色夹克 L", "orders_hint": 716},
        {"sku": "PNT-RD-L", "name": "红色直筒裤 L", "orders_hint": 708},
        {"sku": "HOD-OL-S", "name": "橄榄绿连帽衫 S", "orders_hint": 708},
    ]

    @staticmethod
    def _normalize_tx_type(raw: Any) -> Optional[str]:
        if raw is None:
            return None
        s = str(raw).strip().lower()
        if not s:
            return None
        if s in SALE_TX_TOKENS:
            return "sale"
        if s in REFUND_TX_TOKENS:
            return "refund"
        return s

    def profit_live_data(self) -> dict[str, Any]:
        batch = self.erp.fetch_live_batch(
            [
                ("/api/v1/sales-report", {"kind": "profit", "granularity": "month"}),
                ("/api/v1/sales-report", {"kind": "sales", "granularity": "month"}),
                ("/api/v1/exchange-rates/history", {"limit": 8}),
                ("/api/v1/commercial-invoices", {"limit": 6}),
            ]
        )
        profit_rep = batch.get("/api/v1/sales-report|0", {})
        sales_rep = batch.get("/api/v1/sales-report|1", {})
        fx_hist = batch.get("/api/v1/exchange-rates/history|2", {})
        invoices = batch.get("/api/v1/commercial-invoices|3", {})

        connected = profit_rep.get("mode") == "live_erp" and profit_rep.get("status_code") == 200
        if not connected:
            return {"connected": False, "error": profit_rep.get("error", "领星财务实时数据暂不可达")}

        p_data = profit_rep.get("data", {})
        s_data = sales_rep.get("data", {})
        fx_items = fx_hist.get("data", {}).get("items", [])
        missing_fx_count = sum(1 for x in fx_items if x.get("rate") is None or x.get("evidence_status") == "missing")

        return {
            "connected": True,
            "profit_source_count": p_data.get("source_count", 0),
            "profit_metrics": p_data.get("metrics", []),
            "profit_summary": p_data.get("summary", {}),
            "sales_metrics": s_data.get("metrics", []),
            "fx_history_total": fx_hist.get("data", {}).get("total", 0),
            "fx_history_sample": fx_items,
            "fx_missing_in_sample": missing_fx_count,
            "invoices_total": invoices.get("data", {}).get("total", 0),
            "invoices_sample": invoices.get("data", {}).get("items", []),
            "caliber_warning": "口径说明：领星贡献利润 = 净结算 − 按逐单汇率折算售出成本，尚未扣除广告、头程与管理费，且存在缺明细订单，请勿直接与全口径利润混比。",
        }

    def explain_live_profit_with_llm(self) -> dict[str, Any]:
        live = self.profit_live_data()
        if not live.get("connected"):
            return {"status": "error", "message": live.get("error", "未连接领星 ERP")}
        summary_prompt = (
            f"数据源订单数：{live['profit_source_count']}。\n"
            f"核心指标：{live['profit_metrics']}。\n"
            f"汇率历史抽样缺失条数：{live['fx_missing_in_sample']}/{len(live['fx_history_sample'])}。\n"
            "请以跨境财务分析师口吻输出 3 条严谨的证据化解读与取证建议：严禁编造原因、严禁断言平台错误、必须明确提示未扣费用项与缺明细限制。"
        )
        fallback = (
            f"1) 领星实时利润汇总覆盖 {live['profit_source_count']:,} 单，请注意贡献利润口径尚未扣除广告费、头程与管理费；\n"
            f"2) 历史汇率抽样中发现 {live['fx_missing_in_sample']} 条缺失汇率记录，需补齐逐单历史汇率后再做精确归因；\n"
            "3) 建议财务优先核查缺明细订单范围，并结合广告花费报表合并核算真实经营利润。"
        )
        raw_text, llm_mode = self.llm.complete(
            system_prompt="你是严谨的跨境财务对账分析师。只依据给定事实做解释和取证提示，禁止编造数据或使用“由于平台错误”等无证据因果断语。",
            user_prompt=summary_prompt,
            temperature=0.2,
            fallback_text=fallback,
        )
        guarded = sanitize_financial_explanation(raw_text)
        return {
            "status": "ok",
            "llm_mode": llm_mode,
            "llm_model": self.llm._config.llm_model if self.llm.is_configured else "offline_template",
            "guarded": guarded,
        }

    @staticmethod
    def _convert_cogs_to_order_currency(
        order_currency: str,
        cogs_cny: Decimal,
        econ: dict[str, Any],
    ) -> tuple[Optional[Decimal], Optional[float], Optional[str]]:
        """Convert CNY COGS strictly into order_currency; safely isolate malformed/missing FX (never HTTP 500)."""
        curr = order_currency.strip().upper()
        if cogs_cny == Decimal("0.00"):
            return Decimal("0.00"), (1.0 if curr == "CNY" else None), None
        if curr == "CNY":
            return round_money(cogs_cny), 1.0, None
        if curr == "USD":
            fx_raw = econ.get("fx_cny_per_usd")
            fx_dec = _parse_positive_decimal_safe(fx_raw)
            if fx_dec is None:
                return (
                    None,
                    None,
                    f"美元订单存在商品成本但历史汇率 fx_cny_per_usd={fx_raw!r} 缺失或非合法正数，已隔离阻断折算。",
                )
            return round_money(cogs_cny / fx_dec), float(fx_dec), None

        # Non-USD, non-CNY currencies (EUR / GBP / JPY / CAD ...): require explicit currency-matched positive numeric FX pair!
        pair_key = f"fx_cny_per_{curr.lower()}"
        fx_raw = econ.get(pair_key)
        if fx_raw is None and str(econ.get("fx_target_currency") or "").strip().upper() == curr:
            fx_raw = econ.get("fx_cny_per_order_currency")
        fx_dec = _parse_positive_decimal_safe(fx_raw)
        if fx_dec is None:
            return (
                None,
                None,
                f"非美元订单（{curr}）存在人民币商品成本 ¥{float(cogs_cny)}，但 {curr} 对应历史汇率（{pair_key}={fx_raw!r}）缺失或非合法正数，"
                "严禁借用美元汇率替代折算，已隔离阻断计入利润桥。",
            )
        return round_money(cogs_cny / fx_dec), float(fx_dec), None

    @staticmethod
    def _build_currency_bridge(curr: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
        gross_c = sum(int(r["_gross_cents"]) for r in rows)
        fee_c = sum(int(r["_fee_cents"]) for r in rows)
        refund_c = sum(int(r["_refund_cents"]) for r in rows)
        settle_c = sum(int(r["_settlement_cents"]) for r in rows)
        cogs_cny_c = sum(int(r["_cogs_cny_cents"]) for r in rows)
        cogs_curr_sum = sum((to_decimal(r["cogs_in_currency"]) for r in rows), Decimal("0.00"))

        gross_total = cents_to_decimal(gross_c)
        fee_total = cents_to_decimal(fee_c)
        refund_total = cents_to_decimal(refund_c)
        settlement_total = cents_to_decimal(settle_c)
        cogs_cny_total = cents_to_decimal(cogs_cny_c)
        cogs_curr_total = round_money(cogs_curr_sum)
        net_sales_total = round_money(gross_total - refund_total)
        contrib_total = round_money(net_sales_total - fee_total - cogs_curr_total)
        contrib_rate = safe_ratio_pct(contrib_total, net_sales_total, decimals=2)

        return {
            "currency": curr,
            "order_count": len(rows),
            "summary": {
                "gross_sales": float(gross_total),
                "refund": float(refund_total),
                "net_sales": float(net_sales_total),
                "fee_combined": float(fee_total),
                "settlement": float(settlement_total),
                "cogs_cny": float(cogs_cny_total),
                "cogs_usd": float(cogs_curr_total),  # legacy alias kept for UI compatibility
                "cogs_in_currency": float(cogs_curr_total),
                "contribution_profit": float(contrib_total),
                "contribution_rate_pct": float(contrib_rate) if contrib_rate is not None else None,
            },
            "bridge_steps": [
                {"label": "标价销售 (Gross)", "amount": float(gross_total), "type": "positive"},
                {"label": "退款 (Refund)", "amount": float(-refund_total), "type": "negative"},
                {"label": "净销售 (Net Sales)", "amount": float(net_sales_total), "type": "subtotal"},
                {"label": "平台+履约费 (合并)", "amount": float(-fee_total), "type": "negative"},
                {"label": f"商品成本 ({curr} 口径)", "amount": float(-cogs_curr_total), "type": "negative"},
                {"label": "贡献利润", "amount": float(contrib_total), "type": "total"},
            ],
        }

    def live_sku_profit_bridge(
        self,
        sku: str = "TEE-RD-XL",
        date_from: str = "2025-12-01",
        date_to: str = "2025-12-31",
        limit: int = 100,
    ) -> dict[str, Any]:
        """Compute deterministic SKU Profit Bridge directly from Lingxing sales-orders.economics."""
        sku_clean = sku.strip()
        query_params: dict[str, Any] = {"limit": max(1, min(100, int(limit)))}
        if sku_clean:
            query_params["q"] = sku_clean
        if date_from:
            query_params["date_from"] = date_from
        if date_to:
            query_params["date_to"] = date_to

        res = self.erp.fetch_live_batch([("/api/v1/sales-orders", query_params)]).get("/api/v1/sales-orders|0", {})
        if res.get("mode") != "live_erp" or res.get("status_code") != 200:
            return {"connected": False, "error": res.get("error", "领星订单接口暂不可达")}

        first_items = list(res.get("data", {}).get("items", []))
        total_matched = int(res.get("data", {}).get("total") or len(first_items))

        # Deduplicate paginated orders strictly by unique order_sn so repeated pages NEVER inflate counts!
        dedup_orders: list[dict[str, Any]] = []
        seen_order_keys: set[str] = set()
        duplicate_rows_skipped = 0

        def _append_unique(items: list[dict[str, Any]]) -> None:
            nonlocal duplicate_rows_skipped
            for idx_i, o in enumerate(items):
                sn = str(o.get("order_sn") or "").strip()
                uid = sn or f"__id_{o.get('id', idx_i)}"
                if uid in seen_order_keys:
                    duplicate_rows_skipped += 1
                    continue
                seen_order_keys.add(uid)
                dedup_orders.append(o)

        _append_unique(first_items)

        max_fetch = 500
        if len(first_items) >= 100 and total_matched > len(dedup_orders) and sku_clean:
            extra_reqs = [
                ("/api/v1/sales-orders", {**query_params, "limit": 100, "offset": off})
                for off in range(100, min(total_matched, max_fetch), 100)
            ]
            if extra_reqs:
                extra_batch = self.erp.fetch_live_batch(extra_reqs)
                for key in sorted(extra_batch.keys(), key=lambda k: int(k.split("|")[1])):
                    er = extra_batch[key]
                    if er.get("mode") == "live_erp" and er.get("status_code") == 200:
                        _append_unique(er.get("data", {}).get("items", []))

        # Exact SKU or exact order_sn matching (NEVER substring match TEE-RD-S onto TEE-RD-SLIM!)
        filtered_orders: list[dict[str, Any]] = []
        sku_low = sku_clean.lower()
        for o in dedup_orders:
            if not sku_low:
                filtered_orders.append(o)
                continue
            order_sn_low = str(o.get("order_sn") or "").strip().lower()
            item_skus = [
                str(it.get("sku") or "").strip().lower()
                for it in (o.get("item_list") or [])
                if isinstance(it, dict) and str(it.get("sku") or "").strip()
            ]
            if order_sn_low == sku_low or any(s == sku_low for s in item_skus):
                filtered_orders.append(o)

        valid_rows: list[dict[str, Any]] = []
        missing_econ_rows: list[dict[str, Any]] = []
        missing_fx_rows: list[dict[str, Any]] = []
        unallocated_multi_sku_rows: list[dict[str, Any]] = []

        identity_pass = 0
        identity_fail = 0
        identity_unverifiable = 0
        zero_cogs_count = 0

        for o in filtered_orders:
            order_sn = str(o.get("order_sn") or "")
            order_time = str(o.get("order_time") or "")[:19]
            currency = str(o.get("currency") or "").strip().upper()
            econ = o.get("economics")
            is_exact_order_query = bool(sku_low) and order_sn.strip().lower() == sku_low

            # Guard -1: Explicit order currency is REQUIRED (NEVER default missing currency to USD!)
            if not currency:
                missing_econ_rows.append(
                    {
                        "order_sn": order_sn,
                        "order_time": order_time,
                        "status_text": o.get("status_text") or "-",
                        "payment_status": o.get("payment_status") or "-",
                        "currency": "缺失",
                        "top_level_amount": o.get("amount"),
                        "reason": "订单缺少币种（currency）字段，严禁默认按 USD 计算，已阻断计入利润桥。",
                    }
                )
                continue

            # Guard 0: Multi-SKU order protection when querying by SKU (NEVER double-count whole order profit across each SKU!)
            if sku_low and not is_exact_order_query:
                distinct_skus = sorted(
                    {
                        str(it.get("sku") or "").strip()
                        for it in (o.get("item_list") or [])
                        if isinstance(it, dict) and str(it.get("sku") or "").strip()
                    }
                )
                if len(distinct_skus) > 1:
                    unallocated_multi_sku_rows.append(
                        {
                            "order_sn": order_sn,
                            "order_time": order_time,
                            "status_text": o.get("status_text") or "-",
                            "payment_status": o.get("payment_status") or "-",
                            "currency": currency,
                            "skus": distinct_skus,
                            "top_level_amount": o.get("amount"),
                            "reason": (
                                f"多 SKU 组合订单（含 {', '.join(distinct_skus)}），ERP 仅提供订单级 economics 汇总，"
                                "缺少单 SKU 费用与成本分摊明细，已阻断防止整单利润被重复计入多个 SKU。"
                            ),
                        }
                    )
                    continue

            # Guard 1: Missing economics or gross_cents
            if not isinstance(econ, dict) or econ.get("gross_cents") is None:
                missing_econ_rows.append(
                    {
                        "order_sn": order_sn,
                        "order_time": order_time,
                        "status_text": o.get("status_text") or "-",
                        "payment_status": o.get("payment_status") or "-",
                        "currency": currency,
                        "top_level_amount": o.get("amount"),
                        "reason": "缺少 economics.gross_cents 经济快照，已阻断计入利润桥（严禁直接用顶层 amount 替代）。",
                    }
                )
                continue

            # Guard 2: Missing fee_cents, cogs_cny_cents, OR refund_cents (NEVER coerce missing refund/fee/cogs to 0!)
            missing_keys = [k for k in ("fee_cents", "cogs_cny_cents", "refund_cents") if econ.get(k) is None]
            if missing_keys:
                missing_econ_rows.append(
                    {
                        "order_sn": order_sn,
                        "order_time": order_time,
                        "status_text": o.get("status_text") or "-",
                        "payment_status": o.get("payment_status") or "-",
                        "currency": currency,
                        "top_level_amount": o.get("amount"),
                        "reason": f"缺少关键财务字段 {', '.join(missing_keys)}，按 FR-042/046 严禁按 0 视为完整利润，已阻断计入利润桥。",
                    }
                )
                continue

            g_c = _parse_int_safe(econ.get("gross_cents"))
            f_c = _parse_int_safe(econ.get("fee_cents"))
            r_c = _parse_int_safe(econ.get("refund_cents"))
            cogs_cny_c = _parse_int_safe(econ.get("cogs_cny_cents"))
            bad_num_fields = [
                k for k, v in (
                    ("gross_cents", g_c),
                    ("fee_cents", f_c),
                    ("refund_cents", r_c),
                    ("cogs_cny_cents", cogs_cny_c),
                )
                if v is None
            ]
            if bad_num_fields:
                missing_econ_rows.append(
                    {
                        "order_sn": order_sn,
                        "order_time": order_time,
                        "status_text": o.get("status_text") or "-",
                        "payment_status": o.get("payment_status") or "-",
                        "currency": currency,
                        "top_level_amount": o.get("amount"),
                        "reason": f"财务数字字段格式异常（{', '.join(bad_num_fields)} 非合法整数），已隔离阻断该单而不影响其他正常订单。",
                    }
                )
                continue
            assert g_c is not None and f_c is not None and r_c is not None and cogs_cny_c is not None
            cogs_cny = cents_to_decimal(cogs_cny_c)

            # Guard 3: Currency-aware COGS conversion (CNY native, USD via fx_cny_per_usd, other currencies require matching FX!)
            cogs_curr, used_fx_rate, fx_err = self._convert_cogs_to_order_currency(currency, cogs_cny, econ)
            if fx_err is not None or cogs_curr is None:
                missing_fx_rows.append(
                    {
                        "order_sn": order_sn,
                        "order_time": order_time,
                        "currency": currency,
                        "cogs_cny": float(cogs_cny),
                        "fx_cny_per_usd": econ.get("fx_cny_per_usd"),
                        "reason": fx_err or "缺失有效币种汇率，已阻断折算。",
                    }
                )
                continue

            if cogs_cny_c == 0:
                zero_cogs_count += 1

            # Distinguish authoritative raw settlement_cents vs missing/malformed (NEVER self-compute then mark identity passed!)
            raw_settlement = econ.get("settlement_cents")
            parsed_settlement = _parse_int_safe(raw_settlement) if raw_settlement is not None else None
            if parsed_settlement is None:
                s_c = g_c - f_c - r_c
                settlement_source = "estimated"
                identity_status = "unverifiable"
                id_ok: Optional[bool] = None
                identity_unverifiable += 1
            else:
                s_c = parsed_settlement
                settlement_source = "raw"
                id_ok = s_c == (g_c - f_c - r_c)
                if id_ok:
                    identity_pass += 1
                    identity_status = "passed"
                else:
                    identity_fail += 1
                    identity_status = "failed"

            gross_dec = cents_to_decimal(g_c)
            fee_dec = cents_to_decimal(f_c)
            refund_dec = cents_to_decimal(r_c)
            settlement_dec = cents_to_decimal(s_c)

            net_sales_o = round_money(gross_dec - refund_dec)
            contrib_o = round_money(net_sales_o - fee_dec - cogs_curr)

            valid_rows.append(
                {
                    "order_sn": order_sn,
                    "order_time": order_time[:10],
                    "store_name": o.get("store_name") or "-",
                    "status_text": o.get("status_text") or "-",
                    "payment_status": o.get("payment_status") or "-",
                    "currency": currency,
                    "gross": float(gross_dec),
                    "fee": float(fee_dec),
                    "refund": float(refund_dec),
                    "settlement": float(settlement_dec),
                    "settlement_source": settlement_source,
                    "cogs_cny": float(cogs_cny),
                    "fx_rate": used_fx_rate,
                    "cogs_usd": float(cogs_curr),
                    "cogs_in_currency": float(cogs_curr),
                    "net_sales": float(net_sales_o),
                    "contribution_profit": float(contrib_o),
                    "identity_ok": id_ok,
                    "identity_status": identity_status,
                    "_gross_cents": g_c,
                    "_fee_cents": f_c,
                    "_refund_cents": r_c,
                    "_settlement_cents": s_c,
                    "_cogs_cny_cents": cogs_cny_c,
                }
            )

        # Group strictly by currency (NEVER sum USD + EUR directly into one mixed total!)
        rows_by_curr: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in valid_rows:
            rows_by_curr[r["currency"]].append(r)

        currency_groups = [
            self._build_currency_bridge(curr, rows_by_curr[curr])
            for curr in sorted(rows_by_curr.keys())
        ]

        # Strip internal cents helper fields before returning order_rows
        public_order_rows = [
            {k: v for k, v in r.items() if not k.startswith("_")}
            for r in valid_rows
        ]

        mixed_currency_blocked = len(currency_groups) > 1
        if len(currency_groups) == 1:
            g0 = currency_groups[0]
            main_currency = g0["currency"]
            top_summary = g0["summary"]
            bridge_steps = g0["bridge_steps"]
        elif mixed_currency_blocked:
            main_currency = "MULTI"
            top_summary = {
                "gross_sales": None,
                "refund": None,
                "net_sales": None,
                "fee_combined": None,
                "settlement": None,
                "cogs_cny": None,
                "cogs_usd": None,
                "contribution_profit": None,
                "contribution_rate_pct": None,
            }
            bridge_steps = []
        else:
            main_currency = "USD"
            top_summary = {
                "gross_sales": 0.0,
                "refund": 0.0,
                "net_sales": 0.0,
                "fee_combined": 0.0,
                "settlement": 0.0,
                "cogs_cny": 0.0,
                "cogs_usd": 0.0,
                "contribution_profit": 0.0,
                "contribution_rate_pct": None,
            }
            bridge_steps = []

        # Separate 3-Layer Completeness: Fetch vs Calculation vs Identity Consistency (P1-2 & P1-3)
        fetched_unique = len(dedup_orders)
        fetch_complete = fetched_unique >= total_matched
        blocked_total = len(missing_econ_rows) + len(missing_fx_rows) + len(unallocated_multi_sku_rows)
        calculation_complete = fetch_complete and blocked_total == 0
        consistency_verified = (identity_fail == 0) and (identity_unverifiable == 0)
        is_complete_period = fetch_complete and calculation_complete and consistency_verified

        dup_note = f"（已自动去重 {duplicate_rows_skipped} 条重复分页订单）" if duplicate_rows_skipped > 0 else ""
        if is_complete_period:
            coverage_note = (
                f"完整周期核算：拉取 {fetched_unique}/{total_matched} 单{dup_note}，"
                f"有效核算 {len(valid_rows)}/{len(filtered_orders)} 单，结算恒等式全部通过（{identity_pass}/{len(valid_rows)}）。"
            )
        elif calculation_complete and not consistency_verified:
            coverage_note = (
                f"数据一致性异常：虽已拉取 {fetched_unique}/{total_matched} 单{dup_note}并核算 {len(valid_rows)} 单，"
                f"但结算恒等式失败 {identity_fail} 单、缺结算原值（仅推算未核验）{identity_unverifiable} 单，不可视作完整核验通过。"
            )
        elif fetch_complete:
            coverage_note = (
                f"非完整核算（数据已全量拉取 {fetched_unique}/{total_matched} 单{dup_note}，"
                f"但有 {blocked_total} 单因缺币种/缺经济字段/缺对应汇率/多SKU未分摊被阻断，有效核算仅 {len(valid_rows)}/{len(filtered_orders)} 单）。"
            )
        else:
            coverage_note = (
                f"样本口径统计（拉取 {fetched_unique}/{total_matched} 单{dup_note}，有效核算 {len(valid_rows)}/{len(filtered_orders)} 单，"
                f"阻断 {blocked_total} 单，非完整周期全量）。"
            )

        deduction_scope = [
            {"item": "折扣", "status": "已含在标价内", "note": "economics.gross_cents 已为折后成交标价，不重复扣减"},
            {"item": "退款 (refund_cents)", "status": "已扣", "note": "已按逐单 refund_cents 扣减；缺失 refund_cents 的订单已阻断"},
            {"item": "平台费 + 履约费 (fee_cents)", "status": "已扣（合并）", "note": "领星源字段将平台佣金与履约费合并为 fee_cents；缺失 fee_cents 的订单已阻断"},
            {"item": "商品成本 (按订单币种严谨换算)", "status": "已扣", "note": "CNY 订单直用人民币成本；USD 按逐单 fx_cny_per_usd 折算；其他币种无对应汇率即阻断"},
            {"item": "广告费 (ad_traffic.spend)", "status": "未扣（店铺/活动级未分摊）", "note": "广告花费挂在店铺/广告活动层级，不摊入单笔订单"},
            {"item": "头程 / 仓储调整 / 公司管理费", "status": "未知 / 未扣", "note": "源订单快照未包含该项，不按 0 当作完整净利"},
        ]

        return {
            "connected": True,
            "sku": sku_clean,
            "date_from": date_from,
            "date_to": date_to,
            "currency": main_currency,
            "mixed_currency_blocked": mixed_currency_blocked,
            "currency_groups": currency_groups,
            "total_matched_in_erp": total_matched,
            "fetched_unique_orders": fetched_unique,
            "duplicate_rows_skipped": duplicate_rows_skipped,
            "sampled_orders": len(filtered_orders),
            "fetch_complete": fetch_complete,
            "calculation_complete": calculation_complete,
            "consistency_verified": consistency_verified,
            "is_complete_period": is_complete_period,
            "coverage_note": coverage_note,
            "valid_order_count": len(valid_rows),
            "missing_economics_count": len(missing_econ_rows),
            "missing_fx_count": len(missing_fx_rows),
            "unallocated_multi_sku_count": len(unallocated_multi_sku_rows),
            "zero_cogs_order_count": zero_cogs_count,
            "identity_check": {
                "formula": "settlement_cents = gross_cents - fee_cents - refund_cents",
                "passed": identity_pass,
                "failed": identity_fail,
                "unverifiable": identity_unverifiable,
                "all_passed": identity_fail == 0 and identity_unverifiable == 0,
            },
            "summary": top_summary,
            "bridge_steps": bridge_steps,
            "deduction_scope": deduction_scope,
            "order_rows": public_order_rows,
            "missing_economics_orders": missing_econ_rows,
            "missing_fx_orders": missing_fx_rows,
            "unallocated_multi_sku_orders": unallocated_multi_sku_rows,
            "recommended_skus": self.RECOMMENDED_PROFIT_SKUS,
        }

    def live_settlement_reconcile(
        self,
        sku: str = "",
        order_sn: str = "",
        date_from: str = "2025-12-01",
        date_to: str = "2025-12-31",
        preset: str = "",
        limit: int = 20,
    ) -> dict[str, Any]:
        """Gross-to-gross reconciliation enforcing strict FR-048 4-key matching (order_sn, transaction_type, currency, period)."""
        orders: list[dict[str, Any]] = []

        if preset == "typical_cases":
            batch = self.erp.fetch_live_batch(
                [
                    ("/api/v1/sales-orders", {"order_sn": "SO-20260916-OPEN-0299", "limit": 2}),
                    ("/api/v1/sales-orders", {"order_sn": "SO-202512-0138", "limit": 2}),
                    ("/api/v1/sales-orders", {"q": "SIM-R4-20260908", "limit": 3}),
                    ("/api/v1/sales-orders", {"q": "TEE-RD-XL", "date_from": "2025-12-01", "date_to": "2025-12-31", "limit": 12}),
                ]
            )
            seen_sn: set[str] = set()
            for key in sorted(batch.keys()):
                res = batch[key]
                if res.get("mode") == "live_erp" and res.get("status_code") == 200:
                    for it in res.get("data", {}).get("items", []):
                        sn = str(it.get("order_sn") or "")
                        if sn and sn not in seen_sn:
                            seen_sn.add(sn)
                            orders.append(it)
            if not orders:
                return {"connected": False, "error": "领星订单与应收接口暂不可达"}
        else:
            q_params: dict[str, Any] = {"limit": max(1, min(30, int(limit)))}
            if order_sn.strip():
                q_params["q"] = order_sn.strip()
            elif sku.strip():
                q_params["q"] = sku.strip()
            if date_from and not order_sn.strip():
                q_params["date_from"] = date_from
            if date_to and not order_sn.strip():
                q_params["date_to"] = date_to

            res = self.erp.fetch_live_batch([("/api/v1/sales-orders", q_params)]).get("/api/v1/sales-orders|0", {})
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星订单接口暂不可达")}
            orders = res.get("data", {}).get("items", [])

        ar_reqs = [("/api/v1/accounts-receivable", {"order_sn": str(o.get("order_sn") or ""), "limit": 10}) for o in orders if o.get("order_sn")]
        ar_batch = self.erp.fetch_live_batch(ar_reqs) if ar_reqs else {}
        ar_by_sn: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for idx, o in enumerate(orders):
            sn = str(o.get("order_sn") or "")
            ar_res = ar_batch.get(f"/api/v1/accounts-receivable|{idx}", {})
            if ar_res.get("mode") == "live_erp" and ar_res.get("status_code") == 200:
                for rec in ar_res.get("data", {}).get("items", []):
                    if str(rec.get("order_sn") or "") == sn:
                        ar_by_sn[sn].append(rec)

        main_rows: list[dict[str, Any]] = []
        refund_diverted: list[dict[str, Any]] = []
        missing_econ: list[dict[str, Any]] = []
        unmatched_expected: list[dict[str, Any]] = []
        row_expansion: list[dict[str, Any]] = []

        for o in orders:
            sn = str(o.get("order_sn") or "")
            econ = o.get("economics")
            ar_list = ar_by_sn.get(sn, [])
            currency = str(o.get("currency") or "").strip().upper()
            order_time = str(o.get("order_time") or "")[:10]

            if len(ar_list) > 1:
                row_expansion.append(
                    {
                        "order_sn": sn,
                        "ar_count": len(ar_list),
                        "ar_ids": [a.get("id") for a in ar_list],
                        "note": f"一单对应 {len(ar_list)} 条应收记录，已隔离防止一对多直接相减，需先人工核实是否重复入账或分期应收。",
                    }
                )

            ar0 = ar_list[0] if ar_list else None
            ar_due_raw = ar0.get("due_amount") if ar0 else None
            ar_paid_raw = ar0.get("recorded_paid") if ar0 else None
            ar_rev_raw = ar0.get("reversed_amount") if ar0 else None
            ar_bal_raw = ar0.get("balance") if ar0 else None
            ar_ev = ar0.get("evidence_status") if ar0 else None
            ar_vouchers = ar0.get("voucher_ids") if ar0 else []

            gross_c_parsed = _parse_int_safe(econ.get("gross_cents")) if isinstance(econ, dict) else None
            if not isinstance(econ, dict) or gross_c_parsed is None:
                missing_econ.append(
                    {
                        "order_sn": sn,
                        "order_time": order_time,
                        "status_text": o.get("status_text") or "-",
                        "payment_status": o.get("payment_status") or "-",
                        "currency": currency or "待核实",
                        "top_level_amount": o.get("amount"),
                        "ar_due_amount": ar_due_raw,
                        "ar_evidence_status": ar_ev or "无应收记录",
                        "reason": "订单缺少或格式异常 economics.gross_cents，阻断预期金额计算（不能用顶层 amount 替代）；不代表应收或收款为零。",
                    }
                )
                continue

            gross_dec = cents_to_decimal(gross_c_parsed)
            raw_refund = econ.get("refund_cents")
            parsed_refund = _parse_int_safe(raw_refund)
            refund_unknown = (parsed_refund is None) or (parsed_refund < 0)

            if not refund_unknown and parsed_refund > 0:
                refund_dec = cents_to_decimal(parsed_refund)
                refund_diverted.append(
                    {
                        "order_sn": sn,
                        "order_time": order_time,
                        "currency": currency or "USD",
                        "gross_expected": float(gross_dec),
                        "refund_amount": float(refund_dec),
                        "ar_due_amount": ar_due_raw,
                        "ar_reversed_amount": ar_rev_raw,
                        "ar_evidence_status": ar_ev or "待核实",
                        "note": "含退款订单已从主对账分流，请结合退货单与冲销凭证单独核对。",
                    }
                )
                continue

            if not ar_list:
                unmatched_expected.append(
                    {
                        "order_sn": sn,
                        "order_time": order_time,
                        "currency": currency or "USD",
                        "expected_gross": float(gross_dec),
                        "status_text": o.get("status_text") or "-",
                        "payment_status": o.get("payment_status") or "-",
                        "note": "有订单预期毛额，但在应收账款表未查到匹配记录，需排查同步遗漏或取消单未生成应收。",
                    }
                )
                continue

            # Strict symmetric FR-048 4-key check on BOTH order side AND AR side (NEVER default missing order tx_type to 'sale'!)
            order_tx_type = self._normalize_tx_type(
                o.get("transaction_type") or o.get("biz_type") or o.get("doc_type")
            )
            order_period = order_time[:7] if len(order_time) >= 7 else ""

            missing_keys: list[str] = []
            if not order_tx_type:
                missing_keys.append("订单交易类型(order.transaction_type)")
            ar_currencies: list[str] = []
            missing_ar_currency = False
            for a in ar_list:
                c = str(a.get("currency") or "").strip().upper()
                if not c:
                    missing_ar_currency = True
                else:
                    ar_currencies.append(c)
            if not currency or missing_ar_currency:
                missing_keys.append("币种(currency)")
            currency_mismatch = bool(currency and ar_currencies) and any(c != currency for c in ar_currencies)

            ar_periods: list[str] = []
            missing_ar_period = False
            for a in ar_list:
                p_raw = a.get("period") or a.get("settlement_period") or a.get("bill_date") or a.get("record_date")
                p_str = str(p_raw or "").strip()
                if len(p_str) < 7:
                    missing_ar_period = True
                else:
                    ar_periods.append(p_str[:7])
            if not order_period or missing_ar_period:
                missing_keys.append("账期(period)")
            period_mismatch = bool(order_period and ar_periods) and any(p != order_period for p in ar_periods)

            ar_tx_types: list[str] = []
            missing_ar_tx = False
            for a in ar_list:
                tx_raw = a.get("transaction_type") or a.get("biz_type") or a.get("doc_type") or a.get("type")
                norm_tx = self._normalize_tx_type(tx_raw)
                if not norm_tx:
                    missing_ar_tx = True
                else:
                    ar_tx_types.append(norm_tx)
            if missing_ar_tx:
                missing_keys.append("应收交易类型(ar.transaction_type)")
            tx_type_mismatch = bool(order_tx_type and ar_tx_types) and any(tx != order_tx_type for tx in ar_tx_types)

            parsed_dues = [_parse_decimal_safe(a.get("due_amount")) for a in ar_list]
            has_due = bool(parsed_dues) and all(d is not None for d in parsed_dues)
            ar_due_sum = sum((d for d in parsed_dues if d is not None), Decimal("0.00"))
            diff_dec = None if (not has_due or currency_mismatch or missing_ar_currency) else round_money(gross_dec - ar_due_sum)

            # Strictly validate numeric AR cash fields (missing OR malformed strings like 'N/A' stay hypothesis!)
            has_invalid_or_missing_cash_fields = any(
                (_parse_decimal_safe(a.get("recorded_paid")) is None)
                or (_parse_decimal_safe(a.get("balance")) is None)
                for a in ar_list
            )
            has_invalid_reversed = any(
                (a.get("reversed_amount") is not None)
                and (str(a.get("reversed_amount")).strip() != "")
                and (_parse_decimal_safe(a.get("reversed_amount")) is None)
                for a in ar_list
            )
            all_verified = all(a.get("evidence_status") == "verified" for a in ar_list)
            any_mismatch = any(a.get("evidence_status") == "mismatch" for a in ar_list)

            if currency_mismatch:
                category = "hypothesis"
                finding = f"币种不一致（订单 {currency} vs 应收 {'/'.join(sorted(set(ar_currencies)))}），按 FR-048 禁止跨币种核销或判平。"
            elif tx_type_mismatch:
                category = "hypothesis"
                finding = f"交易类型不一致（订单 {order_tx_type} vs 应收 {'/'.join(sorted(set(ar_tx_types)))}），按 FR-048 禁止跨交易类型确认对账。"
            elif period_mismatch:
                category = "hypothesis"
                finding = f"账期不一致（订单月份 {order_period} vs 应收账期 {'/'.join(sorted(set(ar_periods)))}），属于跨期记录，需核实归属账期。"
            elif len(ar_list) > 1:
                category = "hypothesis"
                finding = f"一单对应 {len(ar_list)} 条应收记录（行膨胀），禁止按首条记录状态直接确认，需核对是否拆分或重复应收。"
            elif refund_unknown:
                category = "hypothesis"
                finding = f"订单退款字段 economics.refund_cents={raw_refund!r} 缺失或格式异常，依据财务口径未知退款严禁按 0 视为无退款，保留「待核实」。"
            elif missing_keys:
                category = "hypothesis"
                finding = f"应收记录缺少四维匹配必需字段：{'、'.join(missing_keys)}，按 FR-048 仅四维完整且一致时才允许确认，当前保留「待核实」。"
            elif diff_dec is None:
                category = "hypothesis"
                finding = "应收记录缺失或格式异常 due_amount 字段，无法计算差额，保留「待核实」（不按 0 处理）。"
            elif diff_dec == Decimal("0.00") and all_verified and not has_invalid_or_missing_cash_fields and not has_invalid_reversed:
                category = "confirmed"
                finding = "订单毛额与应收金额四维匹配（订单号/交易类型/币种/账期）且应收核验已确认（注：仅代表应收账务匹配，不代表平台已打款至银行）。"
            elif any_mismatch or has_invalid_or_missing_cash_fields or has_invalid_reversed:
                category = "hypothesis"
                finding = (
                    "金额表面一致但应收核验状态为 mismatch 或已收/余额/冲销字段缺失或格式异常（非合法数字），保留「待核实」（订单“已支付”或存在凭证不等于已完成收款结算）。"
                    if diff_dec == Decimal("0.00")
                    else f"存在差额 {float(diff_dec)} {currency} 且应收字段不完整/格式异常/mismatch，需核对原始凭证与应收明细。"
                )
            elif diff_dec != Decimal("0.00"):
                category = "hypothesis"
                finding = (
                    f"正差异 +{float(diff_dec)} {currency}（疑似少记应收，需核对优惠/拆单/同步记录，不可直接断言平台少打款）。"
                    if diff_dec > Decimal("0.00")
                    else f"负差异 {float(diff_dec)} {currency}（疑似多记应收，需核对冲销记录与订单改价明细）。"
                )
            else:
                category = "hypothesis"
                finding = f"订单毛额与应收金额对平，但应收核验状态为 {ar_ev or '待核实'}，需抽查收款/结算凭证确认。"

            main_rows.append(
                {
                    "order_sn": sn,
                    "order_time": order_time,
                    "status_text": o.get("status_text") or "-",
                    "payment_status": o.get("payment_status") or "-",
                    "currency": currency or "待核实",
                    "expected_gross": float(gross_dec),
                    "actual_due": float(round_money(ar_due_sum)) if has_due else None,
                    "diff": float(diff_dec) if diff_dec is not None else None,
                    "recorded_paid": ar_paid_raw,
                    "reversed_amount": ar_rev_raw,
                    "balance": ar_bal_raw,
                    "evidence_status": ar_ev or "待核实",
                    "voucher_ids": ar_vouchers or [],
                    "ar_row_count": len(ar_list),
                    "missing_match_keys": missing_keys,
                    "category": category,
                    "finding": finding,
                }
            )

        main_rows.sort(
            key=lambda r: (
                0 if r["category"] == "hypothesis" else 1,
                0 if (r["diff"] is not None and r["diff"] != 0) else 1,
                -(abs(r["diff"]) if r["diff"] is not None else 0),
                0 if r["evidence_status"] == "mismatch" else 1,
            )
        )

        diff_count = sum(1 for r in main_rows if r["diff"] is not None and r["diff"] != 0)
        mismatch_or_pending = sum(1 for r in main_rows if r["category"] == "hypothesis")

        return {
            "connected": True,
            "caliber_boundary": (
                "对账口径为「订单毛额 (gross_cents) vs 应收毛额 (due_amount)」，严格校验四维匹配键（订单号、交易类型、币种、账期）；"
                "任一字段缺失或冲突均保留「待核实」，且不等于客户已付款或银行已到账。"
            ),
            "counts": {
                "checked_orders": len(orders),
                "main_reconciled": len(main_rows),
                "amount_diffs": diff_count,
                "needs_verification": mismatch_or_pending,
                "refund_diverted": len(refund_diverted),
                "missing_economics": len(missing_econ),
                "unmatched_expected": len(unmatched_expected),
                "row_expansion": len(row_expansion),
            },
            "main_rows": main_rows,
            "refund_diverted": refund_diverted,
            "missing_economics": missing_econ,
            "unmatched_expected": unmatched_expected,
            "row_expansion": row_expansion,
        }

    def explain_live_sku_or_reconcile(self, mode: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Read-only LLM explainer over deterministic live SKU bridge or reconciliation outputs."""
        if mode == "sku_bridge":
            s = payload.get("summary") or {}
            prompt = (
                f"SKU: {payload.get('sku')}，周期：{payload.get('date_from')} ~ {payload.get('date_to')}，币种：{payload.get('currency')}。\n"
                f"覆盖口径：{payload.get('coverage_note')}。\n"
                f"有效订单 {payload.get('valid_order_count')} 单，缺经济快照阻断 {payload.get('missing_economics_count')} 单，"
                f"多SKU未分摊阻断 {payload.get('unallocated_multi_sku_count', 0)} 单。\n"
                f"标价 {s.get('gross_sales')}，退款 {s.get('refund')}，净销售 {s.get('net_sales')}，"
                f"平台+履约合并费 {s.get('fee_combined')}，商品成本 {s.get('cogs_usd')}（原币 ¥{s.get('cogs_cny')}），"
                f"贡献利润 {s.get('contribution_profit')}，贡献率 {s.get('contribution_rate_pct')}%。\n"
                "请用 3 条简洁要点解释该 SKU 的盈利结构、未扣广告费口径边界与后续财务复核建议。禁止改动数字，禁止无证据断言平台错误。"
            )
            fallback = (
                f"1) SKU「{payload.get('sku')}」本期有效核算 {payload.get('valid_order_count')} 单（{payload.get('coverage_note')}）；\n"
                "2) 口径边界：此处尚未扣除店铺/活动级广告费与头程管理费，多币种订单已分币种统计、绝不跨币种直加；\n"
                f"3) 数据治理：本期发现 {payload.get('missing_economics_count')} 单缺经济快照、{payload.get('unallocated_multi_sku_count', 0)} 单多SKU未分摊，建议核查上游订单明细后再做经营定论。"
            )
        else:
            c = payload.get("counts") or {}
            prompt = (
                f"本次实时结算对账共核查 {c.get('checked_orders')} 笔订单：主对账 {c.get('main_reconciled')} 笔，"
                f"金额差异 {c.get('amount_diffs')} 笔，待核实/mismatch {c.get('needs_verification')} 笔，"
                f"退款单分流 {c.get('refund_diverted')} 笔，缺经济快照阻断 {c.get('missing_economics')} 笔，"
                f"有预期无应收 {c.get('unmatched_expected')} 笔，行膨胀 {c.get('row_expansion')} 笔。\n"
                "请以财务对账分析师口吻输出 3 条核查结论与下一步取证动作：严禁把应收匹配或已支付说成资金已到账，严禁把缺字段当 0，严禁断言平台算错。"
            )
            fallback = (
                f"1) 本次核查 {c.get('checked_orders')} 笔订单，其中 {c.get('needs_verification')} 笔存在待核实、缺四维匹配字段或 mismatch 状态，{c.get('amount_diffs')} 笔存在金额差额；\n"
                f"2) {c.get('refund_diverted')} 笔退款单已单独分流，{c.get('missing_economics')} 笔缺 economics.gross_cents 已阻断预期计算，避免误用顶层 amount；\n"
                "3) 下一步建议按凭证号核对四维键（订单号/交易类型/币种/账期）与实收凭证，应收对平不代表资金已到账。"
            )
        raw_text, llm_mode = self.llm.complete(
            system_prompt="你是严谨的跨境电商财务对账分析师。只依据给定事实解释与提议取证，绝不篡改数字，绝不把应收匹配等同于资金到账，绝不断言平台错误。",
            user_prompt=prompt,
            temperature=0.2,
            fallback_text=fallback,
        )
        guarded = sanitize_financial_explanation(raw_text)
        return {
            "status": "ok",
            "llm_mode": llm_mode,
            "llm_model": self.llm._config.llm_model if self.llm.is_configured else "offline_template",
            "guarded": guarded,
        }

    def live_payables_page(
        self,
        page: int = 1,
        page_size: int = 10,
        q: str = "",
        status: str = "",
    ) -> dict[str, Any]:
        """Read-only paginated accounts payable list from Lingxing ERP (strict numeric hygiene, no 0-fill)."""
        page = max(1, page)
        page_size = max(5, min(50, page_size))
        kw = q.strip().lower()
        st = status.strip().lower()

        def _fmt_ap(raw: dict[str, Any]) -> dict[str, Any]:
            ordered = _parse_decimal_safe(raw.get("ordered_amount"))
            due = _parse_decimal_safe(raw.get("due_amount"))
            paid = _parse_decimal_safe(raw.get("recorded_paid"))
            rev = _parse_decimal_safe(raw.get("reversed_amount"))
            bal = _parse_decimal_safe(raw.get("balance"))
            return {
                "id": raw.get("id"),
                "order_sn": str(raw.get("order_sn") or "-"),
                "counterparty": str(raw.get("counterparty") or "-"),
                "order_status": str(raw.get("order_status") or "-"),
                "currency": str(raw.get("currency") or "CNY").upper(),
                "ordered_amount": float(round_money(ordered)) if ordered is not None else None,
                "due_amount": float(round_money(due)) if due is not None else None,
                "recorded_paid": float(round_money(paid)) if paid is not None else None,
                "reversed_amount": float(round_money(rev)) if rev is not None else None,
                "balance": float(round_money(bal)) if bal is not None else None,
                "evidence_status": str(raw.get("evidence_status") or "待核实"),
                "voucher_ids": raw.get("voucher_ids") or [],
            }

        if not kw and not st:
            res = self.erp.fetch_live_cached(
                "/api/v1/accounts-payable",
                {"limit": page_size, "offset": (page - 1) * page_size},
            )
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星应付账款接口暂不可达")}
            payload = res.get("data") or {}
            items = [_fmt_ap(x) for x in (payload.get("items") or [])]
            total = int(payload.get("total") or len(items))
            return {
                "connected": True,
                "page": page,
                "page_size": page_size,
                "total": total,
                "total_pages": max(1, (total + page_size - 1) // page_size),
                "scan_truncated": False,
                "items": items,
            }

        # Filtered query: paginate across pages (up to 2,000 rows) to avoid missing matches beyond page 1
        all_rows: list[dict[str, Any]] = []
        seen_ids: set[Any] = set()
        source_total = 0
        offset = 0
        max_scan = 2000
        while offset < max_scan:
            res = self.erp.fetch_live_cached("/api/v1/accounts-payable", {"limit": 100, "offset": offset})
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                if offset == 0:
                    return {"connected": False, "error": res.get("error", "领星应付账款接口暂不可达")}
                break
            payload = res.get("data") or {}
            if offset == 0:
                source_total = int(payload.get("total") or 0)
            batch = payload.get("items") or []
            if not batch:
                break
            new_cnt = 0
            for raw in batch:
                key = raw.get("id") or raw.get("order_sn")
                if key in seen_ids:
                    continue
                seen_ids.add(key)
                new_cnt += 1
                all_rows.append(_fmt_ap(raw))
            if new_cnt == 0 or len(batch) < 100 or (source_total and len(all_rows) >= source_total):
                break
            offset += 100

        filtered = []
        for r in all_rows:
            if st and r["evidence_status"].lower() != st:
                continue
            if kw:
                hay = f"{r['order_sn']} {r['counterparty']} {r['order_status']}".lower()
                if kw not in hay:
                    continue
            filtered.append(r)

        total = len(filtered)
        start = (page - 1) * page_size
        return {
            "connected": True,
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": max(1, (total + page_size - 1) // page_size),
            "scan_truncated": bool(source_total and len(all_rows) < source_total),
            "scanned_rows": len(all_rows),
            "source_total": source_total,
            "items": filtered[start : start + page_size],
        }

    def live_invoices_page(
        self,
        page: int = 1,
        page_size: int = 10,
        q: str = "",
        direction: str = "",
        status: str = "",
    ) -> dict[str, Any]:
        """Read-only paginated commercial invoices + active exchange rates from Lingxing ERP."""
        page = max(1, page)
        page_size = max(5, min(50, page_size))
        kw = q.strip().lower()
        dir_f = direction.strip().lower()
        st_f = status.strip().lower()

        def _fmt_inv(raw: dict[str, Any]) -> dict[str, Any]:
            amt = _parse_decimal_safe(raw.get("amount"))
            item_list = raw.get("item_list") or []
            if item_list and isinstance(item_list, list):
                first = item_list[0] if isinstance(item_list[0], dict) else {}
                sku_txt = str(first.get("sku") or "")
                desc_txt = str(first.get("description") or "")
                summary = f"{sku_txt} {desc_txt}".strip()
                if len(item_list) > 1:
                    summary = f"{summary} 等 {len(item_list)} 项"
            else:
                summary = "-"
            return {
                "id": raw.get("id"),
                "invoice_no": str(raw.get("invoice_no") or "-"),
                "direction": str(raw.get("direction") or "").lower(),
                "source_order_no": str(raw.get("source_order_no") or "-"),
                "counterparty_name": str(raw.get("counterparty_name") or "-"),
                "currency": str(raw.get("currency") or "USD").upper(),
                "issue_date": str(raw.get("issue_date") or "-"),
                "amount": float(round_money(amt)) if amt is not None else None,
                "status": str(raw.get("status") or "-").lower(),
                "item_summary": summary or "-",
                "item_count": len(item_list) if isinstance(item_list, list) else 0,
            }

        fx_res = self.erp.fetch_live_cached("/api/v1/exchange-rates", {"limit": 20})
        fx_rates = []
        if fx_res.get("mode") == "live_erp" and fx_res.get("status_code") == 200:
            for r in (fx_res.get("data") or {}).get("items") or []:
                rv = _parse_decimal_safe(r.get("rate"))
                fx_rates.append(
                    {
                        "base_currency": str(r.get("base_currency") or "USD").upper(),
                        "quote_currency": str(r.get("quote_currency") or "CNY").upper(),
                        "effective_date": str(r.get("effective_date") or "-"),
                        "rate": float(rv.quantize(Decimal("0.0001"))) if rv is not None else None,
                        "reason": str(r.get("reason") or ""),
                    }
                )

        if not kw and not dir_f and not st_f:
            res = self.erp.fetch_live_cached(
                "/api/v1/commercial-invoices",
                {"limit": page_size, "offset": (page - 1) * page_size},
            )
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星商业发票接口暂不可达")}
            payload = res.get("data") or {}
            items = [_fmt_inv(x) for x in (payload.get("items") or [])]
            total = int(payload.get("total") or len(items))
            return {
                "connected": True,
                "page": page,
                "page_size": page_size,
                "total": total,
                "total_pages": max(1, (total + page_size - 1) // page_size),
                "exchange_rates": fx_rates,
                "items": items,
            }

        all_rows: list[dict[str, Any]] = []
        seen_ids: set[Any] = set()
        source_total = 0
        offset = 0
        while offset < 1000:
            res = self.erp.fetch_live_cached("/api/v1/commercial-invoices", {"limit": 100, "offset": offset})
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                if offset == 0:
                    return {"connected": False, "error": res.get("error", "领星商业发票接口暂不可达")}
                break
            payload = res.get("data") or {}
            if offset == 0:
                source_total = int(payload.get("total") or 0)
            batch = payload.get("items") or []
            if not batch:
                break
            new_cnt = 0
            for raw in batch:
                key = raw.get("id") or raw.get("invoice_no")
                if key in seen_ids:
                    continue
                seen_ids.add(key)
                new_cnt += 1
                all_rows.append(_fmt_inv(raw))
            if new_cnt == 0 or len(batch) < 100 or (source_total and len(all_rows) >= source_total):
                break
            offset += 100

        filtered = []
        for r in all_rows:
            if dir_f and r["direction"] != dir_f:
                continue
            if st_f and r["status"] != st_f:
                continue
            if kw:
                hay = f"{r['invoice_no']} {r['source_order_no']} {r['counterparty_name']} {r['item_summary']}".lower()
                if kw not in hay:
                    continue
            filtered.append(r)

        total = len(filtered)
        start = (page - 1) * page_size
        return {
            "connected": True,
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": max(1, (total + page_size - 1) // page_size),
            "exchange_rates": fx_rates,
            "items": filtered[start : start + page_size],
        }
