from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal


Outcome = Literal["covered", "excluded", "unclear"]
SPECIAL_EXCESS = Decimal("2000")
PERIOD_LIMIT = Decimal("300000")


@dataclass(frozen=True)
class RuleResult:
    outcome: Outcome
    rule_id: str
    explanation: str
    missing_facts: list[str]


def assess_coverage(
    claim_facts: dict[str, Any], policy: dict[str, Any]
) -> list[RuleResult]:
    results = []
    incident_date = _get_date(claim_facts.get("incident_date"))
    start = _get_date(policy.get("effective_from"))
    end = _get_date(policy.get("effective_to"))
    if incident_date is None or start is None or end is None:
        results.append(
            _unclear(
                "coverage_period",
                "Incident and policy effective dates are needed to determine coverage.",
                [
                    name
                    for name, value in (
                        ("incident_date", incident_date),
                        ("effective_from", start),
                        ("effective_to", end),
                    )
                    if value is None
                ],
            )
        )
    else:
        in_period = start <= incident_date <= end
        results.append(
            RuleResult(
                "covered" if in_period else "excluded",
                "coverage_period",
                "Incident date is checked against the inclusive policy period.",
                [],
            )
        )

    results.extend(
        _matching_rule(
            "insured_vehicle",
            "vehicle_registration",
            claim_facts.get("vehicle_registration"),
            policy.get("vehicle_registration"),
            "Scheduled vehicle must match the claim.",
        )
    )
    results.extend(
        _matching_rule(
            "named_insured",
            "named_insured",
            claim_facts.get("named_insured"),
            policy.get("named_insured"),
            "Named insured must match the policy schedule.",
        )
    )

    incident_type = claim_facts.get("incident_type")
    covered_events = {
        "collision",
        "impact",
        "overturning",
        "fire",
        "explosion",
        "lightning",
        "natural_event",
        "theft",
        "attempted_theft",
        "malicious_damage",
    }
    if incident_type is None:
        results.append(_unclear("covered_event", "Incident type must be verified.", ["incident_type"]))
    else:
        results.append(
            RuleResult(
                "covered" if _normalized(incident_type) in covered_events else "excluded",
                "covered_event",
                "Incident must be a listed insured event.",
                [],
            )
        )

    reported_date = _get_date(claim_facts.get("reported_date"))
    if incident_date is None or reported_date is None:
        results.append(
            _unclear(
                "reporting_window",
                "Incident and report dates are required to determine reporting timeliness.",
                [name for name, value in (("incident_date", incident_date), ("reported_date", reported_date)) if value is None],
            )
        )
    else:
        days_to_report = (reported_date - incident_date).days
        late = days_to_report > 30
        outcome = "unclear" if days_to_report < 0 or late else "covered"
        explanation = (
            "Report date precedes the incident date; verify conflicting dates."
            if days_to_report < 0
            else "Late notice requires manual review."
            if late
            else "Reported within 30 local calendar days."
        )
        results.append(RuleResult(outcome, "reporting_window", explanation, []))

    schedule_use = policy.get("use_type")
    actual_use = claim_facts.get("use_type")
    if schedule_use is None or actual_use is None:
        results.append(_unclear("permitted_use", "Vehicle use must be verified against the schedule.", ["use_type"]))
    elif _normalized(schedule_use) != _normalized(actual_use):
        results.append(RuleResult("unclear", "permitted_use", "Use mismatch requires manual review.", []))
    else:
        results.append(RuleResult("covered", "permitted_use", "Claim use matches the policy schedule.", []))

    for fact, rule_id, explanation in (
        ("wear_or_gradual", "wear_exclusion", "Wear, gradual deterioration or corrosion is excluded."),
        ("pre_inception_damage", "pre_inception_damage", "Damage predating policy inception is excluded."),
        ("intentional_by_insured", "intentional_damage", "Intentional damage by the insured is excluded."),
        ("consequential_loss", "consequential_loss", "Consequential loss is excluded."),
        ("loss_of_use", "loss_of_use", "Loss of use is excluded."),
        ("depreciation", "depreciation", "Depreciation is outside the covered repair estimate."),
        ("routine_maintenance", "routine_maintenance", "Routine maintenance is excluded."),
        ("personal_belongings", "personal_belongings", "Personal belongings are excluded."),
        ("invalid_licence_for_vehicle", "licence_class", "Driving without a valid licence for the vehicle class is excluded."),
        ("intoxication_established", "intoxication", "Intoxication must be established by competent evidence."),
    ):
        results.append(_boolean_exclusion(claim_facts, fact, rule_id, explanation))

    mechanical = claim_facts.get("mechanical_breakdown")
    caused_by_event = claim_facts.get("caused_by_covered_event")
    if mechanical is False:
        results.append(RuleResult("covered", "mechanical_breakdown", "No mechanical or electrical breakdown is established.", []))
    elif mechanical is True and caused_by_event is False:
        results.append(RuleResult("excluded", "mechanical_breakdown", "Mechanical or electrical breakdown not caused by an insured event is excluded.", []))
    elif mechanical is True and caused_by_event is True:
        results.append(RuleResult("covered", "mechanical_breakdown", "Breakdown caused by an insured event is not excluded by this clause.", []))
    else:
        missing = [name for name, value in (("mechanical_breakdown", mechanical), ("caused_by_covered_event", caused_by_event)) if value is None]
        results.append(_unclear("mechanical_breakdown", "The cause of any mechanical or electrical damage is unclear.", missing))

    commercial = claim_facts.get("paid_commercial_carriage")
    if commercial is True and _normalized(schedule_use) == "private":
        results.append(RuleResult("excluded", "commercial_use", "Paid commercial carriage under a private-use schedule is excluded.", []))
    elif commercial is None and _normalized(schedule_use) == "private":
        results.append(_unclear("commercial_use", "Paid commercial carriage must be established or ruled out.", ["paid_commercial_carriage"]))
    elif commercial is None or schedule_use is None:
        results.append(_unclear("commercial_use", "Vehicle schedule and use facts are required.", ["paid_commercial_carriage", "use_type"]))
    else:
        results.append(RuleResult("covered", "commercial_use", "Commercial-carriage exclusion does not apply to the verified schedule and use.", []))
    return results


