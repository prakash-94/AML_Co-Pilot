"""The migration registry's safeguards (stage 6C-4 step S2): strict order, interrupted apply and
roll-back, ownership of tables, column checks and history protection.

Everything runs on the made-up practice Gold in temporary folders. T901 to T903 are throwaway
migrations that exist only here, standing in for a third real one. Nothing here uses a network,
Databricks or any saved dataset.
"""

import json
import re
import sqlite3
from dataclasses import replace

import pytest

from aml_platform import migrations
from aml_platform.bronze import local as bronze_local
from aml_platform.bronze import tables as bronze_tables
from aml_platform.cloud import job as cloud_job
from aml_platform.cloud import objects
from aml_platform.detection import local, record
from aml_platform.gold import Places, load, practice, tables
from aml_platform.gold import local as gold_local
from aml_platform.migrations import Migration, MigrationError
from aml_platform.migrations.versions import M001, M002, MIGRATIONS
from tests.test_platform_migrations import NOW, PLACES, findings_of, stamp

T901 = Migration(
    "T901",
    "two practice tables",
    tables={
        "probe_log": ([("id", "STRING", False), ("n", "INT", True)], ["n IS NULL OR n >= 0"]),
        "probe_note": ([("id", "STRING", False), ("note", "STRING", True)], []),
    },
)
T902 = Migration(
    "T902",
    "two columns on a practice table",
    added_columns={"probe_note": [("extra", "INT", True), ("seen_at", "TIMESTAMP", True)]},
)
T903 = Migration("T903", "a third table", tables={"probe_third": ([("id", "STRING", False)], [])})
PROBES = (T901, T902, T903)
ADDED_BY_M001 = M001.added_columns["typology_result"]


class Interrupted(RuntimeError):
    """Stands for the program being stopped."""


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """The practice Gold with one finished build, saved: (folder, build)."""
    folder = tmp_path_factory.mktemp("registry_world")
    spark = local.DetectionSpark(folder / "volumes")
    run_sql = cloud_job.sql_runner(spark)
    tables.provision(run_sql, PLACES, practice.SILVER)
    practice.insert_rows(spark, run_sql, PLACES)
    number = load.build(spark, run_sql, PLACES, "GLD_REG", NOW)["build"]
    gold_local.save(spark, folder)
    return folder, number


@pytest.fixture
def db(built, tmp_path):
    """Output: (session, SQL runner, build) on a private copy."""
    spark = local.DetectionSpark(tmp_path)
    gold_local.restore(spark, built[0])
    return spark, cloud_job.sql_runner(spark), built[1]


def full(name: str) -> str:
    """Output: a practice table's full name."""
    return PLACES.table(name)


def present(run_sql) -> set[str]:
    """Output: the tables of the practice area."""
    return {r["tableName"] for r in run_sql(f"SHOW TABLES IN {full('x').rsplit('.', 1)[0]}")}


def columns_of(run_sql, name: str) -> list[tuple[str, str]]:
    """Output: a table's columns and types, in order."""
    return [
        (r["col_name"], r["data_type"].upper()) for r in run_sql(f"DESCRIBE TABLE {full(name)}")
    ]


def snapshot(spark, run_sql) -> dict:
    """Output: every table but the registry: its columns, rules and rows."""
    out = {}
    for table in sorted(spark.columns):
        if table.endswith(migrations.REGISTRY):
            continue
        rows = sorted(
            json.dumps(r, sort_keys=True, default=str) for r in run_sql(f"SELECT * FROM {table}")
        )
        out[table] = (list(spark.columns[table]), dict(spark.rules[table]), rows)
    return out


def log_of(run_sql) -> list[tuple[str, str]]:
    """Output: every event, in order."""
    return [(r["migration_id"], r["event"]) for r in migrations.events(run_sql, PLACES)]


def breaking(run_sql, pattern: str, nth: int = 1):
    """Output: a runner that stops the program at the nth statement matching the pattern."""
    seen = []

    def run(statement):
        if re.search(pattern, statement):
            seen.append(statement)
            if len(seen) == nth:
                raise Interrupted(statement[:80])
        return run_sql(statement)

    return run


def adding_only(run_sql, how_many: int):
    """Output: a runner that adds the first few columns of an ADD COLUMNS, then stops."""

    def run(statement):
        found = re.fullmatch(r"(ALTER TABLE \S+ ADD COLUMNS \()(.*)\)", statement)
        if found:
            some = ", ".join(found[2].split(", ")[:how_many])
            run_sql(f"{found[1]}{some})")
            raise Interrupted("after some columns")
        return run_sql(statement)

    return run


LOG_INSERT = r"INSERT INTO \S*schema_migration"


def stop_apply(db, listed, target: str, pattern: str, nth: int = 1) -> None:
    """Applies one migration and stops the program part way."""
    spark, run_sql, _ = db
    with pytest.raises(Interrupted):
        migrations.apply_next(
            spark, breaking(run_sql, pattern, nth), PLACES, listed, target, stamp(1)
        )


def write_event(
    db, migration_id: str, event: str, sequence: int, checksum: str = "x", note: str = "{}"
) -> None:
    """Writes one history row by hand, as damage or as a state to test."""
    spark, run_sql, _ = db
    name = full(migrations.REGISTRY)
    description = (migrations.REGISTRY_COLUMNS, migrations.REGISTRY_CHECKS, True)
    bronze_tables.ensure(run_sql, name, description, {f for f in present(run_sql)})
    row = {
        "migration_id": migration_id,
        "event": event,
        "checksum": checksum,
        "at": NOW,
        "note": note,
        "sequence": sequence,
    }
    record.append(spark, run_sql, name, migrations.REGISTRY_COLUMNS, [row])


# ── definitions, checksums and reading ──
def test_m001_and_m002_keep_their_checksums():
    assert (M001.checksum(), M002.checksum()) == ("fb897d2bb5e88964", "9967269b816fc1da")


def test_append_only_changes_a_checksum_only_when_it_is_used():
    assert replace(T901, append_only=()).checksum() == T901.checksum()
    assert replace(T901, append_only=("probe_log",)).checksum() != T901.checksum()


def _with_table(name: str, columns=(("id", "STRING", False),)) -> Migration:
    """Output: a migration creating one table."""
    return Migration("T950", "bad", tables={name: (list(columns), [])})


def _with_added(table: str, column=("extra", "INT", True)) -> Migration:
    """Output: a migration adding one column."""
    return Migration("T950", "bad", added_columns={table: [column]})


