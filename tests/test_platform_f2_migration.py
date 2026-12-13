"""M003, the migration for the ten Gold F2 tables (stage 6C-4 step S3, parts 1 and 2).

M003 is fixed text. These tests hold it to the F2 schema as the code defines it today, show what the
registry does with it, and show that F2 tables made before it existed are refused and never taken
over. Everything runs on an empty stand-in in a temporary folder. Nothing here uses a network,
Databricks or any saved dataset.
"""

import sqlite3

import pytest

from aml_platform import migrations
from aml_platform.bronze import tables as bronze_tables
from aml_platform.bronze.local import StandInError
from aml_platform.cloud import job as cloud_job
from aml_platform.detection import local, record
from aml_platform.gold import schema as f1_schema
from aml_platform.gold.f2 import build, schema
from aml_platform.migrations import MigrationError
from aml_platform.migrations.versions import M001, M002, M003, M004, MIGRATIONS
from tests.test_platform_migration_registry import Interrupted, breaking, snapshot
from tests.test_platform_migrations import NOW, PLACES, stamp

FEATURE_TABLES = (
    "flow_link",
    "flow_path",
    "flow_path_hop",
    "signal_account_daily",
    "signal_customer_daily",
    "baseline_metric_daily",
    "baseline_peer_daily",
)
LOG = "build_log_f2"
TEN = (*FEATURE_TABLES, LOG, "feature_catalog_f2", "proof_activity_f2")
FIRST_TWO = (M001, M002)
M003_CHECKSUM = "85852f9cb1c99233"
STATUS_TODAY = "status IN ('STARTED','SUCCEEDED')"
STATUS_IN_M003 = "status IN ('STARTED','SUCCEEDED','ROLLED_BACK')"
WRITES = ("CREATE TABLE", "INSERT", "ALTER", "DROP", "UPDATE", "DELETE", "TRUNCATE")
REGISTRY = PLACES.table(migrations.REGISTRY)


def schema_today() -> dict[str, tuple[list, list, bool]]:
    """Output: name -> (columns, CHECK rules, append-only) as the F2 code defines the ten tables."""
    found = {t.name: schema.description(t.name) for t in schema.tables()}
    found[schema.LOG_NAME] = (list(schema.LOG_COLUMNS), list(schema.LOG_CHECKS), True)
    found[schema.CATALOG_NAME] = (build._catalog_description(), [], False)
    found[schema.SCRATCH_NAME] = f1_schema.description(f1_schema.proof_table().name)
    return found


def later(name: str) -> list:
    """Output: the columns a later migration (M004, D-167) adds to a table of M003."""
    return list(M004.added_columns.get(name, ()))


def planned(name: str) -> tuple[list, list, bool]:
    """Output: what M003 must hold for a table: today's definition without the columns added later,
    except that the build log has the `note` column and the ROLLED_BACK status, written when a build
    is abandoned or rolled back.
    """
    columns, checks, append_only = schema_today()[name]
    added = {column for column, _, _ in later(name)}
    columns = [column for column in columns if column[0] not in added]
    if name == LOG:
        columns = [*columns, ("note", "STRING", True)]
        checks = [STATUS_IN_M003 if rule == STATUS_TODAY else rule for rule in checks]
    return list(columns), list(checks), append_only


def make_f2_the_old_way(run_sql, places, only: tuple[str, ...] = TEN) -> None:
    """Makes F2 tables as group 4a's build did before the registry: each from its own description in
    the schema, with no registry. That code was removed from the build in step 2 of S3; this is how
    the saved group 4a databases came to hold their F2 tables.
    """
    run_sql(f"CREATE SCHEMA IF NOT EXISTS {places.table('x').rsplit('.', 1)[0]}")
    found = {n for n in present(run_sql)}
    for name in only:
        bronze_tables.ensure(run_sql, places.table(name), schema_today()[name], found)


