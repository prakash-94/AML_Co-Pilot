"""Money mules: an account that collects from several people and passes the money on quickly,
often a new or long-quiet account, sometimes sharing a device with other customers.

There is no typology note for money mules in this project: the signs are the generally described
ones and every limit is judgement. "Soon" is Gold's 48 hours. None was tuned against the answer key.
"""

from aml_platform.detection.rules.base import Condition, Rule

JUDGED = "judgement"

ACCOUNT = Rule(
    "MUL-A1",
    "MONEY_MULE",
    "ACCOUNT",
    30,
    (
        Condition("several_senders", "senders_30d", ">=", 3, 15, "Different non-cash payers in 30 days", JUDGED),
        Condition("mostly_passed_on", "rapid_out_share_30d", ">=", 0.7, 20, "Share of money out that left within 48 hours of money coming in", JUDGED),
        Condition("material_sum", "in_usd_30d", ">=", 3_000, 5, "Dollars received in 30 days", JUDGED),
    ),
    (
        Condition("young_account", "account_age_days", "<=", 180, 25, "Age of the account in days", JUDGED),
        Condition("shared_device", "shared_device_customers_30d", ">=", 1, 20, "Other customers on the same devices, 30 days", JUDGED),
        Condition("woke_up", "dormant_returns_30d", ">=", 1, 15, "Returns after 60 or more quiet days", JUDGED),
        Condition("new_parties", "new_parties_30d", ">=", 3, 10, "Parties first dealt with in 30 days", JUDGED),
    ),
    "collected_and_passed_on",
)

RULES = (ACCOUNT,)
