"""Structuring and smurfing: cash split into deposits just under the 10,000 reporting limit.

Limits come from the old application's rule (aml_copilot/detection/structuring.py, D-003: at least
three deposits from 7,000 to under 10,000 within 90 days; why 7,000: UNKNOWN) and from the red flags
in typology_docs/structuring.md. Points are judgement. None was tuned against the answer key.
Since D2 each condition names its kind of evidence, and a HIGH score needs a kind that the main
signal (cash) does not supply: several people handing in cash, or the money moved on fast (D-131).
"""

from aml_platform.detection.rules.base import Condition, Rule

OLD_APP = "old application rule (D-003)"
NOTE = "typology_docs/structuring.md red flags"
JUDGED = "judgement"

_THREE = Condition("near_limit_deposits", "near_cash_count_90d", ">=", 3, 40, "Cash deposits just under the reporting limit in 90 days", OLD_APP, "CASH")
_SPREAD = (
    Condition("many_deposits", "near_cash_count_90d", ">=", 5, 10, "Five or more of them", JUDGED, "CASH"),
    Condition("several_places", "cash_places_30d", ">=", 2, 15, "Cash used at several places in 30 days", NOTE, "CASH"),
    Condition("several_people", "cash_conductors_30d", ">=", 2, 15, "Several different people handed in cash in 30 days", NOTE, "LINK"),
)

# A shop or other business that takes cash every day often deposits just under the limit: that is
# ordinary for it. On the development data 14 of the 15 ordinary accounts flagged at HIGH were
# businesses and no laundering story was one. Cash-heavy businesses belong to the cash-intensive
# pattern of stage 6B, which judges the cash against what the business is expected to handle
# (D-133). Until then a business that structures is not caught by this rule.
_PERSON = Condition("personal_account", "customer_type", "==", "INDIVIDUAL", 0, "The customer is a person", JUDGED, "PROFILE")

ACCOUNT = Rule(
    "STR-A1",
    "STRUCTURING",
    "ACCOUNT",
    90,
    (_THREE, _PERSON),
    (
        *_SPREAD,
        Condition("moved_on", "passed_on_share_30d", ">=", 0.5, 20, "Share of money in that left within 48 hours", JUDGED, "FLOW"),
    ),
    "near_limit_cash",
)

# The same across all of a customer's own accounts, so splitting between accounts does not hide it.
CUSTOMER = Rule(
    "STR-C1",
    "STRUCTURING",
    "CUSTOMER",
    90,
    (
        Condition("near_limit_deposits", "near_cash_count_90d", ">=", 3, 35, "Cash deposits just under the reporting limit in 90 days", OLD_APP, "CASH"),
        Condition("several_accounts", "active_account_count", ">=", 2, 10, "Active own accounts in 30 days", JUDGED, "CASH"),
        _PERSON,
    ),
    _SPREAD,
    "near_limit_cash",
)

RULES = (ACCOUNT, CUSTOMER)
