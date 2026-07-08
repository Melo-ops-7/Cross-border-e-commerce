"""Action Ledger and Multi-Dimensional Audit Dashboard (FR-033, FR-040, ACC-019)."""

from __future__ import annotations

from collections import Counter
from typing import Any, Optional

from ecom_agent.control_plane.models import ActionRecord


class ActionLedger:
    """Append-only audit log recording every Control Plane routing decision."""

    def __init__(self) -> None:
        self._records: list[ActionRecord] = []

    def append(self, record: ActionRecord) -> ActionRecord:
        self._records.append(record)
        return record

    def all(self) -> list[ActionRecord]:
        return list(self._records)


class AuditDashboard:
    """Multi-dimensional filter and aggregation engine over ActionLedger (FR-040)."""

    def __init__(self, ledger: ActionLedger) -> None:
        self._ledger = ledger

    def query(
        self,
        action_type: Optional[str] = None,
        risk_level: Optional[str] = None,
        outcome: Optional[str] = None,
        object_ref: Optional[str] = None,
        source_module: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> dict[str, Any]:
        records = self._ledger.all()
        filtered: list[ActionRecord] = []

        for rec in records:
            if action_type and rec.action_type != action_type:
                continue
            if risk_level and rec.risk_level.value != risk_level:
                continue
            if outcome and rec.outcome.value != outcome:
                continue
            if object_ref and object_ref.lower() not in rec.object_ref.lower():
                continue
            if source_module and rec.source_module != source_module:
                continue
            # FR-040: Time filter applies ONLY to records carrying created_at
            if (date_from or date_to) and rec.created_at:
                rec_day = rec.created_at[:10]
                if date_from and rec_day < date_from:
                    continue
                if date_to and rec_day > date_to:
                    continue
            filtered.append(rec)

        by_outcome = Counter(r.outcome.value for r in filtered)
        by_risk = Counter(r.risk_level.value for r in filtered)
        by_version = Counter(r.policy_version for r in filtered)
        by_module = Counter(r.source_module for r in filtered)

        return {
            "total": len(filtered),
            "counts_by_outcome": dict(by_outcome),
            "counts_by_risk": dict(by_risk),
            "counts_by_policy_version": dict(by_version),
            "counts_by_module": dict(by_module),
            "records": [r.to_dict() for r in reversed(filtered)],
        }
