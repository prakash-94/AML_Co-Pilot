"""Layering: money passed on quickly, often abroad or in a loop, to hide where it came from.

The signs come from typology_docs/rapid_wire_transfers.md (chains completed in hours to days,
crossing borders, between related accounts) and the old application rule
(aml_copilot/detection/layering.py: a short window). "Soon" is Gold's 48 hours. Amounts and shares
are judgement, using the 10,000 reporting limit as what counts as a material sum for a person and 100,000
for a business (rules/__init__.py). None was tuned against the answer key. Since D2 the share is
measured on the money that came IN (how much of it was passed on), not on the money that went out, and
there is no finding without a kind of evidence other than speed and size:
a loop of transfers or another country, the two signs the pattern document names (D-130, D-131).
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
        Condition("much_passed_on", "rapid_out_peer_multiple_30d", ">=", 1.0, 20, "Money sent out within 48 hours of money coming in, as a multiple of what is material for this kind of customer, 30 days", JUDGED, "FLOW"),
        Condition("mostly_passed_on", "passed_on_share_30d", ">=", 0.7, 20, "Share of money in that left within 48 hours", JUDGED, "FLOW"),
        # Passing money THROUGH means about what came in goes out. When far more goes out than came in,
        # the payments are funded from elsewhere (savings, pay). On the development data the
        # middle ordinary account flagged at HIGH sent out 96,000 dollars against 15,000 received,
        # a laundering one 85,000 against 91,000 (D-133).
        Condition("passes_through", "out_in_ratio_30d", "<=", 1.5, 0, "Money out divided by money in, 30 days", JUDGED, "FLOW"),
    ),
    (
        Condition("came_back", "circles_30d", ">=", 1, 25, "Transfers that came back through other accounts, 30 days", NOTE, "LINK"),
        Condition("mostly_abroad", "cross_border_out_share_30d", ">=", 0.5, 20, "Share of money out sent to another country", NOTE, "GEOGRAPHY"),
        Condition("very_large", "rapid_out_peer_multiple_30d", ">=", 5.0, 15, "Five times what is material passed on", JUDGED, "FLOW"),
    ),
    "passed_on_quickly",
    corroboration="FINDING",
)

RULES = (ACCOUNT,)
