"""Versioned additive migrations (D-141): applying, repeating, refusing a changed history, rolling back,
and proving that nothing existing changes.

Gold is built in the stand-in from made-up rows. Nothing here uses a network or Databricks.
"""

import hashlib
import json
from dataclasses import replace

import pytest

from aml_platform import migrations
from aml_platform.cloud import DATASETS
from aml_platform.cloud import job as cloud_job
from aml_platform.detection import batch, local, record
from aml_platform.gold import Places, load, practice, schema, tables
from aml_platform.gold import local as gold_local
from aml_platform.migrations import MigrationError
from aml_platform.migrations.versions import M001, M002

CATALOG = DATASETS["normal"]["catalog"]
# These tests are about the first two migrations. M003 has its own: test_platform_f2_migration.py.
MIGRATIONS = (M001, M002)
PLACES = Places.practice(CATALOG)
NOW = "2026-12-06T10:00:00Z"


def stamp(minute: int) -> str:
    """Output: a time, so that each apply and roll-back has its own."""
    return f"2026-12-06T10:{minute:02d}:00Z"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A saved stand-in holding the practice Gold (one finished build)."""
    folder = tmp_path_factory.mktemp("migration_world")
    spark = local.DetectionSpark(folder / "volumes")
    run_sql = cloud_job.sql_runner(spark)
    tables.provision(run_sql, PLACES, practice.SILVER)
    practice.insert_rows(spark, run_sql, PLACES)
    number = load.build(spark, run_sql, PLACES, "GLD_MIG", NOW)["build"]
    gold_local.save(spark, folder)
    return folder, number


@pytest.fixture
def session(world, tmp_path):
    """Output: (session, SQL runner, build) on a private copy."""
    spark = local.DetectionSpark(tmp_path)
    gold_local.restore(spark, world[0])
    return spark, cloud_job.sql_runner(spark), world[1]


def fingerprint(run_sql, name: str) -> str:
    """Output: a hash of every row of one Gold table, whatever the order."""
    rows = run_sql(f"SELECT * FROM {PLACES.table(name)}")
    return hashlib.sha256("\n".join(sorted(json.dumps(r, sort_keys=True, default=str) for r in rows)).encode()).hexdigest()


def existing_names() -> list[str]:
    """Output: the Gold tables that exist before stage 6C."""
    return [t.name for t in schema.tables()] + ["build_log"]


def test_applying_creates_the_new_tables_and_columns_once(session):
    spark, run_sql, _ = session
    assert migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(1)) == ["M001", "M002"]
    shown = {r["tableName"] for r in run_sql(f"SHOW TABLES IN {PLACES.table('finding_subject').rsplit('.', 1)[0]}")}
    assert set(M001.tables) | set(M002.tables) | {"schema_migration"} <= shown
    columns = {r["col_name"] for r in run_sql(f"DESCRIBE TABLE {PLACES.table('typology_result')}")}
    assert {"finding_version", "supersedes_result_id", "first_event_ts", "status"} <= columns
    assert migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(2)) == []  # the second time nothing happens
    assert migrations.status(run_sql, PLACES) == {
        "M001": {"event": "APPLIED", "checksum": M001.checksum()},
        "M002": {"event": "APPLIED", "checksum": M002.checksum()},
    }


def test_no_existing_gold_table_changes_by_a_single_row_or_column(session):
    spark, run_sql, _ = session
    before = {name: fingerprint(run_sql, name) for name in existing_names()}
    kept = {name: [r["col_name"] for r in run_sql(f"DESCRIBE TABLE {PLACES.table(name)}")] for name in existing_names()}
    migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(1))
    assert {name: fingerprint(run_sql, name) for name in existing_names()} == before
    for name, columns in kept.items():  # every old column is still there, in the same place
        assert [r["col_name"] for r in run_sql(f"DESCRIBE TABLE {PLACES.table(name)}")][: len(columns)] == columns


def test_a_migration_changed_after_it_was_applied_is_refused(session):
    spark, run_sql, _ = session
    migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(1))
    edited = (replace(M001, description="Finding contract, reworded"), M002)
    with pytest.raises(MigrationError, match="changed after"):
        migrations.apply_all(spark, run_sql, PLACES, edited, stamp(2))


def test_only_the_last_migration_can_be_rolled_back_and_only_its_own_tables_are_dropped(session):
    spark, run_sql, _ = session
    migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(1))
    with pytest.raises(MigrationError, match="not the last"):
        migrations.roll_back(spark, run_sql, PLACES, MIGRATIONS, "M001", stamp(2))
    before = {name: fingerprint(run_sql, name) for name in existing_names()}
    assert sorted(migrations.roll_back(spark, run_sql, PLACES, MIGRATIONS, "M002", stamp(3))) == sorted(M002.tables)
    folder = PLACES.table("finding_subject").rsplit(".", 1)[0]
    shown = {r["tableName"] for r in run_sql(f"SHOW TABLES IN {folder}")}
    assert not set(M002.tables) & shown and set(M001.tables) <= shown  # M001 untouched
    assert {name: fingerprint(run_sql, name) for name in existing_names()} == before
    assert migrations.status(run_sql, PLACES)["M002"]["event"] == "ROLLED_BACK"
    with pytest.raises(MigrationError, match="not applied again"):  # applied once only (row 8)
        migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(4))
    history = [(r["migration_id"], r["event"]) for r in migrations.history(run_sql, PLACES)]
    assert history == [("M001", "APPLIED"), ("M002", "APPLIED"), ("M002", "ROLLED_BACK")]


def test_rolling_back_the_first_migration_leaves_the_added_columns_and_every_old_table(session):
    spark, run_sql, _ = session
    migrations.apply_all(spark, run_sql, PLACES, (M001,), stamp(1))
    run_sql_before = {name: fingerprint(run_sql, name) for name in existing_names()}
    dropped = migrations.roll_back(spark, run_sql, PLACES, (M001,), "M001", stamp(2))
    assert sorted(dropped) == sorted(M001.tables)
    columns = {r["col_name"] for r in run_sql(f"DESCRIBE TABLE {PLACES.table('typology_result')}")}
    assert "finding_version" in columns  # an old table cannot safely lose a column: it stays, empty and unread
    note = next(r for r in migrations.history(run_sql, PLACES) if r["event"] == "ROLLED_BACK")["note"]
    assert "left in place" in note
    assert {name: fingerprint(run_sql, name) for name in existing_names()} == run_sql_before


def findings_of(run_sql, number):
    """Output: what the frozen slow path finds, without the ids and times that depend on the run."""
    found, _ = batch.detect(run_sql, PLACES, number, batch.Reference(run_sql, PLACES))
    return sorted((f.rule_id, f.subject_id, str(f.window_start), str(f.window_end), f.score, str(f.detected_on)) for f in found)


def test_the_frozen_rules_find_exactly_the_same_before_and_after_the_migrations(session, world, tmp_path):
    spark, run_sql, number = session
    before = findings_of(run_sql, number)
    migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(1))
    assert findings_of(run_sql, number) == before and before  # same findings, and there are some


def test_the_history_only_ever_grows(session):
    spark, run_sql, _ = session
    migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(1))
    first = len(migrations.history(run_sql, PLACES))
    migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(2))
    migrations.roll_back(spark, run_sql, PLACES, MIGRATIONS, "M002", stamp(3))
    assert first == 2 and len(migrations.history(run_sql, PLACES)) == 3


def test_every_new_table_has_a_run_or_key_column_and_no_name_or_restricted_column():
    for migration in MIGRATIONS:
        for name, (columns, _) in migration.tables.items():
            names = {c[0] for c in columns}
            assert names & {"run_id", "logged_run_id", "pipeline_name", "feed", "backfill_id"}, name
            assert not names & {"legal_name", "full_name", "listed_name", "date_of_birth", "declared_annual_income_usd"}, name


def test_the_record_tables_exist_for_the_migrations_to_extend(session):
    _, run_sql, _ = session
    assert record.provision(run_sql, PLACES) >= 0  # the finding tables are made before columns are added to them