@pytest.mark.parametrize(
    "listed",
    [
        lambda: (T901, T901),
        lambda: (T901, replace(T901, migration_id="T951")),
        lambda: (_with_table("account_window"),),
        lambda: (_with_table("build_log"),),
        lambda: (_with_table("typology_result"),),
        lambda: (_with_table("pipeline_run"),),
        lambda: (_with_table(migrations.REGISTRY),),
        lambda: (_with_table("Bad Name; DROP"),),
        lambda: (_with_table("probe_x", (("id", "MAP<STRING,INT>", False),)),),
        lambda: (_with_added("typology_result", ("extra", "INT", False)),),
        lambda: (_with_added("account_window"),),
        lambda: (replace(T901, append_only=("probe_third",)),),
    ],
    ids=[
        "same-id",
        "same-table",
        "f1-table",
        "build-log",
        "record-table",
        "run-log",
        "registry",
        "bad-name",
        "type",
        "not-null-added",
        "added-to-f1",
        "append-only-unknown",
    ],
)
def test_a_bad_definition_is_refused_before_anything_changes(db, listed):
    spark, run_sql, _ = db
    before = present(run_sql)
    with pytest.raises(MigrationError):
        migrations.apply_all(spark, run_sql, PLACES, listed(), stamp(1))
    assert present(run_sql) == before


def test_a_catalog_this_project_did_not_make_is_refused_for_apply_and_roll_back(db):
    spark, run_sql, _ = db
    foreign = Places.practice("workspace")
    spark.statements.clear()
    for call in (
        lambda: migrations.apply_all(spark, run_sql, foreign, (T901,), stamp(1)),
        lambda: migrations.apply_next(spark, run_sql, foreign, (T901,), "T901", stamp(1)),
        lambda: migrations.roll_back(spark, run_sql, foreign, (T901,), "T901", stamp(1)),
    ):
        with pytest.raises(objects.ProvisionError):
            call()
    assert not [s for s in spark.statements if s.startswith(("CREATE", "INSERT", "DROP", "ALTER"))]


def test_reading_where_there_is_no_registry_creates_nothing(db):
    _, run_sql, _ = db
    before = present(run_sql)
    assert migrations.history(run_sql, PLACES) == [] and migrations.status(run_sql, PLACES) == {}
    assert migrations.events(run_sql, PLACES) == [] and present(run_sql) == before


# ── strict order ──
@pytest.mark.parametrize("target", ["T901", "T903"])
def test_a_later_migration_never_applies_ahead_of_an_earlier_one(db, target):
    spark, run_sql, _ = db
    before = present(run_sql)
    listed = (M001, M002, T901, T902, T903)
    with pytest.raises(MigrationError, match="M001, M002"):
        migrations.apply_next(spark, run_sql, PLACES, listed, target, stamp(1))
    assert present(run_sql) == before  # nothing created or logged, no finding table


def test_apply_next_applies_exactly_the_next_one_and_is_idle_when_it_is_done(db):
    spark, run_sql, _ = db
    assert migrations.apply_next(spark, run_sql, PLACES, PROBES, "T901", stamp(1)) == ["T901"]
    assert migrations.apply_next(spark, run_sql, PLACES, PROBES, "T901", stamp(2)) == []
    assert "probe_third" not in present(run_sql)
    with pytest.raises(MigrationError, match="T902"):
        migrations.apply_next(spark, run_sql, PLACES, PROBES, "T903", stamp(3))


def test_apply_all_goes_in_list_order_and_a_second_run_changes_nothing(db):
    spark, run_sql, _ = db
    listed = (M001, M002, T901, T902, T903)
    assert migrations.apply_all(spark, run_sql, PLACES, listed, stamp(1)) == [
        "M001",
        "M002",
        "T901",
        "T902",
        "T903",
    ]
    spark.statements.clear()
    assert migrations.apply_all(spark, run_sql, PLACES, listed, stamp(2)) == []
    assert not [
        s for s in spark.statements if s.startswith(("CREATE TABLE", "ALTER", "INSERT", "DROP"))
    ]


@pytest.mark.parametrize(
    "listed", [(M002,), (T901,), (T901, T902)], ids=["m002", "tables", "columns"]
)
def test_only_a_migration_that_adds_columns_to_a_finding_table_creates_the_finding_tables(
    db, listed
):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, listed, stamp(1))
    assert not set(record.TABLES) & present(run_sql)


def test_a_log_that_skips_a_migration_is_refused(db):
    spark, run_sql, _ = db
    write_event(db, "T902", "APPLY_STARTED", 1, T902.checksum())
    write_event(db, "T902", "APPLIED", 2, T902.checksum())
    with pytest.raises(MigrationError):
        migrations.apply_all(spark, run_sql, PLACES, PROBES, stamp(1))
    with pytest.raises(MigrationError):
        migrations.roll_back(spark, run_sql, PLACES, PROBES, "T902", stamp(2))


# ── an interrupted apply ──
@pytest.mark.parametrize(
    "pattern, nth",
    [(r"CREATE TABLE \S*probe_log", 1), (r"CREATE TABLE \S*probe_note", 1), (LOG_INSERT, 2)],
    ids=["first-table", "second-table", "before-applied"],
)
def test_an_interrupted_apply_is_not_applied_and_a_retry_completes_it_once(db, pattern, nth):
    spark, run_sql, _ = db
    stop_apply(db, PROBES, "T901", pattern, nth)
    assert log_of(run_sql) == [("T901", "APPLY_STARTED")]
    assert (
        migrations.status(run_sql, PLACES)["T901"]["event"] == "APPLY_STARTED"
        and migrations.history(run_sql, PLACES) == []
    )
    assert migrations.apply_next(spark, run_sql, PLACES, PROBES, "T901", stamp(2)) == ["T901"]
    assert log_of(run_sql) == [("T901", "APPLY_STARTED"), ("T901", "APPLIED")]
    assert columns_of(run_sql, "probe_log") == [("id", "STRING"), ("n", "INT")]
    assert list(spark.rules[full("probe_log")]) == ["probe_log_check_1"]


def test_a_definition_changed_before_the_retry_is_refused(db):
    spark, run_sql, _ = db
    stop_apply(db, PROBES, "T901", LOG_INSERT, 2)
    changed = (replace(T901, description="reworded"), T902, T903)
    with pytest.raises(MigrationError, match="changed"):
        migrations.apply_next(spark, run_sql, PLACES, changed, "T901", stamp(2))
    assert log_of(run_sql) == [("T901", "APPLY_STARTED")]


