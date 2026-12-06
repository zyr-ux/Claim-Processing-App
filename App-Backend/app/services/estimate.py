from decimal import Decimal, ROUND_HALF_UP
from typing import Any


MONEY = Decimal("0.01")
TAX_RATE = Decimal("0.18")


def calculate_estimate(
    items: list[dict[str, Any]],
    rate_card: dict[str, dict[str, Any]],
    standard_excess: Decimal | int | str = 5000,
    voluntary_excess: Decimal | int | str = 0,
    special_excess: Decimal | int | str | None = 0,
    remaining_limit: Decimal | int | str | None = None,
) -> dict[str, Any]:
    lines = []
    subtotal = Decimal(0)
    unknown_items = []
    for item in items:
        code = item.get("item_code")
        quantity = _decimal(item.get("quantity", 1))
        rate = rate_card.get(code)
        if item.get("visible_damage") is not True:
            unknown_items.append(item)
            lines.append(
                {
                    "item_code": code,
                    "quantity": item.get("quantity", 1),
                    "amount": None,
                    "status": "visible_damage_not_verified",
                }
            )
            continue
        if rate is None or quantity is None or quantity <= 0:
            unknown_items.append(item)
            lines.append(
                {
                    "item_code": code,
                    "quantity": item.get("quantity", 1),
                    "amount": None,
                    "status": "unknown_rate_or_quantity",
                }
            )
            continue
        parts = _decimal(rate.get("parts_inr"))
        hours = _decimal(rate.get("labour_hours"))
        hourly_rate = _decimal(rate.get("labour_rate_inr_per_hour"))
        if parts is None or hours is None or hourly_rate is None:
            unknown_items.append(item)
            lines.append(
                {
                    "item_code": code,
                    "quantity": item.get("quantity", 1),
                    "amount": None,
                    "status": "incomplete_rate",
                }
            )
            continue
        if min(parts, hours, hourly_rate) < 0:
            raise ValueError("Rate-card amounts and hours must be non-negative")
        amount = (parts + hours * hourly_rate) * quantity
        subtotal += amount
        lines.append(
            {
                "item_code": code,
                "quantity": quantity,
                "amount": _money(amount),
                "status": "priced",
            }
        )

    tax = _money(subtotal * TAX_RATE)
    gross = _money(subtotal + tax)
    excess_values = [_decimal(value) for value in (standard_excess, voluntary_excess, special_excess)]
    if any(value is not None and value < 0 for value in excess_values):
        raise ValueError("Excess values must be non-negative amounts")
    known_excess = [value for value in excess_values if value is not None]
    total_excess = _money(sum(known_excess, Decimal(0))) if len(known_excess) == len(excess_values) else None
    net_before_limit = max(Decimal(0), gross - total_excess) if total_excess is not None else None
    remaining = _decimal(remaining_limit) if remaining_limit is not None else None
    if remaining is not None and remaining < 0:
        raise ValueError("Remaining limit must be non-negative")
    net = (
        _money(min(net_before_limit, remaining))
        if remaining is not None and net_before_limit is not None
        else _money(net_before_limit)
        if net_before_limit is not None
        else None
    )
    flags = ["unknown_line_items_preserved"] if unknown_items else []
    if remaining is None:
        flags.append("remaining_limit_unknown")
        net = None
    if any(item.get("status") != "priced" for item in lines):
        flags.append("known_amount_is_partial")
        net = None
    if total_excess is None:
        flags.append("total_excess_unknown")
        net = None
    if net_before_limit is not None and net is not None and net_before_limit > net:
        flags.append("capped_by_remaining_limit")
    return {
        "currency": "INR",
        "lines": lines,
        "unknown_items": unknown_items,
        "parts_and_labour_subtotal": _money(subtotal),
        "training_tax_rate": TAX_RATE,
        "training_tax": tax,
        "gross_estimate": None if unknown_items else gross,
        "total_excess_applied_once": total_excess,
        "indicative_net": net,
        "remaining_limit": _money(remaining) if remaining is not None else None,
        "flags": flags,
        "is_settlement_offer": False,
    }


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
    except (ArithmeticError, ValueError) as exc:
        raise ValueError("Amounts and quantities must be decimal numbers") from exc
    if not amount.is_finite():
        raise ValueError("Amounts and quantities must be finite decimal numbers")
    return amount


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY, rounding=ROUND_HALF_UP)
