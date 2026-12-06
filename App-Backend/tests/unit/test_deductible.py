import pytest

from app.services.coverage_rules import calculate_deductible


@pytest.mark.parametrize(
    ("driver", "expected"), [(True, 8250), (False, 6250), (None, None)]
)
def test_scheduled_special_excess_needs_verified_driver_fact(driver, expected):
    policy = {"voluntary_excess_paise": 125_000, "young_driver_excess": True}
    facts = {"young_or_inexperienced_driver": driver}
    assert calculate_deductible(policy, facts)["total_excess"] == expected