@pytest.mark.parametrize(
    "damage, word",
    [
        ("INSERT INTO {note} (`id`) SELECT 'x'", "rows"),
        ("ALTER TABLE {note} ADD COLUMNS (`surprise` STRING)", "columns"),
        ("ALTER TABLE {note} ADD CONSTRAINT probe_note_check_9 CHECK (id <> '')", "rule"),
    ],
    ids=["rows", "columns", "rule"],
)
def test_a_retry_refuses_a_leftover_table_that_is_not_as_recorded(db, damage, word):
    spark, run_sql, _ = db
    stop_apply(db, PROBES, "T901", LOG_INSERT, 2)
    run_sql(damage.format(note=full("probe_note")))
    with pytest.raises(MigrationError, match=word):
        migrations.apply_next(spark, run_sql, PLACES, PROBES, "T901", stamp(2))
    assert log_of(run_sql) == [("T901", "APPLY_STARTED")]


def test_a_retry_adds_a_missing_rule(db):
    spark, run_sql, _ = db
    stop_apply(db, PROBES, "T901", LOG_INSERT, 2)
    spark.rules[full("probe_log")].clear()
    migrations.apply_next(spark, run_sql, PLACES, PROBES, "T901", stamp(2))
    assert spark.rules[full("probe_log")] == {"probe_log_check_1": "n IS NULL OR n >= 0"}


def test_a_table_that_was_there_before_is_never_taken_over(db):
    spark, run_sql, _ = db
    run_sql(f"CREATE TABLE {full('probe_note')} (`id` STRING NOT NULL, `note` STRING) USING DELTA")
    run_sql(f"INSERT INTO {full('probe_note')} (`id`) SELECT 'kept'")
    with pytest.raises(MigrationError, match="already exist"):
        migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))
    assert "probe_log" not in present(run_sql) and log_of(run_sql) == []
    assert [r["id"] for r in run_sql(f"SELECT `id` FROM {full('probe_note')}")] == ["kept"]


def test_nothing_else_starts_while_a_migration_is_applying(db):
    spark, run_sql, _ = db
    stop_apply(db, PROBES, "T901", LOG_INSERT, 2)
    with pytest.raises(MigrationError):
        migrations.apply_next(spark, run_sql, PLACES, PROBES, "T902", stamp(2))
    with pytest.raises(MigrationError, match="not the last"):
        migrations.roll_back(spark, run_sql, PLACES, PROBES, "T902", stamp(2))
    assert log_of(run_sql) == [("T901", "APPLY_STARTED")]


def test_a_half_applied_migration_can_be_rolled_back_corrected_and_applied(db):
    spark, run_sql, _ = db
    stop_apply(db, PROBES, "T901", "CREATE TABLE.*probe_note")
    assert sorted(migrations.roll_back(spark, run_sql, PLACES, PROBES, "T901", stamp(2))) == [
        "probe_log",
        "probe_note",
    ]
    assert not {"probe_log", "probe_note"} & present(run_sql)
    corrected = (replace(T901, description="corrected"), T902, T903)
    assert migrations.apply_next(spark, run_sql, PLACES, corrected, "T901", stamp(3)) == ["T901"]
    assert [event for _, event in log_of(run_sql)] == [
        "APPLY_STARTED",
        "ROLLBACK_STARTED",
        "ROLLED_BACK",
        "APPLY_STARTED",
        "APPLIED",
    ]


def test_a_half_applied_roll_back_refuses_a_table_that_holds_rows(db):
    spark, run_sql, _ = db
    stop_apply(db, PROBES, "T901", LOG_INSERT, 2)
    run_sql(f"INSERT INTO {full('probe_note')} (`id`) SELECT 'x'")
    with pytest.raises(MigrationError, match="rows"):
        migrations.roll_back(spark, run_sql, PLACES, PROBES, "T901", stamp(2))
    assert {"probe_log", "probe_note"} <= present(run_sql)


# ── columns added to a table that exists ──
def typology_columns(run_sql) -> dict[str, str]:
    """Output: column -> type of the finding table M001 extends."""
    return dict(columns_of(run_sql, "typology_result"))


@pytest.mark.parametrize("how_many", [0, 3], ids=["before-any-column", "after-three"])
def test_columns_interrupted_part_way_are_completed_by_a_retry(db, how_many):
    spark, run_sql, _ = db
    stopping = adding_only(run_sql, how_many) if how_many else breaking(run_sql, "ADD COLUMNS")
    with pytest.raises(Interrupted):
        migrations.apply_next(spark, stopping, PLACES, MIGRATIONS, "M001", stamp(1))
    assert sum(name in typology_columns(run_sql) for name, _, _ in ADDED_BY_M001) == how_many
    assert migrations.apply_next(spark, run_sql, PLACES, MIGRATIONS, "M001", stamp(2)) == ["M001"]
    held = columns_of(run_sql, "typology_result")
    for name, kind, _ in ADDED_BY_M001:
        assert held.count((name, kind)) == 1


@pytest.mark.parametrize(
    "kind, word", [("INT", "type"), ("STRING", "already")], ids=["other-type", "same-type"]
)
def test_a_column_the_registry_did_not_add_is_refused_before_anything_starts(db, kind, word):
    spark, run_sql, _ = db
    record.provision(run_sql, PLACES)
    run_sql(f"ALTER TABLE {full('typology_result')} ADD COLUMNS (`status` {kind})")
    with pytest.raises(MigrationError, match=word):
        migrations.apply_all(spark, run_sql, PLACES, (M001,), stamp(1))
    assert log_of(run_sql) == [] and "finding_subject" not in present(run_sql)


def test_a_wrong_typed_column_that_appears_before_a_retry_is_refused_and_left_alone(db):
    spark, run_sql, _ = db
    with pytest.raises(Interrupted):
        migrations.apply_next(
            spark, breaking(run_sql, "ADD COLUMNS"), PLACES, MIGRATIONS, "M001", stamp(1)
        )
    run_sql(f"ALTER TABLE {full('typology_result')} ADD COLUMNS (`status` INT)")
    with pytest.raises(MigrationError, match="type"):
        migrations.apply_next(spark, run_sql, PLACES, MIGRATIONS, "M001", stamp(2))
    assert typology_columns(run_sql)[
        "status"
    ] == "INT" and "finding_version" not in typology_columns(run_sql)


def _half_applied_columns(db) -> None:
    """Applies T901, then T902 as far as its first column, then rolls T902 back."""
    spark, run_sql, _ = db
    migrations.apply_next(spark, run_sql, PLACES, PROBES, "T901", stamp(1))
    with pytest.raises(Interrupted):
        migrations.apply_next(spark, adding_only(run_sql, 1), PLACES, PROBES, "T902", stamp(2))
    assert migrations.roll_back(spark, run_sql, PLACES, PROBES, "T902", stamp(3)) == []


