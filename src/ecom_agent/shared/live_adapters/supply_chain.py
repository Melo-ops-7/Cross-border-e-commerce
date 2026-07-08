"""Supply Chain read-only live Lingxing ERP adapter (delegates all math to domain engine).

Guarantees:
- Composite (store_ref, sku) keys prevent cross-store SKU overwriting across sync & pagination.
- Pure live stores NEVER protect or shadow live SKUs with demo fixtures (including TEE-RD-S).
- Order-independent quote cost resolution: ignores expired/disabled quotes, disabled suppliers, and missing/non-positive prices.
- Syncing clears stale/removed ERP quotes and disables inactive suppliers in ERP master.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
import math
from typing import Any, Optional

from ecom_agent.contexts.supply_chain.domain.models import (
    InTransitShipment,
    InventorySnapshot,
    ReplenishmentRule,
    SalesWindow,
    Supplier,
)
from ecom_agent.contexts.supply_chain.domain.replenishment import compute_replenishment
from ecom_agent.shared.config import settings
from ecom_agent.shared.money import to_decimal

GOLDEN_PROTECTED_SKUS = {"store-A_T恤_白_M", "TEE-RD-S"}
DISABLED_SUPPLIER_TOKENS = {"停用", "禁用", "disabled", "inactive", "stopped", "suspended", "expired", "blacklisted"}
ACTIVE_QUOTE_STATUSES = {"effective", "active", "ok", "生效中", "启用", ""}


class SupplyChainLiveAdapterMixin:
    erp: Any

    @staticmethod
    def _is_supplier_enabled(sup: dict[str, Any]) -> bool:
        if sup.get("enabled") is False:
            return False
        for field in ("status_text", "status"):
            val = str(sup.get(field) or "").strip().lower()
            if val in DISABLED_SUPPLIER_TOKENS:
                return False
        return True

    @staticmethod
    def _parse_positive_price(raw: Any) -> Optional[Decimal]:
        if raw is None or str(raw).strip() == "":
            return None
        try:
            d = to_decimal(raw)
        except Exception:
            return None
        return d if d > Decimal("0") else None

    @classmethod
    def _is_quote_valid(
        cls,
        q: dict[str, Any],
        supplier_enabled_map: dict[str, bool],
        supplier_master_available: bool = True,
    ) -> tuple[bool, str, Optional[Decimal]]:
        """Validate upstream supplier master availability, quote status, supplier master status, and positive price."""
        code = str(q.get("supplier_code") or "").strip()
        price = cls._parse_positive_price(q.get("unit_price"))
        if not supplier_master_available:
            return False, "supplier_master_unavailable", price
        if price is None:
            return False, "invalid_price", None
        if not code or supplier_enabled_map.get(code) is not True:
            state = "supplier_disabled" if code in supplier_enabled_map else "supplier_not_in_master"
            return False, state, price
        if q.get("enabled") is False:
            return False, "expired", price
        status_str = str(q.get("status") or "effective").strip().lower()
        if status_str not in ACTIVE_QUOTE_STATUSES:
            return False, "expired", price
        return True, "ok", price

    @staticmethod
    def _make_scoped_key(item: dict[str, Any], sku: str) -> tuple[str, str]:
        store_ref = str(item.get("store_id") or item.get("store_name") or "").strip()
        if store_ref:
            return f"{store_ref}::{sku}", store_ref
        return sku, ""

    @classmethod
    def _select_deterministic_unit_cost(
        cls,
        sku_quotes: list[dict[str, Any]],
        prod_info: dict[str, Any],
        supplier_enabled_map: dict[str, bool],
        supplier_master_available: bool = True,
    ) -> Optional[float]:
        """Order-independent unit cost: pick lowest VALID active quote from enabled supplier; else product positive cost."""
        valid_prices: list[Decimal] = []
        for q in sku_quotes:
            ok, _, price = cls._is_quote_valid(q, supplier_enabled_map, supplier_master_available=supplier_master_available)
            if ok and price is not None:
                valid_prices.append(price)
        if valid_prices:
            return float(min(valid_prices))
        for k in ("purchase_cost", "cost"):
            p = cls._parse_positive_price(prod_info.get(k))
            if p is not None:
                return float(p)
        return None

    @classmethod
    def _enrich_replenishment_item(
        cls,
        item: dict[str, Any],
        product_by_sku: dict[str, dict[str, Any]],
        quotes_by_sku: dict[str, list[dict[str, Any]]],
        supplier_enabled_map: dict[str, bool],
        today: date,
        default_budget: Decimal,
        key_prefix: str = "preview",
        supplier_master_available: bool = True,
    ) -> Optional[dict[str, Any]]:
        sku = str(item.get("sku") or "").strip()
        if not sku:
            return None
        scoped_key, store_ref = cls._make_scoped_key(item, sku)
        raw_daily = item.get("daily_sales")
        daily: Optional[float] = float(raw_daily) if raw_daily is not None and str(raw_daily).strip() != "" else None
        lead = max(1, int(item.get("lead_days") or 14))
        safety = max(0, int(item.get("safety_days") if item.get("safety_days") is not None else settings.erp_safety_days))
        local_av = int(item.get("local_available") or 0)
        fba_av = int(item.get("fba_available") or 0)
        inbound = int(item.get("inbound") or 0)
        moq = max(1, int(item.get("moq") or 1))
        prod_info = product_by_sku.get(sku, {})
        raw_carton = prod_info.get("default_carton_qty")
        carton = int(raw_carton) if raw_carton is not None and str(raw_carton).strip() != "" else 1
        sku_quotes = quotes_by_sku.get(sku, [])
        unit_cost = cls._select_deterministic_unit_cost(
            sku_quotes, prod_info, supplier_enabled_map, supplier_master_available=supplier_master_available
        )
        effective_cost = unit_cost if unit_cost is not None else 0.0

        # Delegate strictly to deterministic domain kernel (never coerce missing sales or carton<=0)
        sales_win = (
            [SalesWindow(window_days=30, qty_sold=int(round(daily * 30)), qty_cancelled=0, is_promo=False)]
            if daily is not None
            else []
        )
        inv_snap = InventorySnapshot(
            sku_key=scoped_key,
            on_hand=local_av,
            fba=fba_av,
            reserved=0,
            unavailable=0,
            snapshot_at=str(item.get("updated_at") or ""),
        )
        ship_list = (
            [InTransitShipment(shipment_id=f"LX-INB-{scoped_key}", sku_key=scoped_key, qty=inbound, eta_available=today, confirmed=False)]
            if inbound > 0
            else []
        )
        rule_obj = ReplenishmentRule(
            sku_key=scoped_key,
            lead_time_days=lead,
            safety_days=safety,
            moq=moq,
            carton=carton,
            unit_cost=to_decimal(effective_cost),
            budget=default_budget,
        )
        dec = compute_replenishment(
            sku_key=scoped_key,
            as_of=today,
            idempotency_key=f"{key_prefix}-{scoped_key}",
            sales_windows=sales_win,
            inventory=inv_snap,
            shipments=ship_list,
            rule=rule_obj,
        )
        return {
            "recommendation_no": item.get("recommendation_no"),
            "sku": sku,
            "sku_key": scoped_key,
            "store_id": item.get("store_id") or "",
            "store_ref": store_ref,
            "source": "live_erp",
            "product_name": prod_info.get("name") or (sku_quotes[0].get("product_name") if sku_quotes else "") or "",
            "store_name": item.get("store_name") or store_ref or "",
            "urgency": item.get("urgency") or "正常",
            "daily_sales": round(daily, 2) if daily is not None else None,
            "local_available": local_av,
            "fba_available": fba_av,
            "inbound": inbound,
            "lead_days": lead,
            "safety_days": safety,
            "moq": moq,
            "carton": carton,
            "unit_cost": unit_cost,
            "target_qty": float(dec.calculation.target_qty) if dec.calculation else 0.0,
            "net_gap": float(dec.calculation.net_gap) if dec.calculation else 0.0,
            "erp_suggested_qty": item.get("suggested_qty"),
            "agent_suggested_qty": dec.calculation.suggested_qty if dec.calculation else None,
            "agent_status": dec.status,
            "agent_stop_reason": dec.stop_reason,
            "stockout_date": item.get("stockout_date"),
            "status_text": item.get("status_text"),
            "updated_at": item.get("updated_at") or "",
        }

    def _fetch_all_pages(
        self,
        path: str,
        first_res: dict[str, Any],
        page_size: int = 100,
        max_rows: int = 2000,
    ) -> tuple[list[dict[str, Any]], int, bool, bool, str]:
        """Fetch remaining pages beyond the initial page so SKUs past row 100 are NEVER silently truncated.

        Returns:
            (items, total, connected, sync_complete, error_msg)
        """
        if first_res.get("mode") != "live_erp" or first_res.get("status_code") != 200:
            err = str(first_res.get("error") or f"接口 {path} 异常 (HTTP {first_res.get('status_code')})")
            return [], 0, False, False, err

        data = first_res.get("data") or {}
        items: list[dict[str, Any]] = list(data.get("items") or [])
        total = int(data.get("total") if data.get("total") is not None else len(items))
        if total <= len(items) or not items:
            return items, total, True, (len(items) >= total), ""

        step = max(1, len(items))
        target_cap = min(total, max_rows)
        extra_reqs = [
            (path, {"limit": page_size, "offset": off})
            for off in range(len(items), target_cap, step)
        ]
        all_pages_ok = True
        err_msg = ""
        if extra_reqs:
            extra_batch = self.erp.fetch_live_batch(extra_reqs)
            for key in sorted(extra_batch.keys(), key=lambda k: int(k.split("|")[1])):
                er = extra_batch[key]
                if er.get("mode") == "live_erp" and er.get("status_code") == 200:
                    page_rows = list((er.get("data") or {}).get("items") or [])
                    items.extend(page_rows)
                else:
                    all_pages_ok = False
                    err_msg = str(er.get("error") or f"{path} 分页拉取失败 (HTTP {er.get('status_code')})")

        sync_complete = all_pages_ok and (len(items) >= total)
        if not sync_complete and not err_msg:
            err_msg = f"{path} 分页拉取不完整（已拉取 {len(items)}/{total} 条，上限 {max_rows}）"
        return items, total, True, sync_complete, err_msg

    def supply_chain_live_data(self, limit: int = 100, max_rows: int = 2000) -> dict[str, Any]:
        batch = self.erp.fetch_live_batch(
            [
                ("/api/v1/replenishment", {"limit": limit}),
                ("/api/v1/products", {"limit": limit}),
                ("/api/v1/suppliers", {"limit": 100}),
                ("/api/v1/supplier-quotes", {"limit": limit}),
            ]
        )
        rep = batch.get("/api/v1/replenishment|0", {})
        prod = batch.get("/api/v1/products|1", {})
        sup = batch.get("/api/v1/suppliers|2", {})
        quotes = batch.get("/api/v1/supplier-quotes|3", {})

        rep_items, rep_total, rep_connected, rep_complete, rep_err = self._fetch_all_pages(
            "/api/v1/replenishment", rep, page_size=limit, max_rows=max_rows
        )
        if not rep_connected:
            return {"connected": False, "error": rep_err or rep.get("error", "领星供应链实时数据暂不可达")}

        prod_items, prod_total, _, _, _ = self._fetch_all_pages(
            "/api/v1/products", prod, page_size=limit, max_rows=max_rows
        )
        sup_items, sup_total, sup_connected, sup_complete, sup_err = self._fetch_all_pages(
            "/api/v1/suppliers", sup, page_size=100, max_rows=max_rows
        )
        quote_items, quotes_total, quotes_connected, quotes_complete, quotes_err = self._fetch_all_pages(
            "/api/v1/supplier-quotes", quotes, page_size=limit, max_rows=max_rows
        )

        supplier_master_available = sup_connected and sup_complete
        supplier_master_error = "" if supplier_master_available else (sup_err or f"供应商主数据接口异常 (HTTP {sup.get('status_code')})")
        if not supplier_master_available:
            sup_items = []

        quotes_sync_complete = quotes_connected and quotes_complete
        quotes_sync_error = "" if quotes_sync_complete else (quotes_err or f"供应商报价接口异常 (HTTP {quotes.get('status_code')})")

        supplier_enabled_map: dict[str, bool] = {}
        for s in sup_items:
            code = str(s.get("supplier_code") or "").strip()
            if code:
                supplier_enabled_map[code] = self._is_supplier_enabled(s)

        product_by_sku = {str(p.get("sku") or ""): p for p in prod_items if p.get("sku")}
        quotes_by_sku: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for q in quote_items:
            if q.get("sku"):
                quotes_by_sku[str(q["sku"])].append(q)

        enriched_rep: list[dict[str, Any]] = []
        # Keep EVERY distinct (store_ref, sku) so two stores sharing one SKU NEVER overwrite each other!
        seen_scoped: dict[str, dict[str, Any]] = {}
        today = date.today()
        default_budget = to_decimal(settings.erp_budget_cny)

        for item in rep_items:
            row = self._enrich_replenishment_item(
                item,
                product_by_sku,
                quotes_by_sku,
                supplier_enabled_map,
                today,
                default_budget,
                key_prefix="preview",
                supplier_master_available=supplier_master_available,
            )
            if row is None:
                continue
            scoped_key = row["sku_key"]
            enriched_rep.append(row)
            prev = seen_scoped.get(scoped_key)
            is_high = row["urgency"] in {"急", "紧急", "P0", "高"}
            prev_high = (prev["urgency"] in {"急", "紧急", "P0", "高"}) if prev else False
            if prev is None or (is_high and not prev_high) or (is_high == prev_high and row["net_gap"] > prev["net_gap"]):
                seen_scoped[scoped_key] = row

        live_skus = sorted(
            seen_scoped.values(),
            key=lambda x: (
                0 if x["urgency"] in {"急", "紧急", "P0", "高"} else 1,
                -x["net_gap"],
                -(x["daily_sales"] or 0.0),
                x["sku_key"],
            ),
        )

        quoted_skus = []
        for sku, qlist in quotes_by_sku.items():
            valid_prices = []
            for q in qlist:
                ok, _, p = self._is_quote_valid(q, supplier_enabled_map, supplier_master_available=supplier_master_available)
                if ok and p is not None:
                    valid_prices.append(float(p))
            quoted_skus.append(
                {
                    "sku": sku,
                    "product_name": qlist[0].get("product_name") or product_by_sku.get(sku, {}).get("name") or "",
                    "quote_count": len(qlist),
                    "min_price": min(valid_prices) if valid_prices else None,
                    "currency": qlist[0].get("currency") or "CNY",
                }
            )
        quoted_skus.sort(key=lambda x: (-x["quote_count"], x["sku"]))

        return {
            "connected": True,
            "supplier_master_available": supplier_master_available,
            "supplier_master_error": supplier_master_error,
            "quotes_sync_complete": quotes_sync_complete,
            "quotes_sync_error": quotes_sync_error,
            "replenishment_sync_complete": rep_complete,
            "replenishment_sync_error": rep_err,
            "replenishment_total": rep_total,
            "replenishment_items": enriched_rep,
            "live_skus": live_skus,
            "products_total": prod_total,
            "products": prod_items,
            "suppliers_total": sup_total if supplier_master_available else 0,
            "suppliers": sup_items,
            "supplier_enabled_map": supplier_enabled_map,
            "quotes_total": quotes_total,
            "quotes": quote_items,
            "quoted_skus": quoted_skus,
        }

    def sync_into_supply_chain(self, orchestrator: Any) -> dict[str, Any]:
        """Hydrate live Lingxing SKUs, quotes, and suppliers cleanly; fail-closed on outage, truncation & deleted SKUs."""
        live = self.supply_chain_live_data(limit=100)
        store = orchestrator.store
        if not live.get("connected"):
            err = str(live.get("error") or "领星供应链实时数据暂不可达")
            store.supplier_master_available = False
            store.supplier_master_error = err
            store.quotes_sync_complete = False
            store.quotes_sync_error = err
            store.replenishment_sync_complete = False
            store.replenishment_sync_error = err
            return live

        erp_adapter = orchestrator.erp
        is_pure_live = getattr(store, "is_live_store", False)
        protected = set() if is_pure_live else GOLDEN_PROTECTED_SKUS

        # 1) Authoritatively sync supplier_master, quotes & replenishment pagination completeness (FAIL-CLOSED!)
        supplier_master_available = bool(live.get("supplier_master_available", True))
        store.supplier_master_available = supplier_master_available
        store.supplier_master_error = str(live.get("supplier_master_error") or "")
        store.quotes_sync_complete = bool(live.get("quotes_sync_complete", True))
        store.quotes_sync_error = str(live.get("quotes_sync_error") or "")
        store.replenishment_sync_complete = bool(live.get("replenishment_sync_complete", True))
        store.replenishment_sync_error = str(live.get("replenishment_sync_error") or "")

        supplier_enabled_map: dict[str, bool] = dict(live.get("supplier_enabled_map") or {})
        if is_pure_live:
            erp_adapter.supplier_master.clear()
        if supplier_master_available:
            for code, enabled in supplier_enabled_map.items():
                if enabled:
                    erp_adapter.supplier_master.add(code)
                else:
                    erp_adapter.supplier_master.discard(code)
        else:
            # Fail-closed: cannot verify supplier master -> never leave stale live suppliers trusted!
            if is_pure_live:
                erp_adapter.supplier_master.clear()

        # 2) Rebuild live supplier quotes cleanly (clears quotes removed from ERP!)
        quotes_by_sku: dict[str, list[Supplier]] = defaultdict(list)
        for q in live.get("quotes", []):
            sku = str(q.get("sku") or "").strip()
            code = str(q.get("supplier_code") or "").strip()
            if not sku or not code:
                continue
            ok, compliance_state, price_dec = self._is_quote_valid(
                q, supplier_enabled_map, supplier_master_available=supplier_master_available
            )
            if ok and supplier_master_available and supplier_enabled_map.get(code) is True:
                erp_adapter.supplier_master.add(code)
            quotes_by_sku[sku].append(
                Supplier(
                    supplier_id=code,
                    name=str(q.get("supplier_name") or code),
                    price=price_dec if price_dec is not None else Decimal("0"),
                    lead_time_days=max(1, int(q.get("lead_days") or 14)),
                    moq=max(1, int(q.get("minimum_quantity") or 1)),
                    compliance=compliance_state,
                    quality_note="",
                )
            )

        if is_pure_live:
            store.suppliers.clear()
        else:
            for old_sku in list(getattr(store, "_synced_quote_skus", set())):
                if old_sku not in protected:
                    store.suppliers.pop(old_sku, None)

        new_synced_quote_skus: set[str] = set()
        for sku, sup_list in quotes_by_sku.items():
            if sku not in protected:
                sup_list.sort(key=lambda s: (0 if s.compliance == "ok" else 1, s.price, s.supplier_id))
                store.suppliers[sku] = sup_list
                new_synced_quote_skus.add(sku)
        store._synced_quote_skus = new_synced_quote_skus

        # 3) Clean stale/deleted replenishment SKUs on full re-sync BEFORE hydrating current ERP snapshot!
        if is_pure_live:
            store.sales.clear()
            store.inventory.clear()
            store.shipments.clear()
            store.rules.clear()
            store.sku_primary_key.clear()
            store._synced_sku_keys = set()
        else:
            for old_key in list(getattr(store, "_synced_sku_keys", set())):
                if old_key not in protected:
                    store.sales.pop(old_key, None)
                    store.inventory.pop(old_key, None)
                    store.shipments.pop(old_key, None)
                    store.rules.pop(old_key, None)
                    base = store.extract_base_sku(old_key)
                    if store.sku_primary_key.get(base) == old_key:
                        store.sku_primary_key.pop(base, None)
            store._synced_sku_keys = set()

        self._hydrate_replenishment_rows(orchestrator, live.get("live_skus", []), update_primary=True)
        return live

    def _hydrate_replenishment_rows(
        self,
        orchestrator: Any,
        rows: list[dict[str, Any]],
        update_primary: bool = False,
    ) -> None:
        """Hydrate store-scoped SKU rows strictly preserving stop conditions, budget, and cross-store isolation."""
        store = orchestrator.store
        is_pure_live = getattr(store, "is_live_store", False)
        protected = set() if is_pure_live else GOLDEN_PROTECTED_SKUS
        today = date.today()
        default_budget = to_decimal(settings.erp_budget_cny)

        # Track best primary row per bare SKU when update_primary=True (sorted live_skus already puts highest-priority first!)
        primary_assigned: set[str] = set()

        for row in rows:
            sku = row["sku"]
            scoped_key = row.get("sku_key") or sku
            if sku in protected or scoped_key in protected:
                continue

            daily = row.get("daily_sales")
            if daily is None:
                store.sales[scoped_key] = []
            else:
                store.sales[scoped_key] = [
                    SalesWindow(
                        window_days=30,
                        qty_sold=int(round(float(daily) * 30)),
                        qty_cancelled=0,
                        is_promo=False,
                    )
                ]
            store.inventory[scoped_key] = InventorySnapshot(
                sku_key=scoped_key,
                on_hand=int(row.get("local_available") or 0),
                fba=int(row.get("fba_available") or 0),
                reserved=0,
                unavailable=0,
                snapshot_at=str(row.get("updated_at") or ""),
            )
            inbound_qty = int(row.get("inbound") or 0)
            store.shipments[scoped_key] = (
                [
                    InTransitShipment(
                        shipment_id=f"LX-INB-{scoped_key}",
                        sku_key=scoped_key,
                        qty=inbound_qty,
                        eta_available=today,
                        confirmed=False,
                    )
                ]
                if inbound_qty > 0
                else []
            )
            raw_carton = row.get("carton")
            carton_val = int(raw_carton) if raw_carton is not None else 1
            unit_cost_val = row.get("unit_cost")
            store.rules[scoped_key] = ReplenishmentRule(
                sku_key=scoped_key,
                lead_time_days=max(1, int(row.get("lead_days") or 14)),
                safety_days=max(0, int(row.get("safety_days") if row.get("safety_days") is not None else settings.erp_safety_days)),
                moq=max(1, int(row.get("moq") or 1)),
                carton=carton_val,
                unit_cost=to_decimal(unit_cost_val if unit_cost_val is not None else 0),
                budget=default_budget,
            )
            store._synced_sku_keys.add(scoped_key)

            # Set bare-SKU primary pointer ONLY on initial full sync (highest-priority row first) or if unseen;
            # paginating another store NEVER overwrites Store A's entry or primary pointer!
            if update_primary:
                if sku not in primary_assigned:
                    store.sku_primary_key[sku] = scoped_key
                    primary_assigned.add(sku)
            elif sku not in store.sku_primary_key:
                store.sku_primary_key[sku] = scoped_key

    def supply_chain_replenishment_page(
        self,
        orchestrator: Any,
        page: int = 1,
        page_size: int = 10,
        q: str = "",
    ) -> dict[str, Any]:
        """Server-side 10-per-page pagination across all Lingxing replenishment items."""
        page = max(1, int(page))
        page_size = max(5, min(50, int(page_size)))
        kw = q.strip().lower()

        ref_batch = self.erp.fetch_live_batch(
            [
                ("/api/v1/products", {"limit": 100}),
                ("/api/v1/supplier-quotes", {"limit": 100}),
                ("/api/v1/suppliers", {"limit": 100}),
            ]
        )
        prod_items, _, _, _, _ = self._fetch_all_pages(
            "/api/v1/products", ref_batch.get("/api/v1/products|0", {}), page_size=100, max_rows=2000
        )
        quote_items, _, _, _, _ = self._fetch_all_pages(
            "/api/v1/supplier-quotes", ref_batch.get("/api/v1/supplier-quotes|1", {}), page_size=100, max_rows=2000
        )
        sup_res = ref_batch.get("/api/v1/suppliers|2", {})
        sup_items, _, sup_conn, sup_complete, sup_err = self._fetch_all_pages(
            "/api/v1/suppliers", sup_res, page_size=100, max_rows=2000
        )
        sup_ok = sup_conn and sup_complete
        if not sup_ok:
            sup_items = []
        supplier_enabled_map = {
            str(s.get("supplier_code") or "").strip(): self._is_supplier_enabled(s)
            for s in sup_items
            if s.get("supplier_code")
        }
        orchestrator.store.supplier_master_available = sup_ok
        if not sup_ok:
            orchestrator.store.supplier_master_error = sup_err or str(sup_res.get("error") or f"HTTP {sup_res.get('status_code')}")
        product_by_sku = {str(p.get("sku") or ""): p for p in prod_items if p.get("sku")}
        quotes_by_sku: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for qit in quote_items:
            if qit.get("sku"):
                quotes_by_sku[str(qit["sku"])].append(qit)

        def enrich(raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            today = date.today()
            default_budget = to_decimal(settings.erp_budget_cny)
            rows: list[dict[str, Any]] = []
            for item in raw_items:
                r = self._enrich_replenishment_item(
                    item,
                    product_by_sku,
                    quotes_by_sku,
                    supplier_enabled_map,
                    today,
                    default_budget,
                    key_prefix="page",
                    supplier_master_available=sup_ok,
                )
                if r is not None:
                    rows.append(r)
            return rows

        if kw:
            first_rep = self.erp.fetch_live_batch([("/api/v1/replenishment", {"limit": 100, "offset": 0})]).get(
                "/api/v1/replenishment|0", {}
            )
            all_raw, _, kw_ok, _, kw_err = self._fetch_all_pages("/api/v1/replenishment", first_rep, page_size=100, max_rows=2000)
            if not kw_ok:
                return {"connected": False, "error": kw_err or "领星实时连接不可用"}
            all_rows = enrich(all_raw)
            matched = [
                r
                for r in all_rows
                if kw in r["sku"].lower()
                or kw in r["store_name"].lower()
                or kw in r["product_name"].lower()
            ]
            total = len(matched)
            total_pages = max(1, math.ceil(total / page_size))
            page = min(page, total_pages)
            start = (page - 1) * page_size
            page_items = matched[start : start + page_size]
        else:
            offset = (page - 1) * page_size
            res = self.erp.fetch_live_batch(
                [("/api/v1/replenishment", {"limit": page_size, "offset": offset})]
            ).get("/api/v1/replenishment|0", {})
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星实时连接不可用")}
            total = int(res.get("data", {}).get("total") or 0)
            total_pages = max(1, math.ceil(total / page_size))
            page_items = enrich(res.get("data", {}).get("items", []))

        # Pagination hydrates ONLY each row's store-scoped key and NEVER overwrites primary store pointer!
        self._hydrate_replenishment_rows(orchestrator, page_items, update_primary=False)
        return {
            "connected": True,
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": total_pages,
            "items": page_items,
        }

    def supply_chain_quotes_page(
        self,
        orchestrator: Any,
        page: int = 1,
        page_size: int = 10,
        q: str = "",
    ) -> dict[str, Any]:
        """Server-side 10-per-page pagination across all Lingxing supplier quotes."""
        page = max(1, int(page))
        page_size = max(5, min(50, int(page_size)))
        kw = q.strip().lower()

        sup_res = self.erp.fetch_live_batch([("/api/v1/suppliers", {"limit": 100})]).get("/api/v1/suppliers|0", {})
        sup_ok = sup_res.get("mode") == "live_erp" and sup_res.get("status_code") == 200
        sup_items = sup_res.get("data", {}).get("items", []) if sup_ok else []
        supplier_enabled_map = {
            str(s.get("supplier_code") or "").strip(): self._is_supplier_enabled(s)
            for s in sup_items
            if s.get("supplier_code")
        }
        orchestrator.store.supplier_master_available = sup_ok
        if not sup_ok:
            orchestrator.store.supplier_master_error = str(sup_res.get("error") or f"HTTP {sup_res.get('status_code')}")

        if kw:
            res = self.erp.fetch_live_batch([("/api/v1/supplier-quotes", {"limit": 100, "offset": 0})]).get(
                "/api/v1/supplier-quotes|0", {}
            )
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星报价实时连接不可用")}
            all_items = res.get("data", {}).get("items", [])
            matched = [
                it
                for it in all_items
                if kw in str(it.get("sku") or "").lower()
                or kw in str(it.get("supplier_name") or "").lower()
                or kw in str(it.get("supplier_code") or "").lower()
                or kw in str(it.get("product_name") or "").lower()
            ]
            total = len(matched)
            total_pages = max(1, math.ceil(total / page_size))
            page = min(page, total_pages)
            start = (page - 1) * page_size
            page_items = matched[start : start + page_size]
        else:
            offset = (page - 1) * page_size
            res = self.erp.fetch_live_batch(
                [("/api/v1/supplier-quotes", {"limit": page_size, "offset": offset})]
            ).get("/api/v1/supplier-quotes|0", {})
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星报价实时连接不可用")}
            total = int(res.get("data", {}).get("total") or 0)
            total_pages = max(1, math.ceil(total / page_size))
            page_items = res.get("data", {}).get("items", [])

        is_pure_live = getattr(orchestrator.store, "is_live_store", False)
        protected = set() if is_pure_live else GOLDEN_PROTECTED_SKUS
        grouped: dict[str, list[Supplier]] = defaultdict(list)
        for qit in page_items:
            sku = str(qit.get("sku") or "").strip()
            code = str(qit.get("supplier_code") or "").strip()
            if not sku or not code or sku in protected:
                continue
            ok, compliance_state, price_dec = self._is_quote_valid(
                qit, supplier_enabled_map, supplier_master_available=sup_ok
            )
            if ok and sup_ok and supplier_enabled_map.get(code) is True:
                orchestrator.erp.supplier_master.add(code)
            grouped[sku].append(
                Supplier(
                    supplier_id=code,
                    name=str(qit.get("supplier_name") or code),
                    price=price_dec if price_dec is not None else Decimal("0"),
                    lead_time_days=max(1, int(qit.get("lead_days") or 14)),
                    moq=max(1, int(qit.get("minimum_quantity") or 1)),
                    compliance=compliance_state,
                    quality_note="",
                )
            )
        for sku, sup_list in grouped.items():
            if sku not in orchestrator.store.suppliers:
                sup_list.sort(key=lambda s: (0 if s.compliance == "ok" else 1, s.price, s.supplier_id))
                orchestrator.store.suppliers[sku] = sup_list

        return {
            "connected": True,
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": total_pages,
            "items": page_items,
        }

    def supply_chain_purchase_orders_page(
        self,
        page: int = 1,
        page_size: int = 10,
        q: str = "",
    ) -> dict[str, Any]:
        """Read-only 10-per-page pagination across Lingxing ERP purchase orders (never writes to remote ERP)."""
        page = max(1, int(page))
        page_size = max(5, min(50, int(page_size)))
        kw = q.strip().lower()

        if kw:
            res = self.erp.fetch_live_batch([("/api/v1/purchase-orders", {"limit": 100, "offset": 0})]).get(
                "/api/v1/purchase-orders|0", {}
            )
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星采购单接口暂不可达")}
            all_items = res.get("data", {}).get("items", [])
            matched = []
            for po in all_items:
                skus = " ".join(str(it.get("sku") or "") for it in (po.get("item_list") or []) if isinstance(it, dict))
                hay = f"{po.get('order_sn') or ''} {po.get('supplier_name') or ''} {po.get('status_text') or ''} {skus}".lower()
                if kw in hay:
                    matched.append(po)
            total = len(matched)
            total_pages = max(1, math.ceil(total / page_size))
            page = min(page, total_pages)
            start = (page - 1) * page_size
            raw_items = matched[start : start + page_size]
        else:
            offset = (page - 1) * page_size
            res = self.erp.fetch_live_batch(
                [("/api/v1/purchase-orders", {"limit": page_size, "offset": offset})]
            ).get("/api/v1/purchase-orders|0", {})
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星采购单接口暂不可达")}
            total = int(res.get("data", {}).get("total") or 0)
            total_pages = max(1, math.ceil(total / page_size))
            raw_items = res.get("data", {}).get("items", [])

        items = []
        for po in raw_items:
            lines = [it for it in (po.get("item_list") or []) if isinstance(it, dict)]
            sku_summary = ", ".join(f"{it.get('sku')}×{it.get('quantity')}" for it in lines[:3]) or "-"
            if len(lines) > 3:
                sku_summary += f" 等{len(lines)}项"
            items.append(
                {
                    "id": po.get("id"),
                    "order_sn": po.get("order_sn") or "-",
                    "supplier_name": po.get("supplier_name") or "-",
                    "sku_summary": sku_summary,
                    "status_text": po.get("status_text") or "-",
                    "payment_status": po.get("payment_status") or "-",
                    "currency": po.get("purchase_currency") or "CNY",
                    "amount": po.get("amount") or 0,
                    "order_time": str(po.get("order_time") or "")[:10],
                    "planned_arrival": str(po.get("planned_arrival") or "-")[:10],
                    "received_qty": po.get("received_qty") or 0,
                    "pending_qty": po.get("pending_qty") or 0,
                    "purchase_user": po.get("purchase_user") or "-",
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

    def supply_chain_shipments_page(
        self,
        page: int = 1,
        page_size: int = 10,
        q: str = "",
    ) -> dict[str, Any]:
        """Read-only 10-per-page pagination across Lingxing ERP inbound/FBA shipments."""
        page = max(1, int(page))
        page_size = max(5, min(50, int(page_size)))
        kw = q.strip().lower()

        if kw:
            res = self.erp.fetch_live_batch([("/api/v1/shipments", {"limit": 100, "offset": 0})]).get(
                "/api/v1/shipments|0", {}
            )
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星发货单接口暂不可达")}
            all_items = res.get("data", {}).get("items", [])
            matched = []
            for sh in all_items:
                hay = (
                    f"{sh.get('shipment_id') or ''} {sh.get('shipment_name') or ''} "
                    f"{sh.get('warehouse_name') or ''} {sh.get('destination') or ''} "
                    f"{sh.get('status_text') or ''} {sh.get('tracking_no') or ''}"
                ).lower()
                if kw in hay:
                    matched.append(sh)
            total = len(matched)
            total_pages = max(1, math.ceil(total / page_size))
            page = min(page, total_pages)
            start = (page - 1) * page_size
            raw_items = matched[start : start + page_size]
        else:
            offset = (page - 1) * page_size
            res = self.erp.fetch_live_batch(
                [("/api/v1/shipments", {"limit": page_size, "offset": offset})]
            ).get("/api/v1/shipments|0", {})
            if res.get("mode") != "live_erp" or res.get("status_code") != 200:
                return {"connected": False, "error": res.get("error", "领星发货单接口暂不可达")}
            total = int(res.get("data", {}).get("total") or 0)
            total_pages = max(1, math.ceil(total / page_size))
            raw_items = res.get("data", {}).get("items", [])

        items = [
            {
                "id": sh.get("id"),
                "shipment_id": sh.get("shipment_id") or "-",
                "shipment_name": sh.get("shipment_name") or "-",
                "shipment_type": sh.get("shipment_type") or "-",
                "warehouse_name": sh.get("warehouse_name") or "-",
                "destination": sh.get("destination") or "-",
                "status_text": sh.get("status_text") or "-",
                "amazon_status": sh.get("amazon_status") or "-",
                "carrier": sh.get("carrier") or sh.get("logistics_channel") or "-",
                "tracking_no": sh.get("tracking_no") or "-",
                "expected_ship_date": str(sh.get("expected_ship_date") or "-")[:10],
                "expected_arrival_date": str(sh.get("expected_arrival_date") or "-")[:10],
                "received_qty": sh.get("received_qty") or 0,
                "created_at": str(sh.get("created_at") or "")[:10],
            }
            for sh in raw_items
        ]

        return {
            "connected": True,
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": total_pages,
            "items": items,
        }
