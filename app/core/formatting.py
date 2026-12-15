"""Human-readable number formatting for generated narrative text."""

from __future__ import annotations

import math


def format_number(value: float | int | None) -> str:
    """Thousands separators and sensible precision: 486026.93 -> '486,026.93', 3126 -> '3,126'."""
    if value is None:
        return "n/a"
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(f):
        return "n/a"
    if f.is_integer():
        return f"{int(f):,}"
    if abs(f) >= 1:
        return f"{f:,.2f}"
    return f"{f:.4g}"


def format_percent(value: float | int | None, signed: bool = False) -> str:
    if value is None:
        return "n/a"
    f = float(value)
    text = f"{abs(f):.1f}%"
    if not signed:
        return f"{f:.1f}%"
    if f > 0:
        return f"+{text}"
    if f < 0:
        return f"−{text}"
    return text


def humanize_identifier(name: str) -> str:
    """'product_category' -> 'product category'."""
    return name.replace("_", " ").strip()


def pluralize(noun: str) -> str:
    """Naive English plural for the last word of a phrase ('product category' -> 'product categories')."""
    head, _, last = noun.rpartition(" ")
    if not last:
        return noun
    if last.endswith("s"):
        plural = last
    elif last.endswith("y") and len(last) > 1 and last[-2] not in "aeiou":
        plural = last[:-1] + "ies"
    elif last.endswith(("x", "ch", "sh")):
        plural = last + "es"
    else:
        plural = last + "s"
    return f"{head} {plural}" if head else plural
