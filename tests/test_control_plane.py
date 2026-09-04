"""Tests for Enterprise Control Plane: Risk, Autonomy Matrix, Policy Versions, Approval State Machine & Audit (ACC-018, ACC-019, ACC-026)."""

from decimal import Decimal
import pytest

from ecom_agent.control_plane import (
    ActionIntent,
    ApprovalState,
    AutonomyLevel,
    ControlPlane,
    DecisionOutcome,
    InvalidApprovalTransition,
    RiskLevel,
    UnauthorizedApproverError,
)


def test_payment_always_denied_and_read_always_auto():
    cp = ControlPlane(autonomy_level=AutonomyLevel.AUTO)
    pay = cp.route(ActionIntent(action_type="payment", object_ref="INV-1", amount=Decimal("10")))
    assert pay.outcome == DecisionOutcome.DENY

    read = cp.route(ActionIntent(action_type="read_inventory", object_ref="SKU-1", amount=Decimal("999999"), is_read_only=True))
    assert read.outcome == DecisionOutcome.AUTO


def test_autonomy_matrix_3x3():
    cp = ControlPlane()
    # Assist: always deny write
    for amt in (Decimal("1000"), Decimal("50000"), Decimal("600000")):
        d = cp.route(ActionIntent(action_type="create_purchase_order", object_ref="S", amount=amt), autonomy_override=AutonomyLevel.ASSIST)
        assert d.outcome == DecisionOutcome.DENY

    # Semi-auto: LOW->approval, MEDIUM->approval, HIGH->multi_approval
    assert cp.route(ActionIntent(action_type="create_purchase_order", object_ref="S", amount=Decimal("4800")), autonomy_override=AutonomyLevel.SEMI_AUTO).outcome == DecisionOutcome.APPROVAL
    assert cp.route(ActionIntent(action_type="create_purchase_order", object_ref="S", amount=Decimal("50000")), autonomy_override=AutonomyLevel.SEMI_AUTO).outcome == DecisionOutcome.APPROVAL
    d_hi = cp.route(ActionIntent(action_type="create_purchase_order", object_ref="S", amount=Decimal("600000")), autonomy_override=AutonomyLevel.SEMI_AUTO)
    assert d_hi.outcome == DecisionOutcome.MULTI_APPROVAL
    assert d_hi.required_approvers == ["采购经理", "财务", "负责人"]

    # Auto: LOW->auto, MEDIUM->approval, HIGH->multi_approval
    assert cp.route(ActionIntent(action_type="create_purchase_order", object_ref="S", amount=Decimal("4800")), autonomy_override=AutonomyLevel.AUTO).outcome == DecisionOutcome.AUTO


def test_policy_version_cross_recompute_and_rollback():
    """ACC-018: Same amount 4800 is LOW in v1 (<10000) and MEDIUM in v2 (<1000)."""
    cp = ControlPlane(autonomy_level=AutonomyLevel.AUTO)
    comparisons = cp.compare_across_versions(4800, "create_purchase_order", autonomy=AutonomyLevel.AUTO)
    by_ver = {c["policy_version"]: c for c in comparisons}
    assert by_ver["v1"]["risk_level"] == RiskLevel.LOW.value
    assert by_ver["v1"]["outcome"] == DecisionOutcome.AUTO.value
    assert by_ver["v2"]["risk_level"] == RiskLevel.MEDIUM.value
    assert by_ver["v2"]["outcome"] == DecisionOutcome.APPROVAL.value

    cp.policy_registry.activate("v2")
    assert cp.policy_registry.active.version == "v2"
    cp.policy_registry.rollback()
    assert cp.policy_registry.active.version == "v1"


def test_approval_state_machine_blocks_illegal_jump_and_unauthorized_approver():
    """ACC-026: Skipping PENDING -> EXECUTED or using wrong approver raises error."""
    cp = ControlPlane(autonomy_level=AutonomyLevel.SEMI_AUTO)
    dec = cp.route(ActionIntent(action_type="create_purchase_order", object_ref="SKU-1", amount=Decimal("50000")))
    assert dec.approval_id is not None

    with pytest.raises(InvalidApprovalTransition):
        cp.approvals.mark_executed(dec.approval_id)

    with pytest.raises(UnauthorizedApproverError):
        cp.approvals.approve(dec.approval_id, approver="实习生")

    ticket = cp.approvals.approve(dec.approval_id, approver="采购经理")
    assert ticket.state == ApprovalState.APPROVED
    executed = cp.approvals.mark_executed(dec.approval_id)
    assert executed.state == ApprovalState.EXECUTED


def test_audit_dashboard_multidim_filtering():
    """ACC-019: Multi-dimensional filtering & aggregation over ActionLedger."""
    cp = ControlPlane(autonomy_level=AutonomyLevel.AUTO)
    cp.route(ActionIntent(action_type="create_purchase_order", object_ref="SKU-A", amount=Decimal("4800")))
    cp.route(ActionIntent(action_type="payment", object_ref="INV-9", amount=Decimal("100")))
    dash = cp.audit.query(outcome="deny")
    assert dash["total"] == 1
    assert dash["counts_by_outcome"]["deny"] == 1
    assert dash["records"][0]["policy_version"] == "v1"
