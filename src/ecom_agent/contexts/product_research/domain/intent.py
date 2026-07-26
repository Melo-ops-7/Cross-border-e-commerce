"""Intent classifier for all 11 Product Research intents (FR-001)."""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from ecom_agent.contexts.product_research.domain.models import (
    IntentResult,
    SUPPORTED_MARKETPLACES,
    VALID_INTENTS,
)
from ecom_agent.shared.llm import LLMClient

SAMPLE_QUESTIONS: list[dict[str, str]] = [
    {"id": "1", "expected_intent": "full_pipeline", "purpose": "决定是否进入打样阶段", "question": "我想在亚马逊美国站卖宠物饮水机，请做一次完整的选品调研，看看还有没有市场机会，值不值得做？"},
    {"id": "2", "expected_intent": "market_overview", "purpose": "估计市场容量和可接受的售价", "question": "亚马逊美国站宠物饮水机的市场规模有多大？月销量和平均售价是多少？"},
    {"id": "3", "expected_intent": "trend", "purpose": "安排试销和备货时间", "question": "亚马逊美国站宠物饮水机过去 12 个月的销量趋势如何？有没有明显的淡旺季？"},
    {"id": "4", "expected_intent": "competitor", "purpose": "确定对标产品和定价区间", "question": "亚马逊美国站宠物饮水机有哪些主要竞品？排名前十的竞品分别卖多少钱？"},
    {"id": "5", "expected_intent": "profit", "purpose": "判断售价能否覆盖成本并达到利润目标", "question": "宠物饮水机采购成本为 40 元人民币，在亚马逊美国站售价 29.99 美元，扣除佣金、物流和 FBA 费用后，净利润是多少？"},
    {"id": "6", "expected_intent": "keyword", "purpose": "筛选商品标题和广告用词", "question": "亚马逊美国站宠物饮水机有哪些高搜索量、低竞争度的关键词和长尾搜索词？"},
    {"id": "7", "expected_intent": "review", "purpose": "把高频差评转成样品验收项目", "question": "亚马逊美国站宠物饮水机的差评主要集中在哪些方面？消费者有哪些尚未解决的痛点？"},
    {"id": "8", "expected_intent": "supplier", "purpose": "筛选符合预算和试单数量的供应商", "question": "帮我在 1688 上寻找适合亚马逊美国站的宠物饮水机供应商，采购单价不超过 50 元人民币，起订量不超过 100 件。"},
    {"id": "9", "expected_intent": "category", "purpose": "确定上架类目和竞品范围", "question": "亚马逊美国站宠物饮水机属于哪个类目？请列出从一级类目到末级子类目的完整结构。"},
    {"id": "10", "expected_intent": "score", "purpose": "比较候选商品并找出需要复核的低分项", "question": "请给亚马逊美国站的宠物饮水机做一个选品综合评分，满分 100 分，并说明各项得分理由。"},
    {"id": "11", "expected_intent": "qna", "purpose": "区分平台商品标识和商家库存编码", "question": "亚马逊的 ASIN 和 SKU 有什么区别？请举例说明。"},
]

_MARKETPLACE_HINTS = {
    "US": ("美国站", "美站", "amazon.com", " us ", "美国"),
    "UK": ("英国站", "英站", "amazon.co.uk", " uk ", "英国"),
    "DE": ("德国站", "德站", "amazon.de", " de ", "德国"),
    "JP": ("日本站", "日站", "amazon.co.jp", " jp ", "日本"),
    "CA": ("加拿大站", "加站", "amazon.ca", " ca ", "加拿大"),
}

_KNOWN_KEYWORDS = (
    "宠物饮水机",
    "cat water fountain",
    "pet water fountain",
    "无线耳机",
    "wireless headphones",
    "wireless mouse",
    "蓝牙音箱",
    "空气炸锅",
    "瑜伽垫",
    "纯棉T恤",
    "氮化镓充电器",
    "户外露营灯",
    "筋膜枪",
    "猫砂盆",
    "便携榨汁杯",
)


