"""The life of an F2 build (stage 6C-4 step S3): the writer guard, the build log's lines, which
build may be read, and rolling a build back.

A build goes STARTED, then SUCCEEDED, and may be ROLLED_BACK at any point after it started.
ROLLED_BACK is final: that number is never resumed, marked succeeded or selected again. Nothing here
changes or deletes a feature row.

Two selections are kept apart. `serving_build` is for using the values: it takes only a build made
from today's Silver data (as far as its fingerprint can tell) by today's F1 and F2 code.
`proof_build` is for proving what was stored earlier, whatever code made it, and says how it differs
from today.

Limits. The writer guard holds within one Python process, per database connection: it does not stop
another process, hand-written SQL or a migration. The stand-in gives every process its own database;
a store that processes share is refused, not protected. The input fingerprint sees only each Silver
table's row count and latest load time.
"""

import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass

from aml_platform import migrations
from aml_platform.bronze.local import LocalSpark
from aml_platform.gold import Places, load
from aml_platform.gold.f2 import FEATURE_SET_VERSION, schema
from aml_platform.migrations import MigrationError

STARTED, SUCCEEDED, ROLLED_BACK = "STARTED", "SUCCEEDED", "ROLLED_BACK"
# The log as migration M003 makes it. Logs made before M003 have no note column, so nothing that
# only reads a log may ask for it.
LOG_COLUMNS = (*schema.LOG_COLUMNS, ("note", "STRING", True))
READ_COLUMNS = ("build", "f1_build", "fingerprint", "feature_set_version", "status")
SERVING, PROOF = "current for serving", "historical proof"
ROLLED, ALREADY = "rolled_back", "already_rolled_back"

_MUTEX = threading.Lock()
# id of every database connection that has a writer now -> the token of that writer
_BUSY: dict[int, object] = {}


class WriterBusy(RuntimeError):
    """Another writer of this process holds the database."""


class UnsupportedStore(RuntimeError):
    """The session is not the local stand-in, where one writer can be guaranteed."""


class SessionMismatch(RuntimeError):
    """The SQL runner does not run in the session that rows are handed to."""


class LogRefused(RuntimeError):
    """The build log does not allow this line for this build now."""


class InconsistentLog(RuntimeError):
    """One build number is logged with two F1 builds or two fingerprints."""


class InputChanged(RuntimeError):
    """Silver no longer has the fingerprint the F1 build was made from."""


class UnknownBuild(ValueError):
    """No F2 build has this number."""


class NoServingBuild(ValueError):
    """No build of this F1 build may be used as current."""


class NoProofBuild(ValueError):
    """No build of this F1 build succeeded and is still in force."""


@dataclass(frozen=True)
class BuildState:
    """What the log says about one build number."""

    number: int
    f1_build: int
    fingerprint: str
    feature_set_version: str
    status: str


@dataclass(frozen=True)
class BuildIdentity:
    """Exactly what a reader used: to be recorded with anything it works out."""

    purpose: str
    f1_build: int
    f1_fingerprint: str
    f2_build: int
    f2_fingerprint: str
    feature_set_version: str
    input_matches: bool
    f1_code_current: bool
    f2_code_current: bool
    feature_set_current: bool


@contextmanager
def writer(spark):
    """Holds the one writer's place for this session's database while the block runs. Input: the
    session. Raises UnsupportedStore for anything but the stand-in, WriterBusy when the database
    already has a writer (the second writer is refused, not queued).

    An interrupt or error while the place is taken, held or given back leaves the database free. Not
    covered: a second interrupt that also stops the second attempt to give the place back.
    """
    if not isinstance(spark, LocalSpark):
        raise UnsupportedStore("F2 is built and rolled back only on the local stand-in")
    key = id(spark.db)  # two session objects may share one database
    mine = object()  # only the writer that took the place may give it back
    # The place is taken inside the try block, so that no interrupt after it can skip the release.
    try:
        with _MUTEX:
            if _BUSY.setdefault(key, mine) is not mine:
                raise WriterBusy("another F2 build or rollback is writing to this database")
        yield
    finally:
        try:
            _release(key, mine)
        finally:
            _release(key, mine)  # again, should an interrupt have stopped the first attempt


def _release(key: int, mine: object) -> None:
    """Gives the place back if this writer's token holds it."""
    with _MUTEX:
        if _BUSY.get(key) is mine:
            del _BUSY[key]


def require_same_session(spark, run_sql) -> None:
    """Raises SessionMismatch unless `run_sql` can read a temporary view that `spark` has just made
    under a name of its own. It is called before anything is written: rows are handed to `spark` and
    inserted through `run_sql`, so two sessions would insert whatever the second one still held. It
    reads and writes no table of the database. A runner that sent different statements to different
    sessions would not be found out.
    """
    view = f"f2_session_check_{uuid.uuid4().hex}"
    spark.createDataFrame([(view,)], "`mark` STRING").createOrReplaceTempView(view)
    try:
        found = run_sql(f"SELECT `mark` FROM {view}")
    except sqlite3.Error as error:
        found, cause = [], error
    else:
        cause = None
    if [row["mark"] for row in found] != [view]:
        raise SessionMismatch(
            "the SQL runner belongs to another session than the one given: nothing was written"
        ) from cause