def calculate_deductible(policy: dict[str, Any], claim_facts: dict[str, Any]) -> dict[str, Any]:
    standard = Decimal("5000")
    voluntary_paise = policy.get("voluntary_excess_paise")
    if voluntary_paise is None:
        voluntary = None
    else:
        voluntary = Decimal(voluntary_paise) / Decimal(100)
    special_schedule = policy.get("young_driver_excess")
    young_driver = claim_facts.get("young_or_inexperienced_driver")
    if special_schedule is None or (special_schedule is True and young_driver is None):
        special = None
    else:
        special = SPECIAL_EXCESS if special_schedule is True and young_driver is True else Decimal(0)
    complete = voluntary is not None and special is not None
    return {
        "currency": "INR",
        "standard_excess": standard,
        "voluntary_excess": voluntary,
        "special_excess": special,
        "total_excess": standard + voluntary + special if complete else None,
        "applied_once_per_claim": True,
        "unknown_facts": [
            name
            for name, value in (
                ("voluntary_excess_paise", voluntary_paise),
                ("young_driver_excess", special_schedule),
                ("young_or_inexperienced_driver", young_driver if special_schedule is True else True),
            )
            if value is None
        ],
    }


def calculate_remaining_limit(
    period_limit: Decimal | int | str = PERIOD_LIMIT,
    previous_paid_own_damage: Decimal | int | str | None = None,
) -> Decimal | None:
    if previous_paid_own_damage is None:
        return None
    limit = Decimal(str(period_limit))
    paid = Decimal(str(previous_paid_own_damage))
    if not limit.is_finite() or not paid.is_finite() or limit < 0 or paid < 0:
        raise ValueError("Policy limit and prior payments must be non-negative amounts")
    return max(Decimal(0), limit - paid)


