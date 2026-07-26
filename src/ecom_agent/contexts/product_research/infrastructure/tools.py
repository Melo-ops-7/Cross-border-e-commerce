"""All 9 Product Research Tools (FR-004 ~ FR-012) with live crawl + graceful fallback."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import re
import statistics
from typing import Any, Callable, Optional
from urllib.parse import quote_plus

from ecom_agent.contexts.product_research.domain.calculators import (
    calculate_composite_score,
    calculate_fba_profit,
    get_marketplace_currency,
    lookup_category_tree,
)
from ecom_agent.contexts.product_research.domain.models import BaseResearchTool, utc_now_iso
from ecom_agent.contexts.product_research.infrastructure.crawlers import (
    AMAZON_DOMAINS,
    AmazonSearchCrawler,
    GoogleTrendsProvider,
    resolve_live_search_client,
)
from ecom_agent.shared.config import settings
from ecom_agent.shared.llm import LLMClient

_CN_TO_AMAZON_QUERY: dict[str, str] = {
    "宠物饮水机": "pet water fountain",
    "便携露营灯": "portable camping lantern",
    "露营灯": "camping lantern",
    "索尼耳机": "sony headphones",
    "蓝牙耳机": "wireless bluetooth headphones",
    "筋膜枪": "massage gun",
    "咖啡机": "coffee maker",
    "氮化镓充电器": "65w gan charger",
    "桌面收纳盒": "desk organizer box",
    "纯棉t恤": "cotton t-shirt",
    "连衣裙": "summer dress",
}
_TRANSLATION_CACHE: dict[tuple[str, str], str] = {}


def _resolve_crawl_keyword(keyword: str, marketplace: str, llm: Optional[LLMClient] = None) -> str:
    """Convert Chinese product keywords to concise Amazon/Google Trends search queries for overseas sites."""
    raw = keyword.strip()
    if not raw or not re.search(r"[\u4e00-\u9fff]", raw):
        return raw
    mp = marketplace.upper()
    cache_key = (raw, mp)
    if cache_key in _TRANSLATION_CACHE:
        return _TRANSLATION_CACHE[cache_key]

    low = raw.lower()
    if low in _CN_TO_AMAZON_QUERY:
        translated = _CN_TO_AMAZON_QUERY[low]
        _TRANSLATION_CACHE[cache_key] = translated
        return translated

    if llm is not None and llm.is_configured:
        lang = "Japanese" if mp == "JP" else "English"
        out, mode = llm.complete(
            system_prompt=f"Translate the Chinese e-commerce product keyword into a concise 2-5 word {lang} Amazon search query. Return ONLY the search phrase, no quotes or punctuation.",
            user_prompt=raw,
            temperature=0.0,
            fallback_text=raw,
        )
        cleaned = re.sub(r"[\"'`。\n\r]+", " ", out).strip()
        if mode == "llm" and cleaned and len(cleaned) <= 60:
            _TRANSLATION_CACHE[cache_key] = cleaned
            return cleaned
    return raw


def _should_use_live_crawl(params: dict[str, Any]) -> bool:
    if "live" in params:
        return bool(params["live"])
    if os.getenv("PYTEST_CURRENT_TEST"):
        return False
    return settings.live_crawl_enabled


def _baseline_products(keyword: str, marketplace: str) -> list[dict[str, Any]]:
    kw_lower = keyword.lower()
    if any(k in kw_lower for k in ("宠物饮水机", "fountain", "饮水")):
        return [
            {"asin": "B09PET0001", "title": "PETLIBRO Stainless Steel Cat Water Fountain Ultra-Quiet Pump 2.1L", "price": 29.99, "rating": 4.6, "review_count": 14820, "bsr": 128, "brand": "PETLIBRO", "is_new": False, "bullets": 5, "images": 7, "has_video": True, "has_aplus": True},
            {"asin": "B09PET0002", "title": "Veken 95oz Pet Water Fountain Automatic Dog & Cat Dispenser with Filters", "price": 26.99, "rating": 4.5, "review_count": 21450, "bsr": 95, "brand": "Veken", "is_new": False, "bullets": 5, "images": 7, "has_video": True, "has_aplus": True},
            {"asin": "B0BPET0003", "title": "Rellaty Cordless Stainless Cat Water Fountain Battery Operated 3.2L", "price": 39.99, "rating": 4.4, "review_count": 2380, "bsr": 410, "brand": "Rellaty", "is_new": True, "bullets": 5, "images": 6, "has_video": True, "has_aplus": True},
            {"asin": "B0BPET0004", "title": "Catit Flower Fountain 3L LED Water Level Window", "price": 24.95, "rating": 4.3, "review_count": 9620, "bsr": 520, "brand": "Catit", "is_new": False, "bullets": 5, "images": 6, "has_video": False, "has_aplus": True},
            {"asin": "B0CPET0005", "title": "PawsPik Ceramic Quiet Pet Fountain Easy Clean Dishwasher Safe", "price": 36.99, "rating": 4.5, "review_count": 640, "bsr": 890, "brand": "PawsPik", "is_new": True, "bullets": 5, "images": 7, "has_video": True, "has_aplus": True},
            {"asin": "B0CPET0006", "title": "AONBOY Quiet Cat Water Fountain 2L Clear Window with 3 Replacement Filters", "price": 21.99, "rating": 4.2, "review_count": 3120, "bsr": 1150, "brand": "AONBOY", "is_new": False, "bullets": 4, "images": 5, "has_video": False, "has_aplus": False},
            {"asin": "B0DPET0007", "title": "KittySpout Cordless Stainless Steel Cat Fountain Motion Sensor", "price": 44.99, "rating": 4.6, "review_count": 480, "bsr": 1340, "brand": "KittySpout", "is_new": True, "bullets": 5, "images": 7, "has_video": True, "has_aplus": True},
            {"asin": "B0DPET0008", "title": "ORSDA Stainless Cat Fountain 2L Super Silent Submersible Pump", "price": 28.99, "rating": 4.4, "review_count": 4890, "bsr": 640, "brand": "ORSDA", "is_new": False, "bullets": 5, "images": 6, "has_video": True, "has_aplus": True},
        ]
    # Generic deterministic sample for arbitrary keyword
    base_price = 29.99 if marketplace == "US" else 27.99
    return [
        {"asin": f"B09GEN{idx:04d}", "title": f"Brand{idx} {keyword} Pro Edition ({marketplace})", "price": round(base_price + (idx - 3) * 3.5, 2), "rating": round(4.1 + (idx % 5) * 0.12, 1), "review_count": 350 * idx, "bsr": 250 * idx, "brand": f"Brand{idx if idx <= 5 else idx - 3}", "is_new": idx >= 6, "bullets": 5, "images": 6, "has_video": idx % 2 == 0, "has_aplus": idx <= 6}
        for idx in range(1, 9)
    ]


def _listing_quality_score(item: dict[str, Any]) -> int:
    """FR-007: Listing quality score out of 100 based on title, bullets, images, video, A+."""
    score = 0
    title_len = len(item.get("title", ""))
    score += 25 if 60 <= title_len <= 180 else (18 if title_len >= 30 else 10)
    score += min(25, int(item.get("bullets", 5)) * 5)
    score += min(20, int(item.get("images", 5)) * 3)
    score += 15 if item.get("has_video") else 0
    score += 15 if item.get("has_aplus") else 0
    return min(100, score)


class MarketOverviewTool(BaseResearchTool):
    name = "market_overview"
    description = "分析目标品类的市场容量、价格带、评分分布、品牌集中度与新品占比 (FR-004)"

    def __init__(self, llm: Optional[LLMClient] = None) -> None:
        self.llm = llm

    def execute(self, params: dict[str, Any], context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        keyword = str(params.get("keyword", "")).strip()
        marketplace = str(params.get("marketplace", "US")).upper()
        simulate_failure = bool(params.get("simulate_source_failure", False))

        if simulate_failure:
            return {
                "keyword": keyword,
                "marketplace": marketplace,
                "total_product_count": 0,
                "price_stats": {},
                "rating_stats": {},
                "review_stats": {},
                "brand_count": 0,
                "brand_concentration": 0.0,
                "top_brands": [],
                "new_product_count": 0,
                "new_product_ratio": 0.0,
                "source": f"Amazon {marketplace} 搜索页（抓取不可用）",
                "confidence": "Low",
                "data_timestamp": utc_now_iso(),
                "note": "外部 Amazon 数据源不可用或触发访问限制，已安全返回空统计结构与 Low 置信度。",
            }

        products: list[dict[str, Any]] = []
        domain = AMAZON_DOMAINS.get(marketplace, "com")
        source = f"Amazon {marketplace} 演示基线样本（未开启实时抓取）"
        confidence = "Medium"
        crawl_mode = "baseline"
        crawl_keyword = keyword
        crawl_error = ""

        if _should_use_live_crawl(params):
            crawl_keyword = _resolve_crawl_keyword(keyword, marketplace, llm=self.llm)
            api_client = resolve_live_search_client()
            if api_client is not None:
                provider_name = api_client.PROVIDER_NAME
                crawled = api_client.search_amazon(crawl_keyword, marketplace, limit=16)
                if crawled:
                    products = crawled
                    source = f"{provider_name} · Amazon.{domain} 实时搜索结果（检索词：{crawl_keyword}）"
                    confidence = "High"
                    crawl_mode = "live"
                else:
                    crawl_error = api_client.last_error or f"{provider_name} 未返回有效商品"
                    source = f"{provider_name} · Amazon.{domain} 实时获取失败（{crawl_error}）"
                    confidence = "Low"
                    crawl_mode = "failed"
            else:
                crawler = AmazonSearchCrawler(timeout=10.0, max_retries=2, base_delay=0.4)
                try:
                    crawled = crawler.search(crawl_keyword, marketplace, limit=16)
                    if crawled:
                        products = crawled
                        source = f"Amazon.{domain} 实时搜索结果（检索词：{crawl_keyword}）"
                        confidence = "High"
                        crawl_mode = "live"
                    else:
                        crawl_error = crawler.last_error or "未返回有效商品"
                        source = f"Amazon.{domain} 实时抓取失败（{crawl_error}，参考基线仅用于界面展示）"
                        confidence = "Low"
                        crawl_mode = "failed"
                finally:
                    crawler.close()

        if not products:
            products = _baseline_products(keyword, marketplace)

        prices = [float(p["price"]) for p in products if p.get("price") is not None]
        ratings = [float(p["rating"]) for p in products if p.get("rating")]
        reviews = [int(p["review_count"]) for p in products]
        brand_counts: dict[str, int] = {}
        for p in products:
            b = str(p.get("brand") or "Unknown")
            brand_counts[b] = brand_counts.get(b, 0) + 1

        top_brands = sorted(brand_counts.items(), key=lambda x: x[1], reverse=True)
        top3_share = round(sum(c for _, c in top_brands[:3]) / max(1, len(products)) * 100.0, 1)
        new_count = sum(1 for p in products if p.get("is_new"))
        est_monthly_sales = sum(max(80, int(120000 / max(50, int(p.get("bsr", 800))))) for p in products)

        mp_curr = get_marketplace_currency(marketplace)
        return {
            "keyword": keyword,
            "marketplace": marketplace,
            "currency": mp_curr["currency"],
            "currency_symbol": mp_curr["symbol"],
            "crawl_mode": crawl_mode,
            "crawl_keyword": crawl_keyword,
            "crawl_error": crawl_error,
            "crawl_url": f"https://www.amazon.{domain}/s?k={quote_plus(crawl_keyword)}",
            "total_product_count": len(products),
            "estimated_top_monthly_units": est_monthly_sales,
            "price_stats": {
                "avg": round(statistics.mean(prices), 2) if prices else 0.0,
                "median": round(statistics.median(prices), 2) if prices else 0.0,
                "min": round(min(prices), 2) if prices else 0.0,
                "max": round(max(prices), 2) if prices else 0.0,
                "std": round(statistics.pstdev(prices), 2) if len(prices) > 1 else 0.0,
            },
            "rating_stats": {
                "avg": round(statistics.mean(ratings), 2) if ratings else 0.0,
                "min": round(min(ratings), 2) if ratings else 0.0,
                "max": round(max(ratings), 2) if ratings else 0.0,
            },
            "review_stats": {
                "avg": int(statistics.mean(reviews)) if reviews else 0,
                "median": int(statistics.median(reviews)) if reviews else 0,
                "max": max(reviews) if reviews else 0,
            },
            "brand_count": len(brand_counts),
            "brand_concentration": top3_share,
            "top_brands": [{"brand": b, "count": c} for b, c in top_brands[:5]],
            "new_product_count": new_count,
            "new_product_ratio": round(new_count / max(1, len(products)) * 100.0, 1),
            "products_snapshot": products,
            "source": source,
            "confidence": confidence,
            "data_timestamp": utc_now_iso(),
            "note": "样本反映搜索结果前排商品，不代表全类目真实销量。",
        }


class TrendAnalysisTool(BaseResearchTool):
    name = "trend"
    description = "基于 Google Trends 分析过去 12 个月热度方向、增幅与峰值月份 (FR-005)"

    def __init__(self, llm: Optional[LLMClient] = None) -> None:
        self.llm = llm

    def execute(self, params: dict[str, Any], context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        keyword = str(params.get("keyword", "")).strip()
        marketplace = str(params.get("marketplace", "US")).upper()
        timeframe = str(params.get("timeframe", "12m"))
        provider = GoogleTrendsProvider()

        if params.get("simulate_source_failure"):
            return {
                "keyword": keyword,
                "marketplace": marketplace,
                "timeframe": timeframe,
                "direction": "stable",
                "growth": 0.0,
                "yoy_growth": 0.0,
                "peak_months": [],
                "data": [],
                "formula": "N/A (Google Trends 不可获取)",
                "evidence": {},
                "source": "Google Trends（不可用降级）",
                "confidence": "Low",
                "data_timestamp": utc_now_iso(),
                "note": "Google Trends 暂时不可获取（429/网络受限），按规则返回 stable 与 Low 置信度，不可视作已证实需求稳定。",
            }

        fallback_source = f"Google Trends 演示基线（{marketplace}）"
        crawl_mode = "baseline"
        crawl_error = ""

        if _should_use_live_crawl(params) and not params.get("simulate_down_trend"):
            crawl_kw = _resolve_crawl_keyword(keyword, marketplace, llm=self.llm)
            api_client = resolve_live_search_client()
            if api_client is not None:
                live_data = api_client.fetch_google_trends(crawl_kw, marketplace, timeframe)
                if live_data is not None:
                    live_data["keyword"] = keyword
                    live_data["crawl_keyword"] = crawl_kw
                    return live_data
                crawl_error = api_client.last_error or f"{api_client.PROVIDER_NAME} 趋势获取失败"
            else:
                live_data = provider.fetch_live(crawl_kw, marketplace, timeframe)
                if live_data is not None:
                    live_data["keyword"] = keyword
                    live_data["crawl_keyword"] = crawl_kw
                    return live_data
                crawl_error = provider.last_error_summary or "网络受限"
            return {
                "keyword": keyword,
                "crawl_keyword": crawl_kw,
                "marketplace": marketplace,
                "timeframe": timeframe,
                "direction": "stable",
                "growth": 0.0,
                "yoy_growth": 0.0,
                "peak_months": [],
                "data": [],
                "formula": f"N/A (Google Trends 实时获取失败：{crawl_error})",
                "evidence": {},
                "source": f"Google Trends（实时获取失败降级：{crawl_error}）",
                "confidence": "Low",
                "crawl_mode": "failed",
                "crawl_error": crawl_error,
                "data_timestamp": utc_now_iso(),
                "note": "Google Trends 实时获取失败，严禁伪造上升趋势曲线，已安全降级为 stable / Low 置信度。",
            }

        # Simulate downward trend when explicitly requested for early-abort verification
        if params.get("simulate_down_trend") or "衰退" in keyword or "下滑" in keyword:
            monthly = {
                "2026-01": 84.0, "2026-02": 82.0, "2026-03": 78.0, "2026-04": 74.0,
                "2026-05": 69.0, "2026-06": 65.0, "2026-07": 56.0, "2026-08": 51.0,
                "2026-09": 47.0, "2026-10": 43.0, "2026-11": 40.0, "2026-12": 36.0,
            }
            return provider.build_result(
                keyword, marketplace, timeframe, monthly,
                source=f"Google Trends 演示序列（{marketplace}·下行样本）",
                confidence="Medium",
            )

        monthly = {
            "2026-01": 54.0, "2026-02": 52.0, "2026-03": 58.0, "2026-04": 61.0,
            "2026-05": 64.0, "2026-06": 68.0, "2026-07": 76.0, "2026-08": 74.0,
            "2026-09": 71.0, "2026-10": 75.0, "2026-11": 88.0, "2026-12": 92.0,
        }
        res = provider.build_result(
            keyword, marketplace, timeframe, monthly,
            source=fallback_source,
            confidence="Medium",
        )
        res["crawl_mode"] = crawl_mode
        res["crawl_error"] = crawl_error
        return res


class CategoryTreeTool(BaseResearchTool):
    name = "category"
    description = "展示类目树结构、BSR 基准线与类目规模估计 (FR-006)"

    def execute(self, params: dict[str, Any], context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        keyword = str(params.get("keyword", "")).strip()
        depth = int(params.get("depth", 4))
        tree = lookup_category_tree(keyword, depth=depth)
        return {
            "keyword": keyword,
            "depth": depth,
            "category_tree": tree,
            "source": "Amazon 类目树与 BSR 基准映射表（估算参考）",
            "confidence": "Medium",
            "data_timestamp": utc_now_iso(),
        }


class CompetitorAnalysisTool(BaseResearchTool):
    name = "competitor"
    description = "深度拆解竞品价格、评分、评论数、BSR、预估销量与 Listing 质量分 (FR-007)"

    def execute(self, params: dict[str, Any], context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        keyword = str(params.get("keyword", "")).strip()
        marketplace = str(params.get("marketplace", "US")).upper()
        prior = (context or {}).get("market_overview", {})
        raw_products = prior.get("products_snapshot") or _baseline_products(keyword, marketplace)

        competitors: list[dict[str, Any]] = []
        for p in raw_products:
            bsr = int(p.get("bsr") or 900)
            est_sales = max(60, int(110000 / max(60, bsr)))
            competitors.append(
                {
                    "asin": p["asin"],
                    "title": p["title"],
                    "price": p["price"],
                    "rating": p["rating"],
                    "review_count": p["review_count"],
                    "bsr": bsr,
                    "estimated_sales": est_sales,
                    "brand": p.get("brand", "Unknown"),
                    "listing_quality_score": _listing_quality_score(p),
                    "product_url": p.get("product_url", ""),
                    "image_url": p.get("image_url", ""),
                }
            )
        prices = [c["price"] for c in competitors if c["price"] is not None]
        ratings = [c["rating"] for c in competitors if c["rating"]]
        is_live = prior.get("crawl_mode") == "live"
        domain = AMAZON_DOMAINS.get(marketplace, "com")
        mp_curr = get_marketplace_currency(marketplace)
        return {
            "keyword": keyword,
            "marketplace": marketplace,
            "currency": mp_curr["currency"],
            "currency_symbol": mp_curr["symbol"],
            "competitor_count": len(competitors),
            "asins": [c["asin"] for c in competitors],
            "price_range": {"min": min(prices) if prices else 0.0, "max": max(prices) if prices else 0.0},
            "avg_rating": round(statistics.mean(ratings), 2) if ratings else 0.0,
            "competitors": competitors,
            "crawl_mode": "live" if is_live else "baseline",
            "source": (
                f"Amazon.{domain} 实时竞品拆解（共 {len(competitors)} 款）"
                if is_live
                else f"Amazon {marketplace} 竞品样本与 Listing 完整度评估模型"
            ),
            "confidence": "High" if is_live else "Medium",
            "data_timestamp": utc_now_iso(),
        }


class ReviewAnalysisTool(BaseResearchTool):
    name = "review"
    description = "复用竞品 ASIN 挖掘评论情感、高频卖点、差评痛点与打样改进建议 (FR-008)"

    def __init__(self, llm: Optional[LLMClient] = None) -> None:
        self.llm = llm

    def _ai_predict_category_risks(self, keyword: str, competitors: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
        if self.llm is None or not self.llm.is_configured:
            return None
        titles = [str(c.get("title") or "")[:90] for c in competitors[:5] if c.get("title")]
        comp_block = "\n".join(f"- {t}" for t in titles) if titles else "无竞品标题样本"
        prompt = (
            f"目标跨境选品：{keyword}\n"
            f"亚马逊前排竞品标题样本：\n{comp_block}\n\n"
            "注意：目前未抓取到亚马逊评论原文，请基于该具体品类与上述竞品特征，输出严格 JSON 对象（不要伪造任何提及次数或评论统计数字），字段如下：\n"
            '{"top_praise_points": ["3条该品类核心买家关注卖点"], '
            '"top_pain_points": ["3条该品类最常见退货/差评风险点，须具体到结构/功能/耗材/安装"], '
            '"improvement_suggestions": ["3条对应打样验收与产品改进建议"]}\n'
            "只返回合法 JSON，不要多余文字。"
        )
        raw, mode = self.llm.complete(
            system_prompt="你是亚马逊资深产品开发与品控经理。根据具体商品品类和竞品标题预判核心卖点、差评风险和打样检验项，绝不套用通用废话，绝不虚构评论条数。只输出合法 JSON。",
            user_prompt=prompt,
            temperature=0.25,
            fallback_text="",
        )
        if mode != "llm" or not raw:
            return None
        try:
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.I)
            m = re.search(r"\{[\s\S]*\}", cleaned)
            parsed = json.loads(m.group(0) if m else cleaned)
            if not isinstance(parsed, dict):
                return None
            praise = [{"point": str(x), "mentions": None} for x in (parsed.get("top_praise_points") or [])[:3] if str(x).strip()]
            pain = [{"point": str(x), "mentions": None} for x in (parsed.get("top_pain_points") or [])[:3] if str(x).strip()]
            sugs = [str(x).strip() for x in (parsed.get("improvement_suggestions") or [])[:3] if str(x).strip()]
            if not pain or not sugs:
                return None
            return {"praise": praise, "pain": pain, "suggestions": sugs}
        except Exception:
            return None

    def _ai_summarize_real_reviews(
        self,
        keyword: str,
        fetched_items: list[dict[str, Any]],
        aspects_agg: list[dict[str, Any]],
        snippets: list[dict[str, Any]],
    ) -> Optional[dict[str, Any]]:
        if self.llm is None or not self.llm.is_configured:
            return None
        sum_lines = [
            f"- ASIN {it['asin']}（评分 {it.get('rating') or '-'}，评论 {it.get('reviews_count', 0)} 条）：{it.get('summary') or '无总摘要'}"
            for it in fetched_items
        ]
        asp_lines = [
            f"- 维度 {a['name']}（情绪 {a['sentiment']}，共 {a['mentions']} 次提及：正向 {a['positive_mentions']} / 负向 {a['negative_mentions']}）：{a['summary']}"
            for a in aspects_agg[:8]
        ]
        snip_lines = [
            f"- [{s['asin']} · {s['aspect']}] {s['text'][:240]}"
            for s in snippets[:10]
        ]
        prompt = (
            f"目标选品：{keyword}\n\n"
            f"【亚马逊真实商品评论总摘要】\n{chr(10).join(sum_lines)}\n\n"
            f"【亚马逊买家观点维度统计（真实提及次数）】\n{chr(10).join(asp_lines) or '无'}\n\n"
            f"【亚马逊真实买家评论原文摘录】\n{chr(10).join(snip_lines) or '无'}\n\n"
            "请严格基于上述真实评论与统计（严禁编造不存在的问题或虚构提及次数），用简体中文输出严格 JSON：\n"
            '{"top_praise_points": [{"point": "简洁中文卖点", "mentions": 对应真实正向提及整数或null}], '
            '"top_pain_points": [{"point": "简洁中文差评痛点（贴合上述真实原文抱怨）", "mentions": 对应真实负向提及整数或null}], '
            '"improvement_suggestions": ["3条具体可落地的打样与品控改进建议"]}\n'
            "top_praise_points、top_pain_points、improvement_suggestions 各输出 3 条。只返回合法 JSON。"
        )
        raw, mode = self.llm.complete(
            system_prompt="你是亚马逊资深产品开发与品控经理。请忠实依据提供的真实评论原文与亚马逊统计提炼中文卖点、差评痛点和打样改进建议，严禁虚构评论事实。只输出合法 JSON。",
            user_prompt=prompt,
            temperature=0.15,
            fallback_text="",
        )
        if mode != "llm" or not raw:
            return None
        try:
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.I)
            m = re.search(r"\{[\s\S]*\}", cleaned)
            parsed = json.loads(m.group(0) if m else cleaned)
            if not isinstance(parsed, dict):
                return None

            def _norm_pts(items: Any) -> list[dict[str, Any]]:
                out: list[dict[str, Any]] = []
                for x in (items or [])[:3]:
                    if isinstance(x, dict):
                        pt = str(x.get("point") or "").strip()
                        cnt = x.get("mentions")
                        cnt_val = int(cnt) if isinstance(cnt, (int, float)) and cnt > 0 else None
                    else:
                        pt = str(x).strip()
                        cnt_val = None
                    if pt:
                        out.append({"point": pt, "mentions": cnt_val})
                return out

            praise = _norm_pts(parsed.get("top_praise_points"))
            pain = _norm_pts(parsed.get("top_pain_points"))
            sugs = [str(x).strip() for x in (parsed.get("improvement_suggestions") or [])[:3] if str(x).strip()]
            if not pain or not sugs:
                return None
            return {"praise": praise, "pain": pain, "suggestions": sugs}
        except Exception:
            return None

    def _fetch_live_top2_reviews(
        self,
        keyword: str,
        marketplace: str,
        asins: list[str],
        competitors: list[dict[str, Any]],
        prior_avg_rating: float,
    ) -> Optional[dict[str, Any]]:
        api_client = resolve_live_search_client()
        if api_client is None:
            return None

        # Prefer Top 2 high-review ASINs among leading competitors so Amazon's Customers-Say & snippets are populated
        ranked_asins: list[str] = []
        if competitors:
            ranked_comps = sorted(
                competitors[:8],
                key=lambda c: int(c.get("review_count") or 0),
                reverse=True,
            )
            for c in ranked_comps:
                a = str(c.get("asin") or "").strip()
                if a and a not in ranked_asins:
                    ranked_asins.append(a)
        for a in asins:
            clean_a = str(a or "").strip()
            if clean_a and clean_a not in ranked_asins:
                ranked_asins.append(clean_a)

        target_asins = ranked_asins[:2]
        if not target_asins:
            return None

        fetched: list[dict[str, Any]] = []
        if len(target_asins) == 1:
            one = api_client.fetch_amazon_product_reviews(target_asins[0], marketplace)
            if one is not None:
                fetched.append(one)
        else:
            with ThreadPoolExecutor(max_workers=2) as pool:
                futs = [pool.submit(api_client.fetch_amazon_product_reviews, a, marketplace) for a in target_asins]
                for fut in futs:
                    try:
                        res = fut.result()
                        if res is not None:
                            fetched.append(res)
                    except Exception:
                        continue

        if not fetched:
            return None

        # Merge aspect sentiment counts & verbatim review snippets across Top 2 ASINs
        aspect_bucket: dict[str, dict[str, Any]] = {}
        all_snippets: list[dict[str, Any]] = []
        seen_snips: set[str] = set()
        total_reviews_covered = 0
        ratings_list: list[float] = []

        for item in fetched:
            total_reviews_covered += int(item.get("reviews_count") or 0)
            if item.get("rating"):
                ratings_list.append(float(item["rating"]))
            for asp in (item.get("aspects") or []):
                key = asp["name"].strip().lower()
                if key not in aspect_bucket:
                    aspect_bucket[key] = {
                        "name": asp["name"],
                        "sentiment": asp["sentiment"],
                        "summary": asp["summary"],
                        "mentions": 0,
                        "positive_mentions": 0,
                        "negative_mentions": 0,
                    }
                agg = aspect_bucket[key]
                agg["mentions"] += int(asp.get("mentions") or 0)
                agg["positive_mentions"] += int(asp.get("positive_mentions") or 0)
                agg["negative_mentions"] += int(asp.get("negative_mentions") or 0)
                if not agg["summary"] and asp.get("summary"):
                    agg["summary"] = asp["summary"]
            for sn in (item.get("snippets") or []):
                norm = sn["text"].lower()[:120]
                if norm not in seen_snips:
                    seen_snips.add(norm)
                    all_snippets.append(sn)

        aspects_agg = sorted(aspect_bucket.values(), key=lambda x: x["mentions"], reverse=True)
        total_pos = sum(a["positive_mentions"] for a in aspects_agg)
        total_neg = sum(a["negative_mentions"] for a in aspects_agg)
        total_mentions = sum(a["mentions"] for a in aspects_agg)

        if total_pos + total_neg > 0:
            pos_ratio = round(total_pos / (total_pos + total_neg), 2)
            neg_ratio = round(total_neg / (total_pos + total_neg), 2)
            neu_ratio = round(max(0.0, 1.0 - pos_ratio - neg_ratio), 2)
        else:
            pos_sn = sum(1 for s in all_snippets if s.get("sentiment") == "positive")
            neg_sn = sum(1 for s in all_snippets if s.get("sentiment") == "negative")
            denom = max(1, len(all_snippets))
            pos_ratio = round(pos_sn / denom, 2)
            neg_ratio = round(neg_sn / denom, 2)
            neu_ratio = round(max(0.0, 1.0 - pos_ratio - neg_ratio), 2)

        # Prioritize negative / mixed snippets first so product developers immediately see real complaints
        prioritized_snippets = sorted(
            all_snippets,
            key=lambda s: (0 if s.get("sentiment") == "negative" else (1 if s.get("sentiment") == "mixed" else 2)),
        )[:8]

        # Deterministic extraction from real Amazon aspects
        top_praise = [
            {
                "point": f"{a['name']}：{a['summary']}" if a["summary"] else a["name"],
                "mentions": a["positive_mentions"] or a["mentions"] or None,
            }
            for a in sorted(aspects_agg, key=lambda x: x["positive_mentions"], reverse=True)[:3]
            if (a["positive_mentions"] > 0 or a["sentiment"] == "positive")
        ]
        top_pain = [
            {
                "point": f"{a['name']}：{a['summary']}" if a["summary"] else a["name"],
                "mentions": a["negative_mentions"] or None,
            }
            for a in sorted(aspects_agg, key=lambda x: x["negative_mentions"], reverse=True)[:3]
            if (a["negative_mentions"] > 0 or a["sentiment"] in {"negative", "mixed"})
        ]
        suggestions = [
            f"针对真实高频差评维度「{a['name']}」（负向提及 {a['negative_mentions']} 次）设立打样专项验收项并复核结构/材质"
            for a in sorted(aspects_agg, key=lambda x: x["negative_mentions"], reverse=True)[:3]
            if a["negative_mentions"] > 0
        ]
        if not suggestions and prioritized_snippets:
            suggestions = ["结合上方亚马逊真实评论原文，向供应商核查高频抱怨点的结构与耐久测试报告"]

        # Enhance into crisp Chinese insights strictly grounded in the fetched real reviews when LLM is online
        ai_synth = self._ai_summarize_real_reviews(keyword, fetched, aspects_agg, prioritized_snippets)
        if ai_synth is not None:
            if ai_synth["praise"]:
                top_praise = ai_synth["praise"]
            if ai_synth["pain"]:
                top_pain = ai_synth["pain"]
            if ai_synth["suggestions"]:
                suggestions = ai_synth["suggestions"]

        fetched_asins = [it["asin"] for it in fetched]
        domain = AMAZON_DOMAINS.get(marketplace.upper(), "com")
        avg_rating = round(statistics.mean(ratings_list), 2) if ratings_list else prior_avg_rating
        analyzed_count = total_reviews_covered if total_reviews_covered > 0 else len(all_snippets)

        return {
            "asins": fetched_asins,
            "reused_from_competitor": True,
            "total_reviews_analyzed": analyzed_count,
            "total_aspect_mentions": total_mentions,
            "snippet_count": len(prioritized_snippets),
            "avg_rating": avg_rating,
            "rating_distribution": {},
            "sentiment_scores": {"positive": pos_ratio, "neutral": neu_ratio, "negative": neg_ratio},
            "top_praise_points": top_praise,
            "top_pain_points": top_pain,
            "improvement_suggestions": suggestions,
            "review_snippets": prioritized_snippets,
            "aspects_summary": aspects_agg[:8],
            "amazon_customers_say": [
                {"asin": it["asin"], "summary": it["summary"], "reviews_count": it["reviews_count"]}
                for it in fetched
                if it.get("summary")
            ],
            "review_mode": "live_reviews",
            "source": (
                f"{api_client.PROVIDER_NAME} · Amazon.{domain} 真实买家评论原文与观点摘要"
                f"（Top {len(fetched)} 竞品 ASIN: {', '.join(fetched_asins)}，覆盖 {analyzed_count:,} 条评论）"
            ),
            "confidence": "High",
            "data_timestamp": utc_now_iso(),
        }

    def execute(self, params: dict[str, Any], context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        keyword = str(params.get("keyword", "")).strip()
        marketplace = str(params.get("marketplace", "US")).upper()
        prior_comp = (context or {}).get("competitor", {})
        asins = params.get("asins") or prior_comp.get("asins") or ["B09PET0001", "B09PET0002", "B0BPET0003"]
        competitors = prior_comp.get("competitors") or []

        if params.get("simulate_source_failure"):
            return {
                "asins": asins,
                "total_reviews_analyzed": 0,
                "avg_rating": 0.0,
                "rating_distribution": {},
                "sentiment_scores": {"positive": 0.0, "neutral": 0.0, "negative": 0.0},
                "top_praise_points": [],
                "top_pain_points": [],
                "improvement_suggestions": [],
                "review_mode": "empty",
                "source": "Amazon 评论数据（无可用样本）",
                "confidence": "Low",
                "data_timestamp": utc_now_iso(),
            }

        # Live Top-2 ASIN real customer reviews via SearchApi.io / SerpApi amazon_product
        if _should_use_live_crawl(params):
            live_reviews = self._fetch_live_top2_reviews(
                keyword=keyword,
                marketplace=marketplace,
                asins=list(asins),
                competitors=competitors,
                prior_avg_rating=float(prior_comp.get("avg_rating") or 0.0),
            )
            if live_reviews is not None:
                return live_reviews

        ai_risk = self._ai_predict_category_risks(keyword, competitors)
        if ai_risk is not None:
            comp_avg = float(prior_comp.get("avg_rating") or 0.0)
            return {
                "asins": asins[:5],
                "reused_from_competitor": bool(prior_comp.get("asins")),
                "total_reviews_analyzed": 0,
                "avg_rating": comp_avg,
                "rating_distribution": {},
                "sentiment_scores": {"positive": 0.0, "neutral": 0.0, "negative": 0.0},
                "top_praise_points": ai_risk["praise"],
                "top_pain_points": ai_risk["pain"],
                "improvement_suggestions": ai_risk["suggestions"],
                "review_mode": "ai_risk_prediction",
                "source": f"未抓取评论原文 · AI 基于竞品预判品类风险（ASIN: {', '.join(asins[:3])}，待真实评论复核）",
                "confidence": "Low",
                "data_timestamp": utc_now_iso(),
            }

        is_pet = any(k in keyword.lower() for k in ("宠物", "饮水机", "fountain", "cat"))
        if is_pet:
            return {
                "asins": asins[:5],
                "reused_from_competitor": bool(prior_comp.get("asins")),
                "total_reviews_analyzed": 160,
                "avg_rating": 4.42,
                "rating_distribution": {"5星": 66, "4星": 16, "3星": 7, "2星": 5, "1星": 6},
                "sentiment_scores": {"positive": 0.74, "neutral": 0.12, "negative": 0.14},
                "top_praise_points": [
                    {"point": "304 不锈钢材质易清洁", "mentions": 48},
                    {"point": "大容量免频繁加水", "mentions": 39},
                    {"point": "猫咪爱喝流水", "mentions": 34},
                ],
                "top_pain_points": [
                    {"point": "水泵运行 2 个月后噪声变大", "mentions": 31},
                    {"point": "电源线无防咬编织护套", "mentions": 19},
                    {"point": "滤芯卡槽清理死角多", "mentions": 15},
                ],
                "improvement_suggestions": [
                    "打样验收必测项：要求供应商提供 <28dB 静音磁悬浮/无刷水泵并进行 72h 连续噪声测试",
                    "标配尼龙编织防咬 USB 线缆与干烧断电保护",
                    "优化无死角可拆洗结构，并在详情页明确滤芯更换周期与耗材套装",
                ],
                "review_mode": "baseline",
                "source": f"Amazon 竞品评论词典示例样本（复用 ASIN: {', '.join(asins[:3])}）",
                "confidence": "Medium",
                "data_timestamp": utc_now_iso(),
            }

        return {
            "asins": asins[:5],
            "reused_from_competitor": bool(prior_comp.get("asins")),
            "total_reviews_analyzed": 0,
            "avg_rating": float(prior_comp.get("avg_rating") or 0.0),
            "rating_distribution": {},
            "sentiment_scores": {"positive": 0.0, "neutral": 0.0, "negative": 0.0},
            "top_praise_points": [],
            "top_pain_points": [],
            "improvement_suggestions": [],
            "review_mode": "empty",
            "source": f"未抓取到评论原文（ASIN: {', '.join(asins[:3])}，低置信度返回）",
            "confidence": "Low",
            "data_timestamp": utc_now_iso(),
        }


class KeywordResearchTool(BaseResearchTool):
    name = "keyword"
    description = "扩展核心词与长尾词，评估搜索量、竞争度与启发式 CPC (FR-009)"

    def execute(self, params: dict[str, Any], context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        seed = str(params.get("keyword", "")).strip()
        marketplace = str(params.get("marketplace", "US")).upper()
        is_pet = any(k in seed.lower() for k in ("宠物", "饮水机", "fountain", "cat"))
        raw_terms = (
            [
                "cat water fountain",
                "pet water fountain",
                "stainless steel cat water fountain",
                "cordless cat water fountain battery operated",
                "quiet cat water fountain stainless steel filters",
                "automatic pet water dispenser for indoor cats",
                "ceramic cat water fountain dishwasher safe quiet",
                "cat water fountain replacement filters",
            ]
            if is_pet
            else [
                f"{seed}",
                f"best {seed}",
                f"{seed} for home",
                f"portable {seed} with warranty",
                f"upgraded quiet {seed} lightweight travel kit",
                f"heavy duty {seed} replacement accessories pack",
            ]
        )

        items: list[dict[str, Any]] = []
        for idx, term in enumerate(raw_terms):
            words = term.split()
            word_len = len(words)
            # FR-009 exact rule: >=5 low, >=3 medium, else high
            if word_len >= 5:
                comp = "low"
                cpc = round(0.55 + idx * 0.06, 2)
                vol = max(1200, 9500 - idx * 900)
            elif word_len >= 3:
                comp = "medium"
                cpc = round(0.95 + idx * 0.08, 2)
                vol = max(4500, 22000 - idx * 2100)
            else:
                comp = "high"
                cpc = round(1.65 + idx * 0.12, 2)
                vol = 68000 - idx * 8000

            items.append(
                {
                    "keyword": term,
                    "word_count": word_len,
                    "search_volume": vol,
                    "competition_level": comp,
                    "suggested_cpc": cpc,
                    "is_long_tail": word_len >= 4,
                }
            )

        return {
            "seed_keyword": seed,
            "marketplace": marketplace,
            "keywords": items,
            "groups": {
                "core_keywords": [k["keyword"] for k in items if not k["is_long_tail"]],
                "long_tail_keywords": [k["keyword"] for k in items if k["is_long_tail"]],
                "low_competition_keywords": [k["keyword"] for k in items if k["competition_level"] == "low"],
            },
            "source": "Amazon 搜索建议扩展 + 启发式词长竞争度估算（正式投放须用广告后台复核）",
            "confidence": "Low",
            "data_timestamp": utc_now_iso(),
        }


class ProfitEstimationTool(BaseResearchTool):
    name = "profit"
    description = "测算亚马逊佣金、FBA 配送费、仓储费、头程与关税后的净利润与利润率 (FR-010)"

    def execute(self, params: dict[str, Any], context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        ctx = context or {}
        marketplace = str(params.get("marketplace", "US")).upper()
        mp_cfg = get_marketplace_currency(marketplace)
        cny_per_local = float(mp_cfg["cny_per_unit"])
        sym = str(mp_cfg["symbol"])
        curr_code = str(mp_cfg["currency"])

        market = ctx.get("market_overview", {})
        live_median = float((market.get("price_stats") or {}).get("median") or 0.0)
        is_live_market = market.get("crawl_mode") == "live" and live_median > 0

        # 1) Selling price (always in marketplace local currency)
        if params.get("selling_price") is not None:
            selling_price = float(params["selling_price"])
            price_source = f"手工输入 ({curr_code})"
            price_source_type = "manual"
        elif is_live_market:
            selling_price = round(live_median, 2)
            price_source = f"Amazon {marketplace} 实时中位价"
            price_source_type = "live_market"
        else:
            selling_price = float(mp_cfg["default_price"])
            price_source = "默认假设"
            price_source_type = "default"

        # 2) Cost price (supports CNY or local currency)
        cost_currency = str(params.get("cost_currency") or "CNY").upper()
        if params.get("cost_amount") is not None:
            raw_c = float(params["cost_amount"])
            if cost_currency == "CNY":
                cost_price = round(raw_c / cny_per_local, 2)
                cost_source = f"手工输入 (CNY ¥{raw_c:g})"
            else:
                cost_price = round(raw_c, 2)
                cost_source = f"手工输入 ({sym}{raw_c:g})"
            cost_source_type = "manual"
        elif params.get("cost_price_cny") is not None:
            raw_c = float(params["cost_price_cny"])
            cost_price = round(raw_c / cny_per_local, 2)
            cost_source = f"手工输入 (CNY ¥{raw_c:g})"
            cost_source_type = "manual"
        elif params.get("cost_price") is not None:
            cost_price = float(params["cost_price"])
            cost_source = f"手工输入 ({sym}{cost_price:g})"
            cost_source_type = "manual"
        elif is_live_market:
            cost_price = round(max(1.5, selling_price * 0.28), 2)
            cost_source = "系统估算（售价×28%）"
            cost_source_type = "estimated"
        else:
            cost_price = float(mp_cfg["default_cost_local"])
            cost_source = "系统默认估算"
            cost_source_type = "default"

        if params.get("simulate_low_margin"):
            cost_price = round(selling_price * 0.58, 2)
            cost_source = "低毛利情景模拟（售价×58%）"
            cost_source_type = "estimated"

        # 3) Freight (supports CNY or local currency)
        freight_currency = str(params.get("freight_currency") or "CNY").upper()
        if params.get("freight_amount") is not None:
            raw_f = float(params["freight_amount"])
            shipping_freight = round(raw_f / cny_per_local, 2) if freight_currency == "CNY" else round(raw_f, 2)
            freight_source = f"手工输入 ({'CNY ¥' if freight_currency == 'CNY' else sym}{raw_f:g})"
            freight_source_type = "manual"
        elif params.get("shipping_freight_cny") is not None:
            raw_f = float(params["shipping_freight_cny"])
            shipping_freight = round(raw_f / cny_per_local, 2)
            freight_source = f"手工输入 (CNY ¥{raw_f:g})"
            freight_source_type = "manual"
        elif params.get("shipping_freight") is not None:
            shipping_freight = float(params["shipping_freight"])
            freight_source = f"手工输入 ({sym}{shipping_freight:g})"
            freight_source_type = "manual"
        elif is_live_market:
            max_frt = round(18.0 * float(mp_cfg["fba_scale"]), 2)
            min_frt = float(mp_cfg["default_freight_local"])
            shipping_freight = round(min(max_frt, max(min_frt, selling_price * 0.06)), 2)
            freight_source = "系统估算（售价×6%区间）"
            freight_source_type = "estimated"
        else:
            shipping_freight = float(mp_cfg["default_freight_local"])
            freight_source = "系统默认估算"
            freight_source_type = "default"

        # 4) Physical specs (weight / dimensions) & duty rate — disclose defaults explicitly
        weight_manual = params.get("weight_lb") is not None
        weight_lb = float(params["weight_lb"]) if weight_manual else 1.6
        dims_manual = any(params.get(k) is not None for k in ("length_in", "width_in", "height_in"))
        length_in = float(params["length_in"]) if params.get("length_in") is not None else 8.0
        width_in = float(params["width_in"]) if params.get("width_in") is not None else 7.5
        height_in = float(params["height_in"]) if params.get("height_in") is not None else 5.5

        if params.get("duty_rate_pct") is not None:
            duty_rate = max(0.0, float(params["duty_rate_pct"]) / 100.0)
            duty_manual = True
        elif params.get("duty_rate") is not None:
            duty_rate = max(0.0, float(params["duty_rate"]))
            duty_manual = True
        else:
            duty_rate = 0.05
            duty_manual = False

        category = str(params.get("category", "pet_supplies"))
        ad_manual = params.get("ad_rate_pct") is not None and float(params.get("ad_rate_pct") or 0.0) > 0
        return_manual = params.get("return_rate_pct") is not None and float(params.get("return_rate_pct") or 0.0) > 0
        ad_rate_pct = float(params.get("ad_rate_pct") or 0.0)
        return_rate_pct = float(params.get("return_rate_pct") or 0.0)

        calc = calculate_fba_profit(
            selling_price=selling_price,
            cost_price=cost_price,
            weight_lb=weight_lb,
            length_in=length_in,
            width_in=width_in,
            height_in=height_in,
            category=category,
            marketplace=marketplace,
            shipping_freight=shipping_freight,
            duty_rate=duty_rate,
            ad_rate_pct=ad_rate_pct,
            return_rate_pct=return_rate_pct,
        )

        # Build transparent assumption disclosure for UI & scoring banner
        if cost_source_type == "manual" and freight_source_type == "manual":
            cost_mode = "manual"
        elif cost_source_type == "manual" or freight_source_type == "manual":
            cost_mode = "partial_manual"
        else:
            cost_mode = "estimated"
        has_default_logistics_or_tax = not (weight_manual and dims_manual and duty_manual)
        has_unverified_assumptions = (cost_mode != "manual") or has_default_logistics_or_tax
        if cost_mode == "estimated":
            cost_basis_badge = "估算结果 · 待报价确认"
        elif cost_mode == "partial_manual":
            cost_basis_badge = "部分估算 · 待报价确认"
        elif has_default_logistics_or_tax:
            cost_basis_badge = "已填成本 · 含默认规格/税率假设"
        else:
            cost_basis_badge = "全项手工精算"

        assumptions_summary = {
            "cost_mode": cost_mode,
            "has_default_logistics_or_tax": has_default_logistics_or_tax,
            "has_unverified_assumptions": has_unverified_assumptions,
            "ad_return_deducted": ad_manual or return_manual,
            "basis_badge": cost_basis_badge,
            "items": [
                {"key": "selling_price", "label": "售价", "value": f"{sym}{calc['selling_price']}", "source_type": price_source_type, "source_label": price_source},
                {"key": "cost_price", "label": "采购成本", "value": f"{sym}{calc['cost_price']}（约 ¥{calc['cost_price_cny']}）", "source_type": cost_source_type, "source_label": cost_source},
                {"key": "shipping_freight", "label": "头程运费", "value": f"{sym}{calc['shipping_freight']}（约 ¥{calc['shipping_freight_cny']}）", "source_type": freight_source_type, "source_label": freight_source},
                {"key": "weight_dimensions", "label": "重量与尺寸", "value": f"{weight_lb:g} lb · {length_in:g}×{width_in:g}×{height_in:g} in", "source_type": "manual" if (weight_manual and dims_manual) else "default", "source_label": "手工输入" if (weight_manual and dims_manual) else "默认规格假设（影响 FBA 配送费）"},
                {"key": "duty_rate", "label": "进口关税率", "value": f"{calc['duty_rate_pct']:g}%", "source_type": "manual" if duty_manual else "default", "source_label": "手工输入" if duty_manual else "默认假设（5%）"},
                {"key": "ad_return", "label": "广告与退货", "value": (f"广告 {ad_rate_pct:g}% / 退货 {return_rate_pct:g}%" if (ad_manual or return_manual) else "初筛暂未扣除"), "source_type": "manual" if (ad_manual or return_manual) else "omitted", "source_label": "手工输入" if (ad_manual or return_manual) else "未扣（可展开假设精算）"},
            ],
        }

        calc["target_margin"] = float(params.get("target_margin", settings.default_target_margin))
        calc["meets_target"] = calc["profit_margin"] >= calc["target_margin"]
        calc["price_source"] = price_source
        calc["cost_source"] = cost_source
        calc["freight_source"] = freight_source
        calc["cost_basis_badge"] = cost_basis_badge
        calc["has_unverified_assumptions"] = has_unverified_assumptions
        calc["assumptions_summary"] = assumptions_summary
        calc["cost_price_cny_est"] = calc["cost_price_cny"]
        calc["source"] = f"FBA 费率与利润模型（{curr_code} · 1 {curr_code}≈{cny_per_local} CNY · {cost_basis_badge}）"
        calc["confidence"] = "High" if not has_unverified_assumptions and price_source_type in {"manual", "live_market"} else "Medium"
        calc["data_timestamp"] = utc_now_iso()
        return calc


class SupplierSourcingTool(BaseResearchTool):
    name = "supplier"
    description = "优先匹配领星 ERP 真实供应商报价，新品则结合 AI 产业带核价与 1688/Alibaba 直达寻源"

    def __init__(
        self,
        llm: Optional[LLMClient] = None,
        erp: Optional[Any] = None,
        live_erp_check: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.llm = llm
        self.erp = erp
        self.live_erp_check = live_erp_check

    @staticmethod
    def _build_search_links(product: str) -> list[dict[str, str]]:
        kw = quote_plus(product or "跨境电商热卖品")
        return [
            {
                "platform": "1688",
                "label": "1688 搜真实货源",
                "url": f"https://s.1688.com/selloffer/offer_search.htm?keywords={kw}",
            },
            {
                "platform": "Alibaba",
                "label": "Alibaba 搜真实货源",
                "url": f"https://www.alibaba.com/trade/search?SearchText={kw}",
            },
        ]

    @staticmethod
    def _extract_match_tokens(product: str) -> list[str]:
        raw = product.strip().lower()
        if not raw:
            return []
        tokens: list[str] = []
        # Full phrase + English/alphanumeric words
        tokens.append(raw)
        for tok in re.findall(r"[a-z0-9\-]{2,}", raw):
            if tok not in {"us", "uk", "de", "jp", "ca", "amazon", "fba", "1688"}:
                tokens.append(tok)
        # Meaningful Chinese segments and 2-char bigrams for matching ERP product names
        cn_parts = re.findall(r"[\u4e00-\u9fff]{2,}", raw)
        stop = {"亚马逊", "美国站", "英国站", "德国站", "日本站", "选品", "调研", "供应商", "跨境", "适合"}
        for part in cn_parts:
            if part not in stop:
                tokens.append(part)
            if len(part) >= 3:
                for i in range(len(part) - 1):
                    bg = part[i : i + 2]
                    if bg not in stop:
                        tokens.append(bg)
        # Preserve order, deduplicate
        seen: set[str] = set()
        out: list[str] = []
        for t in tokens:
            if t not in seen:
                seen.add(t)
                out.append(t)
        return out

    def _match_erp_suppliers(self, product: str) -> list[dict[str, Any]]:
        if self.erp is None:
            return []
        if self.live_erp_check is not None and not self.live_erp_check():
            return []
        tokens = self._extract_match_tokens(product)
        if not tokens:
            return []
        try:
            batch = self.erp.fetch_live_batch(
                [
                    ("/api/v1/supplier-quotes", {"limit": 100}),
                    ("/api/v1/suppliers", {"limit": 100}),
                ]
            )
            q_res = batch.get("/api/v1/supplier-quotes|0", {})
            s_res = batch.get("/api/v1/suppliers|1", {})
            if q_res.get("mode") != "live_erp" or q_res.get("status_code") != 200:
                return []

            sup_level_map = {
                str(s.get("supplier_code") or ""): str(s.get("level") or "")
                for s in s_res.get("data", {}).get("items", [])
            }
            rating_by_level = {"S": 5.0, "A": 4.9, "一级供应商": 4.9, "B": 4.6, "常规": 4.5}

            scored_matches: list[tuple[int, dict[str, Any]]] = []
            seen_keys: set[tuple[str, str]] = set()
            for q in q_res.get("data", {}).get("items", []):
                if not q.get("enabled", True):
                    continue
                sku = str(q.get("sku") or "")
                pname = str(q.get("product_name") or "")
                sname = str(q.get("supplier_name") or "")
                scode = str(q.get("supplier_code") or "")
                haystack = f"{sku} {pname} {sname}".lower()
                # Skip pure generic test/demo rows unless explicitly searched
                if any(tag in haystack for tag in ("演示服装", "教学测试", "uat-lax", "a03qa")) and "教学" not in product:
                    continue
                hit_score = sum(len(tok) for tok in tokens if tok in haystack)
                if hit_score < 2:
                    continue
                dedup = (scode, sku)
                if dedup in seen_keys:
                    continue
                seen_keys.add(dedup)

                raw_price = float(q.get("unit_price") or 0)
                currency = str(q.get("currency") or "CNY").upper()
                price_cny = round(raw_price * 7.2, 2) if currency == "USD" else round(raw_price, 2)
                price_usd = round(raw_price, 2) if currency == "USD" else round(price_cny / 7.2, 2)
                lvl = sup_level_map.get(scode, "")
                scored_matches.append(
                    (
                        hit_score,
                        {
                            "name": sname or scode,
                            "platform": "领星ERP",
                            "price_cny": price_cny,
                            "price_usd": price_usd,
                            "min_order_qty": max(1, int(q.get("minimum_quantity") or 1)),
                            "store_rating": rating_by_level.get(lvl, 4.7),
                            "total_revenue": lvl or "ERP合作供应商",
                            "contact_info": f"SKU {sku} · {pname or '实盘报价'} · 交期 {q.get('lead_days') or 14} 天（{q.get('quote_no') or '-'}）",
                            "product_url": "",
                            "is_erp_live": True,
                        },
                    )
                )

            scored_matches.sort(key=lambda x: (-x[0], x[1]["price_cny"]))
            return [m[1] for m in scored_matches[:6]]
        except Exception:
            return []

    def _generate_llm_industry_belt_candidates(
        self,
        product: str,
        platform: str,
        max_price_cny: Optional[float],
        max_moq: Optional[int],
    ) -> list[dict[str, Any]]:
        if self.llm is None or not self.llm.is_configured:
            return []
        links = self._build_search_links(product)
        url_1688 = links[0]["url"]
        url_ali = links[1]["url"]
        constraint_parts = []
        if max_price_cny is not None:
            constraint_parts.append(f"单价上限约 ¥{max_price_cny}")
        if max_moq is not None:
            constraint_parts.append(f"起订量上限约 {max_moq} 件")
        constraints_txt = "；".join(constraint_parts) if constraint_parts else "无额外硬上限"

        prompt = (
            f"请针对跨境电商选品「{product}」生成 4 条贴合该品类真实中国产业带的寻源档位参考（用于 1688 / Alibaba 找厂询价），"
            f"约束条件：{constraints_txt}。\n"
            "严格要求：\n"
            "1) 禁止编造看似真实但虚构的具体公司全称，name 必须写成「产业带地区 + 工厂类型（寻源档位）」，例如「宁波慈溪 · 小家电源头模具厂（寻源参考）」；\n"
            "2) price_cny 和 min_order_qty 必须是符合该品类的合理区间数字；\n"
            "3) contact_info 写明核心产业带、关键验厂/材质/认证核查点（如 FCC/CE/UL/RoHS/纺织水洗标等）；\n"
            "4) 只返回合法 JSON 数组，不要输出任何额外解释文字。每个元素包含字段："
            'name, platform("1688寻源"或"Alibaba寻源"), price_cny(数字), min_order_qty(整数), store_rating(4.5~4.9数字), contact_info。'
        )
        raw, mode = self.llm.complete(
            system_prompt="你是资深中国跨境电商供应链寻源专家，熟悉全国各品类产业带（深圳/东莞/宁波/义乌/广州/佛山/中山/澄海/晋江/南通/永康等）。只输出严格 JSON 数组，绝不虚构具体注册公司名。",
            user_prompt=prompt,
            temperature=0.25,
            fallback_text="",
        )
        if mode != "llm" or not raw:
            return []
        try:
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.I)
            match = re.search(r"\[[\s\S]*\]", cleaned)
            arr = json.loads(match.group(0) if match else cleaned)
            if not isinstance(arr, list):
                return []
            out: list[dict[str, Any]] = []
            for item in arr[:4]:
                if not isinstance(item, dict):
                    continue
                price_cny = round(max(1.0, float(item.get("price_cny") or 35.0)), 2)
                moq = max(1, int(float(item.get("min_order_qty") or 100)))
                plat = str(item.get("platform") or "1688寻源")
                rating = round(min(5.0, max(4.0, float(item.get("store_rating") or 4.7))), 1)
                out.append(
                    {
                        "name": str(item.get("name") or f"{product} 产业带寻源档"),
                        "platform": plat,
                        "price_cny": price_cny,
                        "price_usd": round(price_cny / 7.2, 2),
                        "min_order_qty": moq,
                        "store_rating": rating,
                        "total_revenue": "AI产业带估算",
                        "contact_info": str(item.get("contact_info") or "建议通过 1688/Alibaba 索样核价与资质查验"),
                        "product_url": url_ali if "alibaba" in plat.lower() else url_1688,
                        "is_erp_live": False,
                    }
                )
            return out
        except Exception:
            return []

    @classmethod
    def _fallback_category_candidates(cls, product: str) -> list[dict[str, Any]]:
        links = cls._build_search_links(product)
        url_1688, url_ali = links[0]["url"], links[1]["url"]
        kw = product.lower()
        if any(k in kw for k in ("宠物", "饮水机", "猫", "狗", "pet", "fountain")):
            return [
                {"name": "宁波慈溪 · 小家电模具源头厂（寻源参考）", "platform": "1688寻源", "price_cny": 32.0, "price_usd": 4.44, "min_order_qty": 500, "store_rating": 4.7, "total_revenue": "产业带参考", "contact_info": "宁波慈溪小家电带 · 重点核验水泵噪音(<28dB)与耐用性", "product_url": url_1688, "is_erp_live": False},
                {"name": "深圳宝安 · 智能宠物硬件 OEM 厂（寻源参考）", "platform": "1688寻源", "price_cny": 36.5, "price_usd": 5.07, "min_order_qty": 100, "store_rating": 4.9, "total_revenue": "产业带参考", "contact_info": "深圳智能硬件带 · 支持亚马逊贴标与静音无刷泵定制", "product_url": url_1688, "is_erp_live": False},
                {"name": "东莞松山湖 · 小单快反组装厂（寻源参考）", "platform": "1688寻源", "price_cny": 42.0, "price_usd": 5.83, "min_order_qty": 50, "store_rating": 4.8, "total_revenue": "产业带参考", "contact_info": "东莞制造带 · 支持 50 件试销与 FCC/CE/UL 检测报告", "product_url": url_1688, "is_erp_live": False},
                {"name": "广深外贸 · FBA DDP 出口服务商（寻源参考）", "platform": "Alibaba寻源", "price_cny": 48.0, "price_usd": 6.67, "min_order_qty": 80, "store_rating": 4.8, "total_revenue": "产业带参考", "contact_info": "珠三角外贸带 · 支持英文彩盒与亚马逊 FBA 头程配套", "product_url": url_ali, "is_erp_live": False},
            ]
        if any(k in kw for k in ("耳机", "充电", "音响", "电源", "数码", "电子", "灯", "3c", "usb", "led", "蓝牙")):
            return [
                {"name": "深圳宝安/龙华 · 3C 数码 OEM 源头厂（寻源参考）", "platform": "1688寻源", "price_cny": 45.0, "price_usd": 6.25, "min_order_qty": 200, "store_rating": 4.8, "total_revenue": "产业带参考", "contact_info": "深圳电子产业带 · 必查 FCC/CE/RoHS 与电池 UN38.3/MSDS", "product_url": url_1688, "is_erp_live": False},
                {"name": "东莞长安 · 模具注塑与声学装配厂（寻源参考）", "platform": "1688寻源", "price_cny": 52.0, "price_usd": 7.22, "min_order_qty": 100, "store_rating": 4.8, "total_revenue": "产业带参考", "contact_info": "东莞制造带 · 支持私模微创新与老化测试报告", "product_url": url_1688, "is_erp_live": False},
                {"name": "珠三角外贸 · 小单试销供货档（寻源参考）", "platform": "Alibaba寻源", "price_cny": 60.0, "price_usd": 8.33, "min_order_qty": 50, "store_rating": 4.7, "total_revenue": "产业带参考", "contact_info": "支持小批量 FBA 贴标与英文说明书配套", "product_url": url_ali, "is_erp_live": False},
            ]
        if any(k in kw for k in ("t恤", "卫衣", "连衣裙", "服", "裤", "鞋", "帽", "袜", "棉", "shirt", "hoodie", "dress")):
            return [
                {"name": "广州番禺/东莞虎门 · 跨境服装快反厂（寻源参考）", "platform": "1688寻源", "price_cny": 28.0, "price_usd": 3.89, "min_order_qty": 100, "store_rating": 4.8, "total_revenue": "产业带参考", "contact_info": "珠三角服装带 · 重点核对欧美尺码表与缩水率测试", "product_url": url_1688, "is_erp_live": False},
                {"name": "宁波/杭州 · 针织成衣外贸厂（寻源参考）", "platform": "1688寻源", "price_cny": 35.0, "price_usd": 4.86, "min_order_qty": 50, "store_rating": 4.8, "total_revenue": "产业带参考", "contact_info": "长三角纺织带 · 核对面料克重、色牢度与水洗标规范", "product_url": url_1688, "is_erp_live": False},
                {"name": "义乌/佛山 · 小单现货供货档（寻源参考）", "platform": "Alibaba寻源", "price_cny": 42.0, "price_usd": 5.83, "min_order_qty": 30, "store_rating": 4.7, "total_revenue": "产业带参考", "contact_info": "支持多尺码混批试销与 FNSKU 贴标", "product_url": url_ali, "is_erp_live": False},
            ]
        return [
            {"name": f"浙江义乌/宁波 · {product} 源头代工档（寻源参考）", "platform": "1688寻源", "price_cny": 26.0, "price_usd": 3.61, "min_order_qty": 200, "store_rating": 4.7, "total_revenue": "产业带参考", "contact_info": "长三角百货/制造带 · 适合核对开模与常规大货成本", "product_url": url_1688, "is_erp_live": False},
            {"name": f"广东深莞 · {product} 品质升级 OEM 档（寻源参考）", "platform": "1688寻源", "price_cny": 36.0, "price_usd": 5.00, "min_order_qty": 100, "store_rating": 4.8, "total_revenue": "产业带参考", "contact_info": "珠三角制造带 · 支持功能微创新、定制彩盒与质检报告", "product_url": url_1688, "is_erp_live": False},
            {"name": f"跨境外贸 · {product} 小单试销档（寻源参考）", "platform": "Alibaba寻源", "price_cny": 45.0, "price_usd": 6.25, "min_order_qty": 50, "store_rating": 4.8, "total_revenue": "产业带参考", "contact_info": "支持 50 件起订试销、合规认证核查与 FBA 贴标", "product_url": url_ali, "is_erp_live": False},
        ]

    def execute(self, params: dict[str, Any], context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        product = str(params.get("keyword", "")).strip() or "跨境选品"
        platform = str(params.get("platform", "1688"))
        max_price_cny = params.get("max_price_cny")
        max_moq = params.get("max_moq")
        search_links = self._build_search_links(product)

        # Tier 1: Real Lingxing ERP supplier quotes matching this product
        erp_candidates = self._match_erp_suppliers(product)
        match_mode = "category_estimate"
        source = "品类产业带参考估算（非 1688 实时报价，请点击直达链接核价）"
        confidence = "Low"

        if erp_candidates:
            candidates = erp_candidates
            match_mode = "erp_live"
            source = "领星 ERP 实时供应商报价库（自有合作供应商）"
            confidence = "High"
        else:
            # Tier 2: Live LLM category-specific industry belt sourcing guidance
            llm_candidates = self._generate_llm_industry_belt_candidates(product, platform, max_price_cny, max_moq)
            if llm_candidates:
                candidates = llm_candidates
                match_mode = "ai_industry_belt"
                source = "AI 产业带寻源与核价估算（新品尚未入 ERP 库，附 1688/Alibaba 直达入口）"
                confidence = "Low"
            else:
                # Tier 3: Multi-category offline fallback (deterministic for pytest / offline mode)
                candidates = self._fallback_category_candidates(product)
                match_mode = "category_estimate"
                source = "品类产业带参考估算（离线基线，附 1688/Alibaba 直达入口）"
                confidence = "Medium"

        filtered = list(candidates)
        if max_price_cny is not None:
            within_price = [c for c in filtered if c["price_cny"] <= float(max_price_cny)]
            if within_price or match_mode == "erp_live":
                filtered = within_price
        if max_moq is not None:
            within_moq = [c for c in filtered if c["min_order_qty"] <= int(max_moq)]
            if within_moq or match_mode == "erp_live":
                filtered = within_moq
        filtered.sort(key=lambda x: x["price_cny"])

        prices = [c["price_cny"] for c in filtered]
        return {
            "product_name": product,
            "platform": "领星ERP" if match_mode == "erp_live" else platform,
            "match_mode": match_mode,
            "supplier_count": len(filtered),
            "price_range_cny": {"min": min(prices) if prices else 0.0, "max": max(prices) if prices else 0.0},
            "suppliers": filtered,
            "search_links": search_links,
            "source": source,
            "confidence": confidence if filtered else "Low",
            "data_timestamp": utc_now_iso(),
        }


class CompositeScoreTool(BaseResearchTool):
    name = "score"
    description = "五维加权综合评分（需求30%/趋势15%/竞争25%/利润20%/供应链10%）(FR-012)"

    def execute(self, params: dict[str, Any], context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        ctx = context or {}
        keyword = str(params.get("keyword", "")).strip()

        market = ctx.get("market_overview", {})
        trend = ctx.get("trend", {})
        profit = ctx.get("profit", {})
        supplier = ctx.get("supplier", {})

        market_count = int(market.get("total_product_count", 8))
        market_low = str(market.get("confidence", "")).lower() == "low"
        trend_low = str(trend.get("confidence", "")).lower() == "low"
        market_failed = (market_count == 0) or bool(market.get("_stage_failed")) or (market.get("crawl_mode") == "failed")
        trend_failed = bool(trend.get("_stage_failed")) or (trend.get("crawl_mode") == "failed")
        profit_failed = bool(profit.get("_stage_failed")) or (bool(ctx) and "profit" in ctx and profit.get("profit_margin") is None)

        missing_reasons: list[str] = []
        if market_failed:
            missing_reasons.append("Amazon 市场实时采集为空或失败")
        if trend_failed:
            missing_reasons.append("Google Trends 实时获取失败")
        if profit_failed:
            missing_reasons.append("利润测算环节异常或缺失有效利润率")
        if not missing_reasons and market_low and trend_low:
            missing_reasons.append("市场概览与趋势分析置信度均为 Low")

        insufficient_evidence = bool(missing_reasons)

        # Derive transparent dimension scores from upstream context or explicit overrides
        default_demand = 0.0 if market_failed else (82.0 if market_count >= 6 else 45.0)
        demand_score = float(params.get("demand_score", default_demand))
        direction = trend.get("direction", "up")
        trend_score = float(params.get("trend_score", 0.0 if trend_failed else {"up": 85.0, "stable": 68.0, "down": 30.0}.get(direction, 65.0)))
        concentration = float(market.get("brand_concentration", 45.0))
        default_comp = 0.0 if market_failed else max(40.0, min(90.0, 105.0 - concentration * 0.7))
        competition_score = float(params.get("competition_score", default_comp))
        if profit_failed:
            profit_score = float(params.get("profit_score", 0.0))
        else:
            margin = float(profit.get("profit_margin", 31.0))
            profit_score = float(params.get("profit_score", max(20.0, min(95.0, margin * 2.5))))
        sup_cnt = int(supplier.get("supplier_count", 3))
        supply_chain_score = float(params.get("supply_chain_score", 82.0 if sup_cnt >= 2 else 55.0))

        result = calculate_composite_score(
            keyword=keyword,
            demand_score=demand_score,
            trend_score=trend_score,
            competition_score=competition_score,
            profit_score=profit_score,
            supply_chain_score=supply_chain_score,
        )
        result["insufficient_evidence"] = insufficient_evidence
        result["evidence_gaps"] = missing_reasons
        result["profit_is_estimated"] = bool(profit.get("has_unverified_assumptions", True)) if profit else True
        result["profit_basis_badge"] = str(profit.get("cost_basis_badge") or "估算结果 · 待报价确认") if profit else "估算结果 · 待报价确认"
        if insufficient_evidence:
            result["grade"] = "D"
            result["recommendation"] = "defer"
            result["advice"] = (
                f"证据不足，暂缓决策：{'、'.join(missing_reasons)}，"
                "关键决策证据缺失或实时采集失败，严禁据此直接建议试销或备货。"
            )
            result["confidence"] = "Low"
        else:
            result["confidence"] = "High" if str(market.get("confidence", "")).lower() == "high" else "Medium"
        result["source"] = "五维加权评分模型（需求30%/趋势15%/竞争25%/利润20%/供应链10%）"
        result["data_timestamp"] = utc_now_iso()
        return result


def build_default_tools(
    llm: Optional[LLMClient] = None,
    erp: Optional[Any] = None,
    live_erp_check: Optional[Callable[[], bool]] = None,
) -> dict[str, BaseResearchTool]:
    tools: list[BaseResearchTool] = [
        MarketOverviewTool(llm=llm),
        TrendAnalysisTool(llm=llm),
        CategoryTreeTool(),
        CompetitorAnalysisTool(),
        ReviewAnalysisTool(llm=llm),
        KeywordResearchTool(),
        ProfitEstimationTool(),
        SupplierSourcingTool(llm=llm, erp=erp, live_erp_check=live_erp_check),
        CompositeScoreTool(),
    ]
    return {t.name: t for t in tools}
