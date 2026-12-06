"""Cryptocurrency conversion and cycling: money bought into crypto and sold out again in the same
stretch, swaps between assets, coins sent on, use of a mixing service.

Red flags from typology_docs/crypto_conversion_cycling.md: rapid in and out with no holding period,
mixing or tumbling services, movement between wallets. Only wallets and events the data holds are
seen. Every limit is judgement, written before any scoring of this pattern (D-136). Frequent traders
who move between exchanges and their own wallets are the innocent look-alikes.
"""

from aml_platform.detection.rules.base import Condition, Rule

NOTE = "typology_docs/crypto_conversion_cycling.md red flags"
JUDGED = "judgement"

CUSTOMER = Rule(
    "CRY-I1",
    "CRYPTO_CYCLING",
    "CUSTOMER",
    90,
    # Rapid in, rapid out with no holding period (the note): crypto bought and then sent on to other
    # wallets. The laundering customers on the development data bought and sent on almost the same
    # dollars; the version that asked for crypto SOLD found none of them (D-137).
    (Condition("bought_and_sent_on", "crypto_pass_usd_90d", ">=", 10_000, 30, "Dollars of crypto both bought and sent on to other wallets, the smaller of the two, 90 days", NOTE, "FLOW"),),
    (
        Condition("many_swaps", "crypto_swaps_90d", ">=", 2, 20, "Swaps from one asset to another, 90 days", NOTE, "SHAPE"),
        Condition("mixing", "crypto_to_mixing_usd_90d", ">=", 1, 40, "Dollars of crypto sent to a mixing service, 90 days", NOTE, "LINK"),
        Condition("sent_abroad", "cross_border_out_usd_30d", ">=", 10_000, 20, "Dollars sent to another country, 30 days", NOTE, "GEOGRAPHY"),
        Condition("quick_turnaround", "rapid_out_share_30d", ">=", 0.5, 10, "Share of money out that left within 48 hours of money in", NOTE, "FLOW"),
    ),
    "none",
    corroboration="FINDING",
    feed="INDICATOR",
)

RULES = (CUSTOMER,)
