"""Versioned, additive migrations for the tables stage 6C adds (D-141).

A migration says which new tables it creates and which nullable columns it adds to existing tables.
Nothing else: it never changes, renames or removes an existing column, row or table.

- `apply_all` applies the migrations that are not yet applied, in order, once; applying again does
  nothing. It refuses to go on when an applied migration's definition has changed since (its
  checksum differs), because that means the history can no longer be trusted.
- `roll_back` undoes the LAST applied migration: it drops only the tables that migration created
  (never any other table) and records that it did. Columns added to existing tables are left in
  place, empty and unread (an old table cannot lose a column safely); the record says so.
- Every apply and roll-back is a new row in `schema_migration`, never an update, so the history is
  complete.

run_sql is any function that takes one SQL statement and returns its rows as dictionaries.
"""

import hashlib
import json
from dataclasses import dataclass, field

from aml_platform.bronze import tables as bronze_tables
from aml_platform.detection import record
from aml_platform.gold import Places
from aml_platform.gold.tables import add_missing_columns

REGISTRY = "schema_migration"
REGISTRY_COLUMNS = [
    ("migration_id", "STRING", False),
    ("event", "STRING", False),
    ("checksum", "STRING", False),
    ("at", "TIMESTAMP", False),
    ("note", "STRING", True),
]
REGISTRY_CHECKS = ["event IN ('APPLIED','ROLLED_BACK')"]
Columns = list[tuple[str, str, bool]]


class MigrationError(RuntimeError):
    """A migration cannot be applied or rolled back safely."""


@dataclass(frozen=True)
class Migration:
    """One additive change. tables: new table name -> (columns, CHECK rules). added_columns: an
    existing table's name -> the nullable columns to add to it.
    """

    migration_id: str
    description: str
    tables: dict = field(default_factory=dict)
    added_columns: dict = field(default_factory=dict)

    def checksum(self) -> str:
        """Output: a fingerprint of the definition: change it and the history no longer matches."""
        text = json.dumps(
            [self.migration_id, self.description, self.tables, self.added_columns], sort_keys=True, default=list
        )
        return hashlib.sha256(text.encode()).hexdigest()[:16]


def _registry(run_sql, places: Places) -> str:
    """Makes sure the history table exists. Output: its full name."""
    full = places.table(REGISTRY)
    folder = full.rsplit(".", 1)[0]
    present = {row.get("tableName") for row in run_sql(f"SHOW TABLES IN {folder}")}
    bronze_tables.ensure(run_sql, full, (REGISTRY_COLUMNS, REGISTRY_CHECKS, False), present)
    return full


def history(run_sql, places: Places) -> list[dict]:
    """Output: every apply and roll-back, oldest first."""
    full = _registry(run_sql, places)
    return sorted(run_sql(f"SELECT * FROM {full}"), key=lambda r: (str(r["at"]), r["event"] != "APPLIED"))


def status(run_sql, places: Places) -> dict[str, dict]:
    """Output: migration id -> {'event': latest event, 'checksum': the checksum then}."""
    latest: dict[str, dict] = {}
    for row in history(run_sql, places):
        latest[row["migration_id"]] = {"event": row["event"], "checksum": row["checksum"]}
    return latest


def _log(spark, run_sql, full: str, migration: Migration, event: str, now: str, note: str) -> None:
    """Appends one row of history."""
    row = {"migration_id": migration.migration_id, "event": event, "checksum": migration.checksum(), "at": now, "note": note}
    record.append(spark, run_sql, full, REGISTRY_COLUMNS, [row])


def apply_all(spark, run_sql, places: Places, migrations: tuple, now: str) -> list[str]:
    """Input: a session, a SQL runner, the places, the migrations in order and the time.

    Output: the ids applied now (none when everything is already applied). Raises MigrationError when
    an applied migration's definition has changed.
    """
    record.provision(run_sql, places)  # the finding tables that migrations add columns to
    full = _registry(run_sql, places)
    current, done = status(run_sql, places), []
    for migration in migrations:
        known = current.get(migration.migration_id)
        if known and known["event"] == "APPLIED":
            if known["checksum"] != migration.checksum():
                raise MigrationError(f"{migration.migration_id} was changed after it was applied")
            continue
        folder = full.rsplit(".", 1)[0]
        present = {row.get("tableName") for row in run_sql(f"SHOW TABLES IN {folder}")}
        for name, (columns, checks) in migration.tables.items():
            bronze_tables.ensure(run_sql, f"{folder}.{name}", (columns, checks, False), present)
        for name, columns in migration.added_columns.items():
            add_missing_columns(run_sql, f"{folder}.{name}", columns)
        _log(spark, run_sql, full, migration, "APPLIED", now, "created " + ", ".join(migration.tables) if migration.tables else "added columns")
        done.append(migration.migration_id)
    return done


def roll_back(spark, run_sql, places: Places, migrations: tuple, migration_id: str, now: str) -> list[str]:
    """Undoes the last applied migration, which must be the one named. Output: the tables dropped.

    Raises MigrationError when it is not the last applied one. Only tables the migration itself
    created are dropped; added columns stay (empty, unread).
    """
    full = _registry(run_sql, places)
    applied = [m for m in migrations if status(run_sql, places).get(m.migration_id, {}).get("event") == "APPLIED"]
    if not applied or applied[-1].migration_id != migration_id:
        raise MigrationError(f"{migration_id} is not the last applied migration")
    migration = applied[-1]
    folder = full.rsplit(".", 1)[0]
    dropped = []
    for name in migration.tables:
        run_sql(f"DROP TABLE IF EXISTS {folder}.{name}")
        dropped.append(name)
    note = "dropped " + ", ".join(dropped) if dropped else "no table to drop"
    if migration.added_columns:
        note += "; added columns left in place, empty and unread"
    _log(spark, run_sql, full, migration, "ROLLED_BACK", now, note)
    return dropped
