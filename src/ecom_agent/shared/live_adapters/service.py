"""Service, Returns & Compliance read-only live Lingxing ERP adapter."""

from __future__ import annotations

import math
from typing import Any


class ServiceLiveAdapterMixin:
    erp: Any

    def service_live_data(self, limit: int = 12) -> dict[str, Any]:
        batch = self.erp.fetch_live_batch(
            [
                ("/api/v1/sales-returns", {"limit": limit}),
                ("/api/v1/sales-orders", {"limit": 8}),
            ]
        )
        rets = batch.get("/api/v1/sales-returns|0", {})
        ords = batch.get("/api/v1/sales-orders|1", {})

        connected = rets.get("mode") == "live_erp" and rets.get("status_code") == 200
        if not connected:
            return {"connected": False, "error": rets.get("error", "领星退货实时数据暂不可达")}

        ret_items = rets.get("data", {}).get("items", [])
        ord_items = ords.get("data", {}).get("items", [])

        normalized_rma = []
        for r in ret_items:
            lines = r.get("item_list") or []
            qty_req = sum(int(ln.get("quantity") or 0) for ln in lines if isinstance(ln, dict))
            skus = [str(ln.get("sku") or "") for ln in lines if isinstance(ln, dict)]
            normalized_rma.append(
                {
                    "return_no": r.get("return_no"),
                    "order_id": r.get("order_id"),
                    "skus": ", ".join(s for s in skus if s) or "-",
                    "qty_requested": qty_req,
                    "reason": r.get("reason") or "-",
                    "state": r.get("state") or "-",
                    "refund_amount": r.get("refund_amount") or "0.00",
                    "currency": r.get("currency") or "USD",
                    "created_at": r.get("created_at"),
                    "authorized_at": r.get("authorized_at"),
                    "received_at": r.get("received_at"),
                    "refunded_at": r.get("refunded_at"),
                    "warehouse_name": r.get("warehouse_name") or "-",
                }
            )

        return {
            "connected": True,
            "returns_total": rets.get("data", {}).get("total", 0),
            "returns_sample": normalized_rma,
            "orders_total": ords.get("data", {}).get("total", 0),
            "orders_sample": [
                {
                    "order_sn": o.get("order_sn"),
                    "platform": o.get("platform"),
                    "store_name": o.get("store_name"),
                    "site": o.get("site"),
                    "country": o.get("country"),
                    "amount": o.get("amount"),
                    "currency": o.get("currency"),
                    "status_text": o.get("status_text"),
                    "fulfillment_status": o.get("fulfillment_status"),
                    "refund_status": o.get("refund_status"),
                    "order_time": o.get("order_time"),
                    "delivered_at": o.get("delivered_at"),
                    "total_qty": sum(int(i.get("quantity") or 0) for i in (o.get("item_list") or []) if isinstance(i, dict)) or None,
                    "skus": ", ".join(str(i.get("sku", "")) for i in (o.get("item_list") or []) if isinstance(i, dict)),
                    "remark": o.get("remark") or "",
                }
                for o in ord_items
            ],
        }

    def sync_into_service(self, service: Any) -> dict[str, Any]:
        """Hydrate live Lingxing orders into ServiceComplianceService fact store without fabricating qty/site/delivered_date."""
        live = self.service_live_data(limit=12)
        if not live.get("connected"):
            return live
        for o in live.get("orders_sample", []):
            order_sn = str(o.get("order_sn") or "").strip()
            if not order_sn or order_sn in {"ORD-2026-8801", "ORD-2026-8820"}:
                continue
            skus = o.get("skus") or "-"
            store_name = str(o.get("store_name") or "")
            currency = str(o.get("currency") or "USD").upper()
            explicit_site = str(o.get("site") or o.get("country") or "").strip().upper()
            upper_store = store_name.upper()
            if explicit_site in {"DE", "FR", "IT", "ES", "EU"} or "EU" in upper_store or "DE" in upper_store or currency == "EUR":
                site = "EU"
            elif explicit_site == "UK" or "UK" in upper_store or currency == "GBP":
                site = "UK"
            elif explicit_site == "JP" or "JP" in upper_store or currency == "JPY":
                site = "JP"
            elif explicit_site == "US" or "US" in upper_store or currency == "USD":
                site = "US"
            else:
                site = explicit_site or "UNKNOWN"
            hint = f"{skus} {store_name}".lower()
            if any(k in hint for k in ("chg", "sony", "wh-1000", "usb", "gan", "充电", "耳机", "电池", "电子")):
                category = "electronics_3c"
            elif any(k in hint for k in ("tee", "drs", "jkt", "skt", "pnt", "hod", "apparel", "服", "恤", "裙")):
                category = "apparel"
            else:
                category = "general"
            service.orders_fact_store[order_sn] = {
                "order_no": order_sn,
                "site": site,
                "sku": skus,
                "product_name": f"{store_name or '领星订单'} · {skus}",
                "category": category,
                "qty": o.get("total_qty") if o.get("total_qty") is not None else "待核实",
                "amount": str(o.get("amount") or "0.00"),
                "currency": currency,
                "order_date": str(o.get("order_time") or "")[:10] or "待核实",
                "delivered_date": str(o.get("delivered_at") or "")[:10] or "待核实（ERP未提供签收日）",
                "fulfillment_status": str(o.get("fulfillment_status") or o.get("status_text") or "已同步"),
                "refund_receipt": o.get("refund_status") if o.get("refund_status") not in {None, "", "none", "未退款"} else None,
            }
        return live

    def service_returns_page(
        self,
        page: int = 1,
        page_size: int = 10,
        q: str = "",
    ) -> dict[str, Any]:
        """Read-only 10/page pagination across all Lingxing /api/v1/sales-returns with refund_view separation."""
        page = max(1, int(page))
        page_size = max(5, min(50, int(page_size)))
        kw = q.strip().lower()

        if kw:
            res = self.erp.fetch_live_batch([("/api/v1/sales-returns", {"limit": 100, "offset": 0})]).get(
                "/api/v1/sales-returns|0", {}
            )
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星退货单接口暂不可达")}
            all_items = res.get("data", {}).get("items", [])
            matched = []
            for r in all_items:
                rv = r.get("refund_view") if isinstance(r.get("refund_view"), dict) else {}
                skus = " ".join(str(ln.get("sku") or "") for ln in (r.get("item_list") or []) if isinstance(ln, dict))
                hay = (
                    f"{r.get('return_no') or ''} {r.get('order_id') or ''} {rv.get('order_sn') or ''} "
                    f"{r.get('reason') or ''} {r.get('state') or ''} {skus} {r.get('warehouse_name') or ''}"
                ).lower()
                if kw in hay:
                    matched.append(r)
            total = len(matched)
            total_pages = max(1, math.ceil(total / page_size))
            page = min(page, total_pages)
            start = (page - 1) * page_size
            raw_items = matched[start : start + page_size]
        else:
            offset = (page - 1) * page_size
            res = self.erp.fetch_live_batch(
                [("/api/v1/sales-returns", {"limit": page_size, "offset": offset})]
            ).get("/api/v1/sales-returns|0", {})
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星退货单接口暂不可达")}
            total = int(res.get("data", {}).get("total") or 0)
            total_pages = max(1, math.ceil(total / page_size))
            raw_items = res.get("data", {}).get("items", [])

        items = []
        for r in raw_items:
            lines = [ln for ln in (r.get("item_list") or []) if isinstance(ln, dict)]
            qty_req = sum(int(ln.get("quantity") or 0) for ln in lines)
            skus = ", ".join(str(ln.get("sku") or "") for ln in lines if ln.get("sku")) or "-"
            rv = r.get("refund_view") if isinstance(r.get("refund_view"), dict) else {}
            req_amt = (rv.get("requested") or {}).get("amount") if isinstance(rv.get("requested"), dict) else r.get("refund_amount")
            auth_amt = (rv.get("authorized") or {}).get("amount") if isinstance(rv.get("authorized"), dict) else None
            act_amt = (rv.get("actual") or {}).get("amount") if isinstance(rv.get("actual"), dict) else None
            events = r.get("events") if isinstance(r.get("events"), list) else []
            items.append(
                {
                    "id": r.get("id"),
                    "return_no": r.get("return_no") or "-",
                    "order_id": r.get("order_id"),
                    "order_sn": rv.get("order_sn") or f"#{r.get('order_id') or '-'}",
                    "store_name": rv.get("store_name") or "-",
                    "skus": skus,
                    "qty_requested": qty_req,
                    "reason": r.get("reason") or "-",
                    "state": r.get("state") or "-",
                    "currency": r.get("currency") or "USD",
                    "refund_amount": r.get("refund_amount") or "0.00",
                    "refund_requested": req_amt or "0.00",
                    "refund_authorized": auth_amt,
                    "refund_actual": act_amt,
                    "evidence_status": rv.get("evidence_status") or "-",
                    "warehouse_name": r.get("warehouse_name") or "-",
                    "created_at": str(r.get("created_at") or "-")[:10],
                    "authorized_at": str(r.get("authorized_at") or "-")[:10],
                    "received_at": str(r.get("received_at") or "-")[:10],
                    "refunded_at": str(r.get("refunded_at") or "-")[:10],
                    "event_count": len(events),
                }
            )

        return {
            "connected": True,
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": total_pages,
            "items": items,
        }
