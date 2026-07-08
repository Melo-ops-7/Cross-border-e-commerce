"""Risk Assessor & Policy Version Registry (FR-030, FR-039, Rule 9.2.4)."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from ecom_agent.control_plane.models import PolicyVersion, RiskLevel
from ecom_agent.shared.money import to_decimal


class PolicyVersionRegistry:
    """Manages multiple policy versions, active pointer, rollback, and cross-version lookup."""

    def __init__(self) -> None:
        self._versions: dict[str, PolicyVersion] = {}
        self._history: list[str] = []
        self._active_version: str = "v1"

        # Default v1 matching SRS Rule 9.2.4 (<1万 low, 1万-50万 medium, >50万 high)
        self.register(
            PolicyVersion(
                version="v1",
                low_max=Decimal("10000"),
                medium_max=Decimal("500000"),
                description="默认基线策略：<1万低风险，1万~50万中风险，>50万高风险",
            ),
            activate=True,
        )
        # Stricter v2 matching PDF Section 8.3 (1000元以上须审批)
        self.register(
            PolicyVersion(
                version="v2",
                low_max=Decimal("1000"),
                medium_max=Decimal("100000"),
                description="收紧风控策略：<1千低风险，1千~10万中风险，>10万高风险",
            ),
            activate=False,
        )

    def register(self, policy: PolicyVersion, activate: bool = False) -> PolicyVersion:
        if policy.low_max < Decimal("0") or policy.medium_max < policy.low_max:
            raise ValueError("策略阈值非法：要求 0 <= low_max <= medium_max")
        self._versions[policy.version] = policy
        if activate:
            self.activate(policy.version)
        return policy

    def activate(self, version: str) -> PolicyVersion:
        if version not in self._versions:
            raise KeyError(f"策略版本不存在: {version}")
        if self._active_version != version:
            self._history.append(self._active_version)
        self._active_version = version
        return self._versions[version]

    def delete(self, version: str) -> str:
        if version not in self._versions:
            raise KeyError(f"策略版本不存在: {version}")
        if version == self._active_version:
            raise ValueError(f"当前正在生效的策略版本 {version} 不可直接删除，请先切换至其他版本")
        if version == "v1":
            raise ValueError("内置默认基线策略 v1 不可删除")
        if len(self._versions) <= 1:
            raise ValueError("至少需保留一个有效风控策略版本")
        del self._versions[version]
        self._history = [h for h in self._history if h != version]
        return version

    def rollback(self) -> PolicyVersion:
        while self._history:
            prev = self._history.pop()
            if prev in self._versions:
                self._active_version = prev
                return self._versions[prev]
        return self.active

    @property
    def active(self) -> PolicyVersion:
        return self._versions[self._active_version]

    def get(self, version: Optional[str] = None) -> PolicyVersion:
        target = version or self._active_version
        if target not in self._versions:
            raise KeyError(f"策略版本不存在: {target}")
        return self._versions[target]

    def list_versions(self) -> list[dict[str, object]]:
        return [
            {**p.to_dict(), "is_active": p.version == self._active_version}
            for p in self._versions.values()
        ]


class RiskAssessor:
    """Deterministic risk level classifier backed by PolicyVersionRegistry."""

    def __init__(self, registry: PolicyVersionRegistry) -> None:
        self._registry = registry

    def assess(
        self,
        amount: Decimal | int | float | str,
        action_type: str = "",
        policy_version: Optional[str] = None,
    ) -> tuple[RiskLevel, PolicyVersion]:
        policy = self._registry.get(policy_version)
        dec_amount = to_decimal(amount)

        if action_type.lower() in {"payment", "pay", "transfer_funds", "wire_payment"}:
            return RiskLevel.HIGH, policy

        if dec_amount < policy.low_max:
            return RiskLevel.LOW, policy
        if dec_amount <= policy.medium_max:
            return RiskLevel.MEDIUM, policy
        return RiskLevel.HIGH, policy
