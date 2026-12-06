"""Cash-intensive businesses: far more cash than the business is expected to handle.

Red flags from typology_docs/cash_intensive_business.md: deposited cash inconsistent with the
business's size, minimal staff relative to the cash, several cash businesses under one owner. The
cash is judged against what the company declared as its expected cash (the KYC value), which is how
the structuring rules leave cash-heavy businesses to this rule (D-133). Every limit is judgement,
written before any scoring of this pattern (D-136). Seasonal peaks and growing businesses are the
innocent look-alikes.
"""

from aml_platform.detection.rules.base import Condition, Rule

NOTE = "typology_docs/cash_intensive_business.md red flags"
JUDGED = "judgement"

CUSTOMER = Rule(
    "CAS-I1",
    "CASH_INTENSIVE",
    "CUSTOMER",
    30,
    (
        Condition("business", "customer_type", "==", "BUSINESS", 0, "The customer is a company", JUDGED, "PROFILE"),
        Condition("far_more_cash", "cash_vs_business_expected_ratio", ">=", 3.0, 35, "Cash against what the company is expected to handle", NOTE, "CASH"),
    ),
    (
        Condition("mostly_cash", "cash_share_30d", ">=", 0.8, 10, "Share of the money moved that was cash", JUDGED, "CASH"),
        Condition("near_limit_bursts", "near_threshold_cash_count_30d", ">=", 2, 15, "Cash deposits just under the reporting limit, 30 days", JUDGED, "CASH"),
        Condition("moved_on", "rapid_out_share_30d", ">=", 0.5, 20, "Share of money out that left within 48 hours of money in", JUDGED, "FLOW"),
        Condition("many_regions", "cash_regions_30d", ">=", 3, 20, "Regions where cash was paid in, 30 days", JUDGED, "GEOGRAPHY"),
        Condition("few_staff", "business_employee_count", "<=", 3, 20, "Declared employees", NOTE, "SHAPE"),
        Condition("shared_address", "same_address_businesses", ">=", 1, 10, "Other companies at its address", NOTE, "LINK"),
    ),
    "cash_in",
    corroboration="FINDING",
    feed="INDICATOR",
)

RULES = (CUSTOMER,)
