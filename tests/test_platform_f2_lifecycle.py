"""Stage 6C-4 step S3: the life of an F2 build. The writer guard, the log's lines, rollback, what a
build resumes or abandons, the input checks, and the two selections (serving and historical proof).
Local stand-in only.
"""

import sqlite3
import threading

import pytest

from aml_platform.bronze import tables as bronze_tables
from aml_platform.gold import checks as f1_checks
from aml_platform.gold import load, local
from aml_platform.gold.f2 import build, checks, lifecycle, schema
from aml_platform.gold.local import GoldSpark
from aml_platform.migrations import MigrationError
from tests import test_platform_gold_f2 as f2_tests
from tests.test_platform_gold import NOW, PRACTICE, runner
from tests.test_platform_gold_f2 import (
    Interrupted,
    interrupted,
    run_build,
    statuses,
    stop_before_success,
    stop_during,
    stored,
)

# The F2 tests' fixtures: F1 built and the migrations applied, then a private copy for each test.
f1_only, unbuilt = f2_tests.f1_only, f2_tests.unbuilt

LOG = PRACTICE.table(schema.LOG_NAME)
FEATURES = [t.name for t in schema.tables()]
EVERY_F2 = [*FEATURES, schema.CATALOG_NAME]


def silver(spark, table: str) -> str:
    """Output: a Silver table's name, quoted for the stand-in's database."""
    return f'"{PRACTICE.silver_table(table)}"'


def add_a_row(spark, table: str = "counterparty") -> None:
    """Changes Silver so that its fingerprint sees it: one row more."""
    name = silver(spark, table)
    spark.db.execute(f"INSERT INTO {name} SELECT * FROM {name} LIMIT 1")


def newer_load_time(spark, when: str = "2027-01-01 00:00:00") -> None:
    """Changes Silver so that its fingerprint sees it: a later load time."""
    spark.db.execute(f"UPDATE {silver(spark, 'account')} SET _loaded_at = '{when}'")


def everything(run_sql) -> dict:
    """Output: every row of every F2 table but the log."""
    return {n: sorted(map(repr, run_sql(f"SELECT * FROM {PRACTICE.table(n)}"))) for n in EVERY_F2}


def line(number: int, status: str, f1_build: int = 1, fingerprint: str = "a-b-c", note=None):
    """Output: one log line."""
    return {
        "build": number,
        "f1_build": f1_build,
        "fingerprint": fingerprint,
        "feature_set_version": "F2",
        "status": status,
        "at": NOW,
        "note": note,
    }


def lines_of(run_sql, number: int) -> list[tuple]:
    """Output: (status, note) of every log line of one build."""
    rows = run_sql(f"SELECT `status`, `note` FROM {LOG} WHERE `build` = {number}")
    return [(r["status"], r["note"]) for r in rows]


def roll_back(unbuilt, number: int, reason: str = "found to be wrong") -> str:
    """Rolls one build back."""
    spark, run_sql, _ = unbuilt
    return lifecycle.roll_back(spark, run_sql, PRACTICE, number, reason, NOW)


# ── the writer guard ──
def tried(spark) -> str:
    """Output: what happens to a would-be writer of this session."""
    try:
        with lifecycle.writer(spark):
            return "entered"
    except (lifecycle.WriterBusy, lifecycle.UnsupportedStore) as refused:
        return type(refused).__name__


def test_a_second_writer_of_one_database_is_refused_from_anywhere_in_the_process(tmp_path):
    # The guard runs no SQL here, so SQLite's own thread rule has no part in what is shown.
    first, second = GoldSpark(tmp_path / "a"), GoldSpark(tmp_path / "b")
    alias = GoldSpark(tmp_path / "c")
    alias.db = first.db
    with lifecycle.writer(first):
        assert tried(first) == "WriterBusy"  # nested, same thread
        from_thread: list[str] = []
        thread = threading.Thread(target=lambda: from_thread.append(tried(first)))
        thread.start()
        thread.join()
        assert from_thread == ["WriterBusy"]
        assert tried(alias) == "WriterBusy"  # another session object, the same database
        assert tried(second) == "entered"  # a database of its own
    assert tried(first) == "entered"


def test_the_place_is_given_back_after_an_error(tmp_path):
    spark = GoldSpark(tmp_path)
    with pytest.raises(KeyError), lifecycle.writer(spark):
        raise KeyError("boom")
    assert tried(spark) == "entered"


