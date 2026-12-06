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
    (Condition("bought_and_sold", "crypto_two_way_usd_90d", ">=", 3_000, 30, "Dollars of crypto both bought and sold, the smaller of the two, 90 days", NOTE, "FLOW"),),
    (
        Condition("many_swaps", "crypto_swaps_90d", ">=", 2, 20, "Swaps from one asset to another, 90 days", NOTE, "SHAPE"),
        Condition("sent_on", "crypto_sent_out_usd_90d", ">=", 3_000, 15, "Dollars of crypto sent to other wallets, 90 days", NOTE, "LINK"),
        Condition("mixing", "crypto_to_mixing_usd_90d", ">=", 1, 40, "Dollars of crypto sent to a mixing service, 90 days", NOTE, "LINK"),
        Condition("foreign_sessions", "foreign_sessions_30d", ">=", 1, 10, "Online sessions from another country, 30 days", JUDGED, "GEOGRAPHY"),
    ),
    "none",
    corroboration="FINDING",
    feed="INDICATOR",
)

RULES = (CUSTOMER,)
