"""Funnel accounts: cash paid in at places in several regions, then moved on quickly, often by an
account with many payers and few payees.

There is no typology note for funnel accounts in this project. The signs are the generally described
ones (cash deposits in different areas, withdrawn or sent on soon after) and every limit is judgement,
written before any scoring of this pattern (D-136). Clubs, landlords and online sellers collect many
small payments and are the innocent look-alikes.
"""

from aml_platform.detection.rules.base import Condition, Rule

JUDGED = "judgement"

CUSTOMER = Rule(
    "FUN-I1",
    "FUNNEL_ACCOUNT",
    "CUSTOMER",
    30,
    (
        Condition("several_regions", "cash_regions_30d", ">=", 3, 25, "Regions where cash was paid in, 30 days", JUDGED, "GEOGRAPHY"),
        Condition("passed_on_fast", "rapid_out_share_30d", ">=", 0.5, 20, "Share of money out that left within 48 hours of money in", JUDGED, "FLOW"),
        # A funnel gathers money from many places into one or two payees; a customer who pays many
        # different payees is spending. On the development data this took the ordinary customers
        # flagged from 69 to 9 and kept both laundering customers found before (D-137).
        Condition("few_payees", "recipients_30d", "<=", 2, 15, "Different payees, 30 days", JUDGED, "SHAPE"),
    ),
    (
        Condition("many_payers", "senders_30d", ">=", 6, 15, "Different payers, 30 days", JUDGED, "SHAPE"),
        Condition("cash_funded", "cash_in_usd_30d", ">=", 3_000, 10, "Cash paid in, dollars, 30 days", JUDGED, "CASH"),
        Condition("many_places", "cash_places_30d", ">=", 4, 10, "Places used for cash, 30 days", JUDGED, "CASH"),
        Condition("many_hands", "cash_conductors_30d", ">=", 3, 25, "Different people who handed in cash, 30 days", JUDGED, "LINK"),
    ),
    "collected_and_passed_on",
    corroboration="FINDING",
    feed="INDICATOR",
)

RULES = (CUSTOMER,)
