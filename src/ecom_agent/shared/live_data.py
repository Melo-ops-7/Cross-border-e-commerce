"""Live Lingxing ERP Data Bridge facade composing per-domain read-only adapters.

Each bounded context owns its focused adapter module under `live_adapters/`:
- overview.py: Executive overview dashboard snapshot
- supply_chain.py: Replenishment, suppliers, quotes, POs, shipments (delegates math to domain kernel)
- profit.py: SKU profit bridge, gross-to-gross AR reconciliation, read-only LLM explainer
- ads.py: Campaign grouping (currency + attribution window), 3-dimension drilldown, quality audit
- service.py: Returns/RMA pagination and conservative order fact hydration
"""

from __future__ import annotations

from typing import Optional

from ecom_agent.shared.erp_client import LingxingERPClient
from ecom_agent.shared.live_adapters import (
    AdsLiveAdapterMixin,
    OverviewLiveAdapterMixin,
    ProfitLiveAdapterMixin,
    ServiceLiveAdapterMixin,
    SupplyChainLiveAdapterMixin,
)
from ecom_agent.shared.llm import LLMClient


class LingxingLiveDataBridge(
    OverviewLiveAdapterMixin,
    SupplyChainLiveAdapterMixin,
    ProfitLiveAdapterMixin,
    AdsLiveAdapterMixin,
    ServiceLiveAdapterMixin,
):
    """Transforms live Lingxing ERP read-only endpoints into domain-ready views."""

    def __init__(self, erp: LingxingERPClient, llm: Optional[LLMClient] = None) -> None:
        self.erp = erp
        self.llm = llm or LLMClient()
