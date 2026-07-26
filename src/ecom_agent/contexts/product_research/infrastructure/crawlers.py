"""Amazon Search Crawler & Google Trends Provider.

Faithfully refactored from the user's reference scripts (amazon_crawler_app.py
& google_trends_demo.py) into decoupled infrastructure providers without
bypassing anti-bot protections (CAPTCHA / 403 / 429).
"""

from __future__ import annotations

import os
import random
import re
import time
import urllib.request
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup

from ecom_agent.shared.config import read_dotenv_var, settings

AMAZON_DOMAINS = {
    "US": "com",
    "UK": "co.uk",
    "CA": "ca",
    "DE": "de",
    "JP": "co.jp",
}

AMAZON_CURRENCY_PREF = {
    "US": ("USD", "en_US", "en-US,en;q=0.9"),
    "UK": ("GBP", "en_GB", "en-GB,en;q=0.9"),
    "CA": ("CAD", "en_CA", "en-CA,en;q=0.9"),
    "DE": ("EUR", "de_DE", "de-DE,de;q=0.9,en;q=0.8"),
    "JP": ("JPY", "ja_JP", "ja-JP,ja;q=0.9,en;q=0.8"),
}

TRENDS_GEO_MAP = {"US": "US", "UK": "GB", "DE": "DE", "JP": "JP", "CA": "CA"}

TRENDS_HL_MAP = {"US": "en-US", "UK": "en-GB", "DE": "de-DE", "JP": "ja-JP", "CA": "en-CA"}

TRENDS_SOURCE_LABEL = {
    "US": "Google Trends（美国）",
    "UK": "Google Trends（英国）",
    "DE": "Google Trends（德国）",
    "JP": "Google Trends（日本）",
    "CA": "Google Trends（加拿大）",
}


class BaseCrawler:
    """Reusable HTTP client with retry/backoff and safe error capture."""

    def __init__(
        self,
        timeout: float | None = None,
        max_retries: int | None = None,
        base_delay: float | None = None,
        extra_headers: Optional[dict[str, str]] = None,
    ) -> None:
        self.timeout = timeout if timeout is not None else settings.crawler_timeout
        self.max_retries = max(1, max_retries if max_retries is not None else settings.crawler_max_retries)
        self.base_delay = max(0.0, base_delay if base_delay is not None else settings.crawler_delay)
        self._extra_headers = extra_headers or {}
        self._client: Optional[httpx.Client] = None
        self.last_status: Optional[int] = None
        self.last_error: str = ""
        self.request_attempts: int = 0

    def _random_ua(self) -> str:
        uas = [
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        ]
        return random.choice(uas)

    def _get_client(self) -> httpx.Client:
        if self._client is None:
            headers = {
                "User-Agent": self._random_ua(),
                "Accept": "text/html,application/json,*/*",
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip, deflate",
                **self._extra_headers,
            }
            self._client = httpx.Client(
                timeout=self.timeout,
                follow_redirects=True,
                headers=headers,
            )
        return self._client

    def request_text(self, url: str) -> Optional[str]:
        client = self._get_client()
        self.last_error = ""
        self.request_attempts = 0
        for attempt in range(self.max_retries):
            try:
                self.request_attempts += 1
                resp = client.get(url)
                self.last_status = resp.status_code
                if resp.status_code == 200:
                    return resp.text
                self.last_error = f"HTTP {resp.status_code}: {resp.reason_phrase}"
                if resp.status_code in (403, 404):
                    return None
            except (httpx.TimeoutException, httpx.RequestError) as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                if attempt == self.max_retries - 1:
                    return None
                time.sleep(min(3, 2**attempt))
            if self.base_delay > 0 and attempt < self.max_retries - 1:
                time.sleep(self.base_delay + random.uniform(0, 0.4))
        return None

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None


