# Synthetic Motor Policy
Document `SYN-MOTOR-M1-2026-01`, version 1.0. Fictional rules, not an actual insurance contract.

## Cover period and reporting
- Effective 1 Jan 2026 through 31 Dec 2026, inclusive; incident date must be within this period.
- Claim should be reported within 30 calendar days. Later notice triggers manual review, not automatic rejection.
- Named insured and scheduled vehicle must match. Driver/use mismatch goes to manual review.

## Covered events
Accidental collision, impact and overturning; fire, explosion, lightning and external natural events; theft/attempted theft; malicious third-party damage, subject to evidence and exclusions.

## Exclusions
Wear/tear, gradual deterioration, corrosion and mechanical/electrical breakdown not caused by covered event; pre-inception damage; intentional damage by insured; paid commercial carriage when schedule says private use; driver without valid licence for vehicle class; intoxication established by competent evidence; consequential loss, loss of use, depreciation, routine maintenance and personal belongings. Exclusion requires established facts. Missing/conflicting evidence means `unclear`, not excluded.

## Excess and limits
- Standard excess INR 5,000 per claim.
- Voluntary excess: schedule amount, default INR 0.
- Young/inexperienced driver excess: additional INR 2,000 only when schedule condition and driver facts establish applicability.
- Apply excess once per claim, not per component.
- Overall own-damage limit INR 300,000 per policy period. Remaining = limit less prior paid own-damage claims in same period. Missing prior-claims data means `unknown`, never assume zero.
- Indicative net = max(0, eligible covered repair amount - total excess), capped by known remaining limit. Not a settlement offer.

## Repair estimate
Use only `SYNTHETIC_REPAIR_RATE_CARD.csv`; estimate only supported visible damage. Parts + labour + 18% training tax. Do not infer hidden chassis, structural, airbag, sensor or mechanical damage. Betterment/depreciation/salvage are out of scope and require human review.

## Evidence checklist
Collision: at least 3 exterior photos (front/overall, damaged close-up, side/opposite context), incident details, policy schedule and driver licence details. Police report where legally required or third-party injury/property damage is reported. Theft: police acknowledgement and proof of ownership/registration mandatory. Missing evidence => `pending_information`.

## Mandatory adjuster review
Injury/third-party/legal proceedings; possible exclusion or driver/use mismatch; outside-period incident; late notice; conflicting policy data or unknown prior claims; poor/manipulated/insufficient evidence; estimate > INR 100,000 or above remaining limit; material model uncertainty.

## State machine
`draft` → `submitted` → `validating` → `pending_information` or `under_assessment` → `pending_review` → `approved_for_progression`, `returned_for_information`, `escalated` or `closed`. Approved-for-progression is not payment authorisation. Closing requires authorised human and reason.

