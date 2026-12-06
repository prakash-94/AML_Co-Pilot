"""The rules of stages 6A and 6B, and which payments count as evidence for each (D-126, D-136).

ALL_RULES are the three patterns of stage 6A, judged from daily window totals on both paths. The
INDICATOR_RULES are the other nine patterns, judged from each customer's pattern values at every month
end on the slow path only. EVERY_RULE is both.
"""

from aml_platform.detection.rules import (
    assets,
    cash_business,
    crypto,
    funnel,
    hawala,
    layering,
    money_mule,
    sanctions,
    shell,
    structuring,
    trade,
)
from aml_platform.detection.rules.base import Condition, MissingFact, Outcome, Rule, evaluate
from aml_platform.gold import ASSET_CATEGORIES

ALL_RULES: tuple[Rule, ...] = (*structuring.RULES, *layering.RULES, *money_mule.RULES)
INDICATOR_RULES: tuple[Rule, ...] = (
    *funnel.RULES, *shell.RULES, *trade.RULES, *cash_business.RULES, *crypto.RULES, *assets.RULES,
    *hawala.RULES, *sanctions.RULES,
)
EVERY_RULE: tuple[Rule, ...] = (*ALL_RULES, *INDICATOR_RULES)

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


def derive_indicator(facts: dict) -> dict:
    """Input: a customer's pattern values at a month end. Output: them with two sums added: what was
    both bought and sent on in crypto (the smaller of the two), and what moved to or from money-service
    businesses. A sum is added only when everything it comes from is present.
    """
    found = dict(facts)
    if "crypto_bought_usd_90d" in facts and "crypto_sent_out_usd_90d" in facts:
        found["crypto_pass_usd_90d"] = min(float(facts["crypto_bought_usd_90d"] or 0), float(facts["crypto_sent_out_usd_90d"] or 0))
    if "money_service_in_usd_30d" in facts and "money_service_out_usd_30d" in facts:
        found["money_service_flow_usd_30d"] = float(facts["money_service_in_usd_30d"] or 0) + float(facts["money_service_out_usd_30d"] or 0)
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


def _cash_in(sign: dict) -> bool:
    """Output: whether a payment is cash paid in."""
    return bool(sign.get("is_cash")) and sign.get("direction") == "IN"


def _property_payments(sign: dict) -> bool:
    """Output: whether money went to a seller of real estate."""
    return sign.get("direction") == "OUT" and sign.get("other_party_category") == "REAL_ESTATE"


def _luxury_payments(sign: dict) -> bool:
    """Output: whether money went to a seller of luxury goods."""
    return sign.get("direction") == "OUT" and sign.get("other_party_category") in ASSET_CATEGORIES


def _money_service_payments(sign: dict) -> bool:
    """Output: whether a payment was to or from a money-service business, or sent abroad."""
    return sign.get("other_party_type") == "MONEY_SERVICE" or (sign.get("direction") == "OUT" and bool(sign.get("is_cross_border")))


def _high_risk_payments(sign: dict) -> bool:
    """Output: whether money went to a country rated high risk."""
    return sign.get("direction") == "OUT" and bool(sign.get("is_high_risk_country"))


EVIDENCE = {
    "near_limit_cash": _near_limit_cash,
    "passed_on_quickly": _passed_on_quickly,
    "collected_and_passed_on": _collected_and_passed_on,
    "cash_in": _cash_in,
    "property_payments": _property_payments,
    "luxury_payments": _luxury_payments,
    "money_service_payments": _money_service_payments,
    "high_risk_payments": _high_risk_payments,
    "none": lambda sign: False,  # nothing in the payments shows it: the facts are the evidence
}

__all__ = [
    "ALL_RULES", "EVERY_RULE", "EVIDENCE", "INDICATOR_RULES", "Condition", "MissingFact", "Outcome", "Rule",
    "derive", "derive_indicator", "evaluate",
]
