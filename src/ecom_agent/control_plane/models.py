"""Domain models for the Enterprise Control Plane."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Optional
import uuid


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AutonomyLevel(str, Enum):
    ASSIST = "assist"        # Level 0: 辅助（只读，所有写操作 deny）
    SEMI_AUTO = "semi_auto"  # Level 1: 半自动（LOW/MEDIUM -> approval, HIGH -> multi_approval）
    AUTO = "auto"            # Level 2: 自治（LOW -> auto, MEDIUM -> approval, HIGH -> multi_approval）


class DecisionOutcome(str, Enum):
    AUTO = "auto"
    APPROVAL = "approval"
    MULTI_APPROVAL = "multi_approval"
    DENY = "deny"


class ApprovalState(str, Enum):
    DRAFT = "DRAFT"
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    EXECUTED = "EXECUTED"
    REJECTED = "REJECTED"


@dataclass(frozen=True)
class PolicyVersion:
    """Versioned risk thresholds supporting rollback & historical recomputation (FR-039)."""

    version: str
    low_max: Decimal          # amount < low_max -> LOW
    medium_max: Decimal       # low_max <= amount <= medium_max -> MEDIUM; > medium_max -> HIGH
    description: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "low_max": float(self.low_max),
            "medium_max": float(self.medium_max),
            "description": self.description,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class ActionIntent:
    """Structured write/read intent submitted by any Agent."""

    action_type: str                 # e.g. create_purchase_order, read_inventory, payment, update_ad_bid
    object_ref: str                  # e.g. SKU / PO ID / Campaign ID
    amount: Decimal = Decimal("0")
    currency: str = "CNY"
    reversibility: bool = True
    is_read_only: bool = False
    idempotency_key: str = ""
    actor: str = "agent"
    source_module: str = "supply_chain"
    metadata: dict[str, Any] = field(default_factory=dict)
    intent_id: str = field(default_factory=lambda: f"INT-{uuid.uuid4().hex[:8].upper()}")


@dataclass(frozen=True)
class PolicyDecision:
    intent_id: str
    risk_level: RiskLevel
    outcome: DecisionOutcome
    required_approvers: list[str]
    policy_version: str
    autonomy_level: AutonomyLevel
    reason: str
    approval_id: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent_id": self.intent_id,
            "risk_level": self.risk_level.value,
            "outcome": self.outcome.value,
            "required_approvers": list(self.required_approvers),
            "policy_version": self.policy_version,
            "autonomy_level": self.autonomy_level.value,
            "reason": self.reason,
            "approval_id": self.approval_id,
        }


@dataclass
class ApprovalTicket:
    approval_id: str
    intent_id: str
    action_type: str
    object_ref: str
    amount: Decimal
    currency: str
    required_approvers: list[str]
    state: ApprovalState = ApprovalState.DRAFT
    approved_by: list[str] = field(default_factory=list)
    rejected_by: Optional[str] = None
    rejection_reason: str = ""
    history: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "approval_id": self.approval_id,
            "intent_id": self.intent_id,
            "action_type": self.action_type,
            "object_ref": self.object_ref,
            "amount": float(self.amount),
            "currency": self.currency,
            "required_approvers": list(self.required_approvers),
            "state": self.state.value,
            "approved_by": list(self.approved_by),
            "rejected_by": self.rejected_by,
            "rejection_reason": self.rejection_reason,
            "history": list(self.history),
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class ActionRecord:
    """Immutable audit ledger entry stamped with policy_version (FR-033)."""

    record_id: str
    action_type: str
    object_ref: str
    amount: Decimal
    currency: str
    risk_level: RiskLevel
    outcome: DecisionOutcome
    approval_id: Optional[str]
    idempotency_key: str
    policy_version: str
    autonomy_level: AutonomyLevel
    actor: str
    source_module: str
    reason: str
    created_at: Optional[str] = field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "action_type": self.action_type,
            "object_ref": self.object_ref,
            "amount": float(self.amount),
            "currency": self.currency,
            "risk_level": self.risk_level.value,
            "outcome": self.outcome.value,
            "approval_id": self.approval_id,
            "idempotency_key": self.idempotency_key,
            "policy_version": self.policy_version,
            "autonomy_level": self.autonomy_level.value,
            "actor": self.actor,
            "source_module": self.source_module,
            "reason": self.reason,
            "created_at": self.created_at,
        }
