"""Ads & Operations read-only live Lingxing ERP adapter (delegates funnel math to domain engine)."""

from __future__ import annotations

from datetime import date
import math
from typing import Any, Optional

from ecom_agent.contexts.ads_operations.domain.ads_engine import (
    AdTrafficFact,
    aggregate_ad_facts,
    audit_data_quality,
    compute_funnel_metrics,
    diagnose_funnel,
    review_search_term_boundary,
)


class AdsLiveAdapterMixin:
    erp: Any

    def ads_live_data(self, limit: int = 100) -> dict[str, Any]:
        batch = self.erp.fetch_live_batch(
            [
                ("/api/v1/ad-report", {"granularity": "month"}),
                ("/api/v1/ad-traffic", {"limit": limit, "dimension": "keywords"}),
                ("/api/v1/replenishment", {"limit": 60}),
            ]
        )
        rep = batch.get("/api/v1/ad-report|0", {})
        traf = batch.get("/api/v1/ad-traffic|1", {})
        repl = batch.get("/api/v1/replenishment|2", {})

        connected = rep.get("mode") == "live_erp" and rep.get("status_code") == 200
        if not connected:
            return {"connected": False, "error": rep.get("error", "领星广告实时数据暂不可达")}

        raw_items = traf.get("data", {}).get("items", [])
        facts: list[AdTrafficFact] = []
        # Strictly group campaigns by (campaign_id, currency, attribution_window_days) per FR-058/059!
        camp_agg: dict[tuple[int, str, int], dict[str, Any]] = {}
        for idx, it in enumerate(raw_items):
            cid = it.get("campaign_id")
            cname = str(it.get("campaign_name") or cid or "UNKNOWN")
            spend_c = int(it.get("spend_cents") or 0)
            sales_c = int(it.get("attributed_sales_cents") or 0)
            imp = int(it.get("impressions") or 0)
            clk = int(it.get("clicks") or 0)
            ords = int(it.get("attributed_orders") or 0)
            curr = it.get("currency")
            win = it.get("attribution_window_days")
            facts.append(
                AdTrafficFact(
                    fact_id=f"LX-AD-{idx+1}",
                    business_date="live-sample",
                    campaign_id=str(cid or cname),
                    store_id="Lingxing-Live",
                    sku="LIVE",
                    keyword_text=it.get("keyword_text"),
                    match_type=str(it.get("match_type") or "UNKNOWN"),
                    search_term=str(it.get("search_term") or it.get("keyword_text") or ""),
                    placement=str(it.get("placement") or "All"),
                    currency=curr,
                    attribution_window_days=win,
                    impressions=imp,
                    clicks=clk,
                    attributed_orders=ords,
                    spend_cents=spend_c,
                    attributed_sales_cents=sales_c,
                )
            )
            if cid is not None and curr and win is not None:
                key = (int(cid), str(curr).upper(), int(win))
                entry = camp_agg.setdefault(
                    key,
                    {
                        "campaign_id": int(cid),
                        "campaign_name": cname,
                        "currency": str(curr).upper(),
                        "attribution_window_days": int(win),
                        "impressions": 0,
                        "clicks": 0,
                        "attributed_orders": 0,
                        "spend_cents": 0,
                        "sales_cents": 0,
                        "row_count": 0,
                    },
                )
                entry["impressions"] += imp
                entry["clicks"] += clk
                entry["attributed_orders"] += ords
                entry["spend_cents"] += spend_c
                entry["sales_cents"] += sales_c
                entry["row_count"] += 1

        live_campaigns = []
        for c in sorted(camp_agg.values(), key=lambda x: -x["spend_cents"])[:40]:
            m = compute_funnel_metrics(c["impressions"], c["clicks"], c["attributed_orders"], c["spend_cents"], c["sales_cents"])
            live_campaigns.append(
                {
                    "campaign_id": c["campaign_id"],
                    "campaign_name": c["campaign_name"],
                    "group_key": f"{c['currency']} · {c['attribution_window_days']}d",
                    "spend": m["spend"],
                    "attributed_sales": m["attributed_sales"],
                    "acos_pct": m["acos_pct"],
                    "roas": m["roas"],
                    "currency": c["currency"],
                    "attribution_window_days": c["attribution_window_days"],
                    "row_count": c["row_count"],
                }
            )

        live_stock_skus = []
        seen_skus: set[str] = set()
        for r in repl.get("data", {}).get("items", []):
            sku = str(r.get("sku") or "").strip()
            if not sku or sku in seen_skus:
                continue
            daily = float(r.get("daily_sales") or 0)
            if daily <= 0:
                continue
            seen_skus.add(sku)
            sellable = int(r.get("local_available") or 0) + int(r.get("fba_available") or 0)
            avail_days = int(round(sellable / daily)) if daily > 0 else 0
            lead_days = max(1, int(r.get("lead_days") or 14))
            live_stock_skus.append(
                {
                    "sku": sku,
                    "store_name": r.get("store_name") or "",
                    "urgency": r.get("urgency") or "正常",
                    "daily_sales": round(daily, 2),
                    "sellable_qty": sellable,
                    "available_days": avail_days,
                    "lead_days": lead_days,
                    "gap_days": max(0, lead_days - avail_days),
                }
            )
        live_stock_skus.sort(key=lambda x: (-x["gap_days"], x["available_days"], -x["daily_sales"]))

        weighted_sample = aggregate_ad_facts(facts, as_of=date.today().isoformat())
        live_quality = audit_data_quality(facts)
        rep_data = rep.get("data", {})
        return {
            "connected": True,
            "report_source_count": rep_data.get("source_count", 0),
            "report_metrics": rep_data.get("metrics", []),
            "report_summary": rep_data.get("summary", {}),
            "traffic_total": traf.get("data", {}).get("total", 0),
            "traffic_sample": raw_items[:12],
            "live_campaigns": live_campaigns,
            "live_stock_skus": live_stock_skus[:25],
            "weighted_sample_audit": weighted_sample,
            "live_data_quality": live_quality,
        }

    def ads_traffic_page(
        self,
        dimension: str = "keywords",
        page: int = 1,
        page_size: int = 10,
        campaign_id: Optional[int] = None,
        currency: Optional[str] = None,
        attribution_window_days: Optional[int] = None,
        q: str = "",
    ) -> dict[str, Any]:
        """Read-only 10/page pagination & 3-dimension drilldown preserving campaign + currency + attribution window."""
        if dimension not in {"keywords", "search-terms", "placement"}:
            dimension = "keywords"
        page = max(1, int(page))
        page_size = max(5, min(50, int(page_size)))
        kw = q.strip().lower()
        curr_filter = str(currency or "").strip().upper()
        win_filter = int(attribution_window_days) if attribution_window_days is not None else None

        base_params: dict[str, Any] = {"dimension": dimension}
        if campaign_id is not None:
            base_params["campaign_id"] = int(campaign_id)

        scan_truncated = False
        scanned_rows = 0
        source_total = 0

        if kw or curr_filter or win_filter is not None:
            # Multi-page scan (up to 2,000 rows) so matches beyond row 100 (e.g. rows 101..105) are NEVER missed!
            params_p1 = {**base_params, "limit": 100, "offset": 0}
            res = self.erp.fetch_live_batch([("/api/v1/ad-traffic", params_p1)]).get("/api/v1/ad-traffic|0", {})
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星广告投放接口暂不可达")}
            first_items = list(res.get("data", {}).get("items", []))
            source_total = int(res.get("data", {}).get("total") or len(first_items))
            all_items = list(first_items)

            max_scan = 2000
            if len(first_items) >= 100 and source_total > len(first_items):
                extra_reqs = [
                    ("/api/v1/ad-traffic", {**base_params, "limit": 100, "offset": off})
                    for off in range(100, min(source_total, max_scan), 100)
                ]
                if extra_reqs:
                    extra_batch = self.erp.fetch_live_batch(extra_reqs)
                    for key in sorted(extra_batch.keys(), key=lambda k: int(k.split("|")[1])):
                        er = extra_batch[key]
                        if er.get("mode") == "live_erp" and er.get("status_code") == 200:
                            page_chunk = er.get("data", {}).get("items", [])
                            if not page_chunk:
                                break
                            all_items.extend(page_chunk)

            scanned_rows = len(all_items)
            scan_truncated = scanned_rows < source_total

            matched = []
            for it in all_items:
                if curr_filter and str(it.get("currency") or "").strip().upper() != curr_filter:
                    continue
                if win_filter is not None:
                    it_win = it.get("attribution_window_days")
                    if it_win is None or int(it_win) != win_filter:
                        continue
                if kw:
                    hay = (
                        f"{it.get('campaign_id') or ''} {it.get('campaign_name') or ''} "
                        f"{it.get('keyword_text') or ''} {it.get('search_term') or ''} "
                        f"{it.get('placement') or ''} {it.get('match_type') or ''}"
                    ).lower()
                    if kw not in hay:
                        continue
                matched.append(it)
            total = len(matched)
            total_pages = max(1, math.ceil(total / page_size))
            page = min(page, total_pages)
            start = (page - 1) * page_size
            raw_items = matched[start : start + page_size]
        else:
            offset = (page - 1) * page_size
            params = {**base_params, "limit": page_size, "offset": offset}
            res = self.erp.fetch_live_batch([("/api/v1/ad-traffic", params)]).get("/api/v1/ad-traffic|0", {})
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星广告投放接口暂不可达")}
            total = int(res.get("data", {}).get("total") or 0)
            source_total = total
            scanned_rows = len(res.get("data", {}).get("items", []))
            total_pages = max(1, math.ceil(total / page_size))
            raw_items = res.get("data", {}).get("items", [])

        rows = []
        for idx, it in enumerate(raw_items):
            imp = int(it.get("impressions") or 0)
            clk = int(it.get("clicks") or 0)
            ords = int(it.get("attributed_orders") or 0)
            spend_c = int(it.get("spend_cents") or 0)
            sales_c = int(it.get("attributed_sales_cents") or 0)
            m = compute_funnel_metrics(imp, clk, ords, spend_c, sales_c)

            if dimension == "keywords":
                dim_val = it.get("keyword_text")
            elif dimension == "search-terms":
                dim_val = it.get("search_term")
            else:
                dim_val = it.get("placement")

            term_for_boundary = str(it.get("search_term") or it.get("keyword_text") or "")
            rows.append(
                {
                    "row_key": f"LX-{dimension}-{page}-{idx+1}",
                    "campaign_id": it.get("campaign_id"),
                    "campaign_name": it.get("campaign_name") or str(it.get("campaign_id") or "-"),
                    "dimension": dimension,
                    "dimension_value": dim_val,
                    "match_type": it.get("match_type") or ("PLACEMENT" if dimension == "placement" else "-"),
                    "currency": it.get("currency"),
                    "attribution_window_days": it.get("attribution_window_days"),
                    "fact_count": it.get("fact_count") or 1,
                    "metrics": m,
                    "diagnostics": diagnose_funnel(m),
                    "search_term_boundary": review_search_term_boundary(term_for_boundary) if term_for_boundary else None,
                }
            )

        return {
            "connected": True,
            "dimension": dimension,
            "preserved_filters": {
                "campaign_id": campaign_id,
                "currency": curr_filter or None,
                "attribution_window_days": win_filter,
                "q": q.strip(),
            },
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": total_pages,
            "source_total": source_total,
            "scanned_rows": scanned_rows,
            "scan_truncated": scan_truncated,
            "items": rows,
        }