def test_matching_columns_left_by_a_half_applied_roll_back_are_accepted(db):
    spark, run_sql, _ = db
    _half_applied_columns(db)
    assert ("extra", "INT") in columns_of(run_sql, "probe_note")  # columns stay (D-141)
    assert migrations.apply_next(spark, run_sql, PLACES, PROBES, "T902", stamp(4)) == ["T902"]
    held = columns_of(run_sql, "probe_note")
    assert held.count(("extra", "INT")) == 1 and held.count(("seen_at", "TIMESTAMP")) == 1


def test_a_left_column_of_another_type_blocks_the_corrected_migration(db):
    spark, run_sql, _ = db
    _half_applied_columns(db)
    corrected = replace(
        T902,
        added_columns={"probe_note": [("extra", "BIGINT", True), ("seen_at", "TIMESTAMP", True)]},
    )
    with pytest.raises(MigrationError, match="type"):
        migrations.apply_next(spark, run_sql, PLACES, (T901, corrected, T903), "T902", stamp(4))
    assert dict(columns_of(run_sql, "probe_note"))["extra"] == "INT"


def test_adding_columns_changes_no_row_and_no_rule_of_the_table(db):
    spark, run_sql, _ = db
    migrations.apply_next(spark, run_sql, PLACES, PROBES, "T901", stamp(1))
    run_sql(f"INSERT INTO {full('probe_note')} (`id`, `note`) SELECT 'a', 'b'")
    migrations.apply_next(spark, run_sql, PLACES, PROBES, "T902", stamp(2))
    row = run_sql(f"SELECT * FROM {full('probe_note')}")
    assert row == [{"id": "a", "note": "b", "extra": None, "seen_at": None}]
    assert spark.rules[full("probe_note")] == {}


def test_m001_leaves_the_rules_of_the_table_it_extends_as_they_were(db):
    spark, run_sql, _ = db
    record.provision(run_sql, PLACES)
    rules = dict(spark.rules[full("typology_result")])
    migrations.apply_all(spark, run_sql, PLACES, (M001,), stamp(1))
    assert spark.rules[full("typology_result")] == rules and len(rules) == 4


# ── what the stand-in can show about the schema ──
# For the tables migrations create, the registry checks names, types and rule names only.
def not_null(spark, name: str) -> set[str]:
    """Output: the columns the stand-in holds as NOT NULL."""
    return {r[1] for r in spark.db.execute(f'PRAGMA table_info("{full(name)}")') if r[3]}


def test_new_tables_keep_not_null_and_the_added_finding_columns_are_nullable(db):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(1))
    for migration in MIGRATIONS:
        for name, (columns, _) in migration.tables.items():
            assert not_null(spark, name) == {c for c, _, nullable in columns if not nullable}, name
    assert not not_null(spark, "typology_result") & {c for c, _, _ in ADDED_BY_M001}
    assert len(ADDED_BY_M001) == 7


def test_every_rule_is_created_with_its_defined_expression(db):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(1))
    for migration in MIGRATIONS:
        for name, (_, checks) in migration.tables.items():
            wanted = {f"{name}_check_{n}": rule for n, rule in enumerate(checks, 1)}
            assert spark.rules[full(name)] == wanted, name


def test_a_table_declared_append_only_refuses_edits(db):
    spark, run_sql, _ = db
    migrations.apply_all(
        spark, run_sql, PLACES, (replace(T901, append_only=("probe_log",)),), stamp(1)
    )
    run_sql(f"INSERT INTO {full('probe_log')} (`id`) SELECT 'a'")
    run_sql(f"INSERT INTO {full('probe_note')} (`id`) SELECT 'a'")
    with pytest.raises(Exception, match="append-only"):
        spark.db.execute(f'DELETE FROM "{full("probe_log")}"')
    spark.db.execute(f'DELETE FROM "{full("probe_note")}"')


# ── history ──
@pytest.mark.parametrize("statement", ["UPDATE {t} SET event = 'ROLLED_BACK'", "DELETE FROM {t}"])
def test_history_cannot_be_edited(db, statement):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))
    with pytest.raises(Exception, match="append-only"):
        spark.db.execute(statement.format(t=f'"{full(migrations.REGISTRY)}"'))


def test_roll_back_is_last_first_and_a_rolled_back_migration_is_never_applied_again(db):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, PROBES, stamp(1))
    with pytest.raises(MigrationError, match="not the last"):
        migrations.roll_back(spark, run_sql, PLACES, PROBES, "T901", stamp(2))
    migrations.roll_back(spark, run_sql, PLACES, PROBES, "T903", stamp(2))
    migrations.roll_back(spark, run_sql, PLACES, PROBES, "T902", stamp(3))
    for call in (
        lambda: migrations.apply_all(spark, run_sql, PLACES, PROBES, stamp(4)),
        lambda: migrations.apply_next(spark, run_sql, PLACES, PROBES, "T902", stamp(4)),
    ):
        with pytest.raises(MigrationError, match="not applied again"):
            call()
    with pytest.raises(MigrationError, match="T903 was applied and rolled back"):
        migrations.apply_next(spark, run_sql, PLACES, PROBES, "T903", stamp(4))
    assert migrations.status(run_sql, PLACES)["T901"]["event"] == "APPLIED"
    assert "probe_third" not in present(run_sql)


@pytest.mark.parametrize(
    "history",
    [
        ["APPLIED"],
        ["ROLLBACK_STARTED"],
        ["ROLLED_BACK"],
        ["APPLY_STARTED", "APPLY_STARTED"],
        ["APPLY_STARTED", "ROLLED_BACK"],
        ["APPLY_STARTED", "APPLIED", "APPLIED"],
        ["APPLY_STARTED", "APPLIED", "APPLY_STARTED"],
        ["APPLY_STARTED", "APPLIED", "ROLLED_BACK"],
        ["APPLY_STARTED", "APPLIED", "ROLLBACK_STARTED", "ROLLED_BACK", "APPLY_STARTED"],
        ["APPLY_STARTED", "ROLLBACK_STARTED", "APPLIED"],
    ],
    ids=lambda history: "-".join(e.lower() for e in history),
)
def test_every_forbidden_transition_is_refused(db, history):
    spark, run_sql, _ = db
    for number, event in enumerate(history, 1):
        write_event(db, "T901", event, number, T901.checksum())
    with pytest.raises(MigrationError):
        migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))
    with pytest.raises(MigrationError):
        migrations.roll_back(spark, run_sql, PLACES, (T901,), "T901", stamp(2))


