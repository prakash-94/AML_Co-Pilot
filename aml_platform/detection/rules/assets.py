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

_BEYOND_MEANS = Condition("beyond_means", "asset_out_vs_expected_ratio", ">=", 3.0, 20, "Property and luxury payments against three months of expected volume", NOTE, "PROFILE")
_SUPPORT = (
    Condition("cash_funded", "cash_in_usd_30d", ">=", 5_000, 15, "Cash paid in, dollars, 30 days", JUDGED, "CASH"),
    Condition("new_account", "newest_account_age_days", "<=", 180, 15, "Age of the newest own account in days", JUDGED, "NEWNESS"),
    Condition("crypto_proceeds", "crypto_sold_usd_90d", ">=", 5_000, 15, "Dollars of crypto sold, 90 days", JUDGED, "LINK"),
    Condition("risky_country", "high_risk_out_usd_30d", ">=", 1, 15, "Dollars sent to a high-risk country, 30 days", JUDGED, "GEOGRAPHY"),
)

REAL_ESTATE = Rule(
    "REA-I1",
    "REAL_ESTATE",
    "CUSTOMER",
    90,
    (Condition("property_payments", "real_estate_out_usd_90d", ">=", 50_000, 30, "Dollars paid to real estate sellers, 90 days", NOTE, "FLOW"), _BEYOND_MEANS),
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
    (Condition("luxury_payments", "luxury_out_usd_90d", ">=", 15_000, 30, "Dollars paid to sellers of luxury goods, 90 days", JUDGED, "FLOW"), _BEYOND_MEANS),
    _SUPPORT,
    "luxury_payments",
    corroboration="FINDING",
    feed="INDICATOR",
)

RULES = (REAL_ESTATE, LUXURY)
