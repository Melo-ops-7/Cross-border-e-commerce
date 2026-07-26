"""Product Research Agent Orchestrator (FR-001 ~ FR-017).

Handles:
- 11-intent recognition and routing (full_pipeline / single_tool / qna)
- 9-step serial pipeline with early abort rules (trend == down, margin < target_margin)
- Tool result caching (6h TTL) with hit reporting
- Single-tool fault isolation (one tool error never crashes the pipeline)
- Evidence-table Markdown report generation (Source / Evidence / Confidence / Timestamp)
"""

from __future__ import annotations

from dataclasses import replace as dc_replace
import json
from typing import Any, Callable, Optional

from ecom_agent.contexts.product_research.domain.intent import SAMPLE_QUESTIONS, classify_intent, classify_intent_rules
from ecom_agent.contexts.product_research.domain.models import (
    BaseResearchTool,
    IntentResult,
    PIPELINE_STAGES,
    STAGE_LABELS,
    StageResult,
    utc_now_iso,
)
from ecom_agent.contexts.product_research.infrastructure.cache import TTLCache
from ecom_agent.contexts.product_research.infrastructure.tools import build_default_tools
from ecom_agent.shared.config import settings
from ecom_agent.shared.llm import LLMClient


class ResearchOrchestrator:
    """Product Research Agent coordinating all 9 tools, cache, early aborts, and reports."""

    def __init__(
        self,
        tools: Optional[dict[str, BaseResearchTool]] = None,
        cache: Optional[TTLCache] = None,
        llm: Optional[LLMClient] = None,
        target_margin: Optional[float] = None,
        erp: Optional[Any] = None,
        live_erp_check: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.llm = llm or LLMClient()
        self.erp = erp
        self.live_erp_check = live_erp_check
        self.tools = tools or build_default_tools(llm=self.llm, erp=self.erp, live_erp_check=self.live_erp_check)
        self.cache = cache or TTLCache(default_ttl_hours=settings.cache_ttl_hours)
        self.target_margin = target_margin if target_margin is not None else settings.default_target_margin

    def run(self, user_input: str, extra_params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Main synchronous entry point (FR-001 + FR-002)."""
        force_full = bool((extra_params or {}).get("force_full_pipeline", False))
        if force_full:
            intent_result = classify_intent_rules(user_input, default_marketplace=settings.default_marketplace)
            intent_result = dc_replace(intent_result, intent="full_pipeline")
        else:
            intent_result = classify_intent(user_input, llm=self.llm, default_marketplace=settings.default_marketplace)
        merged_params = {**intent_result.additional_params, **(extra_params or {})}
        # If caller explicitly selected a marketplace (e.g., UI dropdown), keep it consistent everywhere
        if extra_params and extra_params.get("marketplace"):
            effective_mp = str(extra_params["marketplace"]).upper()
            intent_result = dc_replace(intent_result, marketplace=effective_mp)
            merged_params["marketplace"] = effective_mp

        if force_full or intent_result.intent == "full_pipeline":
            return self.run_pipeline(
                keyword=intent_result.keyword,
                marketplace=intent_result.marketplace,
                params=merged_params,
                intent_result=intent_result,
            )

        if intent_result.intent in self.tools:
            return self._run_single_tool(intent_result, merged_params)

        return self._run_qna(user_input, intent_result)

    def run_pipeline(
        self,
        keyword: str,
        marketplace: str = "US",
        params: Optional[dict[str, Any]] = None,
        intent_result: Optional[IntentResult] = None,
    ) -> dict[str, Any]:
        """FR-003: Fixed 9-stage serial pipeline with early termination rules."""
        extra = dict(params or {})
        target_margin = float(extra.get("target_margin", self.target_margin))
        stage_outputs: dict[str, dict[str, Any]] = {}
        stages: list[StageResult] = []
        aborted = False
        abort_reason = ""
        aborted_stage = ""

        for stage_name in PIPELINE_STAGES:
            if aborted:
                stages.append(
                    StageResult(
                        stage=stage_name,
                        label=STAGE_LABELS[stage_name],
                        status="skipped",
                        data={},
                        source="Pipeline Early-Abort",
                        evidence=f"因 {aborted_stage} 触发终止规则，跳过后续阶段",
                        confidence="Low",
                        note=abort_reason,
                    )
                )
                continue

            tool = self.tools[stage_name]
            tool_params = {
                "keyword": keyword,
                "marketplace": marketplace,
                "target_margin": target_margin,
                **extra,
            }
            result_data, cached, error_msg = self._invoke_tool_safe(tool, tool_params, stage_outputs)
            if error_msg:
                result_data = {**result_data, "_stage_failed": True, "confidence": "Low", "error": error_msg}
            stage_outputs[stage_name] = result_data

            if error_msg:
                stages.append(
                    StageResult(
                        stage=stage_name,
                        label=STAGE_LABELS[stage_name],
                        status="failed",
                        data=result_data,
                        source=result_data.get("source", f"{stage_name}（降级）"),
                        evidence=f"单工具执行异常已隔离：{error_msg}",
                        confidence="Low",
                        cached=cached,
                        note="单环节异常已降级处理，不影响其他分析环节。",
                    )
                )
                continue

            stages.append(
                StageResult(
                    stage=stage_name,
                    label=STAGE_LABELS[stage_name],
                    status="completed",
                    data=result_data,
                    source=str(result_data.get("source", stage_name)),
                    evidence=self._summarize_evidence(stage_name, result_data),
                    confidence=str(result_data.get("confidence", "Medium")),
                    data_timestamp=str(result_data.get("data_timestamp", utc_now_iso())),
                    cached=cached,
                )
            )

            # Business Rule 9.1.1: Abort when trend direction is down
            if stage_name == "trend" and result_data.get("direction") == "down":
                aborted = True
                aborted_stage = "trend"
                abort_reason = (
                    f"触发终止规则 9.1.1：品类「{keyword}」趋势方向为下行（down，变化率 {result_data.get('growth')}%），"
                    "建议放弃该品类并提前终止后续调研。"
                )
                stages[-1].status = "aborted"
                stages[-1].note = abort_reason

            # Business Rule 9.1.2: Abort when profit margin < target_margin (default 25%)
            elif stage_name == "profit" and float(result_data.get("profit_margin", 0.0)) < target_margin:
                aborted = True
                aborted_stage = "profit"
                abort_reason = (
                    f"触发终止规则 9.1.2：测算利润率 {result_data.get('profit_margin')}% 低于目标利润率 {target_margin}%，"
                    "建议调整定价/采购成本或放弃，已提前终止后续调研。"
                )
                stages[-1].status = "aborted"
                stages[-1].note = abort_reason

        report_md, report_llm_mode = self.generate_report(keyword, marketplace, stages, stage_outputs, aborted, abort_reason)

        return {
            "mode": "full_pipeline",
            "llm_mode": report_llm_mode,
            "llm_model": self.llm._config.llm_model if self.llm.is_configured else "offline_template",
            "intent": (intent_result.to_dict() if intent_result else {"intent": "full_pipeline", "keyword": keyword, "marketplace": marketplace, "additional_params": extra}),
            "keyword": keyword,
            "marketplace": marketplace,
            "aborted": aborted,
            "aborted_stage": aborted_stage,
            "abort_reason": abort_reason,
            "stages": [s.to_dict() for s in stages],
            "stage_outputs": stage_outputs,
            "report_markdown": report_md,
            "cache_stats": self.cache.stats(),
        }

    def _run_single_tool(self, intent_result: IntentResult, params: dict[str, Any]) -> dict[str, Any]:
        tool = self.tools[intent_result.intent]
        tool_params = {
            "keyword": intent_result.keyword,
            "marketplace": intent_result.marketplace,
            "target_margin": self.target_margin,
            **params,
        }
        data, cached, error_msg = self._invoke_tool_safe(tool, tool_params, {})
        if error_msg:
            qna = self._run_qna(intent_result.raw_input, intent_result)
            qna["degraded_from_tool"] = intent_result.intent
            qna["tool_error"] = error_msg
            return qna

        stage = StageResult(
            stage=tool.name,
            label=STAGE_LABELS.get(tool.name, tool.name),
            status="completed",
            data=data,
            source=str(data.get("source", tool.name)),
            evidence=self._summarize_evidence(tool.name, data),
            confidence=str(data.get("confidence", "Medium")),
            data_timestamp=str(data.get("data_timestamp", utc_now_iso())),
            cached=cached,
        )
        return {
            "mode": "single_tool",
            "intent": intent_result.to_dict(),
            "tool": tool.name,
            "cached": cached,
            "result": data,
            "stage": stage.to_dict(),
            "answer_markdown": f"### {stage.label}结果（{intent_result.keyword} · {intent_result.marketplace}）\n\n"
            f"- **核心依据**：{stage.evidence}\n"
            f"- **数据来源**：{stage.source}\n"
            f"- **置信度**：{stage.confidence}（更新时间：{stage.data_timestamp}）\n"
            f"- **缓存命中**：{'是' if cached else '否'}\n",
        }

    def _run_qna(self, user_input: str, intent_result: IntentResult) -> dict[str, Any]:
        fallback = self._deterministic_qna_answer(user_input)
        answer, llm_mode = self.llm.complete(
            system_prompt="你是跨境电商选品顾问，请使用与用户一致的语言，简洁准确地回答跨境电商专业问题，不要编造未验证的数据。",
            user_prompt=user_input,
            temperature=0.3,
            fallback_text=fallback,
        )
        return {
            "mode": "qna",
            "intent": intent_result.to_dict(),
            "llm_mode": llm_mode,
            "answer_markdown": answer,
        }

    def _invoke_tool_safe(
        self,
        tool: BaseResearchTool,
        params: dict[str, Any],
        context: dict[str, Any],
    ) -> tuple[dict[str, Any], bool, str]:
        cache_key_params = {k: v for k, v in params.items() if k != "bypass_cache"}
        if not params.get("bypass_cache"):
            cached_val = self.cache.get(tool.name, cache_key_params)
            if cached_val is not None:
                return dict(cached_val), True, ""
        try:
            data = tool.execute(params, context=context)
            self.cache.set(tool.name, cache_key_params, data)
            return data, False, ""
        except Exception as exc:
            return (
                {
                    "source": f"{tool.name}（异常降级）",
                    "confidence": "Low",
                    "data_timestamp": utc_now_iso(),
                    "error": str(exc),
                },
                False,
                str(exc),
            )

    @staticmethod
    def _summarize_evidence(stage: str, data: dict[str, Any]) -> str:
        if stage == "market_overview":
            ps = data.get("price_stats", {})
            sym = data.get("currency_symbol", "$")
            return f"样本 {data.get('total_product_count', 0)} 款，均价 {sym}{ps.get('avg', 0)}（{sym}{ps.get('min', 0)}~{sym}{ps.get('max', 0)}），Top3 品牌集中度 {data.get('brand_concentration', 0)}%，新品占比 {data.get('new_product_ratio', 0)}%"
        if stage == "trend":
            return f"方向 {data.get('direction')}，前后半段变化 {data.get('growth')}%，公式 {data.get('formula', 'N/A')}"
        if stage == "category":
            roots = data.get("category_tree", [])
            return f"命中 {len(roots)} 个类目分支（首分支：{roots[0]['name'] if roots else '无'}）"
        if stage == "competitor":
            pr = data.get("price_range", {})
            sym = data.get("currency_symbol", "$")
            return f"拆解 {data.get('competitor_count', 0)} 款竞品，价格区间 {sym}{pr.get('min', 0)}~{sym}{pr.get('max', 0)}，均分 {data.get('avg_rating', 0)}"
        if stage == "review":
            pains = [p["point"] for p in data.get("top_pain_points", [])[:2]]
            if data.get("review_mode") == "live_reviews":
                asins_cnt = len(data.get("asins") or [])
                snips_cnt = int(data.get("snippet_count") or len(data.get("review_snippets") or []))
                return (
                    f"真实抓取 Top {asins_cnt} 竞品评论（覆盖 {int(data.get('total_reviews_analyzed', 0)):,} 条评论 · "
                    f"{snips_cnt} 条原文摘录），正向占比 {int(data.get('sentiment_scores', {}).get('positive', 0)*100)}%，"
                    f"高频痛点：{'；'.join(pains) or '无'}"
                )
            if data.get("review_mode") == "ai_risk_prediction":
                return f"未抓取评论原文 · AI 预判核心风险：{'；'.join(pains) or '待复核'}"
            if int(data.get("total_reviews_analyzed", 0)) == 0:
                return "未获取到评论原文，按低置信度返回"
            return f"分析 {data.get('total_reviews_analyzed', 0)} 条评论，好评率 {int(data.get('sentiment_scores', {}).get('positive', 0)*100)}%，高频痛点：{'；'.join(pains) or '无'}"
        if stage == "keyword":
            lows = data.get("groups", {}).get("low_competition_keywords", [])
            return f"扩展 {len(data.get('keywords', []))} 个词，低竞争长尾词 {len(lows)} 个"
        if stage == "profit":
            sym = data.get("currency_symbol", "$")
            return f"售价 {sym}{data.get('selling_price')}，总费用 {sym}{data.get('total_fees')}，上架毛利 {sym}{data.get('net_profit')}（约 CNY ¥{data.get('net_profit_cny', '-')}），毛利率 {data.get('profit_margin')}%"
        if stage == "supplier":
            pr = data.get("price_range_cny", {})
            mode_lbl = {
                "erp_live": "领星 ERP 真实报价",
                "ai_industry_belt": "AI 产业带寻源档位",
            }.get(str(data.get("match_mode") or ""), "产业带参考档位")
            return f"{mode_lbl} {data.get('supplier_count', 0)} 条，参考区间 ¥{pr.get('min', 0)}~¥{pr.get('max', 0)}"
        if stage == "score":
            return f"综合得分 {data.get('overall_score')}/100（{data.get('grade')} 级 · {data.get('recommendation')}）"
        return "已完成分析"

    def generate_report(
        self,
        keyword: str,
        marketplace: str,
        stages: list[StageResult],
        stage_outputs: dict[str, dict[str, Any]],
        aborted: bool,
        abort_reason: str,
    ) -> tuple[str, str]:
        """FR-013: Generate structured Markdown report with mandatory Source/Evidence/Confidence/Timestamp table."""
        try:
            score_data = stage_outputs.get("score", {})
            profit_data = stage_outputs.get("profit", {})
            market_data = stage_outputs.get("market_overview", {})
            trend_data = stage_outputs.get("trend", {})
            review_data = stage_outputs.get("review", {})
            supplier_data = stage_outputs.get("supplier", {})
            keyword_data = stage_outputs.get("keyword", {})

            lines = [
                f"# 跨境选品调研报告：{keyword}（{marketplace} 站）",
                "",
                "## 1. 执行摘要",
            ]
            if aborted:
                lines.append(f"- **流程结论**：**提前终止** —— {abort_reason}")
            else:
                lines.append(
                    f"- **综合评分**：**{score_data.get('overall_score', 'N/A')} / 100**（等级：**{score_data.get('grade', 'N/A')}**，建议动作：`{score_data.get('recommendation', 'caution')}`）"
                )
                lines.append(f"- **核心建议**：{score_data.get('advice', '建议结合样品与实测报价复核后再决定备货。')}")

            lines.extend(
                [
                    "",
                    "## 2. 各维度数据溯源与可信度总表",
                    "",
                    "| 分析阶段 | 状态 | 关键证据 | 数据来源 | 置信度 | 数据更新时间 |",
                    "|---|---|---|---|---|---|",
                ]
            )
            for s in stages:
                lines.append(f"| {s.label} | {s.status} | {s.evidence} | {s.source} | {s.confidence} | {s.data_timestamp} |")

            m_sym = market_data.get("currency_symbol", "$")
            p_sym = profit_data.get("currency_symbol", m_sym)
            lines.extend(
                [
                    "",
                    "## 3. 市场概览与趋势",
                    f"- 价格区间：`{m_sym}{market_data.get('price_stats', {}).get('min', 0)} ~ {m_sym}{market_data.get('price_stats', {}).get('max', 0)}`（均价 `{m_sym}{market_data.get('price_stats', {}).get('avg', 0)}`），新品占比 `{market_data.get('new_product_ratio', 0)}%`。",
                    f"- 趋势判断：方向 `{trend_data.get('direction', 'N/A')}`，前后半段相对热度变化 `{trend_data.get('growth', 0)}%`（按实际序列如实描述，不等同于绝对销量）。",
                    "",
                    "## 4. 竞品与评论痛点洞察",
                    f"- 评论改进建议：{'；'.join(review_data.get('improvement_suggestions', [])[:3]) or '待补充评论样本'}。",
                    "",
                    "## 5. 关键词与利润测算",
                    f"- 低竞争长尾词：{', '.join(keyword_data.get('groups', {}).get('low_competition_keywords', [])[:3]) or '未执行'}。",
                    f"- 利润测算：售价 `{p_sym}{profit_data.get('selling_price', 'N/A')}`，上架毛利 `{p_sym}{profit_data.get('net_profit', 'N/A')}`（约 `CNY ¥{profit_data.get('net_profit_cny', '-')}`），毛利率 `{profit_data.get('profit_margin', 'N/A')}%`。",
                    "",
                    "## 6. 供应商线索与下一步行动",
                    f"- 候选供应商数：`{supplier_data.get('supplier_count', 0)}` 家；报价区间 `¥{supplier_data.get('price_range_cny', {}).get('min', 0)} ~ ¥{supplier_data.get('price_range_cny', {}).get('max', 0)}`。",
                    "- **下一步行动**：1) 针对高频差评痛点向头部供应商索样验收；2) 核对小批量试单 MOQ 与实际头程物流；3) 确认目标站点认证合规要求后转入供应链计划 Agent 制定首批补货计划。",
                ]
            )
            base_report = "\n".join(lines)
            # Optional live LLM executive commentary (strictly read-only over deterministic facts)
            llm_mode = "deterministic_fallback"
            if self.llm.is_configured:
                ai_note, llm_mode = self.llm.complete(
                    system_prompt="你是跨境电商选品总监。请基于下方已核实的调研事实，用 3 条简洁要点给出可落地的选品策略点评。严格遵守：不得修改任何数字、不得夸大趋势或利润、保留数据置信度边界。",
                    user_prompt=base_report[:2200],
                    temperature=0.3,
                    fallback_text="",
                )
                if llm_mode == "llm" and ai_note:
                    base_report += f"\n\n## 7. AI 选品总监策略点评（实时模型：{self.llm._config.llm_model}）\n\n{ai_note}"
            return base_report, llm_mode
        except Exception:
            # FR-013 fallback: raw JSON summary
            return f"# 选品调研降级报告：{keyword}\n\n```json\n{json.dumps(stage_outputs, ensure_ascii=False, indent=2)}\n```", "deterministic_fallback"

    @staticmethod
    def _deterministic_qna_answer(question: str) -> str:
        lowered = question.lower()
        if "asin" in lowered and "sku" in lowered:
            return (
                "### 亚马逊 ASIN 与 SKU 的核心区别\n\n"
                "1. **ASIN（Amazon Standard Identification Number）**：亚马逊平台自动分配的 **10 位商品目录标识码**（如 `B09PET0001`），全站唯一，用来标识“亚马逊上的哪一个商品页面”。\n"
                "2. **SKU（Stock Keeping Unit）**：商家/ERP 内部自定义的 **库存管理编码**（如 `TEE-RD-S` 或 `store-A_T恤_白_M`），用于管理采购、仓库、成本和财务对账。\n"
                "3. **举例说明**：同一款红色 S 码纯棉 T 恤在亚马逊美国站拥有一个 ASIN `B09DEMO123`，商家可在 ERP 中将其编码为 `TEE-RD-S`（自发货与 FBA 甚至可对应不同 SKU 映射至同一 ASIN）。"
            )
        return (
            f"针对您的跨境电商咨询「{question}」：建议从**目标站点需求容量、价格带竞争格局、全链路 FBA 利润率（≥25% 警戒线）及供应商小单试销可行性**四个维度逐步验证。"
            "如需启动完整 9 步选品调研，请直接输入“请对美国站<产品名>做一次完整选品调研”。"
        )

    def list_tools(self) -> list[dict[str, str]]:
        return [{"name": t.name, "description": t.description} for t in self.tools.values()]

    @staticmethod
    def sample_questions() -> list[dict[str, str]]:
        return list(SAMPLE_QUESTIONS)
