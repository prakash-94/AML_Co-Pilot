"""Sanctions evasion: a name close to a listed one, or money sent to high-risk countries by a customer
tied to owners in such countries.

The name check is a separate screening step that reads names and saves only ids and scores (D-122);
it works only against the made-up list in the data. A close name is a reason to look, not proof: a
common name that resembles a listed one is the innocent look-alike, as is lawful trade with higher-risk
countries. Every limit is judgement, written before any scoring of this pattern (D-136).
"""

from aml_platform.detection import CONFIRMED_MATCH, POSSIBLE_MATCH
from aml_platform.detection.rules.base import Condition, Rule

JUDGED = "judgement"
LIST = "the made-up restricted-party list in the data"

NAME = Rule(
    "SAN-N1",
    "SANCTIONS_EVASION",
    "CUSTOMER",
    30,
    (Condition("close_name", "watchlist_match_score", ">=", POSSIBLE_MATCH, 60, "Closeness of the name to a listed name", LIST, "PROFILE"),),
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
    (Condition("risky_money", "high_risk_out_usd_30d", ">=", 10_000, 30, "Dollars sent to a high-risk country, 30 days", JUDGED, "GEOGRAPHY"),),
    (
        Condition("risky_owner", "high_risk_owner_businesses", ">=", 1, 25, "Owning companies registered in high-risk countries", JUDGED, "LINK"),
        Condition("close_name", "watchlist_match_score", ">=", POSSIBLE_MATCH, 40, "Closeness of the name to a listed name", LIST, "PROFILE"),
        Condition("new_account", "newest_account_age_days", "<=", 180, 15, "Age of the newest own account in days", JUDGED, "NEWNESS"),
        Condition("many_new_parties", "new_parties_30d", ">=", 5, 10, "Parties first dealt with in 30 days", JUDGED, "SHAPE"),
    ),
    "high_risk_payments",
    corroboration="FINDING",
    feed="INDICATOR",
)

RULES = (NAME, MONEY)
