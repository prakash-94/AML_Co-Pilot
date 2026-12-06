"""Trade-based laundering: a company's invoices for goods that are priced out of line, overpaid, or
shipped only in part.

Only what the invoice, shipment and price tables show is judged; goods that never existed cannot be
seen. Every limit is judgement, written before any scoring of this pattern (D-136). Real price swings,
part shipments and instalment payments are the innocent look-alikes.
"""

from aml_platform.detection.rules.base import Condition, Rule

JUDGED = "judgement"

CUSTOMER = Rule(
    "TRA-I1",
    "TRADE_BASED",
    "CUSTOMER",
    90,
    (
        Condition("business", "customer_type", "==", "BUSINESS", 0, "The customer is a company", JUDGED, "PROFILE"),
        Condition("has_invoices", "invoices_90d", ">=", 1, 0, "Invoices of the company, 90 days", JUDGED, "SHAPE"),
    ),
    (
        Condition("priced_high", "invoices_priced_above_range_90d", ">=", 1, 30, "Invoices priced above the normal range, 90 days", JUDGED, "FLOW"),
        Condition("priced_low", "invoices_priced_below_range_90d", ">=", 1, 30, "Invoices priced below the normal range, 90 days", JUDGED, "FLOW"),
        Condition("overpaid", "invoices_overpaid_90d", ">=", 1, 30, "Invoices paid more than their value, 90 days", JUDGED, "FLOW"),
        Condition("far_above", "max_price_to_reference_ratio_90d", ">=", 1.5, 15, "Highest price against the usual price", JUDGED, "FLOW"),
        Condition("part_shipped", "shipped_to_invoiced_ratio_90d", "<=", 0.7, 25, "Average share of an invoice shipped", JUDGED, "SHAPE"),
    ),
    "none",
    corroboration="FINDING",
    feed="INDICATOR",
)

RULES = (CUSTOMER,)