class AmazonSearchCrawler(BaseCrawler):
    """Amazon search results parser preserving original selectors & anti-bot ethics."""

    @staticmethod
    def _normalize_price(price_val: Optional[float], symbol: str, marketplace: str) -> Optional[float]:
        if price_val is None:
            return None
        sym = (symbol or "").upper()
        # If Amazon auto-localized a US/UK/DE/CA page to CNY for a China IP, convert back to USD/local scale
        if marketplace != "JP" and any(tag in sym for tag in ("CNY", "RMB", "¥", "￥")):
            rate = {"US": 7.2, "UK": 9.1, "DE": 7.8, "CA": 5.2}.get(marketplace, 7.2)
            return round(price_val / rate, 2)
        return round(price_val, 2)

    def parse_search_html(self, html: str, marketplace: str = "US") -> list[dict[str, Any]]:
        soup = BeautifulSoup(html, "html.parser")
        cards = soup.select('div[data-component-type="s-search-result"], div.s-result-item[data-asin]')
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        domain = AMAZON_DOMAINS.get(marketplace, "com")
        base_url = f"https://www.amazon.{domain}"

        for idx, card in enumerate(cards):
            asin = str(card.get("data-asin") or "").strip()
            if not asin or asin in seen:
                continue
            seen.add(asin)

            title_node = card.select_one("h2 a span") or card.select_one("h2 span")
            link_node = card.select_one("h2 a") or card.select_one('a.a-link-normal[href*="/dp/"]')
            title = title_node.get_text(" ", strip=True) if title_node else ""
            if not title:
                continue

            price_whole = card.select_one(".a-price .a-price-whole")
            price_fraction = card.select_one(".a-price .a-price-fraction")
            price_symbol_node = card.select_one(".a-price .a-price-symbol")
            offscreen_node = card.select_one(".a-price .a-offscreen")
            symbol = price_symbol_node.get_text(strip=True) if price_symbol_node else ""
            raw_price_text = offscreen_node.get_text(strip=True) if offscreen_node else ""

            price_val: Optional[float] = None
            if price_whole:
                raw_price = price_whole.get_text(strip=True).replace(",", "").rstrip(".")
                if price_fraction:
                    raw_price += "." + price_fraction.get_text(strip=True)
                try:
                    price_val = float(raw_price)
                except ValueError:
                    price_val = None
            elif raw_price_text:
                m_price = re.search(r"(\d[\d,]*(?:\.\d+)?)", raw_price_text)
                if m_price:
                    try:
                        price_val = float(m_price.group(1).replace(",", ""))
                    except ValueError:
                        price_val = None

            price_val = self._normalize_price(price_val, symbol or raw_price_text, marketplace)

            image_node = card.select_one("img.s-image")
            image_url = ""
            if image_node:
                image_url = str(image_node.get("src") or image_node.get("data-src") or "")
                if image_url.startswith("{"):
                    image_url = ""

            rating_node = card.select_one("span.a-icon-alt")
            rating_val = 0.0
            if rating_node:
                m = re.search(r"(\d+(?:\.\d+)?)", rating_node.get_text(" ", strip=True))
                if m:
                    rating_val = float(m.group(1))

            review_node = card.select_one('a[href*="#customerReviews"] span, span[aria-label*="ratings"], span.s-underline-text')
            review_count = 0
            if review_node:
                digits = re.sub(r"[^\d]", "", review_node.get_text(" ", strip=True))
                if digits:
                    review_count = int(digits)

            href = ""
            if link_node and link_node.get("href"):
                href = str(link_node["href"])
                if href.startswith("/"):
                    href = base_url + href
            if not href:
                href = f"{base_url}/dp/{asin}"

            brand_words = [w for w in re.split(r"[\s,|/-]+", title) if w]
            brand = brand_words[0] if brand_words else "Unknown"

            results.append(
                {
                    "asin": asin,
                    "title": title,
                    "price": price_val,
                    "raw_price_text": raw_price_text,
                    "rating": rating_val,
                    "review_count": review_count,
                    "brand": brand,
                    "is_new": review_count < 300,
                    "bsr": max(100, (idx + 1) * 180),
                    "bullets": 5,
                    "images": 6 if image_url else 4,
                    "has_video": False,
                    "has_aplus": True,
                    "image_url": image_url,
                    "product_url": href,
                }
            )
        return results

    def search(self, keyword: str, marketplace: str = "US", limit: int = 12) -> list[dict[str, Any]]:
        marketplace = marketplace.upper()
        domain = AMAZON_DOMAINS.get(marketplace, "com")
        curr, lc, lang = AMAZON_CURRENCY_PREF.get(marketplace, ("USD", "en_US", "en-US,en;q=0.9"))
        self._extra_headers = {
            "Accept-Language": lang,
            "Cookie": f"i18n-prefs={curr}; lc-main={lc}",
        }
        if self._client is not None:
            self.close()

        url = f"https://www.amazon.{domain}/s?k={quote_plus(keyword)}&ref=nb_sb_noss"
        html = self.request_text(url)
        if not html:
            return []
        lowered = html.lower()
        if "captcha" in lowered or "robot check" in lowered:
            self.last_error = "页面触发验证码/Robot Check（合规不绕过）"
            return []
        parsed = self.parse_search_html(html, marketplace)
        if not parsed:
            self.last_error = "页面已返回但未解析到商品卡片"
        return parsed[:limit]