@pytest.fixture
def stand(tmp_path):
    """Output: (session, SQL runner) on an empty stand-in."""
    spark = local.DetectionSpark(tmp_path)
    return spark, cloud_job.sql_runner(spark)


def present(run_sql) -> set[str]:
    """Output: the tables of the practice area."""
    folder = PLACES.table("x").rsplit(".", 1)[0]
    return {r["tableName"] for r in run_sql(f"SHOW TABLES IN {folder}")}


def events_of(run_sql) -> list[tuple[str, str]]:
    """Output: every registry event, in order."""
    return [(r["migration_id"], r["event"]) for r in migrations.events(run_sql, PLACES)]


# ── the definition itself ──
def test_m003_holds_exactly_the_ten_f2_tables():
    assert len(TEN) == 10 and set(M003.tables) == set(TEN) == set(schema_today())
    assert {t.name for t in schema.tables()} == set(FEATURE_TABLES)
    assert M003.added_columns == {}


@pytest.mark.parametrize("name", TEN)
def test_a_table_of_m003_is_the_schemas_table(name):
    columns, checks = M003.tables[name]
    wanted_columns, wanted_checks, append_only = planned(name)
    assert [c[0] for c in columns] == [c[0] for c in wanted_columns]  # names, in order
    assert [c[1] for c in columns] == [c[1] for c in wanted_columns]  # types
    assert [c[2] for c in columns] == [c[2] for c in wanted_columns]  # may be empty
    assert list(checks) == wanted_checks  # every rule's text, in order
    assert (name in M003.append_only) is append_only


def test_the_build_log_differs_from_todays_only_as_planned():
    columns, checks, _ = schema_today()[LOG]
    new_columns, new_checks = M003.tables[LOG]
    assert list(new_columns) == [*columns, ("note", "STRING", True)]
    assert checks[0] == STATUS_TODAY
    assert list(new_checks) == [STATUS_IN_M003, *checks[1:]]


def test_only_the_build_log_is_append_only():
    assert M003.append_only == (LOG,)


def test_the_checksum_of_m003_is_fixed_and_the_earlier_ones_are_unchanged():
    assert M003.checksum() == M003_CHECKSUM
    assert (M001.checksum(), M002.checksum()) == ("fb897d2bb5e88964", "9967269b816fc1da")


def test_m003_is_the_third_migration_of_the_active_list():
    assert [m.migration_id for m in MIGRATIONS] == ["M001", "M002", "M003", "M004"]
    assert MIGRATIONS[:2] == FIRST_TWO and MIGRATIONS[2] is M003


# ── what the registry does with it ──
def test_m003_cannot_be_applied_before_m001_and_m002(stand):
    spark, run_sql = stand
    with pytest.raises(MigrationError, match="M001, M002"):
        migrations.apply_next(spark, run_sql, PLACES, MIGRATIONS, "M003", stamp(1))
    assert present(run_sql) == set()
    migrations.apply_next(spark, run_sql, PLACES, MIGRATIONS, "M001", stamp(2))
    before = present(run_sql)
    with pytest.raises(MigrationError, match="apply M002 first"):
        migrations.apply_next(spark, run_sql, PLACES, MIGRATIONS, "M003", stamp(3))
    assert present(run_sql) == before and not before & set(TEN)