def require_registry(run_sql, places: Places, upto: str = "M004") -> None:
    """Raises MigrationError unless the migration registry shows `upto` applied. F2 makes no table of
    its own (stage 6C-4 step S3): its tables and columns come from the registry, so that nothing made
    before it, and no table of another origin, is ever taken over. Building and serving need M004
    (the peer columns); the build log alone needs only M003.
    """
    found = migrations.status(run_sql, places).get(upto)
    if not found or found["event"] != "APPLIED":
        raise MigrationError(
            f"the F2 tables are not in place: apply the migrations, up to {upto}, before building F2"
        )


def states(run_sql, places: Places) -> dict[int, BuildState]:
    """Output: build number -> its state, for every number the log holds. The state comes from which
    lines there are, not from their times; a ROLLED_BACK line outweighs the others. Raises
    InconsistentLog.
    """
    listed = ", ".join(f"`{name}`" for name in READ_COLUMNS)
    rows = run_sql(f"SELECT {listed} FROM {places.table(schema.LOG_NAME)}")
    order = (STARTED, SUCCEEDED, ROLLED_BACK)
    found: dict[int, BuildState] = {}
    for row in rows:
        state = BuildState(
            int(row["build"]),
            int(row["f1_build"]),
            row["fingerprint"],
            row["feature_set_version"],
            row["status"],
        )
        held = found.get(state.number)
        if held is None:
            found[state.number] = state
            continue
        if (held.f1_build, held.fingerprint) != (state.f1_build, state.fingerprint):
            raise InconsistentLog(f"F2 build {state.number} is logged as two different builds")
        if order.index(state.status) > order.index(held.status):
            found[state.number] = state
    return found


def next_number(found: dict[int, BuildState]) -> int:
    """Output: the number after every one ever logged, so that none is handed out twice."""
    return max(found, default=0) + 1


def add_line(spark, run_sql, places: Places, line: dict) -> bool:
    """Adds one log line, only if the build's earlier lines allow it: STARTED for a new number,
    SUCCEEDED for a started build that neither succeeded nor was rolled back, ROLLED_BACK once for a
    logged build. The condition and the write are one statement over the same row, which is written
    only if it also carries the status and build number asked for. Output: whether it was added.

    Each call hands its row over in a temporary view of its own, so a runner of another session
    finds no view and writes nothing, rather than a row left behind by an earlier call.
    """
    full = places.table(schema.LOG_NAME)
    view = f"incoming_f2_log_{uuid.uuid4().hex}"
    held = f"SELECT 1 FROM {full} r WHERE r.`build` = try_cast(i.`build` AS INT)"
    allowed = {
        STARTED: f"NOT EXISTS ({held})",
        SUCCEEDED: f"EXISTS ({held} AND r.`status` = '{STARTED}') AND NOT EXISTS ({held} "
        f"AND r.`status` IN ('{SUCCEEDED}', '{ROLLED_BACK}'))",
        ROLLED_BACK: f"EXISTS ({held}) AND NOT EXISTS ({held} AND r.`status` = '{ROLLED_BACK}')",
    }[line["status"]]
    names = [column[0] for column in LOG_COLUMNS]
    # Values travel as data, never inside the command text: a rollback reason is free text.
    values = [tuple(None if line.get(n) is None else str(line[n]) for n in names)]
    text = ", ".join(f"`{n}` STRING" for n in names)
    spark.createDataFrame(values, text).createOrReplaceTempView(view)
    typed = ", ".join(
        f"`{n}`" if kind == "STRING" else f"try_cast(`{n}` AS {kind}) AS `{n}`"
        for n, kind, _ in LOG_COLUMNS
    )
    listed = ", ".join(f"`{n}`" for n in names)
    lines = f"SELECT count(*) AS n FROM {full}"
    before = int(run_sql(lines)[0]["n"])
    # The rules checked are those of the status and build asked for, so the row must carry both.
    asked = f"i.`status` = '{line['status']}' AND try_cast(i.`build` AS INT) = {int(line['build'])}"
    run_sql(
        f"INSERT INTO {full} ({listed}) SELECT {typed} FROM {view} i WHERE {asked} AND {allowed}"
    )
    return int(run_sql(lines)[0]["n"]) > before


