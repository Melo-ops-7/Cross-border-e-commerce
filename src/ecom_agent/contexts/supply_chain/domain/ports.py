"""Domain ports (Dependency Inversion Interfaces, SRS Section 15.1.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional, Protocol

from ecom_agent.contexts.supply_chain.domain.models import (
    ERPReceipt,
    InTransitShipment,
    InventorySnapshot,
    ReplenishmentDecision,
    ReplenishmentRule,
    SalesWindow,
    Supplier,
)


class SalesRepository(Protocol):
    def get_sales_windows(self, sku_key: str, as_of: date) -> list[SalesWindow]: ...


class InventoryRepository(Protocol):
    def get_inventory(self, sku_key: str, as_of: date) -> Optional[InventorySnapshot]: ...


class InTransitRepository(Protocol):
    def get_in_transit(self, sku_key: str, as_of: date) -> list[InTransitShipment]: ...


class RuleRepository(Protocol):
    def get_rule(self, sku_key: str) -> Optional[ReplenishmentRule]: ...


class DraftRepository(Protocol):
    def get_draft_qty(self, idempotency_key: str) -> Optional[int]: ...
    def save_draft(self, decision: ReplenishmentDecision) -> None: ...


class SupplierRepository(Protocol):
    def list_suppliers(self, sku_key: str) -> list[Supplier]: ...


class ERPPort(Protocol):
    def create_purchase_order(
        self,
        sku_key: str,
        supplier_id: str,
        qty: int,
        unit_price: Decimal,
        idempotency_key: str,
    ) -> ERPReceipt: ...