def test_a_fresh_apply_makes_the_ten_tables_as_defined_and_a_second_does_nothing(stand):
    spark, run_sql = stand
    applied = migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(1))
    assert applied == ["M001", "M002", "M003", "M004"]
    for name in TEN:
        columns, checks, append_only = planned(name)
        columns = [*columns, *later(name)]  # a later migration's columns follow M003's
        full = PLACES.table(name)
        held = run_sql(f"DESCRIBE TABLE {full}")
        types = [(r["col_name"], r["data_type"].upper()) for r in held]  # reported in lower case
        assert types == [(c[0], c[1]) for c in columns], name
        required = {r[1] for r in spark.db.execute(f'PRAGMA table_info("{full}")') if r[3]}
        assert required == {column for column, _, nullable in columns if not nullable}, name
        assert spark.rules[full] == {f"{name}_check_{n}": rule for n, rule in enumerate(checks, 1)}
        shown = {r["key"] for r in run_sql(f"SHOW TBLPROPERTIES {full}")}
        assert ("delta.appendOnly" in shown) is append_only, name
    before, history = snapshot(spark, run_sql), migrations.events(run_sql, PLACES)
    spark.statements.clear()
    assert migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(2)) == []
    for target in ("M001", "M002", "M003", "M004"):
        assert migrations.apply_next(spark, run_sql, PLACES, MIGRATIONS, target, stamp(3)) == []
    assert not [s for s in spark.statements if s.startswith(WRITES)]
    assert snapshot(spark, run_sql) == before and migrations.events(run_sql, PLACES) == history


def test_an_interrupted_apply_of_m003_completes_once_on_retry(stand):
    spark, run_sql = stand
    migrations.apply_all(spark, run_sql, PLACES, FIRST_TWO, stamp(1))
    stopping = breaking(run_sql, r"CREATE TABLE \S*signal_account_daily")
    with pytest.raises(Interrupted):
        migrations.apply_next(spark, stopping, PLACES, MIGRATIONS, "M003", stamp(2))
    made = present(run_sql) & set(TEN)
    assert made and made != set(TEN)  # stopped part way
    assert migrations.status(run_sql, PLACES)["M003"]["event"] == "APPLY_STARTED"
    # its own, recorded tables are expected on the retry: they are not mistaken for old-way tables
    retried = migrations.apply_next(spark, run_sql, PLACES, MIGRATIONS, "M003", stamp(3))
    assert retried == ["M003"] and set(TEN) <= present(run_sql)
    mine = [event for mid, event in events_of(run_sql) if mid == "M003"]
    assert mine == ["APPLY_STARTED", "APPLIED"]


def test_the_build_log_takes_three_statuses_and_refuses_others_edits_and_deletes(stand):
    spark, run_sql = stand
    migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(1))
    full = PLACES.table(LOG)
    columns = M003.tables[LOG][0]

    def add(status: str) -> None:
        """Adds one line to the build log."""
        row = {
            "build": 1,
            "f1_build": 1,
            "fingerprint": "x",
            "feature_set_version": "F2",
            "status": status,
            "at": NOW,
            "note": None,
        }
        record.append(spark, run_sql, full, columns, [row])

    for status in ("STARTED", "SUCCEEDED", "ROLLED_BACK"):
        add(status)
    with pytest.raises(StandInError, match="build_log_f2_check_1"):
        add("FAILED")
    for edit in (f"UPDATE \"{full}\" SET status = 'SUCCEEDED'", f'DELETE FROM "{full}"'):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            spark.db.execute(edit)
    held = run_sql(f"SELECT `status` FROM {full}")
    assert sorted(r["status"] for r in held) == ["ROLLED_BACK", "STARTED", "SUCCEEDED"]


# ── tables made the old way are refused before anything is applied ──
WAYS = {
    "apply_all": lambda spark, run_sql: migrations.apply_all(
        spark, run_sql, PLACES, MIGRATIONS, stamp(5)
    ),
    "apply_next M001": lambda spark, run_sql: migrations.apply_next(
        spark, run_sql, PLACES, MIGRATIONS, "M001", stamp(5)
    ),
    "apply_next M002": lambda spark, run_sql: migrations.apply_next(
        spark, run_sql, PLACES, MIGRATIONS, "M002", stamp(5)
    ),
    "apply_next M003": lambda spark, run_sql: migrations.apply_next(
        spark, run_sql, PLACES, MIGRATIONS, "M003", stamp(5)
    ),
}