def _extract_marketplace(text: str, default: str = "US") -> str:
    padded = f" {text.lower()} "
    for code, hints in _MARKETPLACE_HINTS.items():
        if any(h in padded for h in hints):
            return code
    return default if default in SUPPORTED_MARKETPLACES else "US"


def _extract_additional_params(text: str) -> dict[str, Any]:
    params: dict[str, Any] = {}
    # Selling price in USD: "$29.99" or "售价 29.99 美元"
    usd_match = re.search(r"(?:售价|卖|price|\$)\s*\$?\s*(\d+(?:\.\d+)?)\s*(?:美元|usd)?", text, re.I)
    if usd_match:
        params["selling_price"] = float(usd_match.group(1))
    # Cost in CNY: "采购成本为 40 元" / "成本 40 元"
    cny_cost = re.search(r"(?:采购成本|成本)(?:为|是)?\s*(\d+(?:\.\d+)?)\s*(?:元|人民币|cny)", text, re.I)
    if cny_cost:
        params["cost_price_cny"] = float(cny_cost.group(1))
        params["cost_price"] = round(float(cny_cost.group(1)) / 7.0, 2)
    else:
        usd_cost = re.search(r"(?:采购成本|成本)(?:为|是)?\s*\$?\s*(\d+(?:\.\d+)?)\s*(?:美元|usd)", text, re.I)
        if usd_cost:
            params["cost_price"] = float(usd_cost.group(1))
    # Supplier max price CNY
    max_price = re.search(r"(?:采购单价|单价)?不超过\s*(\d+(?:\.\d+)?)\s*(?:元|人民币|cny)", text, re.I)
    if max_price:
        params["max_price_cny"] = float(max_price.group(1))
    # Max MOQ
    max_moq = re.search(r"(?:起订量|moq)(?:不超过|<=|小于等于)?\s*(\d+)", text, re.I)
    if max_moq:
        params["max_moq"] = int(max_moq.group(1))
    if "alibaba" in text.lower() or "国际站" in text:
        params["platform"] = "Alibaba"
    elif "1688" in text:
        params["platform"] = "1688"
    return params


