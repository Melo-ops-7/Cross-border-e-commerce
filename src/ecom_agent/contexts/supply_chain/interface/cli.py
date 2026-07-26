"""CLI runner for Supply Chain 8 Golden Cases & End-to-End Approval Workflow."""

from __future__ import annotations

from datetime import date

from ecom_agent.contexts.supply_chain.application.orchestrator import SupplyChainOrchestrator
from ecom_agent.contexts.supply_chain.domain.models import UserRole


def main() -> None:
    orch = SupplyChainOrchestrator()
    print("=== 供应链计划 Agent · 8 类金样回归测试 ===")
    suite = orch.run_golden_suite()
    for item in suite["cases"]:
        mark = "PASS" if item["passed"] else "FAIL"
        print(f" [{mark}] {item['title']} -> status={item['actual_status']}, qty={item['actual_qty']}, stop={item['actual_stop_reason']}")
    print(f"\n总计: {suite['passed']}/{suite['total']} 通过\n")

    print("=== 端到端闭环演示（含检查点审批与续跑）===")
    run = orch.run_workflow("store-A_T恤_白_M", date(2026, 9, 16), "cli-demo-1", role=UserRole.PLANNER)
    print(f"1) 发起运行 {run.run_id}: status={run.status}, PO={run.purchase_order.po_id if run.purchase_order else None}")
    if run.purchase_order and run.purchase_order.approval_id:
        orch.control_plane.approvals.approve_all(run.purchase_order.approval_id)
        resumed = orch.resume_workflow(run.run_id, as_of=date(2026, 9, 16), role=UserRole.PLANNER)
        print(f"2) 审批通过并续跑: status={resumed.status}, ERP PO={resumed.purchase_order.erp_receipt.po_number if resumed.purchase_order and resumed.purchase_order.erp_receipt else None}, ETA={resumed.arrival.eta if resumed.arrival else None}")
        print(f"3) 解释输出: {resumed.explanation}")


if __name__ == "__main__":
    main()