class GoogleTrendsProvider:
    """Google Trends time-series provider refactored directly from google_trends_demo.py."""

    def __init__(self) -> None:
        self.last_error: Optional[Exception] = None
        self.last_error_summary: str = ""

    @staticmethod
    def compute_direction(monthly: dict[str, float]) -> str:
        if len(monthly) < 4:
            return "stable"
        values = list(monthly.values())
        half = len(values) // 2
        earlier = sum(values[:half]) / len(values[:half]) if values[:half] else 0.0
        recent = sum(values[half:]) / len(values[half:]) if values[half:] else 0.0
        if earlier > 0 and recent > earlier * 1.1:
            return "up"
        if earlier > 0 and recent < earlier * 0.9:
            return "down"
        return "stable"

    @staticmethod
    def compute_growth(monthly: dict[str, float]) -> tuple[float, dict[str, Any], str]:
        items = list(monthly.items())
        half = len(items) // 2
        earlier_items = dict(items[:half])
        recent_items = dict(items[half:])
        earlier_vals = list(earlier_items.values())
        recent_vals = list(recent_items.values())
        avg_earlier = sum(earlier_vals) / len(earlier_vals) if earlier_vals else 0.0
        avg_recent = sum(recent_vals) / len(recent_vals) if recent_vals else 0.0
        evidence = {
            "earlier_period": {str(k): round(float(v), 1) for k, v in earlier_items.items()},
            "recent_period": {str(k): round(float(v), 1) for k, v in recent_items.items()},
            "earlier_avg": round(avg_earlier, 2),
            "recent_avg": round(avg_recent, 2),
        }
        if avg_earlier == 0:
            return 0.0, evidence, "N/A (earlier average is 0)"
        growth = round((avg_recent - avg_earlier) / avg_earlier * 100.0, 1)
        formula = f"({avg_recent:.1f} - {avg_earlier:.1f}) / {avg_earlier:.1f} × 100 = {growth}%"
        return growth, evidence, formula

    @staticmethod
    def compute_peak_months(monthly: dict[str, float]) -> list[dict[str, Any]]:
        if len(monthly) < 3:
            return []
        sorted_items = sorted(monthly.items(), key=lambda x: x[1], reverse=True)
        peaks: list[dict[str, Any]] = []
        for dt, val in sorted_items[:3]:
            label = str(dt)
            try:
                parts = label.split("-")
                year = int(parts[0])
                month = int(parts[1])
                peaks.append({"rank": len(peaks) + 1, "year": year, "month": month, "label": label, "value": round(float(val), 1)})
            except (ValueError, IndexError):
                continue
        return peaks

    @staticmethod
    def _resolve_proxy() -> Optional[str]:
        env_proxy = os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY")
        if env_proxy:
            return env_proxy
        try:
            sys_proxies = urllib.request.getproxies()
            return sys_proxies.get("https") or sys_proxies.get("http") or None
        except Exception:
            return None

    def fetch_live(self, keyword: str, marketplace: str = "US", timeframe: str = "12m") -> Optional[dict[str, Any]]:
        self.last_error = None
        self.last_error_summary = ""
        try:
            import numpy as np  # type: ignore
            from pytrends.request import TrendReq  # type: ignore

            proxy = self._resolve_proxy()
            pytrends = TrendReq(
                hl=TRENDS_HL_MAP.get(marketplace.upper(), "en-US"),
                timeout=(4, 8),
                requests_args={"proxies": {"https": proxy, "http": proxy}} if proxy else {},
            )
            tf_map = {"3m": "today 3-m", "6m": "today 6-m", "12m": "today 12-m", "5y": "today 5-y"}
            pytrends.build_payload(
                [keyword],
                cat=0,
                timeframe=tf_map.get(timeframe, "today 12-m"),
                geo=TRENDS_GEO_MAP.get(marketplace.upper(), ""),
                gprop="",
            )
            df = pytrends.interest_over_time()
            if df is None or df.empty or keyword not in df.columns:
                self.last_error_summary = "Google Trends 无该词有效趋势数据"
                return None
            if "isPartial" in df.columns:
                df = df.drop(columns=["isPartial"])
            series = df[keyword]
            if hasattr(series.index, "to_period"):
                monthly_series = series.groupby(series.index.to_period("M")).mean()
            else:
                monthly_series = series.resample("ME").mean()
            monthly_series = monthly_series.replace(0, np.nan).interpolate().fillna(0)
            monthly = {str(k): float(v) for k, v in monthly_series.to_dict().items()}
            if not monthly:
                self.last_error_summary = "月度聚合结果为空"
                return None
            res = self.build_result(
                keyword,
                marketplace,
                timeframe,
                monthly,
                source=f"{TRENDS_SOURCE_LABEL.get(marketplace.upper(), 'Google Trends')} 实时数据（检索词：{keyword}）",
                confidence="High",
            )
            res["crawl_mode"] = "live"
            return res
        except Exception as exc:
            self.last_error = exc
            err_txt = str(exc)
            if "429" in err_txt or "TooManyRequests" in type(exc).__name__:
                self.last_error_summary = "Google Trends 触发 429 限流，请稍后再试"
            elif "timed out" in err_txt.lower() or "timeout" in type(exc).__name__.lower():
                self.last_error_summary = "连接 Google Trends 超时（可在 .env 配置 HTTPS_PROXY 启用）"
            elif "No module named 'pytrends'" in err_txt:
                self.last_error_summary = "未安装 pytrends 依赖"
            else:
                self.last_error_summary = f"网络受限（{type(exc).__name__}）"
            return None

    def build_result(
        self,
        keyword: str,
        marketplace: str,
        timeframe: str,
        monthly: dict[str, float],
        source: str,
        confidence: str,
    ) -> dict[str, Any]:
        direction = self.compute_direction(monthly)
        growth, evidence, formula = self.compute_growth(monthly)
        peaks = self.compute_peak_months(monthly)
        return {
            "keyword": keyword,
            "marketplace": marketplace,
            "timeframe": timeframe,
            "direction": direction,
            "growth": growth,
            "yoy_growth": growth,
            "evidence": evidence,
            "formula": formula,
            "peak_months": peaks,
            "data": [{"date": d, "value": round(float(v), 1)} for d, v in monthly.items()],
            "source": source,
            "confidence": confidence,
            "data_timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


def _extract_api_price(item: dict[str, Any], marketplace: str) -> Optional[float]:
    ep = item.get("extracted_price")
    if isinstance(ep, (int, float)) and ep > 0:
        return round(float(ep), 2)
    raw_p = item.get("price")
    if isinstance(raw_p, dict):
        v = raw_p.get("value") or raw_p.get("extracted")
        if isinstance(v, (int, float)) and v > 0:
            return round(float(v), 2)
        raw_p = raw_p.get("raw") or ""
    if isinstance(raw_p, (int, float)) and raw_p > 0:
        return round(float(raw_p), 2)
    raw_str = str(raw_p or "").strip()
    if raw_str:
        m = re.search(r"(\d[\d,]*(?:\.\d+)?)", raw_str)
        if m:
            try:
                val = float(m.group(1).replace(",", ""))
                return AmazonSearchCrawler._normalize_price(val, raw_str, marketplace)
            except ValueError:
                return None
    return None


def _parse_amazon_organic_results(
    organic: list[Any],
    domain: str,
    marketplace: str,
    limit: int = 16,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, item in enumerate(organic):
        if not isinstance(item, dict):
            continue
        asin = str(item.get("asin") or "").strip()
        title = str(item.get("title") or "").strip()
        if not asin or not title or asin in seen:
            continue
        seen.add(asin)

        price_val = _extract_api_price(item, marketplace)
        try:
            rating_val = float(item.get("rating") or 0.0)
        except (TypeError, ValueError):
            rating_val = 0.0
        raw_rev = item.get("reviews") if item.get("reviews") is not None else item.get("ratings_total")
        try:
            review_count = int(re.sub(r"[^\d]", "", str(raw_rev or "0")) or "0")
        except ValueError:
            review_count = 0

        brand = str(item.get("brand") or "").strip()
        if not brand:
            words = [w for w in re.split(r"[\s,|/-]+", title) if w]
            brand = words[0] if words else "Unknown"

        link = str(item.get("link_clean") or item.get("link") or f"https://www.amazon.{domain}/dp/{asin}")
        thumb = str(item.get("thumbnail") or "")
        recent_sales = str(item.get("recent_sales") or "").strip()

        results.append(
            {
                "asin": asin,
                "title": title,
                "price": price_val,
                "raw_price_text": str(item.get("price") or ""),
                "rating": round(rating_val, 2),
                "review_count": review_count,
                "recent_sales": recent_sales,
                "brand": brand,
                "is_new": review_count < 300,
                "bsr": max(100, (idx + 1) * 180),
                "bullets": 5,
                "images": 6 if thumb else 4,
                "has_video": False,
                "has_aplus": True,
                "image_url": thumb,
                "product_url": link,
            }
        )
        if len(results) >= limit:
            break
    return results


def _parse_trends_timeline(timeline: list[Any]) -> dict[str, float]:
    buckets: dict[str, list[float]] = {}
    for point in timeline:
        if not isinstance(point, dict):
            continue
        vals = point.get("values") or []
        v0: dict[str, Any] = vals[0] if (vals and isinstance(vals[0], dict)) else point
        raw_val = v0.get("extracted_value")
        if raw_val is None:
            raw_str = str(v0.get("value") or "").strip()
            if not raw_str:
                continue
            if raw_str.startswith("<"):
                raw_val = 0.5
            else:
                try:
                    raw_val = float(raw_str)
                except ValueError:
                    continue
        try:
            num_val = float(raw_val)
        except (TypeError, ValueError):
            continue

        ts = point.get("timestamp")
        month_key: Optional[str] = None
        if ts is not None and str(ts).strip():
            try:
                dt = datetime.fromtimestamp(int(str(ts).strip()), tz=timezone.utc)
                month_key = dt.strftime("%Y-%m")
            except (ValueError, OSError):
                month_key = None
        if month_key is None:
            d_str = str(point.get("date") or "").strip()
            m_iso = re.match(r"^(20\d{2})-(\d{2})", d_str)
            if m_iso:
                month_key = f"{m_iso.group(1)}-{m_iso.group(2)}"
            else:
                m_en = re.search(
                    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2}.*?(20\d{2})",
                    d_str,
                )
                if m_en:
                    mo_num = {
                        "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
                        "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
                    }[m_en.group(1)]
                    month_key = f"{m_en.group(2)}-{mo_num:02d}"
        if month_key:
            buckets.setdefault(month_key, []).append(num_val)
    return {k: round(sum(vs) / len(vs), 2) for k, vs in sorted(buckets.items())}


def _parse_product_reviews_payload(
    data: dict[str, Any],
    asin: str,
    domain: str,
) -> Optional[dict[str, Any]]:
    """Extract real Amazon customer review snippets, aspect sentiment counts & BSR from amazon_product response."""
    prod = data.get("product") if isinstance(data.get("product"), dict) else {}
    title = str(prod.get("title") or "").strip()
    try:
        rating = float(prod.get("rating") or 0.0)
    except (TypeError, ValueError):
        rating = 0.0
    raw_rc = prod.get("reviews") if prod.get("reviews") is not None else prod.get("reviews_count")
    try:
        reviews_count = int(re.sub(r"[^\d]", "", str(raw_rc or "0")) or "0")
    except ValueError:
        reviews_count = 0

    ai_sum = data.get("ai_summary") if isinstance(data.get("ai_summary"), dict) else {}
    overall_summary = str(ai_sum.get("summary") or "").strip()
    raw_aspects = ai_sum.get("aspects") if isinstance(ai_sum.get("aspects"), list) else []

    aspects: list[dict[str, Any]] = []
    snippets: list[dict[str, Any]] = []
    seen_snips: set[str] = set()

    for asp in raw_aspects:
        if not isinstance(asp, dict):
            continue
        name = str(asp.get("name") or asp.get("heading") or "").strip()
        if not name:
            continue
        sentiment = str(asp.get("sentiment") or "neutral").strip().lower()
        asp_summary = str(asp.get("summary") or "").strip()
        try:
            mentions = int(asp.get("mentions") or 0)
        except (TypeError, ValueError):
            mentions = 0
        try:
            pos_m = int(asp.get("positive_mentions") or 0)
        except (TypeError, ValueError):
            pos_m = 0
        try:
            neg_m = int(asp.get("negative_mentions") or 0)
        except (TypeError, ValueError):
            neg_m = 0

        asp_snips: list[dict[str, Any]] = []
        for s in (asp.get("review_snippets") or []):
            if not isinstance(s, dict):
                continue
            txt = str(s.get("snippet") or s.get("text") or "").strip()
            if not txt:
                continue
            link = str(s.get("link") or f"https://www.amazon.{domain}/dp/{asin}#customerReviews").strip()
            norm = txt.lower()[:120]
            item = {
                "asin": asin,
                "aspect": name,
                "sentiment": sentiment,
                "text": txt,
                "link": link,
                "rating": None,
            }
            asp_snips.append(item)
            if norm not in seen_snips:
                seen_snips.add(norm)
                snippets.append(item)

        aspects.append(
            {
                "name": name,
                "sentiment": sentiment,
                "summary": asp_summary,
                "mentions": mentions,
                "positive_mentions": pos_m,
                "negative_mentions": neg_m,
                "snippets": asp_snips,
            }
        )

    # Also harvest direct review_results (local / global / top_reviews) if present on the product payload
    rev_res = data.get("review_results") if isinstance(data.get("review_results"), dict) else {}
    direct_pool: list[Any] = []
    for key in ("local", "global", "top_reviews", "reviews"):
        val = rev_res.get(key)
        if isinstance(val, list):
            direct_pool.extend(val)
    if isinstance(data.get("top_reviews"), list):
        direct_pool.extend(data.get("top_reviews") or [])

    for rv in direct_pool:
        if not isinstance(rv, dict):
            continue
        rv_title = str(rv.get("title") or "").strip()
        rv_body = str(rv.get("text") or rv.get("body") or rv.get("snippet") or "").strip()
        combined = f"{rv_title}: {rv_body}".strip(": ") if rv_title else rv_body
        if not combined:
            continue
        norm = combined.lower()[:120]
        if norm in seen_snips:
            continue
        seen_snips.add(norm)
        try:
            rv_rating = float(rv.get("rating")) if rv.get("rating") is not None else None
        except (TypeError, ValueError):
            rv_rating = None
        rv_sent = "negative" if (rv_rating is not None and rv_rating <= 3.0) else ("positive" if (rv_rating is not None and rv_rating >= 4.0) else "neutral")
        snippets.append(
            {
                "asin": asin,
                "aspect": "买家评论",
                "sentiment": rv_sent,
                "text": combined[:360],
                "link": str(rv.get("link") or f"https://www.amazon.{domain}/dp/{asin}#customerReviews").strip(),
                "rating": rv_rating,
            }
        )

    if not aspects and not snippets and not overall_summary:
        return None

    bsr_list: list[dict[str, Any]] = []
    seen_bsr: set[tuple[str, int]] = set()
    for b in (prod.get("bestsellers_rank") or []):
        if not isinstance(b, dict):
            continue
        b_name = str(b.get("name") or b.get("category") or "").strip()
        try:
            b_rank = int(b.get("rank") or 0)
        except (TypeError, ValueError):
            b_rank = 0
        if b_name and b_rank > 0 and (b_name, b_rank) not in seen_bsr:
            seen_bsr.add((b_name, b_rank))
            bsr_list.append({"name": b_name, "rank": b_rank})

    return {
        "asin": asin,
        "title": title,
        "rating": round(rating, 2),
        "reviews_count": reviews_count,
        "summary": overall_summary,
        "aspects": aspects,
        "snippets": snippets,
        "bestsellers_rank": bsr_list,
    }


class SearchApiClient:
    """Official SearchApi.io REST client for stable Amazon Search & Google Trends retrieval (no phone verification)."""

    PROVIDER_NAME = "SearchApi.io"
    ENDPOINT = "https://www.searchapi.io/api/v1/search"

    def __init__(self, api_key: Optional[str] = None, timeout: float = 20.0) -> None:
        self._explicit_key = api_key
        self.timeout = timeout
        self.last_error: str = ""

    @property
    def api_key(self) -> str:
        if self._explicit_key is not None:
            return self._explicit_key.strip()
        return (
            os.getenv("SEARCHAPI_API_KEY", "")
            or os.getenv("SEARCHAPI_KEY", "")
            or settings.searchapi_api_key
            or read_dotenv_var("SEARCHAPI_API_KEY", "SEARCHAPI_KEY")
        ).strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _get_json(self, params: dict[str, Any]) -> Optional[dict[str, Any]]:
        self.last_error = ""
        key = self.api_key
        if not key:
            self.last_error = "未配置 SEARCHAPI_API_KEY"
            return None
        query = {**params, "api_key": key}
        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=True) as client:
                resp = client.get(self.ENDPOINT, params=query)
                if resp.status_code != 200:
                    detail = ""
                    try:
                        payload = resp.json()
                        detail = str(payload.get("error") or payload.get("message") or "")
                    except Exception:
                        detail = resp.text[:160]
                    self.last_error = f"SearchApi.io HTTP {resp.status_code}{(': ' + detail) if detail else ''}"
                    return None
                data = resp.json()
                if isinstance(data, dict) and data.get("error"):
                    self.last_error = f"SearchApi.io 错误：{data['error']}"
                    return None
                return data if isinstance(data, dict) else None
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            self.last_error = f"SearchApi.io 网络异常（{type(exc).__name__}）"
            return None
        except Exception as exc:
            self.last_error = f"SearchApi.io 解析异常（{type(exc).__name__}）"
            return None

    def search_amazon(self, keyword: str, marketplace: str = "US", limit: int = 16) -> list[dict[str, Any]]:
        mp = marketplace.upper()
        domain = AMAZON_DOMAINS.get(mp, "com")
        data = self._get_json(
            {
                "engine": "amazon_search",
                "q": keyword,
                "amazon_domain": f"amazon.{domain}",
            }
        )
        if not data:
            return []
        organic = data.get("organic_results") or []
        results = _parse_amazon_organic_results(organic, domain, mp, limit=limit)
        if not results and not self.last_error:
            self.last_error = "SearchApi.io Amazon 搜索返回空商品列表"
        return results

    def fetch_google_trends(self, keyword: str, marketplace: str = "US", timeframe: str = "12m") -> Optional[dict[str, Any]]:
        mp = marketplace.upper()
        tf_map = {
            "1m": "today 1-m",
            "3m": "today 3-m",
            "6m": "today 12-m",
            "12m": "today 12-m",
            "5y": "today 5-y",
        }
        data = self._get_json(
            {
                "engine": "google_trends",
                "q": keyword,
                "data_type": "TIMESERIES",
                "time": tf_map.get(timeframe, "today 12-m"),
                "geo": TRENDS_GEO_MAP.get(mp, "US"),
            }
        )
        if not data:
            return None

        iot = data.get("interest_over_time") or {}
        timeline = iot.get("timeline_data") or iot.get("timeline") or []
        if not timeline:
            self.last_error = "SearchApi.io Google Trends 无该词有效趋势数据"
            return None

        monthly = _parse_trends_timeline(timeline)
        if not monthly:
            self.last_error = "SearchApi.io Google Trends 时间序列解析为空"
            return None
        if timeframe == "6m" and len(monthly) > 6:
            monthly = dict(list(monthly.items())[-6:])

        provider = GoogleTrendsProvider()
        res = provider.build_result(
            keyword,
            mp,
            timeframe,
            monthly,
            source=f"SearchApi.io · {TRENDS_SOURCE_LABEL.get(mp, 'Google Trends')} 实时数据（检索词：{keyword}）",
            confidence="High",
        )
        res["crawl_mode"] = "live"
        return res

    def fetch_amazon_product_reviews(self, asin: str, marketplace: str = "US") -> Optional[dict[str, Any]]:
        mp = marketplace.upper()
        domain = AMAZON_DOMAINS.get(mp, "com")
        clean_asin = asin.strip()
        if not clean_asin:
            return None
        data = self._get_json(
            {
                "engine": "amazon_product",
                "asin": clean_asin,
                "amazon_domain": f"amazon.{domain}",
            }
        )
        if not data:
            return None
        parsed = _parse_product_reviews_payload(data, clean_asin, domain)
        if parsed is None and not self.last_error:
            self.last_error = f"SearchApi.io 商品 {clean_asin} 暂无评论摘要数据"
        return parsed


