"""M004, the migration that adds the peer figures to baseline_metric_daily (D-167).

What must hold: applying it adds exactly three empty columns; rolling it back removes exactly those
three and leaves every other value, table, rule and history line as it was; it is not applied again
once it has been applied and rolled back; M003 cannot be rolled back under it; and no other
migration may remove columns on roll-back.

Everything runs on made-up practice data in temporary folders, on the local stand-in only.
"""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from aml_platform import migrations
from aml_platform.gold import local
from aml_platform.gold.f2 import build, lifecycle, schema
from aml_platform.gold.local import GoldSpark
from aml_platform.migrations import Migration, MigrationError
from aml_platform.migrations.versions import M001, M002, M003, M004, MIGRATIONS
from tests.test_platform_f2_migration import WRITES
from tests.test_platform_f2_rollback import history, snapshot
from tests.test_platform_gold import NOW, PRACTICE, practised, runner
from tests.test_platform_migration_registry import Interrupted, breaking
from tests.test_platform_migrations import stamp

TABLE = PRACTICE.table("baseline_metric_daily")
ADDED = (("peer_count", "INT", True), ("peer_median", "DOUBLE", True), ("peer_mad", "DOUBLE", True))
NAMES = [name for name, _, _ in ADDED]
M004_CHECKSUM = "ee73c224e9740b99"


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    """The practice world with M001 to M003, then M004, then one F2 build, saved. Output: the folder,
    the F1 and F2 build numbers and what the database held before M004 was applied.
    """
    spark, verdict = practised(tmp_path_factory.mktemp("m004"))
    run_sql = runner(spark)
    migrations.apply_all(spark, run_sql, PRACTICE, MIGRATIONS[:3], stamp(1))
    before = snapshot(spark)
    assert migrations.apply_all(spark, run_sql, PRACTICE, MIGRATIONS, stamp(2)) == ["M004"]
    applied = snapshot(spark)
    f1 = verdict["build"]["build"]
    f2 = build.build(spark, run_sql, PRACTICE, f1, "F2_M004", NOW)["build"]
    folder = tmp_path_factory.mktemp("m004_saved")
    local.save(spark, folder)
    return SimpleNamespace(folder=folder, f1=f1, f2=f2, before=before, applied=applied)


@pytest.fixture
def copy(saved, tmp_path):
    """Output: (session, SQL runner) on a private copy with M004 applied and an F2 build."""
    spark = GoldSpark(tmp_path)
    local.restore(spark, saved.folder)
    return spark, runner(spark)


def roll_back(spark, run_sql, migration: str = "M004", minute: int = 30) -> list[str]:
    """Rolls one migration back. Output: the tables it says it dropped."""
    return migrations.roll_back(spark, run_sql, PRACTICE, MIGRATIONS, migration, stamp(minute))


def columns_of(spark) -> list[str]:
    """Output: the columns baseline_metric_daily has in the database itself."""
    return [row[1] for row in spark.db.execute(f'PRAGMA table_info("{TABLE}")')]


def values_of(spark, columns: list[str]) -> list[str]:
    """Output: every row of baseline_metric_daily, the given columns only, each as text, sorted."""
    listed = ", ".join(f'"{name}"' for name in columns)
    return sorted(map(repr, spark.db.execute(f'SELECT {listed} FROM "{TABLE}"').fetchall()))


def elsewhere(taken: dict) -> tuple:
    """Output: everything a snapshot holds that does not belong to baseline_metric_daily or to the
    migration history.
    """
    registry = PRACTICE.table(migrations.REGISTRY)
    return (
        {key: found for key, found in taken["objects"].items() if found[0] != TABLE},
        {name: held for name, held in taken["rows"].items() if name not in (TABLE, registry)},
        {name: held for name, held in taken["columns"].items() if name != TABLE},
        {name: held for name, held in taken["rules"].items() if name != TABLE},
    )


# ── the definition ──
def test_m004_adds_three_empty_able_columns_to_one_table_and_makes_none():
    assert (M004.migration_id, M004.tables, M004.append_only) == ("M004", {}, ())
    assert M004.added_columns == {"baseline_metric_daily": ADDED}
    assert M004.drop_added_on_rollback is True
    assert [m.migration_id for m in MIGRATIONS] == ["M001", "M002", "M003", "M004"]


def test_m003_and_m004_together_are_the_schemas_table():
    made = [c[0] for c in M003.tables["baseline_metric_daily"][0]] + NAMES
    described = [name for name, _, _ in schema.description("baseline_metric_daily")[0]]
    assert sorted(made) == sorted(described)


