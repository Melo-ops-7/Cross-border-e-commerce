"""Tests for Module 1: Product Research Agent (ACC-001 ~ ACC-009, ACC-020 ~ ACC-023)."""

from ecom_agent.contexts.product_research.application.orchestrator import ResearchOrchestrator
from ecom_agent.contexts.product_research.domain.intent import SAMPLE_QUESTIONS, classify_intent_rules
from ecom_agent.contexts.product_research.domain.models import BaseResearchTool
from ecom_agent.contexts.product_research.infrastructure.crawlers import AmazonSearchCrawler, GoogleTrendsProvider


def test_all_11_sample_questions_intent_recognition():
    """ACC-001: Verify all 11 documentation sample questions map to exact expected intents."""
    for item in SAMPLE_QUESTIONS:
        result = classify_intent_rules(item["question"])
        assert result.intent == item["expected_intent"], f"Q{item['id']} got {result.intent}"


def test_full_9_stage_pipeline_and_report_evidence_table():
    """ACC-002 ~ ACC-007: Full 9-step serial pipeline with source/evidence/confidence/timestamp report."""
    agent = ResearchOrchestrator()
    out = agent.run("我想在亚马逊美国站卖宠物饮水机，请做一次完整的选品调研，看看还有没有市场机会？")
    assert out["mode"] == "full_pipeline"
    assert out["aborted"] is False
    assert len(out["stages"]) == 9
    assert all(s["status"] == "completed" for s in out["stages"])
    assert out["stage_outputs"]["review"]["reused_from_competitor"] is True
    assert out["stage_outputs"]["score"]["grade"] in {"A", "B", "C", "D"}
    assert "数据来源" in out["report_markdown"] and "置信度" in out["report_markdown"]


def test_early_abort_on_down_trend_and_low_margin():
    """Rules 9.1.1 & 9.1.2: Abort immediately on down trend or margin < 25%."""
    agent = ResearchOrchestrator()
    down = agent.run_pipeline("宠物饮水机", "US", params={"simulate_down_trend": True, "bypass_cache": True})
    assert down["aborted"] is True
    assert down["aborted_stage"] == "trend"
    assert sum(1 for s in down["stages"] if s["status"] == "skipped") == 7

    low_m = agent.run_pipeline("宠物饮水机", "US", params={"simulate_low_margin": True, "bypass_cache": True})
    assert low_m["aborted"] is True
    assert low_m["aborted_stage"] == "profit"
    assert sum(1 for s in low_m["stages"] if s["status"] == "skipped") == 2


def test_single_tool_qna_and_cache_hit():
    """ACC-008, ACC-009, ACC-023: Single tool routing, QnA routing, and 6h TTL cache hit."""
    agent = ResearchOrchestrator()
    r1 = agent.run("计算一下卖 $29.99 的利润")
    assert r1["mode"] == "single_tool"
    assert r1["tool"] == "profit"
    assert r1["cached"] is False
    assert r1["result"]["net_profit"] > 0

    r2 = agent.run("计算一下卖 $29.99 的利润")
    assert r2["cached"] is True

    qna = agent.run("亚马逊的 ASIN 和 SKU 有什么区别？请举例说明。")
    assert qna["mode"] == "qna"
    assert "ASIN" in qna["answer_markdown"] and "SKU" in qna["answer_markdown"]


def test_external_source_degradation_and_single_tool_fault_isolation():
    """ACC-020 & ACC-021: Graceful Low-confidence degradation and isolated tool error."""
    agent = ResearchOrchestrator()
    degraded = agent.run_pipeline("宠物饮水机", "US", params={"simulate_source_failure": True, "bypass_cache": True})
    assert degraded["stage_outputs"]["market_overview"]["confidence"] == "Low"
    assert degraded["stage_outputs"]["trend"]["direction"] == "stable"
    assert degraded["stage_outputs"]["trend"]["confidence"] == "Low"

    class BrokenKeywordTool(BaseResearchTool):
        name = "keyword"
        description = "broken"
        def execute(self, params, context=None):
            raise RuntimeError("simulated upstream failure")

    agent.tools["keyword"] = BrokenKeywordTool()
    res = agent.run_pipeline("宠物饮水机", "US", params={"bypass_cache": True})
    assert any(s["stage"] == "keyword" and s["status"] == "failed" for s in res["stages"])
    assert res["stage_outputs"]["score"]["overall_score"] > 0  # Pipeline finished!


def test_amazon_html_parser_and_google_trends_math():
    html = """
    <div data-component-type="s-search-result" data-asin="B09TEST123">
      <h2><a href="/dp/B09TEST123"><span>Quiet Pet Fountain</span></a></h2>
      <span class="a-price"><span class="a-price-whole">29</span><span class="a-price-fraction">99</span></span>
      <span class="a-icon-alt">4.6 out of 5 stars</span>
      <a href="/dp/B09TEST123#customerReviews"><span>1,240</span></a>
    </div>"""
    parsed = AmazonSearchCrawler().parse_search_html(html, "US")
    assert len(parsed) == 1
    assert parsed[0]["asin"] == "B09TEST123"
    assert parsed[0]["price"] == 29.99

    monthly = {"2026-01": 40.0, "2026-02": 40.0, "2026-03": 60.0, "2026-04": 60.0}
    assert GoogleTrendsProvider.compute_direction(monthly) == "up"
    growth, _, _ = GoogleTrendsProvider.compute_growth(monthly)
    assert growth == 50.0
