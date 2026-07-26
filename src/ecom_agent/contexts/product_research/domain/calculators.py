"""Deterministic calculators for Product Research (FR-006, FR-010, FR-012)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ecom_agent.shared.money import round_money, safe_ratio_pct, to_decimal

# FR-010: Size-tier FBA fulfillment fee schedule (USD)
FBA_FEE_TABLE: dict[str, dict[str, Decimal]] = {
    "small_standard": {"base": Decimal("3.22"), "per_lb": Decimal("0.32"), "storage": Decimal("0.45")},
    "large_standard": {"base": Decimal("4.75"), "per_lb": Decimal("0.42"), "storage": Decimal("0.78")},
    "oversize": {"base": Decimal("9.73"), "per_lb": Decimal("0.65"), "storage": Decimal("1.85")},
}

CATEGORY_REFERRAL_RATES: dict[str, Decimal] = {
    "default": Decimal("0.15"),
    "electronics": Decimal("0.08"),
    "computers": Decimal("0.08"),
    "pet_supplies": Decimal("0.15"),
    "home_kitchen": Decimal("0.15"),
    "apparel": Decimal("0.17"),
}


def determine_size_tier(weight_lb: float, length_in: float, width_in: float, height_in: float) -> str:
    dims = sorted([length_in, width_in, height_in], reverse=True)
    if weight_lb <= 1.0 and dims[0] <= 15 and dims[1] <= 12 and dims[2] <= 0.75:
        return "small_standard"
    if weight_lb <= 20.0 and dims[0] <= 18 and dims[1] <= 14 and dims[2] <= 8:
        return "large_standard"
    return "oversize"


# Multi-marketplace currency, FX (CNY per 1 local unit) & FBA local fee scale
MARKETPLACE_CURRENCY_CONFIG: dict[str, dict[str, Any]] = {
    "US": {"currency": "USD", "symbol": "$", "cny_per_unit": Decimal("7.20"), "fba_scale": Decimal("1.00"), "default_price": 29.99, "default_cost_local": 8.50, "default_freight_local": 2.40},
    "UK": {"currency": "GBP", "symbol": "£", "cny_per_unit": Decimal("9.20"), "fba_scale": Decimal("0.78"), "default_price": 24.99, "default_cost_local": 6.65, "default_freight_local": 1.90},
    "DE": {"currency": "EUR", "symbol": "€", "cny_per_unit": Decimal("7.80"), "fba_scale": Decimal("0.92"), "default_price": 27.99, "default_cost_local": 7.85, "default_freight_local": 2.20},
    "JP": {"currency": "JPY", "symbol": "JPY ¥", "cny_per_unit": Decimal("0.048"), "fba_scale": Decimal("150.00"), "default_price": 4480.0, "default_cost_local": 1275.0, "default_freight_local": 360.0},
    "CA": {"currency": "CAD", "symbol": "C$", "cny_per_unit": Decimal("5.20"), "fba_scale": Decimal("1.38"), "default_price": 39.99, "default_cost_local": 11.75, "default_freight_local": 3.30},
}


def get_marketplace_currency(marketplace: str = "US") -> dict[str, Any]:
    return MARKETPLACE_CURRENCY_CONFIG.get(marketplace.upper(), MARKETPLACE_CURRENCY_CONFIG["US"])


def calculate_fba_profit(
    selling_price: float = 29.99,
    cost_price: float = 8.50,
    weight_lb: float = 1.6,
    length_in: float = 8.0,
    width_in: float = 7.5,
    height_in: float = 5.5,
    category: str = "pet_supplies",
    marketplace: str = "US",
    shipping_freight: float = 2.40,
    duty_rate: float = 0.05,
    currency: str | None = None,
    ad_rate_pct: float = 0.0,
    return_rate_pct: float = 0.0,
) -> dict[str, Any]:
    """FR-010: Deterministic multi-marketplace FBA fee & profit calculator with CNY equivalent."""
    mp = marketplace.upper()
    cfg = get_marketplace_currency(mp)
    resolved_currency = currency or str(cfg["currency"])
    symbol = str(cfg["symbol"])
    cny_rate: Decimal = cfg["cny_per_unit"]
    fba_scale: Decimal = cfg["fba_scale"]

    price = to_decimal(selling_price)
    cost = to_decimal(cost_price)
    freight = to_decimal(shipping_freight)
    duty_r = to_decimal(duty_rate)
    ad_r = max(Decimal("0"), to_decimal(ad_rate_pct)) / Decimal("100")
    ret_r = max(Decimal("0"), to_decimal(return_rate_pct)) / Decimal("100")

    rate = CATEGORY_REFERRAL_RATES.get(category.lower(), CATEGORY_REFERRAL_RATES["default"])
    min_referral = round_money(Decimal("0.30") * fba_scale)
    referral_fee = max(min_referral, round_money(price * rate))

    size_tier = determine_size_tier(weight_lb, length_in, width_in, height_in)
    tier_cfg = FBA_FEE_TABLE[size_tier]
    extra_lb = max(Decimal("0"), to_decimal(weight_lb) - Decimal("1"))
    fba_fulfillment = round_money((tier_cfg["base"] + extra_lb * tier_cfg["per_lb"]) * fba_scale)
    storage_fee = round_money(tier_cfg["storage"] * fba_scale)
    import_duty = round_money(cost * duty_r)

    total_fees = round_money(referral_fee + fba_fulfillment + storage_fee + freight + import_duty)
    total_cost = round_money(cost + total_fees)
    # Pre-ad / pre-return FBA product gross profit (FR-010 baseline)
    net_profit = round_money(price - total_cost)
    margin = safe_ratio_pct(net_profit, price, decimals=2)

    ad_fee = round_money(price * ad_r)
    return_loss = round_money(price * ret_r)
    operating_net_profit = round_money(net_profit - ad_fee - return_loss)
    operating_margin = safe_ratio_pct(operating_net_profit, price, decimals=2)

    return {
        "marketplace": mp,
        "currency": resolved_currency,
        "currency_symbol": symbol,
        "fx_to_cny": float(cny_rate),
        "size_tier": size_tier,
        "weight_lb": float(round_money(to_decimal(weight_lb))),
        "length_in": float(round_money(to_decimal(length_in))),
        "width_in": float(round_money(to_decimal(width_in))),
        "height_in": float(round_money(to_decimal(height_in))),
        "duty_rate_pct": float(round_money(duty_r * Decimal("100"))),
        "selling_price": float(round_money(price)),
        "cost_price": float(round_money(cost)),
        "cost_price_cny": float(round_money(cost * cny_rate)),
        "referral_fee": float(referral_fee),
        "referral_rate_pct": float(rate * Decimal(100)),
        "fba_fulfillment": float(fba_fulfillment),
        "storage_fee": float(storage_fee),
        "shipping_freight": float(round_money(freight)),
        "shipping_freight_cny": float(round_money(freight * cny_rate)),
        "import_duty": float(import_duty),
        "total_fees": float(total_fees),
        "net_profit": float(net_profit),
        "net_profit_cny": float(round_money(net_profit * cny_rate)),
        "profit_margin": float(margin) if margin is not None else 0.0,
        "ad_rate_pct": float(to_decimal(ad_rate_pct)),
        "return_rate_pct": float(to_decimal(return_rate_pct)),
        "ad_fee": float(ad_fee),
        "return_loss": float(return_loss),
        "operating_net_profit": float(operating_net_profit),
        "operating_net_profit_cny": float(round_money(operating_net_profit * cny_rate)),
        "operating_margin": float(operating_margin) if operating_margin is not None else 0.0,
    }


def calculate_composite_score(
    keyword: str,
    demand_score: float,
    trend_score: float,
    competition_score: float,
    profit_score: float,
    supply_chain_score: float,
) -> dict[str, Any]:
    """FR-012: Five-dimension weighted scoring model (30% / 15% / 25% / 20% / 10%)."""
    weights = {
        "market_demand": 0.30,
        "trend": 0.15,
        "competition": 0.25,
        "profit": 0.20,
        "supply_chain": 0.10,
    }
    clamped = {
        "market_demand": max(0.0, min(100.0, round(demand_score, 1))),
        "trend": max(0.0, min(100.0, round(trend_score, 1))),
        "competition": max(0.0, min(100.0, round(competition_score, 1))),
        "profit": max(0.0, min(100.0, round(profit_score, 1))),
        "supply_chain": max(0.0, min(100.0, round(supply_chain_score, 1))),
    }
    overall = round(sum(clamped[k] * weights[k] for k in weights), 2)

    if overall >= 80:
        grade, action, summary = "A", "go", "强烈推荐：需求、利润与竞争结构良好，建议进入打样与小批量试单。"
    elif overall >= 65:
        grade, action, summary = "B", "go", "推荐：具备可行市场机会，建议围绕差评痛点做差异化微创新后试销。"
    elif overall >= 50:
        grade, action, summary = "C", "caution", "谨慎：存在竞争或利润短板，建议进一步核验样品报价与长尾词后再定。"
    else:
        grade, action, summary = "D", "abandon", "不建议：综合机会偏弱，建议放弃或更换细分赛道。"

    return {
        "keyword": keyword,
        "overall_score": overall,
        "score_breakdown": clamped,
        "weights": weights,
        "grade": grade,
        "recommendation": action,
        "advice": summary,
    }


CATEGORY_TREE: list[dict[str, Any]] = [
    {
        "node_id": "2619533011",
        "name": "Pet Supplies (宠物用品)",
        "level": 1,
        "bsr_benchmark": "Top 100 ≈ 3,200 单/月",
        "estimated_category_size": "大型高复购类目（估算）",
        "keywords": ["宠物", "猫", "狗", "pet", "cat", "dog", "饮水机", "猫砂"],
        "children": [
            {
                "node_id": "2975241011",
                "name": "Cats (猫咪用品)",
                "level": 2,
                "bsr_benchmark": "Top 100 ≈ 1,800 单/月",
                "estimated_category_size": "核心细分赛道",
                "children": [
                    {
                        "node_id": "2975265011",
                        "name": "Feeding & Watering Supplies (喂食与饮水)",
                        "level": 3,
                        "bsr_benchmark": "Top 50 ≈ 1,100 单/月",
                        "estimated_category_size": "中高容量刚需",
                        "children": [
                            {
                                "node_id": "2975269011",
                                "name": "Cat Fountains (宠物/猫咪自动饮水机)",
                                "level": 4,
                                "bsr_benchmark": "Top 20 ≈ 850~2,400 单/月",
                                "estimated_category_size": "垂直高增长细分类目（含滤芯耗材复购）",
                                "children": [],
                            }
                        ],
                    }
                ],
            }
        ],
    },
    {
        "node_id": "172282",
        "name": "Electronics (消费电子)",
        "level": 1,
        "bsr_benchmark": "Top 100 ≈ 5,000 单/月",
        "estimated_category_size": "超大型红海类目（高退货/合规敏感）",
        "keywords": ["耳机", "headphone", "mouse", "鼠标", "音箱", "充电", "3c"],
        "children": [
            {
                "node_id": "172541",
                "name": "Headphones & Earbuds (耳机)",
                "level": 2,
                "bsr_benchmark": "Top 50 ≈ 2,600 单/月",
                "estimated_category_size": "品牌集中度高",
                "children": [
                    {
                        "node_id": "12097479011",
                        "name": "Over-Ear Wireless Headphones (头戴式无线耳机)",
                        "level": 3,
                        "bsr_benchmark": "Top 20 ≈ 1,500 单/月",
                        "estimated_category_size": "中高客单价细分",
                        "children": [],
                    }
                ],
            }
        ],
    },
    {
        "node_id": "7141123011",
        "name": "Clothing, Shoes & Jewelry (服饰鞋包)",
        "level": 1,
        "bsr_benchmark": "Top 100 ≈ 2,800 单/月",
        "estimated_category_size": "海量长尾尺码类目",
        "keywords": ["t恤", "服装", "shirt", "衣服", "棉"],
        "children": [
            {
                "node_id": "1040658",
                "name": "Men's Fashion -> T-Shirts (男士基础 T 恤)",
                "level": 2,
                "bsr_benchmark": "Top 50 ≈ 950 单/月",
                "estimated_category_size": "高频走量，关注尺码退货率",
                "children": [],
            }
        ],
    },
    {
        "node_id": "1055398",
        "name": "Home & Kitchen (家居厨房)",
        "level": 1,
        "bsr_benchmark": "Top 100 ≈ 4,200 单/月",
        "estimated_category_size": "大盘刚需类目",
        "keywords": ["家居", "厨房", "炸锅", "榨汁", "露营", "灯"],
        "children": [
            {
                "node_id": "284507",
                "name": "Kitchen & Dining -> Small Appliances (厨房小家电)",
                "level": 2,
                "bsr_benchmark": "Top 50 ≈ 1,300 单/月",
                "estimated_category_size": "功能差异化空间大",
                "children": [],
            }
        ],
    },
]


def lookup_category_tree(keyword: str = "", depth: int = 4) -> list[dict[str, Any]]:
    """FR-006: Return full root category tree or matched branch truncated to depth."""
    def _trim(node: dict[str, Any], max_depth: int) -> dict[str, Any]:
        return {
            "node_id": node["node_id"],
            "name": node["name"],
            "level": node["level"],
            "bsr_benchmark": node["bsr_benchmark"],
            "estimated_category_size": node["estimated_category_size"],
            "children": [_trim(c, max_depth) for c in node.get("children", [])] if node["level"] < max_depth else [],
        }

    kw = keyword.strip().lower()
    if not kw:
        return [_trim(root, depth) for root in CATEGORY_TREE]

    matched = [
        _trim(root, depth)
        for root in CATEGORY_TREE
        if any(tag in kw for tag in root.get("keywords", []))
        or kw in root["name"].lower()
    ]
    if matched:
        return matched
    return [
        {
            "node_id": "CUSTOM-ROOT",
            "name": f"Health, Lifestyle & Specialty ({keyword} 对应细分赛道·待站点实测确认)",
            "level": 1,
            "bsr_benchmark": "Top 100 ≈ 需结合目标站点实际类目排名核验",
            "estimated_category_size": "垂直细分品类（估算参考）",
            "children": [
                {
                    "node_id": "CUSTOM-SUB-1",
                    "name": f"{keyword} 专项末级子类目",
                    "level": 2,
                    "bsr_benchmark": "Top 50 ≈ 请以亚马逊后台类目树与选品工具实测为准",
                    "estimated_category_size": "建议核查类目限制与合规准入要求",
                    "children": [],
                }
            ],
        }
    ]