def test_the_checksums_are_fixed_and_the_earlier_ones_are_unchanged():
    assert (M001.checksum(), M002.checksum(), M003.checksum()) == (
        "fb897d2bb5e88964",
        "9967269b816fc1da",
        "85852f9cb1c99233",
    )
    assert M004.checksum() == M004_CHECKSUM


@pytest.mark.parametrize("table", ["typology_result", "screening_match", "flow_link"])
def test_only_columns_of_a_table_an_earlier_migration_made_may_be_dropped(copy, table):
    spark, run_sql = copy
    # named M004, so that it reaches the table rule and is not refused for its name alone
    greedy = Migration("M004", "drops", added_columns={table: ADDED}, drop_added_on_rollback=True)
    listed = (M001, M002, greedy)
    spark.statements.clear()
    with pytest.raises(MigrationError, match="may only be dropped from a table an earlier migration made"):
        migrations.apply_all(spark, run_sql, PRACTICE, listed, stamp(5))
    assert not [s for s in spark.statements if s.startswith(WRITES)]


OTHERS = {
    "M001": (replace(M001, drop_added_on_rollback=True), M002, M003, M004),
    "M002": (M001, replace(M002, drop_added_on_rollback=True), M003, M004),
    "M003": (M001, M002, replace(M003, drop_added_on_rollback=True), M004),
    # a later one, adding a column to a table that M003 made: the table rule alone would allow it
    "M005": (
        *MIGRATIONS,
        Migration("M005", "drops", added_columns={"flow_link": (("extra", "INT", True),)}, drop_added_on_rollback=True),
    ),
}
WAYS_IN = {
    "apply_all": lambda spark, run_sql, listed: migrations.apply_all(spark, run_sql, PRACTICE, listed, stamp(5)),
    "apply_next": lambda spark, run_sql, listed: migrations.apply_next(
        spark, run_sql, PRACTICE, listed, listed[-1].migration_id, stamp(5)
    ),
    "roll_back": lambda spark, run_sql, listed: migrations.roll_back(
        spark, run_sql, PRACTICE, listed, "M004", stamp(5)
    ),
}


def test_only_m004_removes_columns_on_roll_back():
    assert [m.migration_id for m in MIGRATIONS if m.drop_added_on_rollback] == ["M004"]


@pytest.mark.parametrize("way", list(WAYS_IN))
@pytest.mark.parametrize("other", list(OTHERS))
def test_no_other_migration_may_remove_columns_and_nothing_changes(copy, other, way):
    spark, run_sql = copy
    taken = snapshot(spark)
    spark.statements.clear()
    with pytest.raises(MigrationError, match=f"{other}: only M004 may remove columns on roll-back"):
        WAYS_IN[way](spark, run_sql, OTHERS[other])
    assert not [s for s in spark.statements if s.startswith(WRITES)]
    assert snapshot(spark) == taken


# ── applying ──
def test_applying_adds_exactly_the_three_columns_and_nothing_else(saved):
    before, after = saved.before, saved.applied
    assert [c[0] for c in after["columns"][TABLE]] == [c[0] for c in before["columns"][TABLE]] + NAMES
    assert elsewhere(after) == elsewhere(before)
    old, new = before["history"], after["history"]
    assert new[: len(old)] == old
    assert [(row[0], row[1]) for row in new[len(old) :]] == [("M004", "APPLY_STARTED"), ("M004", "APPLIED")]


def test_applying_again_does_nothing(copy):
    spark, run_sql = copy
    taken = snapshot(spark)
    assert migrations.apply_all(spark, run_sql, PRACTICE, MIGRATIONS, stamp(5)) == []
    assert migrations.apply_next(spark, run_sql, PRACTICE, MIGRATIONS, "M004", stamp(6)) == []
    assert snapshot(spark) == taken


# ── rolling back ──
def test_rolling_back_removes_exactly_the_three_columns_and_keeps_every_other_value(saved, copy):
    spark, run_sql = copy
    before = snapshot(spark)
    kept = [name for name in columns_of(spark) if name not in NAMES]
    values = values_of(spark, kept)
    filled = spark.db.execute(f'SELECT count(peer_count) FROM "{TABLE}"').fetchone()[0]
    assert values and filled  # there is data in the table, and in the columns about to go

    assert roll_back(spark, run_sql) == []  # no table is dropped

    after = snapshot(spark)
    assert columns_of(spark) == kept and values_of(spark, kept) == values
    assert [c[0] for c in spark.columns[TABLE]] == [c[0] for c in before["columns"][TABLE] if c[0] not in NAMES]
    assert elsewhere(after) == elsewhere(before)
    # the table's own definition, rules and protections are again what they were before M004
    for kind, name in saved.before["objects"]:
        if saved.before["objects"][(kind, name)][0] == TABLE:
            assert after["objects"][(kind, name)] == saved.before["objects"][(kind, name)], (kind, name)
    assert after["rules"][TABLE] == saved.before["rules"][TABLE]
    old, new = before["history"], history(spark)
    assert new[: len(old)] == old
    assert [(row[0], row[1]) for row in new[len(old) :]] == [("M004", "ROLLBACK_STARTED"), ("M004", "ROLLED_BACK")]
    assert new[-1][4] == "removed baseline_metric_daily: peer_count, peer_median, peer_mad"


