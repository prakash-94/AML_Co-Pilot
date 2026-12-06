"""Hawala and informal value transfer: money passed through money-service businesses, with several
payers or payees, cash paid in and money sent abroad.

Red flags from the FATF hawala report (typology_docs/hawala_informal_value_transfer.md): collective
accounts with many small deposits, many individuals paying into one account, funds that stay briefly,
frequent transfers abroad with no business reason. The informal transfer itself cannot be seen, only
the payments around it. Every limit is judgement, written before any scoring of this pattern (D-136).
Community savings groups and ordinary remittance businesses are the innocent look-alikes.
"""

from aml_platform.detection.rules.base import Condition, Rule

NOTE = "typology_docs/hawala_informal_value_transfer.md red flags"
JUDGED = "judgement"

CUSTOMER = Rule(
    "HAW-I1",
    "HAWALA",
    "CUSTOMER",
    30,
    (Condition("money_services", "money_service_flow_usd_30d", ">=", 6_000, 30, "Dollars paid to or received from money-service businesses, 30 days", NOTE, "FLOW"),),
    (
        Condition("many_payers", "senders_30d", ">=", 5, 15, "Different payers, 30 days", NOTE, "SHAPE"),
        Condition("many_payees", "recipients_30d", ">=", 5, 15, "Different payees, 30 days", NOTE, "SHAPE"),
        Condition("cash_funded", "cash_in_usd_30d", ">=", 3_000, 15, "Cash paid in, dollars, 30 days", NOTE, "CASH"),
        Condition("sent_abroad", "cross_border_out_usd_30d", ">=", 5_000, 20, "Dollars sent to another country, 30 days", NOTE, "GEOGRAPHY"),
        Condition("stays_briefly", "rapid_out_share_30d", ">=", 0.5, 10, "Share of money out that left within 48 hours of money in", NOTE, "FLOW"),
    ),
    "money_service_payments",
    corroboration="FINDING",
    feed="INDICATOR",
)

RULES = (CUSTOMER,)
