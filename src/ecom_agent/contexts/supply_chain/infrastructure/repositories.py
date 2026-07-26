"""In-memory Golden Sample Repositories & Authoritative Mock ERP Adapter (FR-028, ACC-011~016)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import threading
from typing import Any, Optional

from ecom_agent.contexts.supply_chain.domain.models import (
    ERPReceipt,
    InTransitShipment,
    InventorySnapshot,
    ReplenishmentDecision,
    ReplenishmentRule,
    SalesWindow,
    Supplier,
)


class MockERPAdapter:
    """Authoritative ERP Stub: validates supplier_master, qty > 0, global PO counter & idempotency."""

    def __init__(self, valid_suppliers: Optional[set[str]] = None) -> None:
        self.supplier_master: set[str] = valid_suppliers if valid_suppliers is not None else {"SUP-A", "SUP-B", "SUP-FAST"}
        self._counter: int = 0
        self._idempotency_receipts: dict[str, tuple[ERPReceipt, tuple[str, str, int, Decimal]]] = {}
        self.orders: list[dict[str, Any]] = []
        self._lock = threading.RLock()

    def create_purchase_order(
        self,
        sku_key: str,
        supplier_id: str,
        qty: int,
        unit_price: Decimal,
        idempotency_key: str,
    ) -> ERPReceipt:
        with self._lock:
            payload_sig = (sku_key, supplier_id, qty, unit_price)
            # Idempotency check: same key with identical payload replays PO; changed payload rejects!
            if idempotency_key and idempotency_key in self._idempotency_receipts:
                orig, orig_sig = self._idempotency_receipts[idempotency_key]
                if orig_sig != payload_sig:
                    return ERPReceipt(
                        po_number=None,
                        status="rejected",
                        message=(
                            f"ERP 幂等冲突拒绝：幂等键 {idempotency_key!r} 已绑定单据 {orig.po_number}"
                            f"（SKU={orig_sig[0]}, 供应商={orig_sig[1]}, 数量={orig_sig[2]}），"
                            f"禁止用相同幂等键修改数量或参数（本次数量={qty}）。"
                        ),
                    )
                return ERPReceipt(
                    po_number=orig.po_number,
                    status=orig.status,
                    message=f"幂等重放命中：返回原 ERP 采购单 {orig.po_number}",
                    idempotent_replay=True,
                )

            # Authoritative check 1: Supplier must exist in ERP supplier_master
            if supplier_id not in self.supplier_master:
                return ERPReceipt(
                    po_number=None,
                    status="rejected",
                    message=f"ERP 权威校验拒绝：供应商 {supplier_id!r} 不在 ERP supplier_master 主数据中（unknown_supplier）。",
                )

            # Authoritative check 2: Quantity > 0 and Unit Price > 0
            if qty <= 0:
                return ERPReceipt(
                    po_number=None,
                    status="rejected",
                    message=f"ERP 权威校验拒绝：采购数量非法（qty={qty} <= 0）。",
                )
            if unit_price <= Decimal("0"):
                return ERPReceipt(
                    po_number=None,
                    status="rejected",
                    message=f"ERP 权威校验拒绝：采购单价非法（unit_price={unit_price} <= 0）。",
                )

            self._counter += 1
            po_number = f"PO-2026-{self._counter:04d}"
            receipt = ERPReceipt(
                po_number=po_number,
                status="confirmed",
                message=f"ERP 已权威确认并生成采购订单 {po_number}",
            )
            if idempotency_key:
                self._idempotency_receipts[idempotency_key] = (receipt, payload_sig)
            self.orders.append(
                {
                    "po_number": po_number,
                    "sku_key": sku_key,
                    "supplier_id": supplier_id,
                    "qty": qty,
                    "unit_price": float(unit_price),
                    "total": float(Decimal(qty) * unit_price),
                    "idempotency_key": idempotency_key,
                    "status": "confirmed",
                }
            )
            return receipt


class InMemorySupplyChainStore:
    """In-memory repository supporting both preloaded demo cases and pure isolated live ERP stores."""

    def __init__(self, preload_defaults: bool = True) -> None:
        self.is_live_store: bool = not preload_defaults
        self.sales: dict[str, list[SalesWindow]] = {}
        self.inventory: dict[str, InventorySnapshot] = {}
        self.shipments: dict[str, list[InTransitShipment]] = {}
        self.rules: dict[str, ReplenishmentRule] = {}
        self.suppliers: dict[str, list[Supplier]] = {}
        self.drafts: dict[str, int] = {}
        # Maps bare SKU -> deterministic primary store-scoped key ("store::sku") so pagination never overwrites another store
        self.sku_primary_key: dict[str, str] = {}
        self._synced_quote_skus: set[str] = set()
        self._synced_sku_keys: set[str] = set()
        # Fail-closed health state for upstream supplier master, quotes & replenishment pagination completeness
        self.supplier_master_available: bool = True
        self.supplier_master_error: str = ""
        self.quotes_sync_complete: bool = True
        self.quotes_sync_error: str = ""
        self.replenishment_sync_complete: bool = True
        self.replenishment_sync_error: str = ""
        if preload_defaults:
            self._load_defaults()

    def _load_defaults(self) -> None:
        default_suppliers = [
            Supplier("SUP-A", "华南低价服饰厂", Decimal("10"), lead_time_days=30, moq=120, compliance="ok", quality_note=""),
            Supplier("SUP-B", "深圳快反智造厂", Decimal("11"), lead_time_days=7, moq=100, compliance="ok", quality_note=""),
            Supplier("SUP-C", "资质过期代工厂", Decimal("8"), lead_time_days=10, moq=50, compliance="expired", quality_note=""),
        ]

        # Primary Golden SKU: store-A_T恤_白_M @ 2026-09-16 -> net_gap 230 -> suggested 240 -> 4800 CNY
        primary = "store-A_T恤_白_M"
        self.sales[primary] = [
            SalesWindow(window_days=7, qty_sold=80, qty_cancelled=10, is_promo=False),
            SalesWindow(window_days=30, qty_sold=312, qty_cancelled=12, is_promo=False),  # net 300 / 30 = 10/day
            SalesWindow(window_days=3, qty_sold=150, qty_cancelled=0, is_promo=True),     # promo peak ignored
        ]
        self.inventory[primary] = InventorySnapshot(
            sku_key=primary, on_hand=20, fba=10, reserved=5, unavailable=2, snapshot_at="2026-09-16T08:00:00Z"
        )
        self.shipments[primary] = [
            InTransitShipment("F01", primary, qty=20, eta_available=date(2026, 9, 20), confirmed=True),
            InTransitShipment("F02", primary, qty=40, eta_available=date(2026, 10, 10), confirmed=True),  # > 10-07 ignored
        ]
        self.rules[primary] = ReplenishmentRule(
            sku_key=primary, lead_time_days=21, safety_days=7, moq=120, carton=12, unit_cost=Decimal("20"), budget=Decimal("50000")
        )
        self.suppliers[primary] = list(default_suppliers)

        # ERP Doc Demo SKU: TEE-RD-S @ 2026-03-31 -> net_gap 51 -> suggested 72 -> 2808 CNY -> auto
        erp_sku = "TEE-RD-S"
        self.sales[erp_sku] = [SalesWindow(window_days=30, qty_sold=120, qty_cancelled=0, is_promo=False)]  # 4/day
        self.inventory[erp_sku] = InventorySnapshot(
            sku_key=erp_sku, on_hand=15, fba=70, reserved=90, unavailable=114, snapshot_at="2026-03-31T08:00:00Z"
        )
        self.shipments[erp_sku] = []
        self.rules[erp_sku] = ReplenishmentRule(
            sku_key=erp_sku, lead_time_days=20, safety_days=14, moq=24, carton=24, unit_cost=Decimal("39"), budget=Decimal("10000")
        )
        self.suppliers[erp_sku] = [
            Supplier("SUP-A", "华南低价服饰厂", Decimal("37"), lead_time_days=28, moq=48, compliance="ok"),
            Supplier("SUP-B", "深圳快反智造厂", Decimal("39"), lead_time_days=10, moq=24, compliance="ok"),
            Supplier("SUP-C", "资质过期代工厂", Decimal("30"), lead_time_days=12, moq=24, compliance="expired"),
        ]

    @staticmethod
    def extract_base_sku(sku_key: str) -> str:
        return sku_key.split("::", 1)[1] if "::" in sku_key else sku_key

    def _resolve_key(self, sku_key: str) -> str:
        if sku_key in self.rules or sku_key in self.inventory or sku_key in self.sales:
            return sku_key
        if sku_key in self.sku_primary_key:
            return self.sku_primary_key[sku_key]
        return sku_key

    # Port implementations
    def get_sales_windows(self, sku_key: str, as_of: date) -> list[SalesWindow]:
        k = self._resolve_key(sku_key)
        return list(self.sales.get(k, []))

    def get_inventory(self, sku_key: str, as_of: date) -> Optional[InventorySnapshot]:
        k = self._resolve_key(sku_key)
        return self.inventory.get(k)

    def get_in_transit(self, sku_key: str, as_of: date) -> list[InTransitShipment]:
        k = self._resolve_key(sku_key)
        return list(self.shipments.get(k, []))

    def get_rule(self, sku_key: str) -> Optional[ReplenishmentRule]:
        k = self._resolve_key(sku_key)
        return self.rules.get(k)

    def get_draft_qty(self, idempotency_key: str) -> Optional[int]:
        return self.drafts.get(idempotency_key)

    def save_draft(self, decision: ReplenishmentDecision) -> None:
        if decision.status == "ok" and decision.calculation is not None and decision.idempotency_key:
            self.drafts[decision.idempotency_key] = decision.calculation.suggested_qty

    def list_suppliers(self, sku_key: str) -> list[Supplier]:
        # Match exact store-scoped key first, then base SKU (ERP quotes are SKU-level); NEVER fall back to demo SKU!
        if sku_key in self.suppliers:
            return list(self.suppliers[sku_key])
        base = self.extract_base_sku(sku_key)
        if base in self.suppliers:
            return list(self.suppliers[base])
        return []


def build_golden_cases() -> list[dict[str, Any]]:
    """All 8 golden regression cases from PDF Section 4.11 & ACC-012."""
    base_as_of = date(2026, 9, 16)
    base_sales = [SalesWindow(30, 300, 0, False)]
    base_inv = InventorySnapshot("store-A_T恤_白_M", on_hand=20, fba=10, reserved=5, unavailable=2)
    base_rule = ReplenishmentRule("store-A_T恤_白_M", 21, 7, 120, 12, Decimal("20"), budget=Decimal("50000"))

    return [
        {
            "case_id": "normal_tx_base",
            "title": "1. 正常基线（净缺口 230 → 建议 240）",
            "expected_status": "ok",
            "expected_suggested_qty": 240,
            "expected_stop_reason": None,
            "sku_key": "store-A_T恤_白_M",
            "as_of": base_as_of,
            "sales": base_sales,
            "inventory": base_inv,
            "shipments": [
                InTransitShipment("F01", "store-A_T恤_白_M", 20, date(2026, 9, 20), True),
                InTransitShipment("F02", "store-A_T恤_白_M", 40, date(2026, 10, 10), True),
            ],
            "rule": base_rule,
        },
        {
            "case_id": "duplicate_shipment",
            "title": "2. 重复在途（F01 同步两次，仅计 20 件而非 40 件）",
            "expected_status": "ok",
            "expected_suggested_qty": 240,
            "expected_stop_reason": None,
            "sku_key": "store-A_T恤_白_M",
            "as_of": base_as_of,
            "sales": base_sales,
            "inventory": base_inv,
            "shipments": [
                InTransitShipment("F01", "store-A_T恤_白_M", 20, date(2026, 9, 20), True),
                InTransitShipment("F01", "store-A_T恤_白_M", 20, date(2026, 9, 20), True),
            ],
            "rule": base_rule,
        },
        {
            "case_id": "late_shipment",
            "title": "3. 晚到货件（10-10 > 目标 10-07，不抵扣）",
            "expected_status": "ok",
            "expected_suggested_qty": 252,  # 280 - 30 = 250 -> ceil(250/12)*12 = 252
            "expected_stop_reason": None,
            "sku_key": "store-A_T恤_白_M",
            "as_of": base_as_of,
            "sales": base_sales,
            "inventory": base_inv,
            "shipments": [
                InTransitShipment("F02", "store-A_T恤_白_M", 40, date(2026, 10, 10), True),
            ],
            "rule": base_rule,
        },
        {
            "case_id": "missing_sales",
            "title": "4. 销量缺失（停止，不臆猜）",
            "expected_status": "stop",
            "expected_suggested_qty": None,
            "expected_stop_reason": "missing_sales",
            "sku_key": "store-A_T恤_白_M",
            "as_of": base_as_of,
            "sales": [],
            "inventory": base_inv,
            "shipments": [],
            "rule": base_rule,
        },
        {
            "case_id": "negative_inventory",
            "title": "5. 负库存异常（on_hand = -20 → 停止）",
            "expected_status": "stop",
            "expected_suggested_qty": None,
            "expected_stop_reason": "negative_inventory",
            "sku_key": "store-A_T恤_白_M",
            "as_of": base_as_of,
            "sales": base_sales,
            "inventory": InventorySnapshot("store-A_T恤_白_M", on_hand=-20, fba=10),
            "shipments": [],
            "rule": base_rule,
        },
        {
            "case_id": "zero_carton",
            "title": "6. 箱规为 0（invalid_carton → 停止）",
            "expected_status": "stop",
            "expected_suggested_qty": None,
            "expected_stop_reason": "invalid_carton",
            "sku_key": "store-A_T恤_白_M",
            "as_of": base_as_of,
            "sales": base_sales,
            "inventory": base_inv,
            "shipments": [],
            "rule": ReplenishmentRule("store-A_T恤_白_M", 21, 7, 120, 0, Decimal("20")),
        },
        {
            "case_id": "budget_conflict",
            "title": "7. 货值超预算（4800 > 3000 → 停止，绝不擅自减量）",
            "expected_status": "stop",
            "expected_suggested_qty": 240,
            "expected_stop_reason": "budget_conflict",
            "sku_key": "store-A_T恤_白_M",
            "as_of": base_as_of,
            "sales": base_sales,
            "inventory": base_inv,
            "shipments": [InTransitShipment("F01", "store-A_T恤_白_M", 20, date(2026, 9, 20), True)],
            "rule": ReplenishmentRule("store-A_T恤_白_M", 21, 7, 120, 12, Decimal("20"), budget=Decimal("3000")),
        },
        {
            "case_id": "idempotency_conflict",
            "title": "8. 同幂等键换数量（已有草稿 180 ≠ 本次 240 → 停止）",
            "expected_status": "stop",
            "expected_suggested_qty": 240,
            "expected_stop_reason": "idempotency_conflict",
            "sku_key": "store-A_T恤_白_M",
            "as_of": base_as_of,
            "sales": base_sales,
            "inventory": base_inv,
            "shipments": [InTransitShipment("F01", "store-A_T恤_白_M", 20, date(2026, 9, 20), True)],
            "rule": base_rule,
            "existing_draft_qty": 180,
        },
    ]