@pytest.mark.parametrize(
    "rows",
    [
        [("T999", "APPLY_STARTED", 1)],
        [("T901", "APPLY_STARTED", 1), ("T901", "APPLIED", 1)],
        [("T901", "APPLY_STARTED", 1), ("T901", "APPLIED", 3)],
    ],
    ids=["unknown-id", "repeated-number", "missing-number"],
)
def test_a_damaged_history_is_refused(db, rows):
    spark, run_sql, _ = db
    for migration_id, event, number in rows:
        write_event(db, migration_id, event, number, T901.checksum())
    with pytest.raises(MigrationError):
        migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))


def test_order_comes_from_the_sequence_and_not_from_the_clock(db):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, PROBES, NOW)
    migrations.roll_back(spark, run_sql, PLACES, PROBES, "T903", NOW)
    assert [r["sequence"] for r in migrations.events(run_sql, PLACES)] == list(range(1, 9))
    assert migrations.status(run_sql, PLACES)["T903"]["event"] == "ROLLED_BACK"
    assert log_of(run_sql)[-2:] == [("T903", "ROLLBACK_STARTED"), ("T903", "ROLLED_BACK")]


def test_a_registry_without_sequence_numbers_is_refused(db):
    spark, run_sql, _ = db
    run_sql(
        f"CREATE TABLE {full(migrations.REGISTRY)} "
        "(`migration_id` STRING, `event` STRING, `checksum` STRING) USING DELTA"
    )
    with pytest.raises(MigrationError, match="sequence"):
        migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))


# ── an interrupted roll-back ──
@pytest.mark.parametrize(
    "pattern, nth", [("DROP TABLE", 2), (LOG_INSERT, 2)], ids=["second-drop", "before-rolled-back"]
)
def test_an_interrupted_roll_back_is_finished_by_a_retry_and_touches_only_its_own_tables(
    db, pattern, nth
):
    spark, run_sql, _ = db
    before = snapshot(spark, run_sql)
    migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))
    with pytest.raises(Interrupted):
        migrations.roll_back(
            spark, breaking(run_sql, pattern, nth), PLACES, (T901,), "T901", stamp(2)
        )
    assert migrations.status(run_sql, PLACES)["T901"]["event"] == "ROLLBACK_STARTED"
    with pytest.raises(MigrationError, match="unfinished"):
        migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(3))
    assert sorted(migrations.roll_back(spark, run_sql, PLACES, (T901,), "T901", stamp(3))) == [
        "probe_log",
        "probe_note",
    ]
    assert snapshot(spark, run_sql) == before
    assert [event for _, event in log_of(run_sql)] == [
        "APPLY_STARTED",
        "APPLIED",
        "ROLLBACK_STARTED",
        "ROLLED_BACK",
    ]


def _interrupted_roll_back(db) -> None:
    """Applies T901 and stops its roll-back after the first drop."""
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))
    with pytest.raises(Interrupted):
        migrations.roll_back(
            spark, breaking(run_sql, "DROP TABLE", 2), PLACES, (T901,), "T901", stamp(2)
        )


def test_a_definition_changed_before_the_roll_back_retry_is_refused(db):
    spark, run_sql, _ = db
    _interrupted_roll_back(db)
    with pytest.raises(MigrationError, match="changed"):
        migrations.roll_back(
            spark, run_sql, PLACES, (replace(T901, description="other"),), "T901", stamp(3)
        )
    assert "probe_note" in present(run_sql)


def test_a_table_of_another_shape_under_an_owned_name_is_never_dropped(db):
    spark, run_sql, _ = db
    _interrupted_roll_back(db)
    run_sql(f"CREATE TABLE {full('probe_log')} (`someone_elses` STRING) USING DELTA")
    with pytest.raises(MigrationError, match="columns"):
        migrations.roll_back(spark, run_sql, PLACES, (T901,), "T901", stamp(3))
    assert {"probe_log", "probe_note"} <= present(
        run_sql
    )  # checked before the first drop: nothing went


def test_a_definition_changed_after_it_was_applied_cannot_be_rolled_back(db):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))
    wider = replace(T901, tables={**T901.tables, "probe_third": ([("id", "STRING", False)], [])})
    run_sql(f"CREATE TABLE {full('probe_third')} (`id` STRING NOT NULL) USING DELTA")
    with pytest.raises(MigrationError, match="changed after"):
        migrations.roll_back(spark, run_sql, PLACES, (wider,), "T901", stamp(2))
    assert {"probe_log", "probe_note", "probe_third"} <= present(run_sql)


def test_a_table_that_later_gained_columns_can_still_be_rolled_back(db):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, (T901, T902), stamp(1))
    migrations.roll_back(spark, run_sql, PLACES, (T901, T902), "T902", stamp(2))
    migrations.roll_back(spark, run_sql, PLACES, (T901, T902), "T901", stamp(3))
    assert not {"probe_log", "probe_note"} & present(run_sql)


def test_the_frozen_rules_find_the_same_around_a_later_migration_and_its_roll_back(db):
    spark, run_sql, number = db
    before = findings_of(run_sql, number)
    listed = (M001, M002, T901)
    migrations.apply_all(spark, run_sql, PLACES, listed, stamp(1))
    assert findings_of(run_sql, number) == before and before
    migrations.roll_back(spark, run_sql, PLACES, listed, "T901", stamp(2))
    assert findings_of(run_sql, number) == before


def test_a_recorded_name_that_is_not_a_migrations_own_is_never_put_in_a_command(db):
    spark, run_sql, _ = db
    noted = json.dumps({"tables": {"account_window": {"columns": [], "rules": []}}, "added": {}})
    write_event(db, "T901", "APPLY_STARTED", 1, T901.checksum(), noted)
    spark.statements.clear()
    with pytest.raises(MigrationError, match="may own"):
        migrations.roll_back(spark, run_sql, PLACES, (T901,), "T901", stamp(2))
    assert not [s for s in spark.statements if s.startswith("DROP")]
    assert "account_window" in present(run_sql)


# ── a registry made by the earlier version of this framework (commit 180152d) ──
# Its table, exactly as that code made it: five columns, one rule, not append-only, no numbers.
OLD_COLUMNS = [
    ("migration_id", "STRING", False),
    ("event", "STRING", False),
    ("checksum", "STRING", False),
    ("at", "TIMESTAMP", False),
    ("note", "STRING", True),
]
OLD_CHECKS = ["event IN ('APPLIED','ROLLED_BACK')"]
APPLIED_THEN_ROLLED_BACK = [(M001, "APPLIED"), (M002, "APPLIED"), (M002, "ROLLED_BACK")]
OLD_HISTORIES = {
    "empty": [],  # the earlier code made the table even when only the status was read
    "rolled-back": [
        (migration, event, stamp(minute))
        for minute, (migration, event) in enumerate(APPLIED_THEN_ROLLED_BACK, 1)
    ],
    "same-timestamp": [
        (migration, event, NOW)
        for migration, event in [*APPLIED_THEN_ROLLED_BACK, (M002, "APPLIED")]
    ],
}
OPERATIONS = {
    "events": lambda spark, run_sql: migrations.events(run_sql, PLACES),
    "history": lambda spark, run_sql: migrations.history(run_sql, PLACES),
    "status": lambda spark, run_sql: migrations.status(run_sql, PLACES),
    "apply_all": lambda spark, run_sql: migrations.apply_all(
        spark, run_sql, PLACES, MIGRATIONS, stamp(30)
    ),
    "apply_next": lambda spark, run_sql: migrations.apply_next(
        spark, run_sql, PLACES, MIGRATIONS, "M001", stamp(30)
    ),
    "roll_back": lambda spark, run_sql: migrations.roll_back(
        spark, run_sql, PLACES, MIGRATIONS, "M002", stamp(30)
    ),
}


