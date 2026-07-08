"""Policy Decision Point implementing the 3x3 Autonomy Matrix (FR-031, FR-038, Rule 9.2.6)."""

from __future__ import annotations

from ecom_agent.control_plane.models import (
    ActionIntent,
    AutonomyLevel,
    DecisionOutcome,
    PolicyDecision,
    PolicyVersion,
    RiskLevel,
)

PAYMENT_ACTIONS = {"payment", "pay", "execute_payment", "wire_payment", "refund_payout"}
AD_MUTATION_ACTIONS = {"update_ad_bid", "update_ad_budget", "add_negative_keyword", "mutate_ads"}

SINGLE_APPROVERS = ["采购经理"]
MULTI_APPROVERS = ["采购经理", "财务", "负责人"]
AD_APPROVERS = ["广告负责人", "运营经理"]


class PolicyDecisionPoint:
    """Deterministic Policy Engine: Payment ALWAYS deny, Read ALWAYS auto, Write via matrix."""

    MATRIX: dict[tuple[AutonomyLevel, RiskLevel], DecisionOutcome] = {
        # 辅助（只读）
        (AutonomyLevel.ASSIST, RiskLevel.LOW): DecisionOutcome.DENY,
        (AutonomyLevel.ASSIST, RiskLevel.MEDIUM): DecisionOutcome.DENY,
        (AutonomyLevel.ASSIST, RiskLevel.HIGH): DecisionOutcome.DENY,
        # 半自动
        (AutonomyLevel.SEMI_AUTO, RiskLevel.LOW): DecisionOutcome.APPROVAL,
        (AutonomyLevel.SEMI_AUTO, RiskLevel.MEDIUM): DecisionOutcome.APPROVAL,
        (AutonomyLevel.SEMI_AUTO, RiskLevel.HIGH): DecisionOutcome.MULTI_APPROVAL,
        # 自治
        (AutonomyLevel.AUTO, RiskLevel.LOW): DecisionOutcome.AUTO,
        (AutonomyLevel.AUTO, RiskLevel.MEDIUM): DecisionOutcome.APPROVAL,
        (AutonomyLevel.AUTO, RiskLevel.HIGH): DecisionOutcome.MULTI_APPROVAL,
    }

    def decide(
        self,
        intent: ActionIntent,
        risk_level: RiskLevel,
        policy: PolicyVersion,
        autonomy: AutonomyLevel,
    ) -> PolicyDecision:
        action_lower = intent.action_type.lower()

        # Hard Safety Boundary 1: Payment is ALWAYS denied
        if action_lower in PAYMENT_ACTIONS:
            return PolicyDecision(
                intent_id=intent.intent_id,
                risk_level=RiskLevel.HIGH,
                outcome=DecisionOutcome.DENY,
                required_approvers=[],
                policy_version=policy.version,
                autonomy_level=autonomy,
                reason="安全底线：付款动作永久拒绝（deny），必须由财务人工在外部资金系统执行。",
            )

        # Hard Safety Boundary 2: Read-only actions always auto
        if intent.is_read_only or action_lower.startswith("read_") or action_lower.startswith("query_"):
            return PolicyDecision(
                intent_id=intent.intent_id,
                risk_level=RiskLevel.LOW,
                outcome=DecisionOutcome.AUTO,
                required_approvers=[],
                policy_version=policy.version,
                autonomy_level=autonomy,
                reason="只读查询操作自动放行。",
            )

        # Hard Safety Boundary 3: Direct ad mutations blocked from auto execution (ADS-003)
        if action_lower in AD_MUTATION_ACTIONS:
            return PolicyDecision(
                intent_id=intent.intent_id,
                risk_level=RiskLevel.MEDIUM if risk_level == RiskLevel.LOW else risk_level,
                outcome=DecisionOutcome.DENY if autonomy == AutonomyLevel.ASSIST else DecisionOutcome.APPROVAL,
                required_approvers=AD_APPROVERS if autonomy != AutonomyLevel.ASSIST else [],
                policy_version=policy.version,
                autonomy_level=autonomy,
                reason="广告竞价、预算及否定词变更须经人工审批后方可执行。",
            )

        outcome = self.MATRIX[(autonomy, risk_level)]

        # FR-027: Irreversible actions cannot skip approval if explicitly flagged
        if (
            not intent.reversibility
            and outcome == DecisionOutcome.AUTO
            and intent.metadata.get("enforce_irreversible_approval", False)
        ):
            outcome = DecisionOutcome.APPROVAL

        if outcome == DecisionOutcome.APPROVAL:
            approvers = list(SINGLE_APPROVERS)
            reason = f"策略 {policy.version} ({autonomy.value}) + 风险 {risk_level.value} → 需单级审批（采购经理）。"
        elif outcome == DecisionOutcome.MULTI_APPROVAL:
            approvers = list(MULTI_APPROVERS)
            reason = f"策略 {policy.version} ({autonomy.value}) + 风险 {risk_level.value} → 需多级会签（采购经理 + 财务 + 负责人）。"
        elif outcome == DecisionOutcome.DENY:
            approvers = []
            reason = f"当前处于辅助模式（assist），禁止一切写操作执行。"
        else:
            approvers = []
            reason = f"策略 {policy.version} ({autonomy.value}) + 低风险 → 允许自动执行。"

        return PolicyDecision(
            intent_id=intent.intent_id,
            risk_level=risk_level,
            outcome=outcome,
            required_approvers=approvers,
            policy_version=policy.version,
            autonomy_level=autonomy,
            reason=reason,
        )