def test_threads_never_have_two_writers_inside_at_once(tmp_path):
    spark = GoldSpark(tmp_path)
    inside, most, entered = [0], [0], [0]
    count, gate = threading.Lock(), threading.Barrier(6)

    def work():
        """Tries to be the writer many times, all threads starting each try together."""
        for _ in range(30):
            gate.wait()
            try:
                with lifecycle.writer(spark):
                    with count:
                        inside[0] += 1
                        entered[0] += 1
                        most[0] = max(most[0], inside[0])
                    threading.Event().wait(0.001)
                    with count:
                        inside[0] -= 1
            except lifecycle.WriterBusy:
                pass

    threads = [threading.Thread(target=work) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert most[0] == 1 and entered[0] >= 30


def test_only_the_stand_in_may_be_written(unbuilt):
    _, run_sql, f1_build = unbuilt
    assert tried(object()) == "UnsupportedStore"
    with pytest.raises(lifecycle.UnsupportedStore):
        build.build(object(), run_sql, PRACTICE, f1_build, "F2_S1", NOW)
    with pytest.raises(lifecycle.UnsupportedStore):
        lifecycle.roll_back(object(), run_sql, PRACTICE, 1, "why", NOW)


def test_a_build_and_a_rollback_cannot_run_at_the_same_time(unbuilt, monkeypatch):
    _, run_sql, _ = unbuilt
    seen = []
    real = build._fill

    def fill(*args):
        """Tries a rollback and a second build while the first build is writing."""
        for name, act in (
            ("rollback", lambda: roll_back(unbuilt, 1)),
            ("build", lambda: run_build(unbuilt)),
        ):
            with pytest.raises(lifecycle.WriterBusy):
                act()
            seen.append(name)
        return real(*args)

    monkeypatch.setattr(build, "_fill", fill)
    assert run_build(unbuilt)["build"] == 1
    assert seen == ["rollback", "build"] and statuses(run_sql, 1) == ["STARTED", "SUCCEEDED"]


# ── the log's lines ──
def test_each_line_is_taken_only_after_the_lines_that_allow_it(unbuilt):
    spark, run_sql, _ = unbuilt

    def add(number: int, status: str) -> bool:
        """Output: whether the log took the line."""
        return lifecycle.add_line(spark, run_sql, PRACTICE, line(number, status))

    assert not add(1, "SUCCEEDED") and not add(1, "ROLLED_BACK")  # nothing was started
    assert add(1, "STARTED") and not add(1, "STARTED")
    assert add(1, "SUCCEEDED") and not add(1, "SUCCEEDED")
    assert add(1, "ROLLED_BACK") and not add(1, "ROLLED_BACK")
    assert add(2, "STARTED") and add(2, "ROLLED_BACK")
    assert not add(2, "SUCCEEDED") and not add(2, "STARTED")  # withdrawn for good
    assert statuses(run_sql, 1) == ["STARTED", "SUCCEEDED", "ROLLED_BACK"]
    assert statuses(run_sql, 2) == ["STARTED", "ROLLED_BACK"]


def test_one_number_logged_as_two_builds_is_refused(unbuilt):
    spark, run_sql, _ = unbuilt
    lifecycle.add_line(spark, run_sql, PRACTICE, line(1, "STARTED"))
    bronze_tables.append(
        spark,
        run_sql,
        LOG,
        list(lifecycle.LOG_COLUMNS),
        [line(1, "SUCCEEDED", fingerprint="other")],
    )
    with pytest.raises(lifecycle.InconsistentLog):
        lifecycle.states(run_sql, PRACTICE)


# ── rollback ──
def test_a_rollback_adds_one_line_and_changes_no_row(unbuilt):
    _, run_sql, _ = unbuilt
    run_build(unbuilt)
    held = everything(run_sql)
    reason = "amounts were 'wrong'; DROP TABLE x --"  # travels as data
    assert roll_back(unbuilt, 1, reason) == lifecycle.ROLLED
    assert ("ROLLED_BACK", f"rolled back: {reason}") in lines_of(run_sql, 1)
    assert everything(run_sql) == held
    assert roll_back(unbuilt, 1) == lifecycle.ALREADY  # repeated: nothing more is written
    assert len(lines_of(run_sql, 1)) == 3 and everything(run_sql) == held


def test_a_rollback_needs_a_known_build_and_a_reason(unbuilt):
    _, run_sql, _ = unbuilt
    run_build(unbuilt)
    with pytest.raises(lifecycle.UnknownBuild):
        roll_back(unbuilt, 7)
    with pytest.raises(ValueError, match="reason"):
        roll_back(unbuilt, 1, "   ")
    assert statuses(run_sql, 1) == ["STARTED", "SUCCEEDED"]


def test_a_rollback_stopped_before_its_line_leaves_nothing_and_can_be_run_again(
    unbuilt, monkeypatch
):
    _, run_sql, _ = unbuilt
    run_build(unbuilt)
    with monkeypatch.context() as patch:

        def stop(*args):
            """Stops the program where the line would be written."""
            raise Interrupted("rollback")

        patch.setattr(lifecycle, "add_line", stop)
        with pytest.raises(Interrupted):
            roll_back(unbuilt, 1)
    assert statuses(run_sql, 1) == ["STARTED", "SUCCEEDED"]
    assert roll_back(unbuilt, 1) == lifecycle.ROLLED


def test_a_rollback_needs_the_migrated_log(tmp_path):
    spark = GoldSpark(tmp_path)
    with pytest.raises(MigrationError, match="apply the migrations"):
        lifecycle.roll_back(spark, runner(spark), PRACTICE, 1, "why", NOW)


# ── what is resumed, abandoned or built anew ──
def test_a_rolled_back_build_is_never_used_again_and_numbers_are_never_reused(unbuilt):
    _, run_sql, _ = unbuilt
    assert run_build(unbuilt)["build"] == 1
    held = {n: len(stored(run_sql, n, 1)) for n in EVERY_F2}
    roll_back(unbuilt, 1)
    again = run_build(unbuilt)
    assert (again["build"], again["kind"]) == (2, "new")
    assert statuses(run_sql, 1) == ["STARTED", "SUCCEEDED", "ROLLED_BACK"]
    assert {n: len(stored(run_sql, n, 1)) for n in EVERY_F2} == held
    assert run_build(unbuilt)["kind"] == "done"


def test_an_unfinished_build_that_was_rolled_back_is_not_resumed(unbuilt, monkeypatch):
    _, run_sql, _ = unbuilt
    interrupted(unbuilt, monkeypatch, stop_before_success)
    roll_back(unbuilt, 1)
    assert run_build(unbuilt)["build"] == 2
    assert statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"]


def test_only_the_highest_number_of_an_input_may_be_resumed(unbuilt):
    spark, run_sql, f1_build = unbuilt
    f1 = lifecycle.f1_fingerprint(run_sql, PRACTICE, f1_build)
    fingerprint = f"{f1}-{build.code_fingerprint()}"
    for number, status in ((1, "STARTED"), (2, "STARTED"), (2, "ROLLED_BACK")):
        lifecycle.add_line(spark, run_sql, PRACTICE, line(number, status, f1_build, fingerprint))
    # build 1 is older than the withdrawn build 2: it is not reached back for
    assert build.choose_build(run_sql, PRACTICE, f1_build, fingerprint) == (3, "new")
    assert run_build(unbuilt)["build"] == 3 and statuses(run_sql, 1) == ["STARTED"]


def test_rows_written_now_that_read_back_wrong_abandon_the_build(unbuilt, monkeypatch):
    _, run_sql, _ = unbuilt
    real = build.store

    def store(spark, run, places, table, rows, *rest):
        """Writes one row too few of one table."""
        return real(spark, run, places, table, rows[1:] if table == "flow_link" else rows, *rest)

    with monkeypatch.context() as patch:
        patch.setattr(build, "store", store)
        with pytest.raises(build.StoredContentError):
            run_build(unbuilt)
    assert statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"]
    reason = next(note for status, note in lines_of(run_sql, 1) if status == "ROLLED_BACK")
    assert reason.startswith("abandoned:")
    assert run_build(unbuilt)["build"] == 2 and statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"]


def test_a_computed_value_that_cannot_be_read_leaves_the_build_resumable(unbuilt, monkeypatch):
    _, run_sql, _ = unbuilt
    with monkeypatch.context() as patch:

        def unreadable(*args):
            """A computed value that cannot be read."""
            raise build.UnreadableValue("not a timestamp")

        patch.setattr(build, "content_digest", unreadable)
        with pytest.raises(build.UnreadableValue):
            run_build(unbuilt)
    assert statuses(run_sql, 1) == ["STARTED"]
    assert run_build(unbuilt)["build"] == 1


def test_each_f1_build_gets_its_own_f2_build_and_numbers_are_shared(unbuilt):
    spark, run_sql, first_f1 = unbuilt
    assert run_build(unbuilt)["build"] == 1
    newer_load_time(spark)
    second_f1 = load.build(spark, run_sql, PRACTICE, "GLD_S3", NOW)["build"]
    assert second_f1 != first_f1
    made = build.build(spark, run_sql, PRACTICE, second_f1, "F2_S3", NOW)
    assert (made["build"], made["f1_build"]) == (2, second_f1)  # one series for all F1 builds
    assert lifecycle.proof_build(run_sql, PRACTICE, first_f1).f2_build == 1
    assert lifecycle.proof_build(run_sql, PRACTICE, second_f1).f2_build == 2
    with pytest.raises(lifecycle.InputChanged):  # Silver no longer is what the first F1 build read
        build.build(spark, run_sql, PRACTICE, first_f1, "F2_S4", NOW)
    roll_back(unbuilt, 1)
    assert lifecycle.serving_build(run_sql, PRACTICE, second_f1).f2_build == 2


# ── the input checks before and after a build ──
@pytest.mark.parametrize("change", [add_a_row, newer_load_time])
def test_silver_changed_before_the_build_is_refused_with_nothing_written(unbuilt, change):
    spark, run_sql, _ = unbuilt
    change(spark)
    with pytest.raises(lifecycle.InputChanged, match="before"):
        run_build(unbuilt)
    assert run_sql(f"SELECT * FROM {LOG}") == []
    assert all(rows == [] for rows in everything(run_sql).values())


def test_a_finished_build_is_not_reused_once_silver_changed(unbuilt):
    spark, _, _ = unbuilt
    run_build(unbuilt)
    add_a_row(spark)
    with pytest.raises(lifecycle.InputChanged):
        run_build(unbuilt)


def change_while_loading(monkeypatch, spark, change) -> None:
    """Makes Silver change between the check before the build and the check after it."""
    real = build.source.read_silver

    def read_silver(*args):
        """Reads Silver, then changes it."""
        found = real(*args)
        change(spark)
        return found

    monkeypatch.setattr(build.source, "read_silver", read_silver)


@pytest.mark.parametrize("change", [add_a_row, newer_load_time])
def test_silver_changed_during_the_build_abandons_it(unbuilt, monkeypatch, change):
    spark, run_sql, _ = unbuilt
    with monkeypatch.context() as patch:
        change_while_loading(patch, spark, change)
        with pytest.raises(lifecycle.InputChanged, match="during"):
            run_build(unbuilt)
    assert statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"]
    assert ("ROLLED_BACK", "abandoned: Silver changed during the build") in lines_of(run_sql, 1)
    assert stored(run_sql, "signal_account_daily", 1)  # its rows stay, unused
    assert not lifecycle.add_line(spark, run_sql, PRACTICE, line(1, "SUCCEEDED"))
    with pytest.raises(lifecycle.InputChanged, match="before"):
        run_build(unbuilt)


def raise_every_amount(spark) -> None:
    """A change the fingerprint cannot see: the same rows and load times, other values."""
    spark.db.execute(
        f"UPDATE {silver(spark, 'payment_transaction')} SET amount_usd = amount_usd + 1000"
    )


def add_and_remove_a_row(spark) -> None:
    """A change that is gone again before the check after the build."""
    add_a_row(spark)
    name = silver(spark, "counterparty")
    spark.db.execute(f"DELETE FROM {name} WHERE rowid = (SELECT max(rowid) FROM {name})")


@pytest.mark.parametrize("change", [raise_every_amount, add_and_remove_a_row])
def test_what_the_input_checks_cannot_see_is_a_known_limit(unbuilt, monkeypatch, change):
    # Not wanted behaviour: it pins the documented limit, so that nobody reads more into the check.
    spark, run_sql, _ = unbuilt
    with monkeypatch.context() as patch:
        change_while_loading(patch, spark, change)
        assert run_build(unbuilt)["build"] == 1
    assert statuses(run_sql, 1) == ["STARTED", "SUCCEEDED"]


# ── serving selection and historical proof ──
def test_serving_takes_the_highest_current_build_and_says_exactly_which(unbuilt):
    _, run_sql, f1_build = unbuilt
    made = run_build(unbuilt)
    one = lifecycle.serving_build(run_sql, PRACTICE, f1_build)
    assert (one.purpose, one.f1_build, one.f2_build) == ("current for serving", f1_build, 1)
    assert one.f1_fingerprint == lifecycle.f1_fingerprint(run_sql, PRACTICE, f1_build)
    assert (
        one.f2_fingerprint == made["fingerprint"] and made["f1_fingerprint"] == one.f1_fingerprint
    )
    assert all(
        (one.input_matches, one.f1_code_current, one.f2_code_current, one.feature_set_current)
    )


@pytest.mark.parametrize(
    "older, flag, words",
    [
        ((build, "code_fingerprint"), "f2_code_current", "older F2 code"),
        ((load, "code_fingerprint"), "f1_code_current", "older F1 code"),
        ((lifecycle, "FEATURE_SET_VERSION"), "feature_set_current", "older feature set"),
    ],
)
def test_a_build_of_older_code_is_not_served_but_can_still_be_proved(
    unbuilt, monkeypatch, older, flag, words
):
    _, run_sql, f1_build = unbuilt
    run_build(unbuilt)
    module, name = older
    changed = "F9" if name == "FEATURE_SET_VERSION" else (lambda folder=None: "f" * 16)
    monkeypatch.setattr(module, name, changed)
    with pytest.raises(lifecycle.NoServingBuild, match=words):
        lifecycle.serving_build(run_sql, PRACTICE, f1_build)
    one = lifecycle.proof_build(run_sql, PRACTICE, f1_build)
    assert (one.purpose, one.f2_build, getattr(one, flag)) == ("historical proof", 1, False)


def test_a_changed_input_stops_serving_and_is_said_by_the_proof_selection(unbuilt):
    spark, run_sql, f1_build = unbuilt
    run_build(unbuilt)
    add_a_row(spark)
    with pytest.raises(lifecycle.NoServingBuild, match="Silver changed"):
        lifecycle.serving_build(run_sql, PRACTICE, f1_build)
    assert lifecycle.proof_build(run_sql, PRACTICE, f1_build).input_matches is False


def test_a_withdrawn_or_unfinished_build_is_never_selected(unbuilt, monkeypatch):
    _, run_sql, f1_build = unbuilt

    def refused() -> None:
        """Both selections find nothing."""
        with pytest.raises(lifecycle.NoServingBuild):
            lifecycle.serving_build(run_sql, PRACTICE, f1_build)
        with pytest.raises(lifecycle.NoProofBuild):
            lifecycle.proof_build(run_sql, PRACTICE, f1_build)

    refused()  # nothing built
    interrupted(unbuilt, monkeypatch, stop_before_success)
    refused()  # started only
    run_build(unbuilt)
    roll_back(unbuilt, 1)
    refused()  # withdrawn
    run_build(unbuilt)
    assert lifecycle.serving_build(run_sql, PRACTICE, f1_build).f2_build == 2


def test_serving_needs_the_migrations_and_an_f1_build_that_succeeded(unbuilt, tmp_path):
    _, run_sql, _ = unbuilt
    run_build(unbuilt)
    with pytest.raises(ValueError, match="has not succeeded"):
        lifecycle.serving_build(run_sql, PRACTICE, 99)
    spark = GoldSpark(tmp_path / "empty")
    with pytest.raises(MigrationError, match="apply the migrations"):
        lifecycle.serving_build(runner(spark), PRACTICE, 1)


# ── readers ──
def test_wrong_rows_of_another_build_do_not_reach_the_readers_of_this_one(unbuilt):
    spark, run_sql, f1_build = unbuilt
    run_build(unbuilt)
    before = checks.run(run_sql, PRACTICE, 1, f1_build)
    for table in EVERY_F2:
        full = f'"{PRACTICE.table(table)}"'
        lineage = ("_gold_build", "_run_id", "_built_at")  # by name: M004's columns come after them
        names = ", ".join(f"`{n}`" for n, _ in spark.columns[PRACTICE.table(table)] if n not in lineage)
        spark.db.execute(
            f"INSERT INTO {full} ({names}, _gold_build, _run_id, _built_at) "
            f"SELECT {names}, 2, _run_id, _built_at FROM {full} WHERE _gold_build = 1"
        )
    spark.db.execute(
        f'UPDATE "{PRACTICE.table("signal_account_daily")}" SET tx_count_3d = 999 '
        "WHERE _gold_build = 2"
    )
    assert checks.run(run_sql, PRACTICE, 1, f1_build) == before
    assert f1_checks.failed(before[0]) == []


def test_a_reader_that_has_chosen_may_finish_after_a_rollback(unbuilt):
    _, run_sql, f1_build = unbuilt
    run_build(unbuilt)
    chosen = lifecycle.serving_build(run_sql, PRACTICE, f1_build)
    held = {n: stored(run_sql, n, chosen.f2_build) for n in FEATURES}
    roll_back(unbuilt, chosen.f2_build)
    assert {n: stored(run_sql, n, chosen.f2_build) for n in FEATURES} == held
    with pytest.raises(lifecycle.NoServingBuild):  # but the next choice does not get it
        lifecycle.serving_build(run_sql, PRACTICE, f1_build)


# ── what a past-day proof judges when a table holds nothing ──
def test_a_table_with_no_row_on_a_day_passes_the_proof_and_a_stray_row_in_it_fails(unbuilt):
    spark, run_sql, f1_build = unbuilt
    run_build(unbuilt)
    day = "2026-05-02"
    results = checks.cut_off(run_sql, PRACTICE, 1, f1_build, day)
    judged = {r.table.split(".")[1]: r.rows_checked for r in results}
    assert judged["flow_link"] == 0 and judged["signal_account_daily"] > 0
    assert f1_checks.failed(results) == []
    full = f'"{PRACTICE.table("flow_link")}"'
    spark.db.execute(
        f"INSERT INTO {full} (account_id, as_of_date, in_transaction_id, out_transaction_id, "
        "matched_amount_usd, delay_hours, out_party_type, out_party_id, matching_rule, "
        "feature_set_version, _gold_build, _run_id, _built_at) VALUES "
        f"('A', '{day}', 'IN', 'OUT', 1, 1, 'ACCOUNT', 'B', 'FIFO_168H', 'F2', 1, 'x', '{NOW}')"
    )
    again = checks.cut_off(run_sql, PRACTICE, 1, f1_build, day)
    assert [r.table for r in again if not r.passed] == ["gold.flow_link"]


# ── two defects found in review ──
class Interrupting:
    """Stands for the guard's lock and raises KeyboardInterrupt once, on its nth entry or exit, as
    a Ctrl-C there would. The lock it wraps is never left held.
    """

    def __init__(self, at: str, nth: int):
        self.real, self.at, self.nth = threading.Lock(), at, nth
        self.seen = {"enter": 0, "exit": 0}

    def _reached(self, point: str) -> None:
        """Raises when this is the chosen moment."""
        self.seen[point] += 1
        if point == self.at and self.seen[point] == self.nth:
            raise KeyboardInterrupt

    def __enter__(self):
        self._reached("enter")
        self.real.acquire()

    def __exit__(self, *error):
        self.real.release()
        self._reached("exit")


@pytest.mark.parametrize(
    "at, nth", [("exit", 1), ("enter", 2)], ids=["as-the-place-is-taken", "as-it-is-given-back"]
)
def test_an_interrupt_in_the_writer_guard_does_not_leave_the_database_busy(
    tmp_path, monkeypatch, at, nth
):
    spark = GoldSpark(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(lifecycle, "_MUTEX", Interrupting(at, nth))
        with pytest.raises(KeyboardInterrupt), lifecycle.writer(spark):
            pass
    assert tried(spark) == "entered"
    with lifecycle.writer(spark):  # an interrupted, refused writer takes nothing from the holder
        with monkeypatch.context() as patch:
            patch.setattr(lifecycle, "_MUTEX", Interrupting("exit", 1))
            with pytest.raises(KeyboardInterrupt), lifecycle.writer(spark):
                pass
        assert tried(spark) == "WriterBusy"
    assert tried(spark) == "entered"


def test_a_log_line_is_checked_and_written_from_its_own_operation_and_session(
    unbuilt, f1_only, tmp_path
):
    spark, run_sql, _ = unbuilt
    other = GoldSpark(tmp_path / "other")
    local.restore(other, f1_only[0])
    other_sql = runner(other)
    for status in ("STARTED", "ROLLED_BACK"):  # that session has written log lines before
        assert lifecycle.add_line(other, other_sql, PRACTICE, line(1, status))
    before = lines_of(other_sql, 1)
    # A runner of another session than the rows were given to: nothing of its earlier lines is used.
    with pytest.raises(sqlite3.OperationalError, match="incoming_f2_log"):
        lifecycle.add_line(spark, other_sql, PRACTICE, line(9, "STARTED"))
    assert lines_of(other_sql, 1) == before and lines_of(other_sql, 9) == []
    for number in (1, 2):
        assert lifecycle.add_line(spark, run_sql, PRACTICE, line(number, "STARTED"))
    written = [s for s in spark.statements if s.startswith("INSERT") and "incoming_f2_log" in s]
    views = [s.split(" FROM ")[1].split()[0] for s in written]
    assert len(views) == 2 and len(set(views)) == 2  # one view for each operation


# ── three recovery paths no test reached ──
def damaged_unfinished_build(unbuilt, monkeypatch) -> None:
    """Leaves build 1 stopped just before success, with its stored values then damaged."""
    spark, _, _ = unbuilt
    interrupted(unbuilt, monkeypatch, stop_before_success)
    full = f'"{PRACTICE.table("signal_account_daily")}"'
    spark.db.execute(f"UPDATE {full} SET tx_count_3d = tx_count_3d + 1")


def test_silver_changing_while_a_replacement_is_built_rolls_both_numbers_back(unbuilt, monkeypatch):
    spark, run_sql, _ = unbuilt
    damaged_unfinished_build(unbuilt, monkeypatch)
    real = build._fill

    def fill(*args):
        """Changes Silver once the replacement, build 2, is the one being filled."""
        if args[4] == 2:
            add_a_row(spark)
        return real(*args)

    monkeypatch.setattr(build, "_fill", fill)
    with pytest.raises(lifecycle.InputChanged, match="build 2 is abandoned"):
        run_build(unbuilt)
    assert statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"]
    assert statuses(run_sql, 2) == ["STARTED", "ROLLED_BACK"]
    assert ("ROLLED_BACK", "abandoned: Silver changed during the build") in lines_of(run_sql, 2)


def test_a_replacement_whose_rows_read_back_wrong_is_rolled_back_too(unbuilt, monkeypatch):
    _, run_sql, _ = unbuilt
    damaged_unfinished_build(unbuilt, monkeypatch)
    real = build.store

    def store(spark, run, places, table, rows, number, *rest):
        """Writes one row too few of one table of the replacement, build 2."""
        short = rows[1:] if (table, number) == ("flow_link", 2) else rows
        return real(spark, run, places, table, short, number, *rest)

    monkeypatch.setattr(build, "store", store)
    with pytest.raises(build.StoredContentError, match="flow_link: build 2"):
        run_build(unbuilt)
    assert statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"]
    assert statuses(run_sql, 2) == ["STARTED", "ROLLED_BACK"]
    assert statuses(run_sql, 3) == []  # no third attempt


@pytest.mark.parametrize("damaged", [False, True], ids=["rows-intact", "rows-damaged"])
def test_a_build_whose_abandonment_cannot_be_logged_succeeds_only_after_a_full_check(
    unbuilt, monkeypatch, damaged
):
    spark, run_sql, f1_build = unbuilt
    real = lifecycle.add_line

    def add_line(session, run, places, found):
        """Fails to write the line that abandons."""
        if found["status"] == "ROLLED_BACK":
            raise Interrupted("abandonment")
        return real(session, run, places, found)

    with monkeypatch.context() as patch:
        change_while_loading(patch, spark, add_a_row)
        patch.setattr(lifecycle, "add_line", add_line)
        with pytest.raises(Interrupted):
            run_build(unbuilt)
    assert statuses(run_sql, 1) == ["STARTED"]  # not abandoned, and not succeeded
    with pytest.raises(lifecycle.NoServingBuild):
        lifecycle.serving_build(run_sql, PRACTICE, f1_build)
    with pytest.raises(lifecycle.NoProofBuild):
        lifecycle.proof_build(run_sql, PRACTICE, f1_build)
    with pytest.raises(lifecycle.InputChanged, match="before"):  # while Silver stays changed
        run_build(unbuilt)
    assert statuses(run_sql, 1) == ["STARTED"]
    name = silver(spark, "counterparty")  # Silver is put back as it was
    spark.db.execute(f"DELETE FROM {name} WHERE rowid = (SELECT max(rowid) FROM {name})")
    if damaged:
        full = f'"{PRACTICE.table("signal_account_daily")}"'
        spark.db.execute(f"UPDATE {full} SET tx_count_3d = tx_count_3d + 1")
    again = run_build(unbuilt)
    if damaged:
        assert (again["build"], again["abandoned_build"]) == (2, 1)
        assert statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"]
    else:
        assert (again["build"], again["kind"], again["filled"]) == (1, "resume", [])
        assert statuses(run_sql, 1) == ["STARTED", "SUCCEEDED"]


# ── a runner of another session ──
WRITES = ("CREATE TABLE", "INSERT", "ALTER", "DROP", "UPDATE", "DELETE", "TRUNCATE")


def another_session(f1_only, folder):
    """Output: (session, runner) of a second private database, as `unbuilt` starts."""
    spark = GoldSpark(folder)
    local.restore(spark, f1_only[0])
    return spark, runner(spark)


def held_rows(run_sql) -> dict[tuple[str, int], int]:
    """Output: (table, build) -> how many rows, for the feature tables and the catalog."""
    found = {}
    for table in EVERY_F2:
        rows = run_sql(
            f"SELECT `_gold_build` AS b, count(*) AS n FROM {PRACTICE.table(table)} "
            "GROUP BY `_gold_build`"
        )
        found.update({(table, int(r["b"])): int(r["n"]) for r in rows})
    return found


def whole_log(run_sql) -> list[str]:
    """Output: every log row."""
    return sorted(repr(r) for r in run_sql(f"SELECT * FROM {LOG}"))


def test_a_runner_of_another_session_is_refused_before_anything_is_written(
    unbuilt, f1_only, tmp_path
):
    spark, _, f1_build = unbuilt
    other, other_sql = another_session(f1_only, tmp_path / "other")

    def refused(act) -> None:
        """The call is refused and the other database is exactly as it was."""
        before = held_rows(other_sql), whole_log(other_sql)
        other.statements.clear()
        with pytest.raises(lifecycle.SessionMismatch):
            act()
        assert not [s for s in other.statements if s.startswith(WRITES)]
        assert (held_rows(other_sql), whole_log(other_sql)) == before

    def mismatched_build() -> None:
        """A build whose runner belongs to the other session."""
        build.build(spark, other_sql, PRACTICE, f1_build, "F2_X", NOW)

    refused(mismatched_build)  # nothing built there yet
    build.build(other, other_sql, PRACTICE, f1_build, "F2_B", NOW)
    refused(mismatched_build)  # a finished build there
    refused(lambda: lifecycle.roll_back(spark, other_sql, PRACTICE, 1, "why", NOW))
    with lifecycle.writer(spark):
        pass  # every refusal gave the writer's place back


def withdrawn_build_was_the_last_to_append(other, other_sql, f1_build, monkeypatch) -> None:
    """Build 1 stops after its links and is rolled back; build 2 stops before any row."""
    with monkeypatch.context() as patch:
        stop_during(patch, "flow_path", 0)
        with pytest.raises(Interrupted):
            build.build(other, other_sql, PRACTICE, f1_build, "F2_1", NOW)
    lifecycle.roll_back(other, other_sql, PRACTICE, 1, "why", NOW)

    def stop(*args):
        """Stops the program before the build reads its inputs."""
        raise Interrupted("inputs")

    with monkeypatch.context() as patch:
        patch.setattr(build, "Inputs", stop)
        with pytest.raises(Interrupted):
            build.build(other, other_sql, PRACTICE, f1_build, "F2_2", NOW)


def succeeded_build_was_the_last_to_append(other, other_sql, f1_build, monkeypatch) -> None:
    """Build 1 (of code 1) stops before its catalog; build 2 (of code 2) succeeds. Code 1 is then
    current again for the rest of the test, so that build 1 is the one to resume.
    """
    with monkeypatch.context() as patch:
        patch.setattr(build, "code_fingerprint", lambda folder=None: "1" * 16)
        stop_during(patch, schema.CATALOG_NAME, 0)
        with pytest.raises(Interrupted):
            build.build(other, other_sql, PRACTICE, f1_build, "F2_1", NOW)
    with monkeypatch.context() as patch:
        patch.setattr(build, "code_fingerprint", lambda folder=None: "2" * 16)
        assert build.build(other, other_sql, PRACTICE, f1_build, "F2_2", NOW)["build"] == 2
    monkeypatch.setattr(build, "code_fingerprint", lambda folder=None: "1" * 16)


@pytest.mark.parametrize(
    "prepare, victim",
    [(withdrawn_build_was_the_last_to_append, 1), (succeeded_build_was_the_last_to_append, 2)],
    ids=["onto-a-withdrawn-build", "onto-a-succeeded-build"],
)
def test_a_resumed_build_cannot_add_rows_to_another_build(
    unbuilt, f1_only, tmp_path, monkeypatch, prepare, victim
):
    spark, _, f1_build = unbuilt
    other, other_sql = another_session(f1_only, tmp_path / "other")
    prepare(other, other_sql, f1_build, monkeypatch)
    rows, log = held_rows(other_sql), whole_log(other_sql)
    assert any(number == victim for _, number in rows)
    raised = None
    try:
        build.build(spark, other_sql, PRACTICE, f1_build, "F2_X", NOW)
    except (lifecycle.SessionMismatch, sqlite3.Error) as error:  # rows are looked at first
        raised = error
    assert held_rows(other_sql) == rows
    assert whole_log(other_sql) == log
    assert isinstance(raised, lifecycle.SessionMismatch)


# ── the row written is the row that was asked for ──
@pytest.mark.parametrize(
    "number, status",
    [(9, "SUCCEEDED"), (1, "STARTED"), (5, "STARTED")],
    ids=["another-status", "another-build", "another-unused-number"],
)
def test_a_row_that_differs_from_what_was_asked_is_not_written(
    unbuilt, monkeypatch, number, status
):
    spark, run_sql, _ = unbuilt
    assert lifecycle.add_line(spark, run_sql, PRACTICE, line(1, "STARTED"))
    handed = line(number, status)
    values = [
        tuple(None if handed[n] is None else str(handed[n]) for n, _, _ in lifecycle.LOG_COLUMNS)
    ]
    real = spark.createDataFrame
    # The row handed to the database is made to differ from the line asked for: STARTED of build 9.
    monkeypatch.setattr(spark, "createDataFrame", lambda _, text: real(values, text))
    assert not lifecycle.add_line(spark, run_sql, PRACTICE, line(9, "STARTED"))
    rows = run_sql(f"SELECT `build`, `status` FROM {LOG}")
    assert [(r["build"], r["status"]) for r in rows] == [(1, "STARTED")]
