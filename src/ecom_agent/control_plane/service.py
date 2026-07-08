"""Unified ControlPlane Application Service."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional
import uuid

from ecom_agent.control_plane.approval import ApprovalStateMachine
from ecom_agent.control_plane.ledger import ActionLedger, AuditDashboard
from ecom_agent.control_plane.models import (
    ActionIntent,
    ActionRecord,
    AutonomyLevel,
    DecisionOutcome,
    PolicyDecision,
    PolicyVersion,
)
from ecom_agent.control_plane.policy import PolicyDecisionPoint
from ecom_agent.control_plane.risk import PolicyVersionRegistry, RiskAssessor
from ecom_agent.shared.money import to_decimal


class ControlPlane:
    """Single write-operation governance gateway shared by all 5 Agents."""

    def __init__(self, autonomy_level: AutonomyLevel = AutonomyLevel.SEMI_AUTO) -> None:
        self.autonomy_level: AutonomyLevel = autonomy_level
        self.policy_registry = PolicyVersionRegistry()
        self.risk_assessor = RiskAssessor(self.policy_registry)
        self.pdp = PolicyDecisionPoint()
        self.approvals = ApprovalStateMachine()
        self.ledger = ActionLedger()
        self.audit = AuditDashboard(self.ledger)

    def set_autonomy(self, level: AutonomyLevel | str) -> AutonomyLevel:
        self.autonomy_level = AutonomyLevel(level) if isinstance(level, str) else level
        return self.autonomy_level

    def route(
        self,
        intent: ActionIntent,
        autonomy_override: Optional[AutonomyLevel] = None,
        policy_version: Optional[str] = None,
        create_approval_ticket: bool = True,
    ) -> PolicyDecision:
        autonomy = autonomy_override or self.autonomy_level
        risk_level, policy = self.risk_assessor.assess(
            amount=intent.amount,
            action_type=intent.action_type,
            policy_version=policy_version,
        )
        decision = self.pdp.decide(intent, risk_level, policy, autonomy)

        approval_id: Optional[str] = None
        if create_approval_ticket and decision.outcome in {
            DecisionOutcome.APPROVAL,
            DecisionOutcome.MULTI_APPROVAL,
        }:
            ticket = self.approvals.create_ticket(
                intent_id=intent.intent_id,
                action_type=intent.action_type,
                object_ref=intent.object_ref,
                amount=intent.amount,
                currency=intent.currency,
                required_approvers=decision.required_approvers,
                auto_submit=True,
            )
            approval_id = ticket.approval_id
            decision = PolicyDecision(
                intent_id=decision.intent_id,
                risk_level=decision.risk_level,
                outcome=decision.outcome,
                required_approvers=decision.required_approvers,
                policy_version=decision.policy_version,
                autonomy_level=decision.autonomy_level,
                reason=decision.reason,
                approval_id=approval_id,
            )

        self.ledger.append(
            ActionRecord(
                record_id=f"REC-{uuid.uuid4().hex[:8].upper()}",
                action_type=intent.action_type,
                object_ref=intent.object_ref,
                amount=intent.amount,
                currency=intent.currency,
                risk_level=decision.risk_level,
                outcome=decision.outcome,
                approval_id=approval_id,
                idempotency_key=intent.idempotency_key,
                policy_version=decision.policy_version,
                autonomy_level=decision.autonomy_level,
                actor=intent.actor,
                source_module=intent.source_module,
                reason=decision.reason,
            )
        )
        return decision

    def compare_across_versions(
        self,
        amount: Decimal | int | float | str,
        action_type: str = "create_purchase_order",
        autonomy: Optional[AutonomyLevel] = None,
    ) -> list[dict[str, Any]]:
        """Recompute risk & outcome for the same amount across all registered policy versions (ACC-018)."""
        dec_amount = to_decimal(amount)
        target_autonomy = autonomy or self.autonomy_level
        results: list[dict[str, Any]] = []
        for item in self.policy_registry.list_versions():
            ver = str(item["version"])
            risk_level, policy = self.risk_assessor.assess(dec_amount, action_type, policy_version=ver)
            intent = ActionIntent(action_type=action_type, object_ref="recompute-preview", amount=dec_amount)
            decision = self.pdp.decide(intent, risk_level, policy, target_autonomy)
            results.append(
                {
                    "policy_version": ver,
                    "is_active": item["is_active"],
                    "low_max": item["low_max"],
                    "medium_max": item["medium_max"],
                    "risk_level": risk_level.value,
                    "outcome": decision.outcome.value,
                    "required_approvers": decision.required_approvers,
                }
            )
        return results

    def register_policy_version(
        self,
        version: str,
        low_max: Decimal | float | int,
        medium_max: Decimal | float | int,
        description: str = "",
        activate: bool = True,
    ) -> PolicyVersion:
        return self.policy_registry.register(
            PolicyVersion(
                version=version,
                low_max=to_decimal(low_max),
                medium_max=to_decimal(medium_max),
                description=description,
            ),
            activate=activate,
        )
