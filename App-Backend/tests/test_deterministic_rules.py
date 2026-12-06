from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.services.coverage_rules import assess_coverage, calculate_deductible, calculate_remaining_limit
from app.services.estimate import calculate_estimate


@pytest.mark.parametrize("secret", [None, "short", "replace-with-" + "x" * 32])
def test_settings_reject_missing_or_unsafe_secret(monkeypatch, secret):
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    if secret is not None:
        monkeypatch.setenv("SESSION_SECRET", secret)
    with pytest.raises(ValidationError, match="session_secret"):
        Settings(_env_file=None)


@pytest.mark.parametrize("url", [
    "postgresql://app:app@localhost/claims", "postgresql+pg8000://app:app@/claims",
])
def test_settings_require_valid_pg8000_url(url):
    with pytest.raises(ValidationError, match="database_url") as error:
        Settings(_env_file=None, session_secret="s" * 32, database_url=url)
    assert url not in str(error.value)


@pytest.mark.parametrize(("incident", "reported", "period", "reporting"), [
    ("2026-01-01", "2026-01-31", "covered", "covered"),
    ("2026-01-01", "2026-02-01", "covered", "unclear"),
    ("2026-12-31", "2027-01-01", "covered", "covered"),
    ("2025-12-31", "2026-01-01", "excluded", "covered"),
    ("2027-01-01", "2027-01-02", "excluded", "covered"),
    (None, "2026-01-01", "unclear", "unclear"),
])
def test_coverage_and_reporting_boundaries(incident, reported, period, reporting):
    policy = {"effective_from": "2026-01-01", "effective_to": "2026-12-31"}
    facts = {"incident_date": incident, "reported_date": reported}
    rules = {rule.rule_id: rule.outcome for rule in assess_coverage(facts, policy)}
    assert rules["coverage_period"] == period
    assert rules["reporting_window"] == reporting


@pytest.mark.parametrize(("fact", "rule"), [
    ("wear_or_gradual", "wear_exclusion"), ("pre_inception_damage", "pre_inception_damage"),
    ("intentional_by_insured", "intentional_damage"), ("consequential_loss", "consequential_loss"),
    ("loss_of_use", "loss_of_use"), ("depreciation", "depreciation"),
    ("routine_maintenance", "routine_maintenance"), ("personal_belongings", "personal_belongings"),
    ("invalid_licence_for_vehicle", "licence_class"), ("intoxication_established", "intoxication"),
    ("paid_commercial_carriage", "commercial_use"),
])
@pytest.mark.parametrize(("value", "expected"), [(None, "unclear"), (True, "excluded"), (False, "covered")])
def test_exclusions_require_established_facts(fact, rule, value, expected):
    actual = {item.rule_id: item.outcome for item in assess_coverage({fact: value}, {"use_type": "private"})}
    assert actual[rule] == expected


@pytest.mark.parametrize(("driver", "expected"), [(True, 8250), (False, 6250), (None, None)])
def test_scheduled_special_excess_needs_verified_driver_fact(driver, expected):
    policy = {"voluntary_excess_paise": 125_000, "young_driver_excess": True}
    facts = {"young_or_inexperienced_driver": driver}
    assert calculate_deductible(policy, facts)["total_excess"] == expected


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
    partial = calculate_estimate([item, {**item, "item_code": "UNLISTED"}], rates, remaining_limit=remaining)
    assert partial["gross_estimate"] is None and partial["indicative_net"] is None
