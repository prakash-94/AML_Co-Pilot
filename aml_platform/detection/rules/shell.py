"""Shell companies: a company with little sign of real operations through which money moves quickly.

Red flags from typology_docs/shell_companies.md: no identifiable operations or employees, ownership
routed through other companies, several companies at one address, activity with no plausible
connection to the stated business. Every limit is judgement, written before any scoring of this
pattern (D-136). New start-ups and holding companies with few staff are the innocent look-alikes.
"""

from aml_platform.detection.rules.base import Condition, Rule

NOTE = "typology_docs/shell_companies.md red flags"
JUDGED = "judgement"

CUSTOMER = Rule(
    "SHE-I1",
    "SHELL_COMPANY",
    "CUSTOMER",
    30,
    (
        Condition("business", "customer_type", "==", "BUSINESS", 0, "The customer is a company", JUDGED, "PROFILE"),
        Condition("money_moves_through", "rapid_out_share_30d", ">=", 0.5, 20, "Share of money out that left within 48 hours of money in", NOTE, "FLOW"),
        # No identifiable operations or employees is the first red flag of the note. Required, it took
        # the ordinary companies flagged from 90 to 59 and kept every laundering company (D-137).
        Condition("few_staff", "business_employee_count", "<=", 3, 20, "Declared employees", NOTE, "SHAPE"),
    ),
    (
        Condition("young", "business_age_days", "<=", 365, 25, "Age of the company in days", NOTE, "NEWNESS"),
        Condition("shared_address", "same_address_businesses", ">=", 1, 15, "Other companies at its address", NOTE, "LINK"),
        Condition("owned_by_companies", "owner_businesses", ">=", 1, 10, "Companies that own part of it", NOTE, "LINK"),
        Condition("risky_owner", "high_risk_owner_businesses", ">=", 1, 20, "Owning companies registered in high-risk countries", NOTE, "GEOGRAPHY"),
        Condition("balanced", "out_in_ratio_30d", "<=", 1.5, 10, "Money out divided by money in, 30 days", JUDGED, "FLOW"),
    ),
    "passed_on_quickly",
    corroboration="FINDING",
    feed="INDICATOR",
)

RULES = (CUSTOMER,)
