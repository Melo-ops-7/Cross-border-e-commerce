"""Domain entities and base tool protocol for Product Research Agent (FR-001 ~ FR-018)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


VALID_INTENTS = (
    "full_pipeline",
    "market_overview",
    "trend",
    "category",
    "competitor",
    "review",
    "keyword",
    "profit",
    "supplier",
    "score",
    "qna",
)

SUPPORTED_MARKETPLACES = ("US", "UK", "DE", "JP", "CA")

PIPELINE_STAGES = (
    "market_overview",
    "trend",
    "category",
    "competitor",
    "review",
    "keyword",
    "profit",
    "supplier",
    "score",
)

STAGE_LABELS = {
    "market_overview": "1. 市场概览",
    "trend": "2. 趋势分析",
    "category": "3. 类目穿透",
    "competitor": "4. 竞品分析",
    "review": "5. 评论分析",
    "keyword": "6. 关键词研究",
    "profit": "7. 利润测算",
    "supplier": "8. 供应商寻源",
    "score": "9. 综合评分",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class IntentResult:
    intent: str
    keyword: str
    marketplace: str = "US"
    additional_params: dict[str, Any] = field(default_factory=dict)
    raw_input: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "keyword": self.keyword,
            "marketplace": self.marketplace,
            "additional_params": dict(self.additional_params),
        }


@dataclass
class StageResult:
    stage: str
    label: str
    status: str  # completed | skipped | aborted | failed
    data: dict[str, Any]
    source: str
    evidence: str
    confidence: str  # High | Medium | Low
    data_timestamp: str = field(default_factory=utc_now_iso)
    cached: bool = False
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "label": self.label,
            "status": self.status,
            "data": self.data,
            "source": self.source,
            "evidence": self.evidence,
            "confidence": self.confidence,
            "data_timestamp": self.data_timestamp,
            "cached": self.cached,
            "note": self.note,
        }


class BaseResearchTool(ABC):
    """Unified tool abstraction inspired by trademind-ai provider pattern (Section 13.3)."""

    name: str
    description: str

    @abstractmethod
    def execute(self, params: dict[str, Any], context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Run tool analysis and return structured dictionary with source/confidence/timestamp."""
