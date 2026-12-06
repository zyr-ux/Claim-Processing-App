import pytest

from app.services.coverage_rules import assess_coverage


@pytest.mark.parametrize(
    ("incident", "reported", "period", "reporting"),
    [
        ("2026-01-01", "2026-01-31", "covered", "covered"),
        ("2026-01-01", "2026-02-01", "covered", "unclear"),
        ("2026-12-31", "2027-01-01", "covered", "covered"),
        ("2025-12-31", "2026-01-01", "excluded", "covered"),
        ("2027-01-01", "2027-01-02", "excluded", "covered"),
        (None, "2026-01-01", "unclear", "unclear"),
    ],
)
def test_coverage_and_reporting_boundaries(incident, reported, period, reporting):
    policy = {"effective_from": "2026-01-01", "effective_to": "2026-12-31"}
    facts = {"incident_date": incident, "reported_date": reported}
    rules = {rule.rule_id: rule.outcome for rule in assess_coverage(facts, policy)}
    assert rules["coverage_period"] == period
    assert rules["reporting_window"] == reporting


@pytest.mark.parametrize(
    ("fact", "rule"),
    [
        ("wear_or_gradual", "wear_exclusion"),
        ("pre_inception_damage", "pre_inception_damage"),
        ("intentional_by_insured", "intentional_damage"),
        ("consequential_loss", "consequential_loss"),
        ("loss_of_use", "loss_of_use"),
        ("depreciation", "depreciation"),
        ("routine_maintenance", "routine_maintenance"),
        ("personal_belongings", "personal_belongings"),
        ("invalid_licence_for_vehicle", "licence_class"),
        ("intoxication_established", "intoxication"),
        ("paid_commercial_carriage", "commercial_use"),
    ],
)
@pytest.mark.parametrize(
    ("value", "expected"), [(None, "unclear"), (True, "excluded"), (False, "covered")]
)
def test_exclusions_require_established_facts(fact, rule, value, expected):
    actual = {
        item.rule_id: item.outcome
        for item in assess_coverage({fact: value}, {"use_type": "private"})
    }
    assert actual[rule] == expected
