"""The Gold layer: facts calculated from Silver for AML analysis (Phase 5, D-105 and later).

Rules that hold everywhere in Gold:
- A fact for day D uses only what the bank had RECORDED by the end of D. A payment counts once it is
  posted; a reversed payment counts until the day its reversal was recorded (D-106).
- Gold reads only the Silver tables listed in SILVER_READ, never the answer key, the raw layers or
  the restricted names (D-108).
- Every build adds a new numbered version; nothing is overwritten (D-107).
Gold holds facts and flags only. There are no risk scores and no findings: those are Phase 6.
See docs/platform/PHASE5_GOLD_PLAN.md.
"""

from dataclasses import dataclass

# The definitions of the features (the owner may change any; never chosen by looking at the answer
# key). Near-threshold cash uses the old app's values (D-003; why 7,000: UNKNOWN).
NEAR_THRESHOLD_LOW, REPORTING_THRESHOLD = 7000, 10000
DORMANT_DAYS = 60  # a first activity after this many quiet days is a return
RAPID_HOURS = 48  # money leaving this soon after money arrived moved rapidly
DWELL_LIMIT_HOURS = 168  # an outflow is matched to an inflow at most this long before it
CIRCLE_DAYS = 30  # money back to where it started within this time makes a circle
SHARED_WINDOW_DAYS = 30  # a device is shared when two customers use it within this time
PLACE_IDLE_DAYS = 90  # a cash place is new to an account if never used, or not for longer than this
WINDOWS = (1, 7, 30, 90)
LONGEST_WINDOW = max(WINDOWS)
OWNING_ROLES = ("PRIMARY", "JOINT")  # whose accounts count as a customer's own
FEATURE_SET_VERSION = "F1"  # the definitions above; a change makes a new version
# Kinds of outside party whose payments count as buying luxury assets.
ASSET_CATEGORIES = ("LUXURY_GOODS", "JEWELLERY", "VEHICLES", "ART")
OVERPAY_TOLERANCE = 0.01  # an invoice counts as overpaid beyond this share over its value

# The only Silver tables Gold may read. Anything else is refused by a test (D-108).
SILVER_READ = (
    "account",
    "account_holder",
    "business",
    "business_ownership",
    "country",
    "counterparty",
    "crypto_event",
    "crypto_wallet",
    "customer",
    "digital_session",
    "ip_address",
    "kyc_profile",
    "location",
    "payment_transaction",
    # added for stage 5B
    "alert_history",
    "alert_history_transaction",
    "commodity",
    "fx_rate",
    "investigation_case_account",
    "investigation_case_history",
    "shipment",
    "trade_invoice",
)
# Columns Gold must never read: names, readable personal data and free text.
FORBIDDEN_COLUMNS = (
    "legal_name",
    "full_name",
    "display_name",
    "street_address",
    "postal_code",
    "date_of_birth",
    "national_id_token",
    "email_token",
    "phone_token",
    "reference_text",
    "summary_text",
)
# Sensitive KYC facts: read only by sensitive.py and written only to the gold_sensitive area (D-114).
SENSITIVE_COLUMNS = ("is_pep", "declared_annual_income_usd", "occupation", "source_of_funds")
SENSITIVE_TABLES = ("customer_sensitive_profile",)

# The columns every Gold table gets: which build wrote the row, the run and the time (D-107).
LINEAGE = (
    ("_gold_build", "INT", False),
    ("_run_id", "STRING", False),
    ("_built_at", "TIMESTAMP", False),
)
LINEAGE_NAMES = tuple(name for name, _, _ in LINEAGE)

STREAM, ACTOR = "gold_build", "gold_builder"  # Gold's own audit chain; never a person
RUN_PREFIX = "GLD_"

# What the Databricks step of stage 5B must show on the real data (this code's own numbers, not the
# job's). It builds every Gold table again under a new build number. Stage 5A's own step ("gold",
# 9 tables) ran and passed on 2026-12-04; its record stands.
STEPS = {
    "gold2": {
        "tables": 18,
        "rows": {
            # stage 5A's tables, as measured then
            "account_activity": 130_150,  # one for each payment side that is one of our accounts
            "network_edge_daily": 107_797,
            "account_window": 185_258,
            "account_features_daily": 185_258,
            "account_behaviour_daily": 185_258,
            "customer_window": 150_865,
            "customer_features_daily": 150_865,
            "customer_behaviour_daily": 150_865,
            # stage 5B: each counted straight from the input files made on this computer
            "transaction_indicator": 128_609,  # payment sides that went through
            "account_profile": 71_462,
            "customer_profile": 35_792,
            "counterparty_profile": 18_095,
            "business_profile": 3_636,
            "typology_indicator": 35_792,
            "alert_analytics": 48,
            "investigation_analytics": 40,
            "customer_sensitive_profile": 35_792,
            "feature_catalog": 434,  # one for each described column
        },
    },
    # The same build with the near-limit cash counts over 30 and 7 days added (D-135). It has NOT
    # been run in Databricks: that needs the owner's separate approval. Existing tables get the new
    # columns added (tables.add_missing_columns); only the description count changes.
    "gold3": {
        "tables": 18,
        "rows": {
            "account_activity": 130_150,
            "network_edge_daily": 107_797,
            "account_window": 185_258,
            "account_features_daily": 185_258,
            "account_behaviour_daily": 185_258,
            "customer_window": 150_865,
            "customer_features_daily": 150_865,
            "customer_behaviour_daily": 150_865,
            "transaction_indicator": 128_609,
            "account_profile": 71_462,
            "customer_profile": 35_792,
            "counterparty_profile": 18_095,
            "business_profile": 3_636,
            "typology_indicator": 35_792,
            "alert_analytics": 48,
            "investigation_analytics": 40,
            "customer_sensitive_profile": 35_792,
            "feature_catalog": 440,
        },
    },
}


@dataclass(frozen=True)
class Places:
    """The full names of the schemas one Gold build reads and writes.

    The practice area uses one schema for everything, so practice rows never mix with real ones.
    """

    catalog: str
    silver: str = "silver"
    gold: str = "gold"
    records: str = "monitoring"
    audit: str = "audit"
    sensitive: str = "gold_sensitive"

    def silver_table(self, name: str) -> str:
        """Input: a Silver table name on the allow-list. Output: its full name. Raises KeyError."""
        if name not in SILVER_READ:
            raise KeyError(f"Gold may not read silver.{name}")
        return f"{self.catalog}.{self.silver}.{name}"

    def table(self, name: str) -> str:
        """Input: a Gold table name. Output: its full name; sensitive tables are in their own area."""
        schema = self.sensitive if name in SENSITIVE_TABLES else self.gold
        return f"{self.catalog}.{schema}.{name}"

    def record(self, name: str) -> str:
        """Input: 'pipeline_run' or 'data_quality_result'. Output: its full name."""
        return f"{self.catalog}.{self.records}.{name}"

    @property
    def events(self) -> str:
        """Output: the full name of the audit table."""
        return f"{self.catalog}.{self.audit}.platform_event"

    @property
    def schemas(self) -> tuple[str, ...]:
        """Output: the schemas Gold writes to, once each (Silver is never created or changed)."""
        return tuple(dict.fromkeys((self.gold, self.sensitive, self.records, self.audit)))

    @staticmethod
    def practice(catalog: str, name: str = "gold_test") -> "Places":
        """Output: the places of a practice area (made-up rows only). A run uses the area
        practice.places names (D-117).
        """
        return Places(catalog, name, name, name, name, name)