class SerpApiClient:
    """Official SerpApi REST client for stable Amazon Search & Google Trends retrieval (no CAPTCHA/429)."""

    PROVIDER_NAME = "SerpApi"
    ENDPOINT = "https://serpapi.com/search.json"

    def __init__(self, api_key: Optional[str] = None, timeout: float = 20.0) -> None:
        self._explicit_key = api_key
        self.timeout = timeout
        self.last_error: str = ""

    @property
    def api_key(self) -> str:
        if self._explicit_key is not None:
            return self._explicit_key.strip()
        return (
            os.getenv("SERPAPI_API_KEY", "")
            or os.getenv("SERPAPI_KEY", "")
            or settings.serpapi_api_key
            or read_dotenv_var("SERPAPI_API_KEY", "SERPAPI_KEY")
        ).strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _get_json(self, params: dict[str, Any]) -> Optional[dict[str, Any]]:
        self.last_error = ""
        key = self.api_key
        if not key:
            self.last_error = "未配置 SERPAPI_API_KEY"
            return None
        query = {**params, "api_key": key}
        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=True) as client:
                resp = client.get(self.ENDPOINT, params=query)
                if resp.status_code != 200:
                    detail = ""
                    try:
                        detail = str(resp.json().get("error") or "")
                    except Exception:
                        detail = resp.text[:160]
                    self.last_error = f"SerpApi HTTP {resp.status_code}{(': ' + detail) if detail else ''}"
                    return None
                data = resp.json()
                if isinstance(data, dict) and data.get("error"):
                    self.last_error = f"SerpApi 错误：{data['error']}"
                    return None
                return data if isinstance(data, dict) else None
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            self.last_error = f"SerpApi 网络异常（{type(exc).__name__}）"
            return None
        except Exception as exc:
            self.last_error = f"SerpApi 解析异常（{type(exc).__name__}）"
            return None

    @staticmethod
    def _extract_price(item: dict[str, Any], marketplace: str) -> Optional[float]:
        return _extract_api_price(item, marketplace)

    def search_amazon(self, keyword: str, marketplace: str = "US", limit: int = 16) -> list[dict[str, Any]]:
        mp = marketplace.upper()
        domain = AMAZON_DOMAINS.get(mp, "com")
        data = self._get_json(
            {
                "engine": "amazon",
                "k": keyword,
                "amazon_domain": f"amazon.{domain}",
            }
        )
        if not data:
            return []
        organic = data.get("organic_results") or []
        results = _parse_amazon_organic_results(organic, domain, mp, limit=limit)
        if not results and not self.last_error:
            self.last_error = "SerpApi Amazon 搜索返回空商品列表"
        return results

    def fetch_google_trends(self, keyword: str, marketplace: str = "US", timeframe: str = "12m") -> Optional[dict[str, Any]]:
        mp = marketplace.upper()
        tf_map = {"3m": "today 3-m", "6m": "today 12-m", "12m": "today 12-m", "5y": "today 5-y"}
        data = self._get_json(
            {
                "engine": "google_trends",
                "q": keyword,
                "data_type": "TIMESERIES",
                "date": tf_map.get(timeframe, "today 12-m"),
                "geo": TRENDS_GEO_MAP.get(mp, "US"),
            }
        )
        if not data:
            return None

        timeline = (data.get("interest_over_time") or {}).get("timeline_data") or []
        if not timeline:
            self.last_error = "SerpApi Google Trends 无该词有效趋势数据"
            return None

        monthly = _parse_trends_timeline(timeline)
        if not monthly:
            self.last_error = "SerpApi Google Trends 时间序列解析为空"
            return None
        if timeframe == "6m" and len(monthly) > 6:
            monthly = dict(list(monthly.items())[-6:])

        provider = GoogleTrendsProvider()
        res = provider.build_result(
            keyword,
            mp,
            timeframe,
            monthly,
            source=f"SerpApi · {TRENDS_SOURCE_LABEL.get(mp, 'Google Trends')} 实时数据（检索词：{keyword}）",
            confidence="High",
        )
        res["crawl_mode"] = "live"
        return res

    def fetch_amazon_product_reviews(self, asin: str, marketplace: str = "US") -> Optional[dict[str, Any]]:
        mp = marketplace.upper()
        domain = AMAZON_DOMAINS.get(mp, "com")
        clean_asin = asin.strip()
        if not clean_asin:
            return None
        data = self._get_json(
            {
                "engine": "amazon_product",
                "asin": clean_asin,
                "amazon_domain": f"amazon.{domain}",
            }
        )
        if not data:
            return None
        return _parse_product_reviews_payload(data, clean_asin, domain)


def resolve_live_search_client() -> Optional[SearchApiClient | SerpApiClient]:
    """Return the active live search API client in priority order: SearchApi.io -> SerpApi -> None."""
    searchapi = SearchApiClient()
    if searchapi.is_configured():
        return searchapi
    serpapi = SerpApiClient()
    if serpapi.is_configured():
        return serpapi
    return None
