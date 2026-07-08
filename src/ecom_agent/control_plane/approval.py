"""Strict Approval State Machine (FR-032, Rule 9.2.5, ACC-026).

Valid transitions:
  DRAFT -> PENDING -> APPROVED -> EXECUTED
  DRAFT / PENDING -> REJECTED
Any skip (e.g. DRAFT -> EXECUTED, PENDING -> EXECUTED) raises InvalidApprovalTransition.
Any unauthorized approver raises UnauthorizedApproverError.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import threading
from typing import Optional
import uuid

from ecom_agent.control_plane.models import ApprovalState, ApprovalTicket


class InvalidApprovalTransition(Exception):
    """Raised when an illegal approval state jump is attempted."""


class UnauthorizedApproverError(Exception):
    """Raised when an actor not listed in required_approvers attempts to approve/reject."""


class ApprovalStateMachine:
    """In-memory authoritative approval ticket manager enforcing strict transitions."""

    def __init__(self) -> None:
        self._tickets: dict[str, ApprovalTicket] = {}
        self._lock = threading.RLock()

    def create_ticket(
        self,
        intent_id: str,
        action_type: str,
        object_ref: str,
        amount: Decimal,
        currency: str,
        required_approvers: list[str],
        auto_submit: bool = True,
    ) -> ApprovalTicket:
        with self._lock:
            approval_id = f"APR-{uuid.uuid4().hex[:8].upper()}"
            ticket = ApprovalTicket(
                approval_id=approval_id,
                intent_id=intent_id,
                action_type=action_type,
                object_ref=object_ref,
                amount=amount,
                currency=currency,
                required_approvers=list(required_approvers),
                state=ApprovalState.DRAFT,
            )
            self._record(ticket, "create", "system", "创建审批草稿")
            self._tickets[approval_id] = ticket
            if auto_submit:
                self.submit(approval_id, actor="system")
            return ticket

    def get(self, approval_id: str) -> ApprovalTicket:
        with self._lock:
            if approval_id not in self._tickets:
                raise KeyError(f"审批单不存在: {approval_id}")
            return self._tickets[approval_id]

    def list_tickets(self, state: Optional[str] = None) -> list[ApprovalTicket]:
        with self._lock:
            tickets = list(self._tickets.values())
            if state:
                tickets = [t for t in tickets if t.state.value == state]
            return list(reversed(tickets))

    def submit(self, approval_id: str, actor: str = "system") -> ApprovalTicket:
        with self._lock:
            ticket = self.get(approval_id)
            if ticket.state != ApprovalState.DRAFT:
                raise InvalidApprovalTransition(
                    f"非法状态迁移：仅 DRAFT 可提交审批，当前状态为 {ticket.state.value}"
                )
            ticket.state = ApprovalState.PENDING
            self._record(ticket, "submit", actor, "提交至待审批队列")
            return ticket

    def approve(
        self,
        approval_id: str,
        approver: str,
        comment: str = "",
        is_admin: bool = False,
    ) -> ApprovalTicket:
        with self._lock:
            ticket = self.get(approval_id)
            if ticket.state != ApprovalState.PENDING:
                raise InvalidApprovalTransition(
                    f"非法状态迁移：仅 PENDING 状态可批准，当前状态为 {ticket.state.value}"
                )
            if is_admin:
                for req in list(ticket.required_approvers):
                    if req not in ticket.approved_by:
                        ticket.approved_by.append(req)
                self._record(ticket, "approve", approver or "超级管理员", comment or f"{approver or '超级管理员'}（管理员权限）已直接批准")
                ticket.state = ApprovalState.APPROVED
                self._record(ticket, "all_approved", "system", "管理员终审通过")
                return ticket
            if approver not in ticket.required_approvers:
                raise UnauthorizedApproverError(
                    f"越权审批人：{approver!r} 不在允许审批链 {ticket.required_approvers} 中"
                )
            if approver not in ticket.approved_by:
                ticket.approved_by.append(approver)
            self._record(ticket, "approve", approver, comment or f"{approver} 已同意")

            if all(req in ticket.approved_by for req in ticket.required_approvers):
                ticket.state = ApprovalState.APPROVED
                self._record(ticket, "all_approved", "system", "全部必需审批人已签署通过")
            return ticket

    def approve_all(self, approval_id: str, comment: str = "批量会签通过") -> ApprovalTicket:
        """Convenience helper for multi-level demo approval by all required approvers in sequence."""
        with self._lock:
            ticket = self.get(approval_id)
            for req in list(ticket.required_approvers):
                if req not in ticket.approved_by and ticket.state == ApprovalState.PENDING:
                    self.approve(approval_id, req, comment=comment)
            return ticket

    def reject(
        self,
        approval_id: str,
        approver: str,
        reason: str = "",
        is_admin: bool = False,
    ) -> ApprovalTicket:
        with self._lock:
            ticket = self.get(approval_id)
            if ticket.state not in {ApprovalState.DRAFT, ApprovalState.PENDING}:
                raise InvalidApprovalTransition(
                    f"非法状态迁移：仅 DRAFT/PENDING 状态可驳回，当前状态为 {ticket.state.value}"
                )
            if not is_admin and ticket.required_approvers and approver not in ticket.required_approvers:
                raise UnauthorizedApproverError(
                    f"越权审批人：{approver!r} 不在允许审批链 {ticket.required_approvers} 中"
                )
            ticket.state = ApprovalState.REJECTED
            ticket.rejected_by = approver
            ticket.rejection_reason = reason or "审批驳回"
            self._record(ticket, "reject", approver, ticket.rejection_reason)
            return ticket

    def mark_executed(self, approval_id: str, actor: str = "system") -> ApprovalTicket:
        with self._lock:
            ticket = self.get(approval_id)
            if ticket.state != ApprovalState.APPROVED:
                raise InvalidApprovalTransition(
                    f"非法状态迁移：禁止跳步执行！仅 APPROVED 可进入 EXECUTED，当前状态为 {ticket.state.value}"
                )
            ticket.state = ApprovalState.EXECUTED
            self._record(ticket, "execute", actor, "已执行落账")
            return ticket

    @staticmethod
    def _record(ticket: ApprovalTicket, event: str, actor: str, note: str) -> None:
        ticket.history.append(
            {
                "event": event,
                "actor": actor,
                "state": ticket.state.value,
                "note": note,
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )
