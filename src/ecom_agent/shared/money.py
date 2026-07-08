"""Exact monetary arithmetic using integer cents and Decimal (FR-045 & Rule 9.3.3).

All monetary calculations keep original integer cents or Decimal strings, never
using binary float for bookkeeping. Threshold checks operate on full Decimal
precision, separate from display rounding (2 decimal places, ROUND_HALF_UP).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Optional, Union

NumericLike = Union[int, str, Decimal, float]

TWO_PLACES = Decimal("0.01")
FOUR_PLACES = Decimal("0.0001")


def to_decimal(value: NumericLike) -> Decimal:
    """Convert string/int/Decimal/float safely into Decimal without binary noise."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        try:
            return Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"无法解析金额数值: {value!r}") from exc
    return Decimal(str(value))


def cents_to_decimal(cents: int) -> Decimal:
    """Convert integer minor units (cents) into exact major-unit Decimal."""
    if not isinstance(cents, int):
        raise TypeError(f"分币金额必须为整数 int，当前收到 {type(cents).__name__}")
    return (Decimal(cents) / Decimal(100)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def decimal_to_cents(amount: NumericLike) -> int:
    """Convert major-unit amount into exact integer cents with ROUND_HALF_UP."""
    dec = to_decimal(amount) * Decimal(100)
    return int(dec.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def round_money(amount: NumericLike) -> Decimal:
    """Unified output rounding for display currency amounts (2 decimal places)."""
    return to_decimal(amount).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def format_money(amount: NumericLike, currency: str = "") -> str:
    """Format Decimal amount uniformly to 2 decimal places."""
    rounded = round_money(amount)
    return f"{rounded:.2f} {currency}".strip() if currency else f"{rounded:.2f}"


def safe_ratio_pct(
    numerator: NumericLike,
    denominator: NumericLike,
    decimals: int = 2,
) -> Optional[Decimal]:
    """Compute (numerator / denominator * 100) with Decimal; return None if denominator <= 0."""
    num = to_decimal(numerator)
    den = to_decimal(denominator)
    if den <= Decimal("0"):
        return None
    quant = Decimal("1").scaleb(-decimals)
    return ((num * Decimal(100)) / den).quantize(quant, rounding=ROUND_HALF_UP)


def safe_divide(
    numerator: NumericLike,
    denominator: NumericLike,
    decimals: int = 4,
) -> Optional[Decimal]:
    """Safe Decimal division; returns None when denominator == 0."""
    num = to_decimal(numerator)
    den = to_decimal(denominator)
    if den == Decimal("0"):
        return None
    quant = Decimal("1").scaleb(-decimals)
    return (num / den).quantize(quant, rounding=ROUND_HALF_UP)
