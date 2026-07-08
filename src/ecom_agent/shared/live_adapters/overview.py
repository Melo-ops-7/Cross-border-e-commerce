"""Overview dashboard read-only live Lingxing ERP adapter."""

from __future__ import annotations

from typing import Any


class OverviewLiveAdapterMixin:
    erp: Any

    def overview_snapshot(self) -> dict[str, Any]:
        batch = self.erp.fetch_live_batch(
            [
                ("/api/v1/dashboard", {}),
                ("/api/v1/sales-report", {"kind": "profit", "granularity": "month"}),
                ("/api/v1/ad-report", {"granularity": "month"}),
                ("/api/v1/sales-returns", {"limit": 1}),
            ]
        )
        dash = batch.get("/api/v1/dashboard|0", {})
        sales = batch.get("/api/v1/sales-report|1", {})
        ad_rep = batch.get("/api/v1/ad-report|2", {})
        rets = batch.get("/api/v1/sales-returns|3", {})

        connected = dash.get("mode") == "live_erp" and dash.get("status_code") == 200
        if not connected:
            return {"connected": False, "error": dash.get("error", "领星 ERP 实时连接不可用")}

        dash_data = dash.get("data", {})
        cards = dash_data.get("cards", {})
        alerts = dash_data.get("alerts", [])[:8]
        sales_data = sales.get("data", {})
        ad_data = ad_rep.get("data", {})
        ret_data = rets.get("data", {})

        return {
            "connected": True,
            "generated_at": dash_data.get("generated_at", ""),
            "cards": cards,
            "alerts": alerts,
            "sales_source_count": sales_data.get("source_count", 0),
            "sales_metrics": sales_data.get("metrics", []),
            "ad_metrics": ad_data.get("metrics", []),
            "returns_total": ret_data.get("total", 0),
        }