def make_old_registry(db, rows) -> None:
    """Makes the registry the earlier version made, holding the given (migration, event, time)."""
    spark, run_sql, _ = db
    name = full(migrations.REGISTRY)
    bronze_tables.ensure(run_sql, name, (OLD_COLUMNS, OLD_CHECKS, False), present(run_sql))
    written = [
        {
            "migration_id": migration.migration_id,
            "event": event,
            "checksum": migration.checksum(),
            "at": at,
            "note": f"{event.lower()} by the earlier version",
        }
        for migration, event, at in rows
    ]
    record.append(spark, run_sql, name, OLD_COLUMNS, written)


def registry_as_it_is(spark) -> tuple:
    """Output: the registry table's definition, columns, rules and rows, with the rows in the
    order they are stored.
    """
    name = full(migrations.REGISTRY)
    defined = spark.db.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE tbl_name = ? ORDER BY type, name", (name,)
    ).fetchall()
    stored = spark.db.execute(f'SELECT rowid, * FROM "{name}" ORDER BY rowid').fetchall()
    return defined, list(spark.columns[name]), dict(spark.rules[name]), stored


@pytest.mark.parametrize("operation", list(OPERATIONS))
@pytest.mark.parametrize("old", list(OLD_HISTORIES))
def test_an_old_registry_is_refused_by_every_operation_and_left_exactly_as_it_was(
    db, old, operation
):
    spark, run_sql, _ = db
    make_old_registry(db, OLD_HISTORIES[old])
    registry, others = registry_as_it_is(spark), snapshot(spark, run_sql)
    tables_before = present(run_sql)
    assert len(registry[3]) == len(OLD_HISTORIES[old])
    spark.statements.clear()
    with pytest.raises(MigrationError) as refused:
        OPERATIONS[operation](spark, run_sql)
    message = str(refused.value)
    for phrase in (
        "earlier, unsupported format",
        "no sequence numbers",
        "Do not edit it by hand",
        "controlled rebuild or recovery of the database",
    ):
        assert phrase in message, phrase
    writing = ("CREATE TABLE", "INSERT", "ALTER", "DROP", "UPDATE", "DELETE", "TRUNCATE")
    assert not [s for s in spark.statements if s.startswith(writing)]
    assert registry_as_it_is(spark) == registry
    assert present(run_sql) == tables_before and snapshot(spark, run_sql) == others


# ── recognising a registry by its structure and protections ──
BAD_NUMBERS = {"numbered": 1, "blank": None, "text": "abc", "decimal": 1.5}
# CREATE SCHEMA IF NOT EXISTS is not listed: where a registry exists its schema does, so it changes
# nothing, and an apply has to send it before reading a schema that may not exist yet.
WRITES = ("CREATE TABLE", "INSERT", "ALTER", "DROP", "UPDATE", "DELETE", "TRUNCATE")


def make_altered_old_registry(db, variant: str) -> None:
    """Makes an old registry to which someone added `sequence` by hand: empty, or with history whose
    numbers were filled in one way or another.
    """
    spark, run_sql, _ = db
    make_old_registry(db, [] if variant == "empty" else OLD_HISTORIES["same-timestamp"])
    run_sql(f"ALTER TABLE {full(migrations.REGISTRY)} ADD COLUMNS (`sequence` INT)")
    if variant != "empty":
        name = full(migrations.REGISTRY)
        spark.db.execute(f'UPDATE "{name}" SET sequence = rowid')
        spark.db.execute(
            f'UPDATE "{name}" SET sequence = ? WHERE rowid = 1', (BAD_NUMBERS[variant],)
        )


def refused_and_untouched(db, operation: str, phrase: str) -> str:
    """Runs one operation, requiring a MigrationError that holds the phrase, and requiring that the
    registry, every other table and the list of tables are exactly as before. Output: the message.
    """
    spark, run_sql, _ = db
    registry, others = registry_as_it_is(spark), snapshot(spark, run_sql)
    tables_before = present(run_sql)
    spark.statements.clear()
    with pytest.raises(MigrationError) as refused:
        OPERATIONS[operation](spark, run_sql)
    assert not [s for s in spark.statements if s.startswith(WRITES)]  # no write, no schema change
    assert registry_as_it_is(spark) == registry
    assert present(run_sql) == tables_before and snapshot(spark, run_sql) == others
    message = str(refused.value)
    assert phrase in message and "Do not edit it by hand" in message
    assert "controlled rebuild or recovery of the database" in message
    return message


@pytest.mark.parametrize("operation", list(OPERATIONS))
@pytest.mark.parametrize("variant", ["empty", *BAD_NUMBERS])
def test_an_old_registry_with_sequence_added_by_hand_is_still_refused(db, variant, operation):
    make_altered_old_registry(db, variant)
    message = refused_and_untouched(db, operation, "earlier, unsupported format")
    assert "not append-only" in message


@pytest.mark.parametrize("operation", list(OPERATIONS))
def test_an_old_registry_without_the_column_is_refused_with_tables_unchanged(db, operation):
    make_old_registry(db, OLD_HISTORIES["rolled-back"])
    refused_and_untouched(db, operation, "no sequence numbers")


@pytest.mark.parametrize(
    "dropped", [("no UPDATE",), ("no DELETE",), ("no UPDATE", "no DELETE")], ids=["u", "d", "both"]
)
def test_a_registry_that_lost_its_append_only_protection_is_refused(db, dropped):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))
    for trigger in dropped:
        spark.db.execute(f'DROP TRIGGER "{full(migrations.REGISTRY)} {trigger}"')
    assert "delta.appendOnly" not in properties(run_sql, migrations.REGISTRY)
    for operation in OPERATIONS:
        refused_and_untouched(db, operation, "it is not append-only")


