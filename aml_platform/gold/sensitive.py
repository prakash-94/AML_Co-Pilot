"""The sensitive facts about customers, kept apart from the rest of Gold (stage 5B, D-114).

Whether a customer holds public office, their occupation, declared income and source of money are
read only here and written only to the gold_sensitive area. Nothing else in Gold reads them, and no
other Gold value is worked out from them. Who may read that area is not yet restricted: that is the
access stage (5S), which needs its own approval.
"""

from aml_platform.gold import LONGEST_WINDOW, Places, features
from aml_platform.gold.profiles import MONEY, VERSION, gathered, of_build, on, ratio
from aml_platform.gold.spec import FIXED, LUX, NO_HISTORY, REAL, SENSITIVE, cell, selected

INCOME_DAYS = f"CAST(k.`income` AS DOUBLE) * {LONGEST_WINDOW}.0 / 365.0"
ASSETS_OUT = "CAST(a.`real_estate_out_usd_90d` AS DOUBLE) + CAST(a.`luxury_out_usd_90d` AS DOUBLE)"


def _secret(name: str, kind: str, sql: str, meaning: str, sources: str, window=None, typologies=""):
    """Output: one sensitive column, which may be missing."""
    return cell(name, kind, sql, meaning, sources, window, typologies, empty=True, sensitivity=SENSITIVE)


CELLS = (
    cell("customer_id", "STRING", "s.`customer_id`", "Customer", "customer_profile", timing=FIXED),
    cell("as_of_date", "DATE", "s.`as_of_date`", "A month end; only what was known by it", "customer_profile"),
    cell("feature_set_version", "STRING", VERSION, "Which feature definitions", "", timing=FIXED),
    _secret("is_pep", "BOOLEAN", "k.`pep`", "Holds or is close to public office, on the day", "kyc_profile"),
    _secret("occupation", "STRING", "k.`job`", "Declared occupation on the day", "kyc_profile"),
    _secret("declared_annual_income_usd", MONEY, "k.`income`", "Declared yearly income on the day", "kyc_profile"),
    _secret("source_of_funds", "STRING", "k.`funds`", "Declared source of money on the day", "kyc_profile"),
    _secret("inflow_90d_vs_income_ratio", "DOUBLE", ratio("s.`in_usd_90d`", INCOME_DAYS), "Money in against declared income for the same days", "customer_profile, kyc_profile", LONGEST_WINDOW),
    cell("asset_out_90d_vs_income_ratio", "DOUBLE", ratio(ASSETS_OUT, INCOME_DAYS), "Paid for property and luxury goods against declared income for the same days", "typology_indicator, kyc_profile", LONGEST_WINDOW, f"{REAL}, {LUX}", NO_HISTORY, empty=True, sensitivity=SENSITIVE),
)


def customer_sensitive_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into customer_sensitive_profile)."""
    facts = gathered(
        "customer_id",
        "max(v.`is_pep`) AS `pep`, max(v.`occupation`) AS `job`, "
        "max(v.`declared_annual_income_usd`) AS `income`, max(v.`source_of_funds`) AS `funds`",
        f"FROM gold_se_subjects k LEFT JOIN {places.silver_table('kyc_profile')} v "
        f"ON v.`customer_id` = k.`customer_id` AND {features.valid('v', 'k.`as_of_date`')}",
    )
    final = (
        f"SELECT {selected(CELLS)} FROM gold_se_subjects s "
        f"LEFT JOIN gold_se_facts k ON {on('k', 'customer_id')} "
        f"LEFT JOIN gold_se_assets a ON {on('a', 'customer_id')}"
    )
    steps = [
        *features.shared_views(places, build),
        ("gold_se_subjects", of_build(places, "customer_profile", build)),
        ("gold_se_facts", facts),
        ("gold_se_assets", of_build(places, "typology_indicator", build)),
        ("gold_sensitive_new", final),
    ]
    return steps, "gold_sensitive_new"
