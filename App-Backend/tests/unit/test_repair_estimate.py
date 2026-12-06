from decimal import Decimal


from app.services.coverage_rules import calculate_remaining_limit
from app.services.estimate import calculate_estimate


def test_indicative_estimate_caps_and_preserves_unknowns():
    rate = {"parts_inr": "6500", "labour_hours": "3", "labour_rate_inr_per_hour": "900"}
    item = {"item_code": "BUMP-F", "quantity": 1, "visible_damage": True}
    rates = {"BUMP-F": rate}
    remaining = calculate_remaining_limit(previous_paid_own_damage=295_000)
    capped = calculate_estimate([item, item], rates, remaining_limit=remaining)
    assert capped["gross_estimate"] == Decimal("21712.00")
    assert capped["total_excess_applied_once"] == 5000
    assert capped["indicative_net"] == 5000
    assert calculate_estimate([item], rates, remaining_limit=0)["indicative_net"] == 0
    assert calculate_estimate([item], rates)["indicative_net"] is None
    partial = calculate_estimate(
        [item, {**item, "item_code": "UNLISTED"}], rates, remaining_limit=remaining
    )
    assert partial["gross_estimate"] is None and partial["indicative_net"] is None
