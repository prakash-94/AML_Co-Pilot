"""Rolling back migration M003, the ten Gold F2 tables (stage 6C-4, after step S3).

The claim under test: the roll-back removes exactly those ten tables and changes nothing else in
the database, the frozen rules find the same before and after, and F2 is then refused. M004 (D-167)
stands above M003, and only the last migration may be rolled back, so these tests roll M004 back
first and judge M003's roll-back from there. M004's own roll-back is in test_platform_f2_m004.py.

Everything runs on made-up practice data with planted cases, in temporary folders. Nothing here
uses a network, Databricks or any saved dataset. The database is read straight from SQLite, not
from the stand-in's own notes, so that a table lost behind those notes is still seen.
"""

import hashlib
import json
import sqlite3
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from aml_platform import migrations
from aml_platform.bronze.local import append_only_triggers
from aml_platform.cloud import job as cloud_job
from aml_platform.detection import batch, local, record, screening
from aml_platform.gold import load, practice, tables
from aml_platform.gold import local as gold_local
from aml_platform.gold.f2 import build, checks, lifecycle
from aml_platform.migrations import MigrationError
from aml_platform.migrations.versions import M001, M002, M003, MIGRATIONS
from tests.test_platform_detection import add_names, with_planted
from tests.test_platform_f2_migration import TEN, WRITES
from tests.test_platform_migration_registry import Interrupted, breaking
from tests.test_platform_migrations import NOW, PLACES, stamp

GONE = {PLACES.table(name) for name in TEN}
REGISTRY = PLACES.table(migrations.REGISTRY)
RECORD_TABLES = {**M001.tables, **M002.tables}
PROOF_DAY = "2026-05-31"
FROZEN_RULES_THAT_FIRE = {"STR-A1", "LAY-A1", "MUL-A1", "SAN-N1", "SAN-O1", "SAN-C1"}

# A marker row makes a table's emptiness or loss visible. Text that a CHECK rule restricts is
# chosen; every other value follows from the column's type.
BY_TYPE = {
    "STRING": "marker",
    "INT": 1,
    "BIGINT": 1,
    "DOUBLE": 0.5,
    "BOOLEAN": True,
    "DATE": PROOF_DAY,
    "TIMESTAMP": NOW,
}
CHOSEN = {
    ("finding_subject", "role"): "PRIMARY",
    ("finding_subject", "subject_type"): "CUSTOMER",
    ("finding_reason", "family"): "FLOW",
    ("finding_quality", "quality_label"): "GOOD",
    ("finding_score", "escalation_policy"): "NONE",
    ("finding_group", "status"): "OPEN_CANDIDATE",
    ("processing_state", "status"): "SUCCEEDED",
}


def history(spark) -> list[tuple]:
    """Output: every registry row, in order."""
    columns = "`migration_id`, `event`, `checksum`, `at`, `note`, `sequence`"
    found = spark.db.execute(f'SELECT {columns} FROM "{REGISTRY}" ORDER BY `sequence`')
    return found.fetchall()


def snapshot(spark) -> dict:
    """Output: the database as it is now: every table, index, trigger and view with its
    definition, each table's row count and a fingerprint of its values, the rules and columns the
    stand-in holds, and the registry's rows.

    Temporary objects are the session's working views, rebuilt at each use, so only temporary
    triggers (which could protect or alter a real table) are kept.
    """
    db = spark.db
    listed = db.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall()
    objects = {(kind, name): (table, sql) for kind, name, table, sql in listed}
    rows = {}
    for kind, name in objects:
        if kind == "table":
            # repr keeps a number and the same digits as text apart, and missing apart from empty
            held = sorted(map(repr, db.execute(f'SELECT * FROM "{name}"').fetchall()))
            rows[name] = (len(held), hashlib.sha256("\n".join(held).encode()).hexdigest())
    temporary = db.execute("SELECT name, sql FROM sqlite_temp_master WHERE type = 'trigger'")
    attached = {r[1] for r in db.execute("PRAGMA database_list")} - {"temp"}
    return {
        "databases": sorted(attached),
        "temporary_triggers": sorted(temporary.fetchall()),
        "objects": objects,
        "rows": rows,
        "columns": {name: list(columns) for name, columns in spark.columns.items()},
        "rules": {name: dict(rules) for name, rules in spark.rules.items()},
        "history": history(spark),
    }


