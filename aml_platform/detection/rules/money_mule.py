"""Money mules: a person's account that collects from several payers and passes nearly all of it on
quickly, usually to one or two payees, often a new or long-quiet account, sometimes sharing a device
with other customers.

There is no typology note for money mules in this project: the signs are the generally described
ones and every limit is judgement. "Soon" is Gold's 48 hours. None was tuned against the answer key.
Since D2 (D-130, D-131): only personal accounts are judged, because a business that collects from
many payers is ordinary and belongs to the funnel and shell-company patterns of stage 6B; the share
passed on is measured on the money that came in; and there is no finding without a kind of evidence
other than the shape of the payers and the speed: a young or woken account, or a shared
device.
Since D3 (D-133): the money must go to one or two payees, and "most" is more than half.
"""

from aml_platform.detection.rules.base import Condition, Rule

JUDGED = "judgement"

ACCOUNT = Rule(
    "MUL-A1",
    "MONEY_MULE",
    "ACCOUNT",
    30,
    (
        Condition("personal_account", "customer_type", "==", "INDIVIDUAL", 0, "The account belongs to a person", JUDGED, "PROFILE"),
        Condition("several_senders", "senders_30d", ">=", 3, 15, "Different non-cash payers in 30 days", JUDGED, "SHAPE"),
        # "Most" is more than half. 0.7 missed mules who keep a part (D-133).
        Condition("mostly_passed_on", "passed_on_share_30d", ">=", 0.5, 20, "Share of money in that left within 48 hours", JUDGED, "FLOW"),
        Condition("material_sum", "in_usd_30d", ">=", 3_000, 5, "Dollars received in 30 days", JUDGED, "FLOW"),
        # A mule hands the money to one or two controllers; a person who receives from a few payers
        # and pays many payees is ordinary. On the development data this cut the ordinary customers
        # flagged from 73 to 10 and lost one laundering customer on dataset B (D-133).
        Condition("few_recipients", "recipients_30d", "<=", 2, 20, "Different payees in 30 days", JUDGED, "SHAPE"),
    ),
    (
        Condition("young_account", "account_age_days", "<=", 180, 25, "Age of the account in days", JUDGED, "NEWNESS"),
        Condition("shared_device", "shared_device_customers_30d", ">=", 1, 20, "Other customers on the same devices, 30 days", JUDGED, "LINK"),
        Condition("woke_up", "dormant_returns_30d", ">=", 1, 15, "Returns after 60 or more quiet days", JUDGED, "NEWNESS"),
        Condition("new_parties", "new_parties_30d", ">=", 3, 10, "Parties first dealt with in 30 days", JUDGED, "SHAPE"),
    ),
    "collected_and_passed_on",
    corroboration="FINDING",
)

RULES = (ACCOUNT,)