def _extract_keyword(text: str) -> str:
    lowered = text.lower()
    for kw in _KNOWN_KEYWORDS:
        if kw.lower() in lowered:
            return kw
    # Regex fallback for Chinese product phrases
    patterns = [
        r"(?:卖|分析|调研|评估|寻找|查一下|查看)\s*(?:亚马逊)?(?:美国站|英国站|德国站|日本站|加拿大站)?(?:的)?([A-Za-z0-9\u4e00-\u9fa5\-]{2,16}?)(?:的|市场|趋势|竞品|差评|评论|关键词|供应商|属于|综合评分|采购成本|利润|，|。|\?|$)",
        r"(?:美国站|英国站|德国站|日本站|加拿大站)([A-Za-z0-9\u4e00-\u9fa5\-]{2,16}?)(?:的|有|过去|属于|采购|差评|市场|趋势)",
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            candidate = m.group(1).strip(" ，。？！?的")
            if candidate and candidate not in {"一次", "一下", "一个", "完整", "选品"}:
                return candidate
    return text.strip()


def classify_intent_rules(user_input: str, default_marketplace: str = "US") -> IntentResult:
    """Deterministic intent classifier covering all 11 intents accurately."""
    text = user_input.strip()
    lowered = text.lower()
    marketplace = _extract_marketplace(text, default_marketplace)
    additional = _extract_additional_params(text)

    # Check QnA / conceptual definitions first when no product research action is requested
    if any(k in lowered for k in ("有什么区别", "是什么", "怎么理解", "解释一下", "asin 和 sku", "asin和sku")):
        return IntentResult(
            intent="qna",
            keyword=_extract_keyword(text),
            marketplace=marketplace,
            additional_params=additional,
            raw_input=text,
        )

    # Full pipeline check
    if any(k in lowered for k in ("完整选品", "完整的选品", "完整调研", "全流程调研", "市场机会", "值不值得做", "帮我分析")):
        if not any(k in lowered for k in ("只算利润", "仅计算利润")):
            return IntentResult(
                intent="full_pipeline",
                keyword=_extract_keyword(text),
                marketplace=marketplace,
                additional_params=additional,
                raw_input=text,
            )

    # Single-tool intents in specificity order
    intent_rules: list[tuple[str, tuple[str, ...]]] = [
        ("market_overview", ("市场规模", "市场容量", "市场概览", "价格带", "品牌集中度", "平均售价")),
        ("profit", ("利润", "fba 费用", "fba费用", "佣金", "净利润", "利润率", "卖 $")),
        ("supplier", ("1688", "alibaba", "供应商", "寻源", "货源", "起订量", "工厂")),
        ("review", ("差评", "评论", "痛点", "好评", "消费者吐槽", "买家反馈")),
        ("keyword", ("关键词", "长尾", "搜索词", "cpc", "高搜索量")),
        ("category", ("类目", "子类目", "bsr 基准", "bsr基准", "上架类目")),
        ("competitor", ("竞品", "竞争对手", "排名前十", "对标产品", "asin 拆解")),
        ("trend", ("趋势", "淡旺季", "季节性", "过去 12 个月", "过去12个月", "谷歌趋势", "google trends")),
        ("score", ("综合评分", "打分", "满分 100", "满分100", "五维评分")),
    ]
    for intent_name, triggers in intent_rules:
        if any(t in lowered for t in triggers):
            return IntentResult(
                intent=intent_name,
                keyword=_extract_keyword(text),
                marketplace=marketplace,
                additional_params=additional,
                raw_input=text,
            )

    return IntentResult(
        intent="qna",
        keyword=_extract_keyword(text),
        marketplace=marketplace,
        additional_params=additional,
        raw_input=text,
    )


def classify_intent(
    user_input: str,
    llm: Optional[LLMClient] = None,
    default_marketplace: str = "US",
) -> IntentResult:
    """Hybrid intent classification: deterministic fast-path for explicit intents + LLM disambiguation for ambiguous QnA."""
    rule_result = classify_intent_rules(user_input, default_marketplace)
    # Deterministic rules already resolved a concrete tool/pipeline intent -> guarantees stable cache keys (ACC-023)
    if rule_result.intent != "qna" or llm is None or not llm.is_configured:
        return rule_result

    system_prompt = (
        "你是跨境电商选品意图分类器。仅输出 JSON："
        '{"intent":"...","keyword":"...","marketplace":"US|UK|DE|JP|CA","additional_params":{}}。'
        f"intent 必须是 {list(VALID_INTENTS)} 之一。"
    )
    raw, mode = llm.complete(system_prompt, user_input, temperature=0.1, fallback_text="")
    if mode != "llm" or not raw:
        return rule_result
    try:
        match = re.search(r"\{.*\}", raw, re.S)
        parsed = json.loads(match.group(0) if match else raw)
        intent = parsed.get("intent", "qna")
        if intent not in VALID_INTENTS:
            intent = rule_result.intent
        keyword = str(parsed.get("keyword") or rule_result.keyword).strip() or user_input
        marketplace = str(parsed.get("marketplace") or rule_result.marketplace).upper()
        if marketplace not in SUPPORTED_MARKETPLACES:
            marketplace = default_marketplace
        merged_params = {**rule_result.additional_params, **(parsed.get("additional_params") or {})}
        return IntentResult(
            intent=intent,
            keyword=keyword,
            marketplace=marketplace,
            additional_params=merged_params,
            raw_input=user_input,
        )
    except Exception:
        # ACC-022: LLM parse failure gracefully degrades to deterministic classifier
        return rule_result
