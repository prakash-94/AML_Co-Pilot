"""Structuring and smurfing: cash split into deposits just under the 10,000 reporting limit.

Limits come from the old application's rule (aml_copilot/detection/structuring.py, D-003: at least
three deposits from 7,000 to under 10,000 within 90 days; why 7,000: UNKNOWN) and from the red flags
in typology_docs/structuring.md. Points are judgement. None was tuned against the answer key.
"""

from aml_platform.detection.rules.base import Condition, Rule

OLD_APP = "old application rule (D-003)"
NOTE = "typology_docs/structuring.md red flags"
JUDGED = "judgement"

_THREE = Condition("near_limit_deposits", "near_cash_count_90d", ">=", 3, 40, "Cash deposits just under the reporting limit in 90 days", OLD_APP)
_SPREAD = (
    Condition("many_deposits", "near_cash_count_90d", ">=", 5, 10, "Five or more of them", JUDGED),
    Condition("several_places", "cash_places_30d", ">=", 2, 15, "Cash used at several places in 30 days", NOTE),
    Condition("several_people", "cash_conductors_30d", ">=", 2, 15, "Several different people handed in cash in 30 days", NOTE),
)

ACCOUNT = Rule(
    "STR-A1",
    "STRUCTURING",
    "ACCOUNT",
    90,
    (_THREE,),
    (*_SPREAD, Condition("moved_on", "rapid_out_share_30d", ">=", 0.5, 20, "Share of money out that left soon after money came in", JUDGED)),
    "near_limit_cash",
)

# The same across all of a customer's own accounts, so splitting between accounts does not hide it.
CUSTOMER = Rule(
    "STR-C1",
    "STRUCTURING",
    "CUSTOMER",
    90,
    (
        Condition("near_limit_deposits", "near_cash_count_90d", ">=", 3, 35, "Cash deposits just under the reporting limit in 90 days", OLD_APP),
        Condition("several_accounts", "active_account_count", ">=", 2, 10, "Active own accounts in 30 days", JUDGED),
    ),
    _SPREAD,
    "near_limit_cash",
)

RULES = (ACCOUNT, CUSTOMER)
