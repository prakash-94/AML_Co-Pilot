"""Real estate and luxury asset integration: large payments for property, or for cars, jewellery, art
and similar, that are out of proportion to what the customer is expected to handle.

Red flags from typology_docs/real_estate_integration.md: high-value purchases with no sign of financing,
purchases inconsistent with declared means. The data shows property and luxury purchases only as
payments to a seller of that kind. Every limit is judgement, written before any scoring of these
patterns (D-136). Genuine house purchases funded by savings, family or a sale, and wealthy customers
buying cars, are the innocent look-alikes.
"""

from aml_platform.detection.rules.base import Condition, Rule

NOTE = "typology_docs/real_estate_integration.md red flags"
JUDGED = "judgement"

def _beyond_means(limit: float) -> Condition:
    """Output: the condition that assets bought exceed this multiple of three months of expected volume."""
    return Condition("beyond_means", "asset_out_vs_expected_ratio", ">=", limit, 20, "Property and luxury payments against three months of expected volume", NOTE, "PROFILE")


# What backs a purchase up. Several payers, and money out no more than 1.5 times money in, mean the
# purchase was paid from money that had just been collected, not from savings; both are common among
# ordinary buyers, so they count for little. The development data showed no other fact that told the
# laundering buyers from the ordinary ones (D-137). A young account was dropped: it was as common.
_SUPPORT = (
    Condition("pooled_funds", "senders_30d", ">=", 3, 10, "Different payers, 30 days", JUDGED, "SHAPE"),
    Condition("funded_by_inflows", "out_in_ratio_30d", "<=", 1.5, 5, "Money out divided by money in, 30 days", JUDGED, "FLOW"),
    Condition("cash_funded", "cash_in_usd_30d", ">=", 5_000, 15, "Cash paid in, dollars, 30 days", JUDGED, "CASH"),
    Condition("crypto_proceeds", "crypto_sold_usd_90d", ">=", 5_000, 15, "Dollars of crypto sold, 90 days", JUDGED, "LINK"),
    Condition("risky_country", "high_risk_out_usd_30d", ">=", 5_000, 15, "Dollars sent to a high-risk country, 30 days", JUDGED, "GEOGRAPHY"),
)

REAL_ESTATE = Rule(
    "REA-I1",
    "REAL_ESTATE",
    "CUSTOMER",
    90,
    (Condition("property_payments", "real_estate_out_usd_90d", ">=", 50_000, 30, "Dollars paid to real estate sellers, 90 days", NOTE, "FLOW"), _beyond_means(3.0)),
    _SUPPORT,
    "property_payments",
    corroboration="FINDING",
    feed="INDICATOR",
)

LUXURY = Rule(
    "LUX-I1",
    "LUXURY_ASSET",
    "CUSTOMER",
    90,
    (Condition("luxury_payments", "luxury_out_usd_90d", ">=", 15_000, 30, "Dollars paid to sellers of luxury goods, 90 days", JUDGED, "FLOW"), _beyond_means(1.5)),
    # Wealthy customers who buy cars and jewellery are many, and several payers and a balanced month are
    # as common among them as among the laundering buyers: with those two signs counted, 152 and 126
    # ordinary customers were flagged on the development datasets against 3 laundering ones (D-137).
    _SUPPORT[2:],
    "luxury_payments",
    corroboration="FINDING",
    feed="INDICATOR",
)

RULES = (REAL_ESTATE, LUXURY)
