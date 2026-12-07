"""The Bronze layer: the raw input loaded into tables, exactly as it arrived (D-048, D-089).

Bronze keeps every source value as text and adds where it came from. It never changes, converts or
drops a readable row; cleaning belongs to Silver, which is not built. Nothing here reads the answer
key. See docs/platform/PHASE3_BRONZE_PLAN.md.
"""

from dataclasses import dataclass

# The columns Bronze adds to every table. The owner's names; the last two come from the Phase 1
# design (D-089). They are defined HERE, not in docs/design/model_spec.py: editing that file would
# stop the datasets already made from accepting new parts.
METADATA = (
    ("batch_id", "STRING", False),
    ("source_system", "STRING", False),
    ("source_file", "STRING", False),
    ("ingestion_timestamp", "TIMESTAMP", False),
    ("ingestion_status", "STRING", False),
    ("record_hash", "STRING", False),
    ("rescued_data", "STRING", True),
)
OK, MISSING_REQUIRED, SCHEMA_MISMATCH = "OK", "MISSING_REQUIRED", "SCHEMA_MISMATCH"
STATUSES = (OK, MISSING_REQUIRED, SCHEMA_MISMATCH)

# Past alerts come from a pretend older monitoring system (D-053); everything else from the generator.
SOURCE_SYSTEMS = {
    "legacy_alert": "synthetic_legacy_monitoring",
    "legacy_alert_transaction": "synthetic_legacy_monitoring",
}
DEFAULT_SOURCE_SYSTEM = "synthetic_generator"

# The runs in Databricks. "rows" and "payments" are what Bronze must hold after the step. They are
# written here, not taken from the release list, so a wrong release cannot pass. "verify" loads
# nothing: it checks what the earlier steps loaded (D-095).
STEPS = {
    "bronze1": {"parts": 2, "after": None, "rows": 160_363, "payments": 80_000, "loads": True},
    "bronze2": {"parts": 3, "after": "bronze1", "rows": 240_363, "payments": 120_000, "loads": True},
    "verify": {"parts": 3, "after": "bronze2", "rows": 240_363, "payments": 120_000, "loads": False},
}
DATASET = "normal"
RELEASES_VOLUME = "releases"  # in the landing schema


@dataclass(frozen=True)
class Places:
    """The full names of the schemas one load writes to.

    The practice area uses one schema for all three, so practice records never mix with real ones.
    """

    catalog: str
    tables: str = "bronze"
    records: str = "monitoring"
    audit: str = "audit"
    # The data model of the data this load holds: DM1, the frozen original, unless the c6 profile made it (D-144).
    data_model: str = "DM1"

    def table(self, feed: str) -> str:
        """Input: a feed. Output: the full name of its Bronze table."""
        return f"{self.catalog}.{self.tables}.{feed}_raw"

    def record(self, name: str) -> str:
        """Input: 'ingest_batch', 'ingest_error', 'pipeline_run' or 'data_quality_result'."""
        return f"{self.catalog}.{self.records}.{name}"

    @property
    def events(self) -> str:
        """Output: the full name of the audit table."""
        return f"{self.catalog}.{self.audit}.platform_event"

    @staticmethod
    def practice(catalog: str) -> "Places":
        """Output: the places of the practice area (broken files only)."""
        return Places(catalog, "bronze_test", "bronze_test", "bronze_test")