def differences(before: dict, after: dict) -> list[str]:
    """Input: two snapshots around a roll-back of M003. Output: every change that roll-back must
    not make, in words; empty when there is none. Allowed: the ten F2 tables and what belongs to
    them go, and the registry gains the two rows of the roll-back.
    """
    found = []
    for part in ("databases", "temporary_triggers"):
        if before[part] != after[part]:
            found.append(f"changed {part}")
    for (kind, name), (table, sql) in before["objects"].items():
        if table in GONE:
            continue
        if (kind, name) not in after["objects"]:
            found.append(f"removed {kind} {name}")
        elif after["objects"][(kind, name)] != (table, sql):
            found.append(f"changed {kind} {name}")
    found += [f"added {kind} {name}" for kind, name in after["objects"].keys() - before["objects"]]
    for name, held in before["rows"].items():
        if name not in GONE and name != REGISTRY and after["rows"].get(name, held) != held:
            found.append(f"rows changed in {name}")
    for part in ("columns", "rules"):
        for name in sorted((before[part].keys() | after[part].keys()) - GONE):
            if before[part].get(name) != after[part].get(name):
                found.append(f"{part} changed for {name}")
    old, new = before["history"], after["history"]
    added = [(row[0], row[1], row[2], row[5]) for row in new[len(old) :]]
    expected = [
        ("M003", event, M003.checksum(), len(old) + place)
        for place, event in enumerate(("ROLLBACK_STARTED", "ROLLED_BACK"), 1)
    ]
    if new[: len(old)] != old or added != expected:
        found.append("unexpected registry history")
    return found


def frozen(run_sql, f1_build: int) -> tuple[list[str], dict]:
    """Output: (every finding of the frozen rules with its payments and list entries, each as one
    line of text, sorted; the days each rule could not judge).
    """
    reference = batch.Reference(run_sql, PLACES)
    found, unjudged = batch.detect(run_sql, PLACES, f1_build, reference)
    signs = batch.payment_signs(run_sql, PLACES, f1_build)
    links = screening.Links(run_sql, PLACES, reference)
    lines = []
    for one in found:
        sanctions = one.typology == "SANCTIONS_EVASION"
        line = {
            **asdict(one),
            "payments": batch.evidence(one, signs, reference),
            "list_entries": links.entries(one.customer_id, one.window_end) if sanctions else [],
        }
        lines.append(json.dumps(line, sort_keys=True, default=str))
    return sorted(lines), unjudged


def marker(name: str, columns: list) -> dict:
    """Output: one row the table's rules accept."""
    return {column: CHOSEN.get((name, column), BY_TYPE[kind]) for column, kind, _ in columns}


def practice_world(folder):
    """Output: (session, SQL runner, F1 build) for the practice data with planted cases, its
    names screened.
    """
    real = practice.rows
    practice.rows = lambda: with_planted(real)
    try:
        spark = local.DetectionSpark(folder / "volumes")
        run_sql = cloud_job.sql_runner(spark)
        tables.provision(run_sql, PLACES, practice.SILVER)
        practice.insert_rows(spark, run_sql, PLACES)
        add_names(spark)
        f1_build = load.build(spark, run_sql, PLACES, "GLD_RB", NOW)["build"]
    finally:
        practice.rows = real
    screening.run(spark, run_sql, PLACES, NOW)
    return spark, run_sql, f1_build


@pytest.fixture(scope="module")
def stages(tmp_path_factory):
    """Builds up to the moment before the roll-back and saves it. Output: the folder, both build
    numbers and what the frozen rules found at points A, B and C.
    """
    folder = tmp_path_factory.mktemp("rollback_world")
    spark, run_sql, f1_build = practice_world(folder)
    a = frozen(run_sql, f1_build)
    applied = migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, stamp(1))
    assert applied == ["M001", "M002", "M003", "M004"]
    b = frozen(run_sql, f1_build)
    f2_build = build.build(spark, run_sql, PLACES, f1_build, "F2_RB", NOW)["build"]
    proof = checks.cut_off(run_sql, PLACES, f2_build, f1_build, PROOF_DAY)
    assert proof and all(result.passed for result in proof)
    assert batch.run(spark, run_sql, PLACES, f1_build, NOW)["status"] == "SUCCEEDED"
    for name, (columns, _) in RECORD_TABLES.items():
        record.append(spark, run_sql, PLACES.table(name), columns, [marker(name, columns)])
    c = frozen(run_sql, f1_build)
    gold_local.save(spark, folder)
    return SimpleNamespace(folder=folder, f1=f1_build, f2=f2_build, a=a, b=b, c=c)


