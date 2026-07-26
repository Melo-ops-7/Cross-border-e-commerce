"""Domain entities, value objects, and RBAC rules for Supply Chain Planning (FR-019 ~ FR-041)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any, Optional


class UserRole(str, Enum):
    PLANNER = "planner"  # run + resume
    BUYER = "buyer"      # run only
    VIEWER = "viewer"    # read-only


class PermissionDenied(Exception):
    """Raised when an actor lacks RBAC permission for a supply-chain action (ACC-017)."""


def assert_permission(role: UserRole | str, operation: str) -> None:
    """FR-036: Strict RBAC guard (planner: run+resume, buyer: run, viewer: read)."""
    resolved = UserRole(role) if isinstance(role, str) else role
    allowed: dict[UserRole, set[str]] = {
        UserRole.PLANNER: {"read", "run", "resume"},
        UserRole.BUYER: {"read", "run"},
        UserRole.VIEWER: {"read"},
    }
    if operation not in allowed[resolved]:
        raise PermissionDenied(
            f"权限不足（PermissionDenied）：角色 {resolved.value!r} 无权执行 {operation!r} 操作。"
        )


@dataclass(frozen=True)
class SalesWindow:
    window_days: int
    qty_sold: int
    qty_cancelled: int = 0
    is_promo: bool = False

    @property
    def net_qty(self) -> int:
        return max(0, self.qty_sold - self.qty_cancelled)


@dataclass(frozen=True)
class InventorySnapshot:
    """Snapshot separating sellable stock from reserved & unavailable (refactored from aiku stock ledger)."""

    sku_key: str
    on_hand: int
    fba: int
    reserved: int = 0
    unavailable: int = 0
    snapshot_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "sku_key": self.sku_key,
            "on_hand": self.on_hand,
            "fba": self.fba,
            "reserved": self.reserved,
            "unavailable": self.unavailable,
            "snapshot_at": self.snapshot_at,
        }


@dataclass(frozen=True)
class InTransitShipment:
    shipment_id: str
    sku_key: str
    qty: int
    eta_available: date
    confirmed: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "shipment_id": self.shipment_id,
            "sku_key": self.sku_key,
            "qty": self.qty,
            "eta_available": self.eta_available.isoformat(),
            "confirmed": self.confirmed,
        }


@dataclass(frozen=True)
class ReplenishmentRule:
    sku_key: str
    lead_time_days: int
    safety_days: int
    moq: int
    carton: int
    unit_cost: Decimal
    budget: Optional[Decimal] = None
    season_end: Optional[date] = None
    allow_unlimited_budget: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "sku_key": self.sku_key,
            "lead_time_days": self.lead_time_days,
            "safety_days": self.safety_days,
            "moq": self.moq,
            "carton": self.carton,
            "unit_cost": float(self.unit_cost),
            "budget": float(self.budget) if self.budget is not None else None,
            "season_end": self.season_end.isoformat() if self.season_end else None,
            "allow_unlimited_budget": self.allow_unlimited_budget,
        }


@dataclass(frozen=True)
class ReplenishmentCalculation:
    daily_avg: Decimal
    target_arrival_date: date
    target_qty: Decimal
    effective_in_transit: int
    ignored_shipments: list[dict[str, Any]]
    net_gap: Decimal
    suggested_qty: int
    cargo_value_cny: Decimal

    def to_dict(self) -> dict[str, Any]:
        return {
            "daily_avg": float(self.daily_avg),
            "target_arrival_date": self.target_arrival_date.isoformat(),
            "target_qty": float(self.target_qty),
            "effective_in_transit": self.effective_in_transit,
            "ignored_shipments": list(self.ignored_shipments),
            "net_gap": float(self.net_gap),
            "suggested_qty": self.suggested_qty,
            "cargo_value_cny": float(self.cargo_value_cny),
        }


@dataclass(frozen=True)
class ReplenishmentDecision:
    sku_key: str
    as_of: date
    idempotency_key: str
    status: str  # ok | stop
    stop_reason: Optional[str] = None
    stop_message: str = ""
    approval_route: Optional[str] = None  # auto | approval | multi_approval
    calculation: Optional[ReplenishmentCalculation] = None
    inventory_facts: Optional[InventorySnapshot] = None
    rule: Optional[ReplenishmentRule] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "sku_key": self.sku_key,
            "as_of": self.as_of.isoformat(),
            "idempotency_key": self.idempotency_key,
            "outcome": {
                "status": self.status,
                "stop_reason": self.stop_reason,
                "stop_message": self.stop_message,
                "approval_route": self.approval_route,
            },
            "calculation": self.calculation.to_dict() if self.calculation else None,
            "inventory_facts": self.inventory_facts.to_dict() if self.inventory_facts else None,
            "rule": self.rule.to_dict() if self.rule else None,
        }


@dataclass(frozen=True)
class Supplier:
    supplier_id: str
    name: str
    price: Decimal
    lead_time_days: int
    moq: int
    compliance: str = "ok"  # ok | expired | blacklisted | pending
    quality_note: str = ""  # Non-empty note drops quality score from 100 -> 60

    def to_dict(self) -> dict[str, Any]:
        return {
            "supplier_id": self.supplier_id,
            "name": self.name,
            "price": float(self.price),
            "lead_time_days": self.lead_time_days,
            "moq": self.moq,
            "compliance": self.compliance,
            "quality_note": self.quality_note,
        }


@dataclass(frozen=True)
class SupplierScore:
    supplier: Supplier
    price_score: float
    lead_time_score: float
    quality_score: float
    moq_score: float
    total_score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "supplier_id": self.supplier.supplier_id,
            "name": self.supplier.name,
            "price": float(self.supplier.price),
            "lead_time_days": self.supplier.lead_time_days,
            "moq": self.supplier.moq,
            "quality_note": self.supplier.quality_note,
            "price_score": self.price_score,
            "lead_time_score": self.lead_time_score,
            "quality_score": self.quality_score,
            "moq_score": self.moq_score,
            "total_score": self.total_score,
        }


@dataclass(frozen=True)
class ProcurementPlan:
    sku_key: str
    required_qty: int
    status: str  # ok | stop
    recommended_supplier: Optional[Supplier] = None
    ranked_suppliers: list[SupplierScore] = field(default_factory=list)
    excluded_suppliers: list[dict[str, Any]] = field(default_factory=list)
    recommendation_reason: str = ""
    stop_reason: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "sku_key": self.sku_key,
            "required_qty": self.required_qty,
            "status": self.status,
            "stop_reason": self.stop_reason,
            "recommended_supplier": self.recommended_supplier.to_dict() if self.recommended_supplier else None,
            "ranked_suppliers": [r.to_dict() for r in self.ranked_suppliers],
            "excluded_suppliers": list(self.excluded_suppliers),
            "recommendation_reason": self.recommendation_reason,
        }


@dataclass(frozen=True)
class ERPReceipt:
    po_number: Optional[str]
    status: str  # confirmed | rejected
    message: str
    idempotent_replay: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "po_number": self.po_number,
            "status": self.status,
            "message": self.message,
            "idempotent_replay": self.idempotent_replay,
        }


@dataclass
class PurchaseOrder:
    po_id: str
    sku_key: str
    supplier_id: str
    qty: int
    unit_price: Decimal
    total: Decimal
    idempotency_key: str
    status: str  # pending_approval | confirmed | rejected | failed | denied
    approval_id: Optional[str] = None
    erp_receipt: Optional[ERPReceipt] = None
    order_date: Optional[date] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "po_id": self.po_id,
            "sku_key": self.sku_key,
            "supplier_id": self.supplier_id,
            "qty": self.qty,
            "unit_price": float(self.unit_price),
            "total": float(self.total),
            "idempotency_key": self.idempotency_key,
            "status": self.status,
            "approval_id": self.approval_id,
            "erp_receipt": self.erp_receipt.to_dict() if self.erp_receipt else None,
            "order_date": self.order_date.isoformat() if self.order_date else None,
        }


@dataclass(frozen=True)
class ArrivalTracking:
    po_number: str
    sku_key: str
    supplier_id: str
    order_date: date
    lead_time_days: int
    eta: date
    as_of: date
    status: str  # scheduled | arrived

    def to_dict(self) -> dict[str, Any]:
        return {
            "po_number": self.po_number,
            "sku_key": self.sku_key,
            "supplier_id": self.supplier_id,
            "order_date": self.order_date.isoformat(),
            "lead_time_days": self.lead_time_days,
            "eta": self.eta.isoformat(),
            "as_of": self.as_of.isoformat(),
            "status": self.status,
        }


@dataclass
class SupplyChainRun:
    run_id: str
    sku_key: str
    as_of: date
    idempotency_key: str
    actor_role: str
    status: str  # COMPLETED | PENDING_APPROVAL | STOPPED | REJECTED | FAILED
    checkpoint_stage: str
    replenishment: Optional[ReplenishmentDecision] = None
    procurement: Optional[ProcurementPlan] = None
    purchase_order: Optional[PurchaseOrder] = None
    arrival: Optional[ArrivalTracking] = None
    stop_reason: Optional[str] = None
    explanation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "sku_key": self.sku_key,
            "as_of": self.as_of.isoformat(),
            "idempotency_key": self.idempotency_key,
            "actor_role": self.actor_role,
            "status": self.status,
            "checkpoint_stage": self.checkpoint_stage,
            "stop_reason": self.stop_reason,
            "replenishment": self.replenishment.to_dict() if self.replenishment else None,
            "procurement": self.procurement.to_dict() if self.procurement else None,
            "purchase_order": self.purchase_order.to_dict() if self.purchase_order else None,
            "arrival": self.arrival.to_dict() if self.arrival else None,
            "explanation": self.explanation,
        }