def keep_a_build_line(run_sql) -> None:
    """Puts a line into an old-way build log, to show that it is left exactly as it is."""
    run_sql(
        f"INSERT INTO {PLACES.table(schema.LOG_NAME)} "
        "(`build`, `f1_build`, `fingerprint`, `feature_set_version`, `status`, `at`) "
        f"SELECT 1, 1, 'kept', 'F2', 'SUCCEEDED', '{NOW}'"
    )


@pytest.mark.parametrize("way", list(WAYS))
def test_old_way_f2_tables_are_refused_by_every_way_in_and_nothing_changes(stand, way):
    spark, run_sql = stand
    make_f2_the_old_way(run_sql, PLACES)
    keep_a_build_line(run_sql)
    before = snapshot(spark, run_sql)
    assert present(run_sql) == set(TEN)
    spark.statements.clear()
    with pytest.raises(MigrationError) as refused:
        WAYS[way](spark, run_sql)
    message = str(refused.value)
    assert ("already exist" in message and "M003" in message) or "first" in message
    assert not [s for s in spark.statements if s.startswith(WRITES)]
    assert snapshot(spark, run_sql) == before
    assert present(run_sql) == set(TEN)  # no M001 or M002 table, and no registry table
    assert REGISTRY not in spark.columns


@pytest.mark.parametrize("way", ["apply_all", "apply_next M001"])
def test_the_refusal_names_the_old_way_tables_and_the_migration_they_belong_to(stand, way):
    spark, run_sql = stand
    make_f2_the_old_way(run_sql, PLACES)
    with pytest.raises(MigrationError, match="M003: .*flow_link.* already exist") as refused:
        WAYS[way](spark, run_sql)
    assert "M001" not in str(refused.value) and "M002" not in str(refused.value)


@pytest.mark.parametrize(
    "only",
    [("flow_link",), (LOG,), ("proof_activity_f2", "feature_catalog_f2")],
    ids=["one-feature-table", "only-the-log", "only-supporting-tables"],
)
def test_even_one_old_way_f2_table_is_refused(stand, only):
    spark, run_sql = stand
    make_f2_the_old_way(run_sql, PLACES, only)
    before = snapshot(spark, run_sql)
    with pytest.raises(MigrationError, match="already exist"):
        migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(5))
    assert present(run_sql) == set(only) and snapshot(spark, run_sql) == before
    assert REGISTRY not in spark.columns


def test_the_history_tells_applied_tables_from_old_way_ones_not_their_shape(stand):
    spark, run_sql = stand
    migrations.apply_all(spark, run_sql, PLACES, FIRST_TWO, stamp(1))
    own = present(run_sql)  # the tables of M001 and M002, recorded as theirs
    make_f2_the_old_way(run_sql, PLACES)
    keep_a_build_line(run_sql)
    before, history = snapshot(spark, run_sql), migrations.events(run_sql, PLACES)
    spark.statements.clear()
    with pytest.raises(MigrationError, match="already exist") as refused:
        migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(2))
    assert "M003" in str(refused.value) and "M001" not in str(refused.value)
    assert not [s for s in spark.statements if s.startswith(WRITES)]
    assert snapshot(spark, run_sql) == before and present(run_sql) == own | set(TEN)
    assert migrations.events(run_sql, PLACES) == history
    assert migrations.status(run_sql, PLACES).get("M003") is None


def test_tables_of_a_migration_that_has_not_started_are_refused_whoever_made_them(stand):
    spark, run_sql = stand
    name = min(M002.tables)
    columns, checks = M002.tables[name]
    run_sql(f"CREATE SCHEMA IF NOT EXISTS {PLACES.table('x').rsplit('.', 1)[0]}")
    description = (list(columns), list(checks), False)
    bronze_tables.ensure(run_sql, PLACES.table(name), description, present(run_sql))
    before = snapshot(spark, run_sql)
    with pytest.raises(MigrationError, match=f"M002: {name} already exist"):
        migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(5))
    assert present(run_sql) == {name} and snapshot(spark, run_sql) == before
    assert REGISTRY not in spark.columns