def roll_back(spark, run_sql, places: Places, number: int, reason: str, now: str) -> str:
    """Withdraws one build for good by adding a ROLLED_BACK line; no row of any table is changed or
    removed. Input: the build number and why. Output: ROLLED, or ALREADY when it was withdrawn
    before (nothing is written then). Raises ValueError for a blank reason, UnknownBuild,
    MigrationError unless M003 is applied, SessionMismatch, WriterBusy, UnsupportedStore and
    LogRefused.
    """
    if not reason or not reason.strip():
        raise ValueError("a rollback needs a reason")
    with writer(spark):
        require_same_session(spark, run_sql)
        require_registry(run_sql, places, "M003")
        state = states(run_sql, places).get(int(number))
        if state is None:
            raise UnknownBuild(f"there is no F2 build {number}")
        if state.status == ROLLED_BACK:
            return ALREADY
        line = {
            "build": state.number,
            "f1_build": state.f1_build,
            "fingerprint": state.fingerprint,
            "feature_set_version": state.feature_set_version,
            "status": ROLLED_BACK,
            "at": now,
            "note": f"rolled back: {reason.strip()}",
        }
        if not add_line(spark, run_sql, places, line):
            raise LogRefused(f"the log did not take the rollback of F2 build {number}")
        return ROLLED


def f1_fingerprint(run_sql, places: Places, f1_build: int) -> str:
    """Output: the fingerprint a finished F1 build was logged with. Raises ValueError when the
    build has not succeeded.
    """
    found = run_sql(
        f"SELECT `fingerprint` FROM {places.table('build_log')} "
        f"WHERE `build` = {int(f1_build)} AND `status` = '{SUCCEEDED}'"
    )
    if not found:
        raise ValueError(f"F1 build {f1_build} has not succeeded; F2 follows only a finished build")
    return found[0]["fingerprint"]


def input_matches(run_sql, places: Places, fingerprint: str) -> bool:
    """Input: an F1 build's fingerprint. Output: whether Silver still has its input part. A change
    that keeps every table's row count and latest load time is not seen.
    """
    return load.input_fingerprint(run_sql, places) == fingerprint.split("-")[0]


def _succeeded(run_sql, places: Places, f1_build: int, purpose: str) -> list[BuildIdentity]:
    """Output: every build of one F1 build that succeeded and is not withdrawn, highest number
    first, each with how it differs from today.
    """
    # Imported here because the build module imports this one.
    from aml_platform.gold.f2 import build

    f1 = f1_fingerprint(run_sql, places, f1_build)
    found = states(run_sql, places)
    matches = input_matches(run_sql, places, f1)
    f1_current = f1.split("-")[-1] == load.code_fingerprint()
    f2_code = build.code_fingerprint()
    return [
        BuildIdentity(
            purpose=purpose,
            f1_build=state.f1_build,
            f1_fingerprint=f1,
            f2_build=state.number,
            f2_fingerprint=state.fingerprint,
            feature_set_version=state.feature_set_version,
            input_matches=matches,
            f1_code_current=f1_current,
            f2_code_current=state.fingerprint.rsplit("-", 1)[-1] == f2_code,
            feature_set_current=state.feature_set_version == FEATURE_SET_VERSION,
        )
        for _, state in sorted(found.items(), reverse=True)
        if state.status == SUCCEEDED
        and state.f1_build == int(f1_build)
        and state.fingerprint.startswith(f"{f1}-")
    ]


def serving_build(run_sql, places: Places, f1_build: int) -> BuildIdentity:
    """Output: the highest build of one F1 build whose values may be used now: succeeded, not
    withdrawn, and made from today's input fingerprint by today's F1 and F2 code. The choice holds
    at the moment it is made: a later rollback stops the next choice, not a reader that has already
    chosen. Raises MigrationError unless M004 is applied, ValueError when the F1 build has not
    succeeded, NoServingBuild.
    """
    require_registry(run_sql, places)
    found = _succeeded(run_sql, places, f1_build, SERVING)
    for one in found:
        wanted = (one.input_matches, one.f1_code_current, one.f2_code_current)
        if all(wanted) and one.feature_set_current:
            return one
    why = "none succeeded and is in force"
    if found:
        newest = found[0]
        behind = [
            words
            for words, fine in (
                ("Silver changed since its F1 build", newest.input_matches),
                ("older F1 code", newest.f1_code_current),
                ("older F2 code", newest.f2_code_current),
                ("older feature set", newest.feature_set_current),
            )
            if not fine
        ]
        why = f"build {newest.f2_build} has " + ", ".join(behind)
    raise NoServingBuild(f"no F2 build of F1 build {f1_build} may be used: {why}")


def proof_build(run_sql, places: Places, f1_build: int) -> BuildIdentity:
    """Output: the highest build of one F1 build that succeeded and is not withdrawn, whatever code
    made it, labelled as a historical proof with how it differs from today. It only reads, and it
    works on results saved before M003. Raises ValueError when the F1 build has not succeeded,
    NoProofBuild.
    """
    found = _succeeded(run_sql, places, f1_build, PROOF)
    if not found:
        raise NoProofBuild(f"no F2 build of F1 build {f1_build} succeeded and is in force")
    return found[0]