@pytest.mark.parametrize(
    "number, rule, phrase",
    [
        (1, "event IN ('APPLIED','ROLLED_BACK')", "its rules differ"),
        (2, "sequence >= 0", "its rules differ"),
        (2, None, "a rule is missing"),
        (1, migrations.REGISTRY_CHECKS[0].lower().replace("event in", "event IN"), "rules differ"),
    ],
    ids=["old-event-rule", "other-number-rule", "rule-gone-with-rows", "other-letter-case"],
)
def test_a_registry_whose_rules_are_not_the_current_ones_is_refused(db, number, rule, phrase):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))
    rules = spark.rules[full(migrations.REGISTRY)]
    if rule is None:
        del rules[f"{migrations.REGISTRY}_check_{number}"]
    else:
        rules[f"{migrations.REGISTRY}_check_{number}"] = rule
    for operation in OPERATIONS:
        refused_and_untouched(db, operation, phrase)


@pytest.mark.parametrize("number", ["abc", 1.5], ids=["text", "decimal"])
def test_a_malformed_number_in_a_current_registry_is_refused_without_a_type_error(db, number):
    write_event(db, "T901", "APPLY_STARTED", number, T901.checksum())
    for operation in OPERATIONS:
        refused_and_untouched(db, operation, "blank or not a whole number")


@pytest.mark.parametrize("missing", [1, 2], ids=["no-rule-yet", "one-rule"])
def test_a_registry_whose_creation_was_interrupted_is_completed(db, missing):
    spark, run_sql, _ = db
    pattern = rf"ADD CONSTRAINT {migrations.REGISTRY}_check_{missing}"
    stop_apply(db, PROBES, "T901", pattern)
    assert len(spark.rules[full(migrations.REGISTRY)]) == missing - 1
    spark.statements.clear()
    assert migrations.events(run_sql, PLACES) == [] and migrations.status(run_sql, PLACES) == {}
    assert not [s for s in spark.statements if s.startswith(WRITES)]
    assert migrations.apply_next(spark, run_sql, PLACES, PROBES, "T901", stamp(2)) == ["T901"]
    assert len(spark.rules[full(migrations.REGISTRY)]) == 2
    assert log_of(run_sql) == [("T901", "APPLY_STARTED"), ("T901", "APPLIED")]


# ── what the stand-in reports about a table, and the other code that reads it ──
def properties(run_sql, name: str) -> dict[str, str]:
    """Output: property -> value of a table."""
    return {r["key"]: r["value"] for r in run_sql(f"SHOW TBLPROPERTIES {full(name)}")}


def test_the_stand_in_reports_append_only_and_each_rule_even_after_a_save(db, tmp_path):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, (replace(T901, append_only=("probe_log",)),), NOW)
    expected = {
        "delta.constraints.probe_log_check_1": "n IS NULL OR n >= 0",
        "delta.appendOnly": "true",
    }
    assert properties(run_sql, "probe_log") == expected
    assert properties(run_sql, "probe_note") == {}
    folder = tmp_path / "saved"
    folder.mkdir()
    gold_local.save(spark, folder)
    restored = local.DetectionSpark(tmp_path / "again")
    gold_local.restore(restored, folder)
    again = cloud_job.sql_runner(restored)
    assert properties(again, "probe_log") == expected
    assert migrations.status(again, PLACES)["T901"]["event"] == "APPLIED"


def test_the_other_readers_of_table_properties_still_add_nothing_the_second_time(db):
    spark, run_sql, _ = db
    readers = (
        lambda: objects.provision(run_sql, PLACES.catalog, create_catalog=False),
        lambda: record.provision(run_sql, PLACES),  # through bronze/tables.ensure
        lambda: tables.provision(run_sql, PLACES, practice.SILVER),  # Silver and Gold, likewise
    )
    for provision in readers:
        provision()
        spark.statements.clear()
        provision()
        added = [
            s for s in spark.statements if "ADD CONSTRAINT" in s or s.startswith("CREATE TABLE")
        ]
        assert added == []


def test_the_schema_is_made_before_the_registry_is_looked_for(db):
    # The stand-in lists no tables for a missing schema; a real warehouse is expected to raise. So
    # the order of the statements is checked rather than the outcome.
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))
    spark.statements.clear()
    migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(2))
    first = [s.split()[:2] for s in spark.statements if s.startswith(("CREATE SCHEMA", "SHOW TAB"))]
    assert first[:2] == [["CREATE", "SCHEMA"], ["SHOW", "TABLES"]]


@pytest.mark.parametrize("change", ["extra-column", "number-held-as-text"])
def test_a_registry_with_other_columns_is_refused(db, change):
    _, run_sql, _ = db
    name = full(migrations.REGISTRY)
    columns = list(migrations.REGISTRY_COLUMNS)
    if change == "number-held-as-text":
        columns[-1] = ("sequence", "STRING", False)
    description = (columns, migrations.REGISTRY_CHECKS, True)
    bronze_tables.ensure(run_sql, name, description, present(run_sql))
    if change == "extra-column":
        run_sql(f"ALTER TABLE {name} ADD COLUMNS (`extra` STRING)")
    for operation in OPERATIONS:
        refused_and_untouched(db, operation, "its columns differ")


# ── what counts as append-only in the stand-in ──
BLOCK = "BEGIN SELECT RAISE(ABORT, 'this table is append-only'); END"


def look_alike(kind: str, table: str, change: str) -> str:
    """Output: a trigger with the protection's name that lets some edit through."""
    start = f'CREATE TRIGGER "{table} no {change}"'
    return {
        "does-nothing": f'{start} BEFORE {change} ON "{table}" BEGIN SELECT 1; END',
        "never-fires": f'{start} BEFORE {change} ON "{table}" WHEN 0 {BLOCK}',
        "blocks-some-rows": f'{start} BEFORE {change} ON "{table}" WHEN OLD.sequence > 1 {BLOCK}',
        "wrong-change": f'{start} BEFORE INSERT ON "{table}" WHEN 0 {BLOCK}',
        "other-table": f"{start} BEFORE {change} ON other_table {BLOCK}",
    }[kind]


@pytest.mark.parametrize(
    "changes", [("UPDATE", "DELETE"), ("UPDATE",), ("DELETE",)], ids=["both", "update", "delete"]
)
@pytest.mark.parametrize(
    "kind", ["does-nothing", "never-fires", "blocks-some-rows", "wrong-change", "other-table"]
)
def test_a_trigger_that_only_looks_like_the_protection_does_not_count(db, kind, changes):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))
    name = full(migrations.REGISTRY)
    spark.db.execute("CREATE TABLE other_table (x INT)")
    for change in changes:
        spark.db.execute(f'DROP TRIGGER "{name} no {change}"')
        spark.db.execute(look_alike(kind, name, change))
    assert "delta.appendOnly" not in properties(run_sql, migrations.REGISTRY)
    for operation in OPERATIONS:
        refused_and_untouched(db, operation, "it is not append-only")
    for change in changes:  # the look-alike really does let an edit through
        edit = f'UPDATE "{name}" SET note = note' if change == "UPDATE" else f'DELETE FROM "{name}"'
        spark.db.execute(f"{edit} WHERE sequence = 1")


