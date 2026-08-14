"""RMA Domain Models (refactored from OpenLinker ReturnRecord/ReturnLine) & Root Cause Analytics (FR-073 ~ FR-076)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Optional

from ecom_agent.shared.money import round_money, safe_ratio_pct


@dataclass
class RMALifecycleTimestamps:
    """OpenLinker-inspired independent timestamps instead of rigid single-track status."""

    opened_at: Optional[str] = None      # 申请
    authorized_at: Optional[str] = None  # 授权
    received_at: Optional[str] = None    # 收货
    inspected_at: Optional[str] = None   # 检验
    disposed_at: Optional[str] = None    # 处置
    declined_at: Optional[str] = None
    closed_at: Optional[str] = None

    def current_stage(self) -> str:
        if self.declined_at:
            return "已拒绝"
        if self.disposed_at or self.closed_at:
            return "处置"
        if self.inspected_at:
            return "检验"
        if self.received_at:
            return "收货"
        if self.authorized_at:
            return "授权"
        return "申请"

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.current_stage(),
            "opened_at": self.opened_at,
            "authorized_at": self.authorized_at,
            "received_at": self.received_at,
            "inspected_at": self.inspected_at,
            "disposed_at": self.disposed_at,
            "declined_at": self.declined_at,
            "closed_at": self.closed_at,
        }


@dataclass
class ReturnLine:
    """OpenLinker-refactored ReturnLine mapping strictly back to order line & inspection."""

    line_id: str
    resolved_order_line_id: str
    sku: str
    style: str
    size: str
    batch: str
    qty_requested: int
    qty_received: int = 0
    reason_label: str = ""
    review_text: str = ""
    inspection_result: str = ""  # sellable | defective | pending
    restock_action: str = "pending"  # restocked | scrapped | pending (strictly separate from refund!)

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_id": self.line_id,
            "resolved_order_line_id": self.resolved_order_line_id,
            "sku": self.sku,
            "style": self.style,
            "size": self.size,
            "batch": self.batch,
            "qty_requested": self.qty_requested,
            "qty_received": self.qty_received,
            "reason_label": self.reason_label,
            "review_text": self.review_text,
            "inspection_result": self.inspection_result,
            "restock_action": self.restock_action,
        }


@dataclass
class ReturnRecord:
    """OpenLinker-refactored ReturnRecord preserving raw marketplace status & separating refund vs restock."""

    rma_id: str
    order_no: str
    return_no: str
    site: str
    currency: str
    raw_status: str
    timestamps: RMALifecycleTimestamps
    lines: list[ReturnLine] = field(default_factory=list)
    refund_action: str = "not_issued"  # not_issued | pending_receipt | refunded
    refund_amount: Decimal = Decimal("0.00")
    ticket_closed: bool = False
    raw_payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rma_id": self.rma_id,
            "order_no": self.order_no,
            "return_no": self.return_no,
            "site": self.site,
            "currency": self.currency,
            "raw_status": self.raw_status,
            "lifecycle": self.timestamps.to_dict(),
            "refund_action": self.refund_action,
            "refund_amount": float(round_money(self.refund_amount)),
            "ticket_closed": self.ticket_closed,
            "lines": [ln.to_dict() for ln in self.lines],
        }


def compute_four_after_sales_numbers(records: list[ReturnRecord]) -> list[dict[str, Any]]:
    """FR-074: Distinguish 4 after-sales numbers, their source facts, and what they do NOT mean."""
    req_qty = sum(ln.qty_requested for r in records for ln in r.lines)
    rec_qty = sum(ln.qty_received for r in records for ln in r.lines)
    refund_total = round_money(sum((r.refund_amount for r in records), Decimal("0")))
    closed_tickets = sum(1 for r in records if r.ticket_closed)

    return [
        {
            "metric": "退货申请数（Return Requests）",
            "value": req_qty,
            "unit": "件",
            "source_fact": "客户提交的 RMA 申请行数量汇总",
            "does_not_mean": "不代表商品已寄回或仓库已实收",
        },
        {
            "metric": "实收退货件数（Received Returns）",
            "value": rec_qty,
            "unit": "件",
            "source_fact": "仓库实际签收扫描的退货件数",
            "does_not_mean": "不代表全部可再次上架销售（须看检验与处置结果）",
        },
        {
            "metric": "退款金额（Refund Amount）",
            "value": float(refund_total),
            "unit": "USD",
            "source_fact": "财务资金端实际发生的退款流水汇总",
            "does_not_mean": "不代表退货件数，也包含部分退款或仅退款不退货",
        },
        {
            "metric": "关闭工单数（Closed Tickets）",
            "value": closed_tickets,
            "unit": "单",
            "source_fact": "客服工单系统已结案状态计数",
            "does_not_mean": "不代表客户必然满意或商品根因已彻底消除",
        },
    ]


def calculate_return_rate(
    label: str,
    returned_qty: int,
    fulfilled_qty: Optional[int],
    window: str = "2026-09 (30d)",
    min_sample_threshold: int = 50,
) -> dict[str, Any]:
    """FR-076 & ACC-037 (RET-001/002/003): Consistent denominator; missing -> '未知'; low-sample guard."""
    if fulfilled_qty is None or fulfilled_qty <= 0:
        return {
            "label": label,
            "window": window,
            "returned_qty": returned_qty,
            "fulfilled_qty": fulfilled_qty,
            "return_rate_pct": None,
            "display_rate": "未知",
            "confidence": "Low",
            "low_sample_warning": True,
            "conclusion": "缺少同口径履约件数，退货率标注为「未知」，不做补零估算。",
        }

    rate = safe_ratio_pct(returned_qty, fulfilled_qty, decimals=2)
    low_sample = fulfilled_qty < min_sample_threshold
    if low_sample:
        conclusion = (
            f"样本量不足（履约仅 {fulfilled_qty} 件 < 阈值 {min_sample_threshold} 件），"
            f"虽当前退货率达 {rate}%，暂不宜直接判定为全批次质量缺陷，需补充更多履约样本与质检记录。"
        )
    else:
        conclusion = f"同口径样本充分（履约 {fulfilled_qty} 件），数量退货率 {rate}%，可按款式/尺码/批次下钻根因。"

    return {
        "label": label,
        "window": window,
        "returned_qty": returned_qty,
        "fulfilled_qty": fulfilled_qty,
        "return_rate_pct": float(rate) if rate is not None else None,
        "display_rate": f"{rate}%",
        "confidence": "Low" if low_sample else "High",
        "low_sample_warning": low_sample,
        "conclusion": conclusion,
        "escalation_rule": "任何停售、批量退款或供应商追责动作均须人工确认与额外证据。",
    }


def slice_return_root_causes(records: list[ReturnRecord]) -> dict[str, Any]:
    """FR-075: Slice returns by style / size / batch / site and map text clues to verification directions."""
    by_slice: dict[str, dict[str, Any]] = {}
    evidence_chains: list[dict[str, str]] = []

    for r in records:
        for ln in r.lines:
            key = f"{ln.style} | 尺码:{ln.size} | 批次:{ln.batch} | 站点:{r.site}"
            if key not in by_slice:
                by_slice[key] = {"slice": key, "style": ln.style, "size": ln.size, "batch": ln.batch, "site": r.site, "returned_qty": 0, "received_qty": 0, "samples": []}
            by_slice[key]["returned_qty"] += ln.qty_requested
            by_slice[key]["received_qty"] += ln.qty_received
            by_slice[key]["samples"].append({"rma_id": r.rma_id, "reason_label": ln.reason_label, "review_text": ln.review_text, "inspection": ln.inspection_result})

            text = f"{ln.reason_label} {ln.review_text}"
            if any(k in text for k in ("偏小", "尺码", "紧", "too small", "size")):
                direction = "核对尺码表版本、同尺码仓库实测胸围/衣长与同款履约基数（区分描述偏差与买家偏好）"
            elif any(k in text for k in ("破损", "摔坏", "压扁", "broken", "damaged")):
                direction = "核对包装内托抗压、物流运输链路、收货检验照片与生产批次"
            elif any(k in text for k in ("不能用", "发热", "不兼容", "doesn't work", "overheat")):
                direction = "核对型号协议兼容性、电压/使用情境及安全升级排查记录"
            else:
                direction = "结合评论原文与仓库检验记录核查，不凭单一原因标签直接归责供应商"

            evidence_chains.append(
                {
                    "rma_id": r.rma_id,
                    "order_no": r.order_no,
                    "sku": ln.sku,
                    "review_excerpt": ln.review_text or ln.reason_label,
                    "inspection_result": ln.inspection_result,
                    "next_investigation": direction,
                }
            )

    slices_sorted = sorted(by_slice.values(), key=lambda x: x["returned_qty"], reverse=True)
    return {
        "slice_count": len(slices_sorted),
        "slices": slices_sorted,
        "evidence_chains": evidence_chains,
        "guard_note": "不能从单个差评直接归因整个供应商质量，也不把主题标签直接升格为质量缺陷结论。",
    }