def restored(stages, folder):
    """Output: (session, SQL runner) on a private copy of the saved moment."""
    spark = local.DetectionSpark(folder)
    gold_local.restore(spark, stages.folder)
    return spark, cloud_job.sql_runner(spark)


@pytest.fixture
def copy(stages, tmp_path):
    """Output: (session, SQL runner) on a copy from before the roll-back."""
    return restored(stages, tmp_path / "copy")


def without_m004(spark, run_sql) -> None:
    """Rolls back the migration above M003, so that M003 is the last one."""
    migrations.roll_back(spark, run_sql, PLACES, MIGRATIONS, "M004", stamp(20))


def roll_back(spark, run_sql, minute: int = 30) -> list[str]:
    """Rolls M003 back. Output: the tables it says it dropped."""
    return migrations.roll_back(spark, run_sql, PLACES, MIGRATIONS, "M003", stamp(minute))


@pytest.fixture
def rolled(stages, copy):
    """Output: one roll-back with what was there before and after it."""
    spark, run_sql = copy
    without_m004(spark, run_sql)
    before = snapshot(spark)
    findings_before = frozen(run_sql, stages.f1)
    dropped = roll_back(spark, run_sql)
    return SimpleNamespace(
        spark=spark,
        run_sql=run_sql,
        dropped=dropped,
        before=before,
        after=snapshot(spark),
        findings_before=findings_before,
        findings_after=frozen(run_sql, stages.f1),
    )


def table_names(taken: dict) -> set[str]:
    """Output: the tables a snapshot holds."""
    return {name for kind, name in taken["objects"] if kind == "table"}


# ── before ──
def test_before_the_rollback_every_f2_table_and_every_new_table_holds_rows(copy):
    spark, _ = copy
    taken = snapshot(spark)
    filled = [*TEN, *RECORD_TABLES]
    filled += ["typology_result", "typology_evidence", "risk_score", "screening_match"]
    assert len(TEN) == 10 and GONE <= table_names(taken)
    assert [n for n in filled if not taken["rows"][PLACES.table(n)][0]] == []
    assert taken["databases"] == ["main"]


def test_before_the_rollback_serving_and_the_historical_proof_choose_the_build(stages, copy):
    _, run_sql = copy
    serving = lifecycle.serving_build(run_sql, PLACES, stages.f1)
    proof = lifecycle.proof_build(run_sql, PLACES, stages.f1)
    assert (serving.f2_build, serving.purpose) == (stages.f2, lifecycle.SERVING)
    assert (proof.f2_build, proof.purpose) == (stages.f2, lifecycle.PROOF)


# ── what the roll-back does and does not do ──
def test_the_rollback_removes_exactly_the_ten_f2_tables(rolled):
    before, after = table_names(rolled.before), table_names(rolled.after)
    assert sorted(rolled.dropped) == sorted(TEN)
    assert before - after == GONE and after - before == set()
    assert not [table for table, _ in rolled.after["objects"].values() if table in GONE]
    assert set(rolled.before["columns"]) - set(rolled.after["columns"]) == GONE


def test_every_other_table_index_and_protection_is_exactly_as_it_was(rolled):
    assert differences(rolled.before, rolled.after) == []
    # the comparison had something to compare
    kept = table_names(rolled.before) - GONE - {REGISTRY}
    assert sum(1 for name in kept if rolled.before["rows"][name][0]) > len(RECORD_TABLES)
    assert {kind for kind, _ in rolled.before["objects"]} >= {"table", "index", "trigger"}


