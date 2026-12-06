"""The rules of stage 6A, and which payments count as evidence for each (D-126)."""

from aml_platform.detection.rules import layering, money_mule, structuring
from aml_platform.detection.rules.base import Condition, MissingFact, Outcome, Rule, evaluate

ALL_RULES: tuple[Rule, ...] = (*structuring.RULES, *layering.RULES, *money_mule.RULES)

# Facts worked out from other facts, in one place for both paths.
# What counts as a material sum in 30 days, by kind of customer. A person's 10,000 is the reporting
# limit. A business's 100,000 is about the 95th percentile of businesses' 30-day money in on the
# first made-up dataset, measured without the answer key: 10,000 is ordinary for a business, which met
# the old layering test on 17.6% of its account days against 0.7% for persons (D-130).
MATERIAL_SUM = {"INDIVIDUAL": 10_000, "BUSINESS": 100_000}

DERIVED = {
    "passed_on_share_30d": ("rapid_out_usd_30d", "in_usd_30d"),
    "cross_border_out_share_30d": ("cross_border_out_usd_30d", "out_usd_30d"),
    "out_in_ratio_30d": ("out_usd_30d", "in_usd_30d"),
}


def derive(facts: dict) -> dict:
    """Input: the plain facts. Output: them with the shares, the circle total and the sum passed on
    measured in what is material for this kind of customer added. A share of nothing is None; a fact
    is added only when what it comes from is present.
    """
    found = dict(facts)
    for name, (top, bottom) in DERIVED.items():
        if top in facts and bottom in facts:
            over = float(facts[bottom] or 0)
            found[name] = float(facts[top] or 0) / over if over else None
    kind = facts.get("customer_type")
    if "rapid_out_usd_30d" in facts and kind in MATERIAL_SUM:
        found["rapid_out_peer_multiple_30d"] = float(facts["rapid_out_usd_30d"] or 0) / MATERIAL_SUM[kind]
    if "circles_2step_30d" in facts and "circles_3step_30d" in facts:
        found["circles_30d"] = int(facts["circles_2step_30d"]) + int(facts["circles_3step_30d"])
    return found


def _near_limit_cash(sign: dict) -> bool:
    """Output: whether a payment is a deposit just under the limit."""
    return bool(sign["is_near_threshold_cash"])


def _passed_on_quickly(sign: dict) -> bool:
    """Output: whether money left soon after money came in."""
    return bool(sign["is_rapid_out"])


def _collected_and_passed_on(sign: dict) -> bool:
    """Output: whether a payment brought money in from another party, or passed money on quickly."""
    return bool(sign["is_rapid_out"]) or (sign["direction"] == "IN" and not sign["is_cash"])


EVIDENCE = {
    "near_limit_cash": _near_limit_cash,
    "passed_on_quickly": _passed_on_quickly,
    "collected_and_passed_on": _collected_and_passed_on,
}

__all__ = ["ALL_RULES", "EVIDENCE", "Condition", "MissingFact", "Outcome", "Rule", "derive", "evaluate"]
