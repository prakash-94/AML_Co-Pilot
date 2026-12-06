"""Layering: money passed on quickly, often abroad or in a loop, to hide where it came from.

The signs come from typology_docs/rapid_wire_transfers.md (chains completed in hours to days,
crossing borders, between related accounts) and the old application rule
(aml_copilot/detection/layering.py: a short window). "Soon" is Gold's 48 hours. Amounts and shares
are judgement, using the 10,000 reporting limit as what counts as a material sum. None was tuned
against the answer key.
"""

from aml_platform.detection.rules.base import Condition, Rule

NOTE = "typology_docs/rapid_wire_transfers.md red flags"
JUDGED = "judgement"

ACCOUNT = Rule(
    "LAY-A1",
    "LAYERING",
    "ACCOUNT",
    30,
    (
        Condition("much_passed_on", "rapid_out_usd_30d", ">=", 10_000, 20, "Dollars sent out within 48 hours of money coming in, 30 days", JUDGED),
        Condition("mostly_passed_on", "rapid_out_share_30d", ">=", 0.7, 20, "Share of money out that left that quickly", JUDGED),
    ),
    (
        Condition("came_back", "circles_30d", ">=", 1, 25, "Transfers that came back through other accounts, 30 days", NOTE),
        Condition("mostly_abroad", "cross_border_out_share_30d", ">=", 0.5, 20, "Share of money out sent to another country", NOTE),
        Condition("very_large", "rapid_out_usd_30d", ">=", 50_000, 15, "Fifty thousand dollars or more passed on", JUDGED),
    ),
    "passed_on_quickly",
)

RULES = (ACCOUNT,)
