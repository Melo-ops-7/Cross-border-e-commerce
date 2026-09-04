"""Tests for Module 2: Supply Chain Planning Agent (ACC-011 ~ ACC-017, ACC-024 ~ ACC-025)."""

from datetime import date
from decimal import Decimal
import pytest

from ecom_agent.contexts.supply_chain.application.orchestrator import SupplyChainOrchestrator
from ecom_agent.contexts.supply_chain.domain.models import PermissionDenied, UserRole


def test_primary_replenishment_and_tee_rd_s_golden_math():
    """ACC-011: store-A_T恤_白_M net_gap=230 -> suggested=240; TEE-RD-S net_gap=51 -> 72 -> 2808 CNY."""
    orch = SupplyChainOrchestrator()
    dec = orch.run_replenishment("store-A_T恤_白_M", date(2026, 9, 16), "t-main-1")
    assert dec.status == "ok"
    assert dec.calculation is not None
    assert dec.calculation.net_gap == Decimal("230.00")
    assert dec.calculation.suggested_qty == 240
    assert dec.calculation.cargo_value_cny == Decimal("4800.00")

    tee = orch.run_replenishment("TEE-RD-S", date(2026, 3, 31), "t-tee-1")
    assert tee.status == "ok"
    assert tee.calculation is not None
    assert tee.calculation.net_gap == Decimal("51.00")
    assert tee.calculation.suggested_qty == 72
    assert tee.calculation.cargo_value_cny == Decimal("2808.00")
    assert tee.approval_route == "auto"


def test_all_8_golden_cases_pass():
    """ACC-012 & ACC-024: All 8 golden cases (including 5 stop conditions) pass."""
    orch = SupplyChainOrchestrator()
    suite = orch.run_golden_suite()
    assert suite["total"] == 8
    assert suite["passed"] == 8
    assert suite["all_passed"] is True


def test_supplier_compliance_filter_and_sup_b_96_36():
    """ACC-013: SUP-C expired excluded; SUP-B wins with 96.36 despite higher price due to shorter lead time."""
    orch = SupplyChainOrchestrator()
    plan = orch.run_procurement_plan("store-A_T恤_白_M", 240)
    assert plan.status == "ok"
    assert plan.recommended_supplier is not None
    assert plan.recommended_supplier.supplier_id == "SUP-B"
    assert plan.ranked_suppliers[0].total_score == 96.36
    assert any(e["supplier_id"] == "SUP-C" for e in plan.excluded_suppliers)
    assert "降低缺货风险" in plan.recommendation_reason


def test_erp_authoritative_validation_and_idempotency():
    """ACC-015 & ACC-025: Unknown supplier rejected, qty<=0 rejected, same key replays PO-2026-0001."""
    orch = SupplyChainOrchestrator()
    bad_sup = orch.erp.create_purchase_order("SKU", "SUP-X", 240, Decimal("11"), "k-bad-1")
    assert bad_sup.status == "rejected"

    bad_qty = orch.erp.create_purchase_order("SKU", "SUP-B", -10, Decimal("11"), "k-bad-2")
    assert bad_qty.status == "rejected"

    r1 = orch.erp.create_purchase_order("SKU", "SUP-B", 240, Decimal("11"), "k-idem-1")
    r2 = orch.erp.create_purchase_order("SKU", "SUP-B", 240, Decimal("11"), "k-idem-1")
    assert r1.status == "confirmed"
    assert r1.po_number == "PO-2026-0001"
    assert r2.po_number == "PO-2026-0001"
    assert r2.idempotent_replay is True


def test_e2e_workflow_checkpoint_resume_arrival_and_rbac():
    """ACC-014, ACC-016, ACC-017: Checkpoint pause -> approve -> resume -> ERP PO -> arrival + RBAC."""
    orch = SupplyChainOrchestrator()

    # Viewer cannot run
    with pytest.raises(PermissionDenied):
        orch.run_workflow("store-A_T恤_白_M", date(2026, 9, 16), "wf-v", role=UserRole.VIEWER)

    # Buyer can run -> pauses at PENDING_APPROVAL
    run = orch.run_workflow("store-A_T恤_白_M", date(2026, 9, 16), "wf-1", role=UserRole.BUYER)
    assert run.status == "PENDING_APPROVAL"
    assert run.purchase_order is not None and run.purchase_order.approval_id is not None

    # Buyer CANNOT resume
    with pytest.raises(PermissionDenied):
        orch.resume_workflow(run.run_id, role=UserRole.BUYER)

    # Planner resumes before approval -> still PENDING_APPROVAL
    still_wait = orch.resume_workflow(run.run_id, role=UserRole.PLANNER)
    assert still_wait.status == "PENDING_APPROVAL"

    # Approve and planner resumes -> COMPLETED + ERP PO + ETA 2026-09-23
    orch.control_plane.approvals.approve_all(run.purchase_order.approval_id)
    done = orch.resume_workflow(run.run_id, as_of=date(2026, 9, 16), role=UserRole.PLANNER)
    assert done.status == "COMPLETED"
    assert done.purchase_order.erp_receipt.po_number == "PO-2026-0001"
    assert done.arrival is not None
    assert done.arrival.eta == date(2026, 9, 23)
    assert done.arrival.status == "scheduled"
