"""The Silver layer: Bronze made clean, typed, linked and safe to use (Phase 4, D-096 and later).

Bronze keeps every value as text, exactly as it arrived. Silver gives each value its proper type,
puts every time in UTC, works out US dollar amounts, hides personal data behind keyed tokens, drops
repeats and checks that every link points at a real row. A row that cannot be trusted is never
dropped silently: it goes to the quarantine with a rule and a reason. Every Silver row keeps the
Bronze batch, file and fingerprint it came from. Nothing here reads the answer key.
See docs/platform/PHASE4_SILVER_PLAN.md.
"""

from dataclasses import dataclass

# The columns Silver adds to every table it fills. Defined here, not in docs/design/model_spec.py:
# editing that file would stop the datasets already made from accepting new parts (as for D-089).
LINEAGE = (
    ("_batch_id", "STRING", False),
    ("_source_file", "STRING", False),
    ("_record_hash", "STRING", False),
    ("_silver_run_id", "STRING", False),
    ("_loaded_at", "TIMESTAMP", False),
)
LINEAGE_NAMES = tuple(name for name, _, _ in LINEAGE)

OPEN, FIXED = "OPEN", "FIXED"
# A row whose parent has not arrived is waiting, not rejected for good: it is looked at again.
WAITING = "MISSING_PARENT"

# How many days back an exchange rate may be taken from when the payment's own day has none (D-097).
FX_MAX_AGE_DAYS = 7
# A table that points at itself (a reversal points at the payment it reverses) can need several
# passes: each pass can unlock the rows that point at the previous pass's rows.
MAX_PASSES = 6

STREAM, ACTOR = "silver_build", "silver_transform"  # the audit chain of Silver; never a person
RUN_PREFIX = "SLV_"

# What the one Databricks step must show on the real data (this code's own numbers, not the job's).
# The real input is known to be clean: nothing is rejected and nothing repeats. Customers and
# counterparties are each stored twice (an open and a restricted table), hence the extra rows.
STEPS = {
    # Checks only: every Silver value against its Bronze text, and all other checks. Loads nothing (D-104).
    "verify": {"silver_rows": 240_363 + 6_000 + 3_024, "tables": 27, "after": "silver"},
    "silver": {
        "bronze_rows": 240_363,
        "payments": 120_000,
        "silver_rows": 240_363 + 6_000 + 3_024,
        "tables": 27,
    }
}
SECRET_SCOPE, SECRET_KEY = "aml_platform", "token_key"  # where the owner puts the token key


@dataclass(frozen=True)
class Places:
    """The full names of the schemas one Silver build reads and writes.

    The practice area uses one schema for everything, so practice rows never mix with real ones.
    """

    catalog: str
    bronze: str = "bronze"
    silver: str = "silver"
    restricted: str = "silver_restricted"
    records: str = "monitoring"
    audit: str = "audit"
    # The data model of the data this build holds: DM1, the frozen original, unless the c6 profile made it (D-144).
    data_model: str = "DM1"

    def bronze_table(self, feed: str) -> str:
        """Input: a feed. Output: the full name of its Bronze table."""
        return f"{self.catalog}.{self.bronze}.{feed}_raw"

    def table(self, full: str) -> str:
        """Input: a model table such as 'silver.account'. Output: its full name in this place."""
        schema, name = full.split(".")
        where = self.restricted if schema == "silver_restricted" else self.silver
        return f"{self.catalog}.{where}.{name}"

    @property
    def quarantine(self) -> str:
        """Output: the full name of the quarantine table."""
        return self.table("silver_restricted.quarantine_record")

    def record(self, name: str) -> str:
        """Input: 'pipeline_run' or 'data_quality_result'. Output: its full name."""
        return f"{self.catalog}.{self.records}.{name}"

    @property
    def events(self) -> str:
        """Output: the full name of the audit table (the same table Bronze writes to)."""
        return f"{self.catalog}.{self.audit}.platform_event"

    @property
    def schemas(self) -> tuple[str, ...]:
        """Output: every schema this place needs, once each."""
        return tuple(
            dict.fromkeys((self.bronze, self.silver, self.restricted, self.records, self.audit))
        )

    @staticmethod
    def practice(catalog: str) -> "Places":
        """Output: the places of the practice area (made-up broken rows only)."""
        name = "silver_test"
        return Places(catalog, name, name, name, name, name)