def test_the_history_gains_only_the_two_lines_of_the_rollback(rolled):
    old, new = rolled.before["history"], rolled.after["history"]
    assert new[: len(old)] == old and len(new) == len(old) + 2
    assert [(row[0], row[1], row[5]) for row in new[len(old) :]] == [
        ("M003", "ROLLBACK_STARTED", len(old) + 1),
        ("M003", "ROLLED_BACK", len(old) + 2),
    ]
    assert new[-1][4] == "dropped " + ", ".join(sorted(TEN))
    status = migrations.status(rolled.run_sql, PLACES)
    assert {mid: found["event"] for mid, found in status.items()} == {
        "M001": "APPLIED",
        "M002": "APPLIED",
        "M003": "ROLLED_BACK",
        "M004": "ROLLED_BACK",
    }


def test_the_frozen_rules_and_their_evidence_are_the_same_at_all_four_points(stages, rolled):
    assert stages.a == stages.b == stages.c == rolled.findings_before == rolled.findings_after
    found = [json.loads(line) for line in stages.a[0]]
    assert FROZEN_RULES_THAT_FIRE <= {f["rule_id"] for f in found}
    payments = {(f["rule_id"], f["account_id"]): f["payments"] for f in found}
    assert payments[("STR-A1", "A8")] == ["T1", "T2", "T3"]
    assert payments[("LAY-A1", "A6")] == ["Y2"]
    assert payments[("MUL-A1", "A7")] == ["M1", "M2", "M3", "M4"]
    cited = {entry for f in found if f["customer_id"] == "C2" for entry in f["list_entries"]}
    assert {"W1", "W5"} <= cited


# ── afterwards ──
APPLY_AGAIN = {
    "apply_all": lambda spark, run_sql: migrations.apply_all(
        spark, run_sql, PLACES, MIGRATIONS, stamp(40)
    ),
    "apply_next M003": lambda spark, run_sql: migrations.apply_next(
        spark, run_sql, PLACES, MIGRATIONS, "M003", stamp(40)
    ),
}


@pytest.mark.parametrize("way", list(APPLY_AGAIN))
def test_m003_is_never_applied_again_and_the_earlier_migrations_stay(rolled, way):
    spark, run_sql = rolled.spark, rolled.run_sql
    spark.statements.clear()
    with pytest.raises(MigrationError, match="not applied again"):
        APPLY_AGAIN[way](spark, run_sql)
    for earlier in ("M001", "M002"):
        assert migrations.apply_next(spark, run_sql, PLACES, MIGRATIONS, earlier, stamp(41)) == []
    assert not [s for s in spark.statements if s.startswith(WRITES)]
    assert snapshot(spark) == rolled.after


def test_a_second_rollback_and_a_rollback_below_the_last_are_refused(rolled):
    spark, run_sql = rolled.spark, rolled.run_sql
    for target in ("M003", "M001"):
        with pytest.raises(MigrationError, match=f"{target} is not the last applied"):
            migrations.roll_back(spark, run_sql, PLACES, MIGRATIONS, target, stamp(40))
    assert snapshot(spark) == rolled.after


def test_after_the_rollback_f2_cannot_be_served_built_or_withdrawn(stages, rolled):
    spark, run_sql = rolled.spark, rolled.run_sql
    with pytest.raises(MigrationError, match="not in place"):
        lifecycle.serving_build(run_sql, PLACES, stages.f1)
    with pytest.raises(MigrationError, match="not in place"):
        build.build(spark, run_sql, PLACES, stages.f1, "F2_AFTER", NOW)
    with pytest.raises(MigrationError, match="not in place"):
        lifecycle.roll_back(spark, run_sql, PLACES, stages.f2, "after the roll-back", NOW)
    assert snapshot(spark) == rolled.after


def test_after_the_rollback_the_historical_proof_fails_because_its_log_is_gone(stages, rolled):
    # Today's behaviour, pinned as it is: the database's own message, not one of ours (D-166).
    with pytest.raises(sqlite3.OperationalError, match="no such table: .*build_log_f2"):
        lifecycle.proof_build(rolled.run_sql, PLACES, stages.f1)


