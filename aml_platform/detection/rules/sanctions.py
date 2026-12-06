"""Sanctions evasion: a name close to a listed one (the customer's own, the owner of the customer's
company, or a company the customer pays or is paid by), or money sent to high-risk countries by a
customer tied to owners in such countries.

The name check is a separate screening step that reads names and saves only ids and scores (D-122);
it works only against the made-up list in the data. A close name is a reason to look, not proof: a
common name that resembles a listed one is the innocent look-alike, as is lawful trade with higher-risk
countries. Every limit is judgement, written before any scoring of this pattern (D-136).
"""

from aml_platform.detection import CLOSE_COMPANY, CLOSE_NAME, CONFIRMED_MATCH
from aml_platform.detection.rules.base import Condition, Rule

JUDGED = "judgement"
LIST = "the made-up restricted-party list in the data"

NAME = Rule(
    "SAN-N1",
    "SANCTIONS_EVASION",
    "CUSTOMER",
    30,
    (Condition("close_name", "watchlist_match_score", ">=", CLOSE_NAME, 60, "Closeness of the name to a listed name", LIST, "PROFILE"),),
    (
        Condition("same_name", "watchlist_match_score", ">=", CONFIRMED_MATCH, 30, "Name treated as the same as a listed name", LIST, "PROFILE"),
        Condition("risky_money", "high_risk_out_usd_30d", ">=", 1, 10, "Dollars sent to a high-risk country, 30 days", JUDGED, "GEOGRAPHY"),
    ),
    "high_risk_payments",
    corroboration="NONE",
    feed="INDICATOR",
)

MONEY = Rule(
    "SAN-I1",
    "SANCTIONS_EVASION",
    "CUSTOMER",
    30,
    (Condition("risky_money", "high_risk_out_usd_30d", ">=", 25_000, 30, "Dollars sent to a high-risk country, 30 days", JUDGED, "GEOGRAPHY"),),
    (
        Condition("risky_owner", "high_risk_owner_businesses", ">=", 1, 25, "Owning companies registered in high-risk countries", JUDGED, "LINK"),
        Condition("close_name", "watchlist_match_score", ">=", CLOSE_NAME, 40, "Closeness of the name to a listed name", LIST, "PROFILE"),
        Condition("new_account", "newest_account_age_days", "<=", 180, 15, "Age of the newest own account in days", JUDGED, "NEWNESS"),
        Condition("many_new_parties", "new_parties_30d", ">=", 5, 10, "Parties first dealt with in 30 days", JUDGED, "SHAPE"),
    ),
    "high_risk_payments",
    corroboration="FINDING",
    feed="INDICATOR",
)

OWNER = Rule(
    "SAN-O1",
    "SANCTIONS_EVASION",
    "CUSTOMER",
    30,
    (Condition("listed_owner", "owner_watchlist_score", ">=", CLOSE_NAME, 50, "Closeness of an owner's name to a listed name", LIST, "LINK"),),
    (
        Condition("same_owner_name", "owner_watchlist_score", ">=", CONFIRMED_MATCH, 30, "Owner's name treated as the same as a listed name", LIST, "LINK"),
        Condition("risky_money", "high_risk_out_usd_30d", ">=", 1, 20, "Dollars sent to a high-risk country, 30 days", JUDGED, "GEOGRAPHY"),
        Condition("close_name", "watchlist_match_score", ">=", CLOSE_NAME, 20, "Closeness of the name to a listed name", LIST, "PROFILE"),
    ),
    "high_risk_payments",
    corroboration="HIGH",
    feed="INDICATOR",
)

COUNTERPARTY = Rule(
    "SAN-C1",
    "SANCTIONS_EVASION",
    "CUSTOMER",
    90,
    (
        Condition("listed_counterparty", "listed_counterparty_score", ">=", CLOSE_COMPANY, 40, "Closeness of an outside company's name to a listed name", LIST, "LINK"),
        Condition("paid_them", "listed_counterparty_usd_90d", ">=", 1_000, 20, "Dollars exchanged with such companies, 90 days", JUDGED, "FLOW"),
    ),
    (
        Condition("same_company_name", "listed_counterparty_score", ">=", CONFIRMED_MATCH, 30, "Company's name treated as the same as a listed name", LIST, "LINK"),
        Condition("risky_money", "high_risk_out_usd_30d", ">=", 1, 15, "Dollars sent to a high-risk country, 30 days", JUDGED, "GEOGRAPHY"),
        Condition("many_new_parties", "new_parties_30d", ">=", 5, 10, "Parties first dealt with in 30 days", JUDGED, "SHAPE"),
    ),
    "none",
    corroboration="HIGH",
    feed="INDICATOR",
)

RULES = (NAME, MONEY, OWNER, COUNTERPARTY)