def review_flags(
    claim_facts: dict[str, Any],
    policy: dict[str, Any],
    rules: list[RuleResult],
    estimate: dict[str, Any] | None = None,
) -> list[str]:
    flags = set(claim_facts.get("review_flags", []))
    incident_date = _get_date(claim_facts.get("incident_date"))
    start, end = _get_date(policy.get("effective_from")), _get_date(policy.get("effective_to"))
    if incident_date is not None and start is not None and end is not None and not start <= incident_date <= end:
        flags.add("incident_outside_policy_period")
    reported = _get_date(claim_facts.get("reported_date"))
    if incident_date is not None and reported is not None and (reported - incident_date).days > 30:
        flags.add("late_notice")
    if incident_date is not None and reported is not None and reported < incident_date:
        flags.add("conflicting_incident_and_report_dates")
    for fact, flag in (
        ("third_party_involved", "third_party_involvement"),
        ("injury_involved", "injury_or_legal_proceedings"),
        ("legal_proceedings", "injury_or_legal_proceedings"),
        ("policy_data_conflict", "conflicting_policy_data"),
        ("poor_evidence", "poor_or_insufficient_evidence"),
        ("manipulated_evidence", "poor_or_insufficient_evidence"),
        ("material_model_uncertainty", "material_uncertainty"),
    ):
        if claim_facts.get(fact) is True:
            flags.add(flag)
    if claim_facts.get("previous_paid_own_damage") is None:
        flags.add("prior_paid_claims_unknown")
    if any(rule.outcome == "excluded" for rule in rules):
        flags.add("possible_exclusion")
    if any(rule.outcome == "unclear" for rule in rules):
        flags.add("material_uncertainty")
    if any(rule.rule_id == "permitted_use" and rule.outcome == "unclear" for rule in rules):
        flags.add("driver_or_use_mismatch")
    if estimate is not None:
        if estimate.get("unknown_items"):
            flags.add("unknown_or_unsupported_estimate_items")
        gross = estimate.get("gross_estimate")
        if gross is None and estimate.get("parts_and_labour_subtotal") is not None:
            gross = estimate["parts_and_labour_subtotal"] * Decimal("1.18")
        remaining = estimate.get("remaining_limit")
        if gross is not None and gross > Decimal("100000"):
            flags.add("estimate_above_review_threshold")
        if gross is not None and remaining is not None and gross > remaining:
            flags.add("estimate_above_remaining_limit")
    return sorted(flags)


def _matching_rule(
    rule_id: str,
    fact_name: str,
    claim_value: Any,
    policy_value: Any,
    explanation: str,
) -> list[RuleResult]:
    if claim_value is None or policy_value is None:
        missing = [name for name, value in ((fact_name, claim_value), (f"policy.{fact_name}", policy_value)) if value is None]
        return [_unclear(rule_id, explanation, missing)]
    outcome = "covered" if _normalized(claim_value) == _normalized(policy_value) else "excluded"
    return [RuleResult(outcome, rule_id, explanation, [])]


def _boolean_exclusion(
    facts: dict[str, Any], fact: str, rule_id: str, explanation: str
) -> RuleResult:
    value = facts.get(fact)
    if value is True:
        return RuleResult("excluded", rule_id, explanation, [])
    if value is False:
        return RuleResult("covered", rule_id, "Verified fact does not trigger this exclusion.", [])
    return _unclear(rule_id, "Exclusion status is not established.", [fact])


def _unclear(rule_id: str, explanation: str, missing: list[str]) -> RuleResult:
    return RuleResult("unclear", rule_id, explanation, missing)


def _normalized(value: Any) -> str:
    return str(value or "").strip().casefold()


def _get_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None