def test_a_copy_saved_before_the_rollback_still_serves_and_proves(stages, rolled, tmp_path):
    # A roll-back reaches only the database it is run on (D-166).
    _, untouched = restored(stages, tmp_path / "untouched")
    assert lifecycle.serving_build(untouched, PLACES, stages.f1).f2_build == stages.f2
    assert lifecycle.proof_build(untouched, PLACES, stages.f1).f2_build == stages.f2


def test_an_interrupted_rollback_finishes_on_retry_and_touches_nothing_else(stages, copy):
    spark, run_sql = copy
    without_m004(spark, run_sql)
    before = snapshot(spark)
    with pytest.raises(Interrupted):
        roll_back(spark, breaking(run_sql, r"DROP TABLE", nth=4), 30)
    part_way = snapshot(spark)
    assert len(table_names(part_way) & GONE) == len(TEN) - 3  # three gone, seven still there
    assert migrations.status(run_sql, PLACES)["M003"]["event"] == "ROLLBACK_STARTED"

    for again in APPLY_AGAIN.values():
        with pytest.raises(MigrationError, match="roll-back of M003 is unfinished"):
            again(spark, run_sql)
    with pytest.raises(MigrationError, match="not the last applied"):
        migrations.roll_back(spark, run_sql, PLACES, MIGRATIONS, "M002", stamp(31))
    with pytest.raises(MigrationError, match="not in place"):
        lifecycle.serving_build(run_sql, PLACES, stages.f1)
    with pytest.raises(MigrationError, match="not in place"):
        build.build(spark, run_sql, PLACES, stages.f1, "F2_MID", NOW)
    assert snapshot(spark) == part_way

    assert sorted(roll_back(spark, run_sql, 32)) == sorted(TEN)
    after = snapshot(spark)
    assert table_names(before) - table_names(after) == GONE
    assert differences(before, after) == []


# ── the comparison itself must be able to fail ──
ACCOUNT_WINDOW = PLACES.table("account_window")
LATE_LOG = PLACES.table("late_arrival_log")
NO_UPDATE = next(iter(append_only_triggers(REGISTRY)))
DAMAGE = {
    "row deleted": (
        (
            f'DELETE FROM "{ACCOUNT_WINDOW}" WHERE rowid = '
            f'(SELECT min(rowid) FROM "{ACCOUNT_WINDOW}")'
        ),
        f"rows changed in {ACCOUNT_WINDOW}",
    ),
    "row added": (
        f'INSERT INTO "{ACCOUNT_WINDOW}" SELECT * FROM "{ACCOUNT_WINDOW}" LIMIT 1',
        f"rows changed in {ACCOUNT_WINDOW}",
    ),
    "value changed": (
        f'UPDATE "{ACCOUNT_WINDOW}" SET "_run_id" = \'changed\'',
        f"rows changed in {ACCOUNT_WINDOW}",
    ),
    "table dropped": (f'DROP TABLE "{LATE_LOG}"', f"removed table {LATE_LOG}"),
    "table added": ('CREATE TABLE "intruder" (x)', "added table intruder"),
    "index dropped": (
        f'DROP INDEX "{ACCOUNT_WINDOW} index 0"',
        f"removed index {ACCOUNT_WINDOW} index 0",
    ),
    "protection dropped": (f'DROP TRIGGER "{NO_UPDATE}"', f"removed trigger {NO_UPDATE}"),
}


@pytest.mark.parametrize("kind", list(DAMAGE))
def test_the_comparison_reports_a_change_outside_the_ten_tables(rolled, kind):
    statement, expected = DAMAGE[kind]
    assert differences(rolled.before, rolled.after) == []  # clean until it is damaged
    rolled.spark.db.execute(statement)
    assert differences(rolled.before, snapshot(rolled.spark)) == [expected]


def test_a_rollback_that_also_changed_another_table_is_caught(copy):
    spark, run_sql = copy
    without_m004(spark, run_sql)
    before = snapshot(spark)

    def meddling(statement):
        """Stands for a faulty roll-back: it empties another table as it drops its own."""
        if statement.startswith("DROP TABLE"):
            spark.db.execute(f'DELETE FROM "{ACCOUNT_WINDOW}"')
        return run_sql(statement)

    assert sorted(roll_back(spark, meddling)) == sorted(TEN)
    assert differences(before, snapshot(spark)) == [f"rows changed in {ACCOUNT_WINDOW}"]