@pytest.mark.parametrize("way", ["apply_all", "apply_next"])
def test_m004_is_not_applied_again_after_it_was_rolled_back(copy, way):
    spark, run_sql = copy
    roll_back(spark, run_sql)
    taken = snapshot(spark)
    with pytest.raises(MigrationError, match="M004 was applied and rolled back; it is not applied again"):
        if way == "apply_all":
            migrations.apply_all(spark, run_sql, PRACTICE, MIGRATIONS, stamp(40))
        else:
            migrations.apply_next(spark, run_sql, PRACTICE, MIGRATIONS, "M004", stamp(40))
    assert snapshot(spark) == taken


def test_an_attempt_that_never_finished_can_be_rolled_back_and_applied_again(tmp_path):
    spark, _ = practised(tmp_path)
    run_sql = runner(spark)
    migrations.apply_all(spark, run_sql, PRACTICE, MIGRATIONS[:3], stamp(1))
    stopping = breaking(run_sql, r"INSERT INTO \S*schema_migration", nth=2)  # before APPLIED is written
    with pytest.raises(Interrupted):
        migrations.apply_next(spark, stopping, PRACTICE, MIGRATIONS, "M004", stamp(2))
    assert set(NAMES) <= set(columns_of(spark))
    roll_back(spark, run_sql)
    assert not set(NAMES) & set(columns_of(spark))
    assert migrations.apply_next(spark, run_sql, PRACTICE, MIGRATIONS, "M004", stamp(41)) == ["M004"]
    assert set(NAMES) <= set(columns_of(spark))


@pytest.mark.parametrize(
    "pattern, nth",
    [(r"DROP COLUMNS", 1), (r"INSERT INTO \S*schema_migration", 2)],
    ids=["before-the-columns-go", "after-the-columns-went"],
)
def test_an_interrupted_rollback_finishes_on_retry(copy, pattern, nth):
    spark, run_sql = copy
    with pytest.raises(Interrupted):
        roll_back(spark, breaking(run_sql, pattern, nth))
    with pytest.raises(MigrationError, match="roll-back of M004 is unfinished"):
        migrations.apply_all(spark, run_sql, PRACTICE, MIGRATIONS, stamp(31))
    roll_back(spark, run_sql, minute=32)
    assert not set(NAMES) & set(columns_of(spark))
    assert migrations.status(run_sql, PRACTICE)["M004"]["event"] == "ROLLED_BACK"


def test_a_column_that_is_not_as_recorded_stops_the_rollback_before_anything_goes(copy):
    spark, run_sql = copy
    spark.columns[TABLE] = [(n, "STRING" if n == "peer_mad" else k) for n, k in spark.columns[TABLE]]
    taken = snapshot(spark)
    with pytest.raises(MigrationError, match="peer_mad has type STRING, not DOUBLE"):
        roll_back(spark, run_sql)
    assert snapshot(spark) == taken


def test_m003_cannot_be_rolled_back_under_m004_and_can_afterwards(copy):
    spark, run_sql = copy
    with pytest.raises(MigrationError, match="M003 is not the last applied"):
        roll_back(spark, run_sql, "M003")
    roll_back(spark, run_sql)
    assert sorted(roll_back(spark, run_sql, "M003", 31)) == sorted(M003.tables)


def test_without_m004_f2_is_not_built_or_served_but_is_still_proved_and_withdrawn(saved, copy):
    spark, run_sql = copy
    roll_back(spark, run_sql)
    with pytest.raises(MigrationError, match="up to M004"):
        build.build(spark, run_sql, PRACTICE, saved.f1, "F2_AFTER", NOW)
    with pytest.raises(MigrationError, match="up to M004"):
        lifecycle.serving_build(run_sql, PRACTICE, saved.f1)
    assert lifecycle.proof_build(run_sql, PRACTICE, saved.f1).f2_build == saved.f2
    # withdrawing a build needs only the log that M003 made
    assert lifecycle.roll_back(spark, run_sql, PRACTICE, saved.f2, "made with M004", NOW) == lifecycle.ROLLED