def test_the_real_protection_refuses_edits_and_still_counts_after_a_save(db, tmp_path):
    spark, run_sql, _ = db
    migrations.apply_all(spark, run_sql, PLACES, (T901,), stamp(1))
    folder = tmp_path / "saved"
    folder.mkdir()
    gold_local.save(spark, folder)
    restored = local.DetectionSpark(tmp_path / "again")
    gold_local.restore(restored, folder)
    name = full(migrations.REGISTRY)
    for session in (spark, restored):
        shown = properties(cloud_job.sql_runner(session), migrations.REGISTRY)
        assert shown["delta.appendOnly"] == "true"
        for edit in (f'UPDATE "{name}" SET note = note', f'DELETE FROM "{name}"'):
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                session.db.execute(edit)


def test_the_protection_is_written_as_in_databases_saved_earlier():
    # Only this exact text counts, so changing it would unprotect every database saved before.
    assert bronze_local.append_only_triggers("a.b") == {
        f"a.b no {change}": (
            f'CREATE TRIGGER "a.b no {change}" BEFORE {change} ON "a.b" '
            "BEGIN SELECT RAISE(ABORT, 'this table is append-only'); END"
        )
        for change in ("UPDATE", "DELETE")
    }


# ── rolling back needs the definition the attempt was started with ──
EDITED = (replace(T901, description="edited"), T902, T903)


def refused_roll_back(db, listed) -> None:
    """Requires the roll-back of T901 to be refused with nothing written or changed."""
    spark, run_sql, _ = db
    registry, others = registry_as_it_is(spark), snapshot(spark, run_sql)
    spark.statements.clear()
    with pytest.raises(MigrationError, match="changed since it was started"):
        migrations.roll_back(spark, run_sql, PLACES, listed, "T901", stamp(8))
    assert not [s for s in spark.statements if s.startswith(WRITES)]
    assert registry_as_it_is(spark) == registry and snapshot(spark, run_sql) == others


@pytest.mark.parametrize(
    "pattern, nth",
    [(r"CREATE TABLE \S*probe_note", 1), (LOG_INSERT, 2)],
    ids=["one-table-made", "before-applied"],
)
def test_a_half_applied_migration_is_rolled_back_only_with_its_own_definition(db, pattern, nth):
    spark, run_sql, _ = db
    stop_apply(db, PROBES, "T901", pattern, nth)
    refused_roll_back(db, EDITED)
    migrations.roll_back(spark, run_sql, PLACES, PROBES, "T901", stamp(9))
    assert not {"probe_log", "probe_note"} & present(run_sql)


def test_an_interrupted_roll_back_of_a_half_applied_migration_needs_the_same_definition(db):
    spark, run_sql, _ = db
    stop_apply(db, PROBES, "T901", LOG_INSERT, 2)
    with pytest.raises(Interrupted):
        migrations.roll_back(
            spark, breaking(run_sql, "DROP TABLE", 2), PLACES, PROBES, "T901", stamp(2)
        )
    refused_roll_back(db, EDITED)
    migrations.roll_back(spark, run_sql, PLACES, PROBES, "T901", stamp(9))
    assert not {"probe_log", "probe_note"} & present(run_sql)


def test_a_corrected_second_attempt_is_rolled_back_with_the_corrected_definition(db):
    spark, run_sql, _ = db
    stop_apply(db, PROBES, "T901", LOG_INSERT, 2)
    migrations.roll_back(spark, run_sql, PLACES, PROBES, "T901", stamp(2))
    stop_apply(db, EDITED, "T901", LOG_INSERT, 2)
    refused_roll_back(db, PROBES)  # the first attempt's definition no longer counts
    migrations.roll_back(spark, run_sql, PLACES, EDITED, "T901", stamp(9))
    assert log_of(run_sql)[-1] == ("T901", "ROLLED_BACK")


def test_a_roll_back_started_with_another_definition_is_refused(db):
    spark, run_sql, _ = db
    write_event(db, "T901", "APPLY_STARTED", 1, T901.checksum())
    write_event(db, "T901", "ROLLBACK_STARTED", 2, "x")
    spark.statements.clear()
    with pytest.raises(MigrationError, match="since its roll-back was started"):
        migrations.roll_back(spark, run_sql, PLACES, PROBES, "T901", stamp(9))
    assert not [s for s in spark.statements if s.startswith(WRITES)]


# ── a table of a migration that has not started refuses everything first (stage 6C-4 step S3) ──
@pytest.mark.parametrize("way", ["apply_all", "apply_next"])
def test_a_clash_in_a_later_migration_refuses_before_an_earlier_one_is_applied(db, way):
    spark, run_sql, _ = db
    columns, checks = T903.tables["probe_third"]
    description = (list(columns), list(checks), False)
    bronze_tables.ensure(run_sql, full("probe_third"), description, present(run_sql))
    before, tables_before = snapshot(spark, run_sql), present(run_sql)
    spark.statements.clear()
    with pytest.raises(MigrationError, match="T903: probe_third already exist") as refused:
        if way == "apply_all":
            migrations.apply_all(spark, run_sql, PLACES, PROBES, stamp(1))
        else:
            migrations.apply_next(spark, run_sql, PLACES, PROBES, "T901", stamp(1))
    assert "T901" not in str(refused.value) and "Nothing was changed" in str(refused.value)
    assert not [s for s in spark.statements if s.startswith(WRITES)]
    assert present(run_sql) == tables_before and snapshot(spark, run_sql) == before
    assert full(migrations.REGISTRY) not in spark.columns  # not even the registry was made


def test_the_tables_of_an_applied_migration_are_not_taken_for_a_clash(db):
    spark, run_sql, _ = db
    assert migrations.apply_next(spark, run_sql, PLACES, PROBES, "T901", stamp(1)) == ["T901"]
    spark.statements.clear()
    assert migrations.apply_next(spark, run_sql, PLACES, PROBES, "T902", stamp(2)) == ["T902"]
    assert migrations.apply_all(spark, run_sql, PLACES, PROBES, stamp(3)) == ["T903"]
    assert migrations.apply_all(spark, run_sql, PLACES, PROBES, stamp(4)) == []
