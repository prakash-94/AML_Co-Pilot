"""Loads the released input files into the Bronze tables (D-091).

For each feed, one INSERT adds the released files that are not in its table yet. One INSERT is one
Delta change: either all its rows arrive or none do, so running again after a stop finishes the job
without repeating anything. Only ONE load may run at a time: two at once could both see a file as
missing and load it twice (the checks would then report it).

Each file is verified before loading. A file that fails is not loaded and is recorded; a load with
any such file never reports success (D-006). The loader reads the input area and the release lists
only.
"""

import hashlib
import json
import re
import uuid
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from aml_platform.bronze import (
    DEFAULT_SOURCE_SYSTEM,
    MISSING_REQUIRED,
    OK,
    SCHEMA_MISMATCH,
    SOURCE_SYSTEMS,
    Places,
    audit,
    contract,
    release,
    tables,
)
from aml_platform.generator.writer import sha256_file

PIPELINE = "bronze_ingestion"
SAFE_COLUMN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Fixed wording: a library's own error text can carry addresses or file contents.
REASONS = {
    "MISSING_FILE": "the released file is not there",
    "SIZE_MISMATCH": "the file's size differs from the release list",
    "CHECKSUM_MISMATCH": "the file's contents differ from the release list",
    "UNREADABLE": "the file cannot be read as Parquet",
    "ROW_COUNT_MISMATCH": "the file's row count differs from the release list",
    "UNSAFE_COLUMN_NAME": "a column name is unsafe or repeats another",
    "NOT_TEXT_COLUMN": "a column is not text, so its raw values cannot be kept as sent",
    "LOAD_FAILED": "the load statement failed",
    "LOADED_COUNT_MISMATCH": "the table did not receive the expected number of rows",
}


class LoadError(RuntimeError):
    """Nothing can be loaded."""


def verify_file(entry: dict, files: Path) -> tuple[list[str] | None, str | None]:
    """Input: a release entry and the input folder. Output: (the file's columns, None) when it may be
    loaded, or (None, the kind of problem)."""
    path = files / entry["path"]
    if not path.is_file():
        return None, "MISSING_FILE"
    if path.stat().st_size != entry["bytes"]:
        return None, "SIZE_MISMATCH"
    if sha256_file(path) != entry["sha256"]:
        return None, "CHECKSUM_MISMATCH"
    try:
        found = pq.ParquetFile(path)
        schema, rows = found.schema_arrow, found.metadata.num_rows
    except (pa.ArrowException, OSError, ValueError):
        return None, "UNREADABLE"
    if rows != entry["rows"]:
        return None, "ROW_COUNT_MISMATCH"
    # Names come from a file and go into SQL. Spark ignores capitals, so those count as repeats.
    names = schema.names
    expected = {c.lower(): c for c in contract.feeds(entry.get("data_model", "DM1"))[entry["feed"]]}
    if (
        not all(SAFE_COLUMN.fullmatch(n) for n in names)
        or len({n.lower() for n in names}) != len(names)
        or any(n.lower() in expected and expected[n.lower()] != n for n in names)
    ):
        return None, "UNSAFE_COLUMN_NAME"
    if any(not (pa.types.is_string(f.type) or pa.types.is_large_string(f.type)) for f in schema):
        return None, "NOT_TEXT_COLUMN"
    return names, None


def hash_expression(columns: list[tuple[str, str]]) -> str:
    """Input: (column name, SQL for its value) pairs. Output: SQL for the row's fingerprint.

    Each value is written with its length, so no two different rows can produce the same text, and an
    empty value stays different from a missing one.
    """
    pieces = ", ".join(
        f"CASE WHEN {value} IS NULL THEN '{name}=-' "
        f"ELSE concat('{name}=', length({value}), ':', {value}) END"
        for name, value in columns
    )
    return f"sha2(concat_ws('|', {pieces}), 256)"


def file_select(entry: dict, columns: list[str], files: Path, batch_id: str, loaded_at: str) -> str:
    """Input: a verified release entry and its file's columns. Output: the SELECT giving its Bronze rows."""
    feed, data_model = entry["feed"], entry.get("data_model", "DM1")
    expected = contract.feeds(data_model)[feed]
    extra = [c for c in columns if c not in expected]
    missing = [c for c in expected if c not in columns]
    values = [(c, "CAST(NULL AS STRING)" if c in missing else f"`{c}`") for c in expected]
    if missing or extra:
        status = f"'{SCHEMA_MISMATCH}'"
    else:
        empty = " OR ".join(
            f"(`{c}` IS NULL OR trim(`{c}`) = '')" for c in contract.required(data_model)[feed]
        )
        status = f"CASE WHEN {empty} THEN '{MISSING_REQUIRED}' ELSE '{OK}' END" if empty else f"'{OK}'"
    rescued = (
        f"to_json(struct({', '.join(f'`{c}`' for c in extra)}))" if extra else "CAST(NULL AS STRING)"
    )
    chosen = [f"{value} AS `{name}`" for name, value in values]
    chosen += [
        f"'{batch_id}' AS `batch_id`",
        f"'{SOURCE_SYSTEMS.get(feed, DEFAULT_SOURCE_SYSTEM)}' AS `source_system`",
        f"'{entry['path']}' AS `source_file`",
        f"try_cast('{loaded_at}' AS TIMESTAMP) AS `ingestion_timestamp`",
        f"{status} AS `ingestion_status`",
        f"{hash_expression([*values, *((c, f'`{c}`') for c in extra)])} AS `record_hash`",
        f"{rescued} AS `rescued_data`",
    ]
    return f"SELECT {', '.join(chosen)} FROM parquet.`{(files / entry['path']).as_posix()}`"


def insert_statement(table: str, feed: str, selects: list[str], data_model: str = "DM1") -> str:
    """Input: a table, its feed, one SELECT per file and the data model. Output: the one statement that loads them."""
    names = [c[0] for c in tables.bronze_table(feed, data_model)[0]]
    listed = ", ".join(f"`{n}`" for n in names)
    return f"INSERT INTO {table} ({listed}) " + " UNION ALL ".join(selects)


def states(run_sql, places: Places, feeds: tuple) -> dict[str, dict]:
    """Output: feed -> {(source file, batch id): (rows, source system, load time)} now in its table.

    One question for all the tables: each question to Databricks takes time, however small.
    """
    parts = [
        f"SELECT '{feed}' AS feed, source_file, batch_id, count(*) AS n, "
        f"min(source_system) AS origin, min(ingestion_timestamp) AS loaded_at "
        f"FROM {places.table(feed)} GROUP BY source_file, batch_id"
        for feed in feeds
    ]
    found = {feed: {} for feed in feeds}
    for r in run_sql(" UNION ALL ".join(parts)):
        found[r["feed"]][(r["source_file"], r["batch_id"])] = (
            int(r["n"]),
            r["origin"],
            audit._as_text(r["loaded_at"]),
        )
    return found


class Load:
    """One run of the loader."""

    def __init__(self, spark, run_sql, places: Places, files: Path, releases: Path, log):
        """Input: the session, a SQL runner, where to write, the input and release folders, a logger."""
        self.spark, self.run_sql, self.places = spark, run_sql, places
        self.files, self.releases, self.log = files, releases, log
        self.run_id = "BRZ_" + uuid.uuid4().hex[:16].upper()
        self.refused, self.loaded_files, self.batches, self.recovered = [], [], [], 0
        self.rows_received = self.rows_loaded = 0
        # Records are kept here and written once at the end, even when the load fails part way.
        # If the whole program stops, the next load rebuilds the batch records from the tables.
        self.records = {"ingest_error": [], "ingest_batch": []}
        self.events = []

    def record(self, name: str, rows: list[dict]) -> None:
        """Adds rows to a record table."""
        tables.record(self.spark, self.run_sql, self.places, name, rows)

    def event(self, kind: str, **details) -> None:
        """Remembers one audit event of this run."""
        self.events.append((kind, {"run_id": self.run_id, **details}))

    def flush(self) -> None:
        """Writes the remembered records and audit events, and forgets them."""
        for name, rows in self.records.items():
            self.record(name, rows)
            rows.clear()
        audit.append(self.spark, self.run_sql, self.places, self.events)
        self.events.clear()

    def batch_record(self, feed: str, batch_id: str, source: str, **facts) -> None:
        """Remembers one monitoring.ingest_batch row. Bronze sets nothing aside: quarantined is 0."""
        self.records["ingest_batch"].append(
            {
                "batch_id": batch_id,
                "feed_name": feed,
                "source_system": source,
                "source_uri": (self.files / feed).as_posix(),
                "rows_quarantined": 0,
                **facts,
            }
        )

    def recover_records(self, feed: str, state: dict, known: set[str]) -> None:
        """Writes the record of a batch whose rows arrived but whose record did not (a stop between
        the two). The rows are complete, because one INSERT is all or nothing."""
        lost = {}
        for (_, batch_id), (rows, origin, loaded_at) in state.items():
            if batch_id not in known:
                total = lost.get(batch_id, (0, origin, loaded_at))[0]
                lost[batch_id] = (total + rows, origin, loaded_at)
        for batch_id, (rows, origin, loaded_at) in sorted(lost.items()):
            self.batch_record(
                feed,
                batch_id,
                origin,
                rows_received=rows,
                rows_loaded=rows,
                started_at=loaded_at,
                finished_at=loaded_at,
                batch_status="SUCCEEDED",
            )
            self.event("BATCH_RECORD_RECOVERED", feed=feed, batch_id=batch_id, rows=rows)
            self.recovered += 1

    def feed(self, feed: str, good: list, bad: list, known: set[str], state: dict) -> None:
        """Loads one feed's new files. state is what its table held before this load."""
        table = self.places.table(feed)
        self.recover_records(feed, state, known)
        present = {source for source, _ in state}
        # A file with no rows leaves no trace in the table, so it would look new for ever. It has
        # been verified like every other file, and there is nothing of it to load.
        new = [(e, columns) for e, columns in good if e["rows"] and e["path"] not in present]
        if not new and not bad:
            return
        batch_id, started = "BAT_" + uuid.uuid4().hex[:16].upper(), audit.now()
        expected = sum(entry["rows"] for entry, _ in new)
        received = expected + sum(entry["rows"] for entry, _ in bad)
        problems, loaded = [(entry["path"], kind) for entry, kind in bad], 0
        if new:
            selects = [
                file_select(entry, columns, self.files, batch_id, started) for entry, columns in new
            ]
            try:
                self.run_sql(insert_statement(table, feed, selects, self.places.data_model))
            except Exception as error:  # noqa: BLE001 - any Spark error: record it, never hide it
                self.log(f"{feed}: the load statement failed ({type(error).__name__})")
                problems += [(entry["path"], "LOAD_FAILED") for entry, _ in new]
            else:
                found = self.run_sql(
                    f"SELECT count(*) AS n FROM {table} WHERE batch_id = '{batch_id}'"
                )
                loaded = int(found[0]["n"])
                if loaded != expected:
                    problems.append((f"{feed}/", "LOADED_COUNT_MISMATCH"))
                self.loaded_files += [entry["path"] for entry, _ in new]
        finished = audit.now()
        self.records["ingest_error"] += [
            {
                "batch_id": batch_id,
                "feed_name": feed,
                "source_file": source,
                "error_type": kind,
                "message": REASONS[kind],
                "occurred_at": finished,
            }
            for source, kind in problems
        ]
        self.batch_record(
            feed,
            batch_id,
            SOURCE_SYSTEMS.get(feed, DEFAULT_SOURCE_SYSTEM),
            rows_received=received,
            rows_loaded=loaded,
            started_at=started,
            finished_at=finished,
            batch_status="FAILED" if problems else "SUCCEEDED",
        )
        self.event(
            "FEED_REFUSED_FILES" if problems else "FEED_LOADED",
            feed=feed,
            batch_id=batch_id,
            files=len(new),
            rows_loaded=loaded,
            problems=[f"{source}: {kind}" for source, kind in problems],
        )
        self.refused += [{"source_file": s, "error_type": k} for s, k in problems]
        self.batches.append(batch_id)
        self.rows_received += received
        self.rows_loaded += loaded
        self.log(f"{feed}: {len(new)} new files, {loaded} rows loaded, {len(problems)} problems")


def unreleased(files: Path, released: set[str]) -> int:
    """Output: input data files that are present but in no release, so they were left alone."""
    return sum(
        p.relative_to(files).as_posix() not in released for p in files.glob("*/batch=*/*.parquet")
    )


def load(
    spark,
    run_sql,
    places: Places,
    files: Path,
    releases: Path,
    code_version: str = "unknown",
    log=lambda message: None,
    feeds: tuple | None = None,
) -> dict:
    """Loads every released file that is not in Bronze yet.

    Input: the session, a SQL runner, the places, the input and release folders and optionally which
    feeds have tables here (default: all; a released file of another feed is an error). Output: a summary
    whose status is SUCCEEDED, PARTIAL (some files or tables failed) or FAILED (nothing loaded and
    something failed). Raises release.ReleaseError for an unusable release list and LoadError when
    nothing has been released.
    """
    entries = release.read_releases(releases, places.data_model)
    if not entries:
        raise LoadError("nothing has been released, so there is nothing to load. This is not a success.")
    feeds = tuple(feeds or contract.feeds(places.data_model))
    outside = sorted({entry["feed"] for entry in entries} - set(feeds))
    if outside:
        raise LoadError(f"released files belong to feeds with no table here: {', '.join(outside)}")
    run = Load(spark, run_sql, places, files, releases, log)
    started, status = audit.now(), "FAILED"
    config = hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()[:16]
    try:
        # Written at once, so that even a load that stops dead leaves a sign it was tried.
        run.event("LOAD_STARTED", released_files=len(entries))
        run.flush()
        good, bad = {}, {}
        for entry in entries:
            columns, problem = verify_file(entry, files)
            if problem:
                bad.setdefault(entry["feed"], []).append((entry, problem))
            else:
                good.setdefault(entry["feed"], []).append((entry, columns))
        found = run_sql(f"SELECT batch_id FROM {places.record('ingest_batch')}")
        known = {row["batch_id"] for row in found}
        held = states(run_sql, places, feeds)
        for feed in feeds:
            run.feed(feed, good.get(feed, []), bad.get(feed, []), known, held[feed])
        status = "SUCCEEDED" if not run.refused else "PARTIAL" if run.rows_loaded else "FAILED"
        run.event("LOAD_FINISHED", status=status, rows_loaded=run.rows_loaded)
    finally:
        try:
            run.flush()
        except BaseException:
            status = "FAILED"  # a load whose records are missing is not a success
            raise
        finally:
            run.record(
                "pipeline_run",
                [
                    {
                        "run_id": run.run_id,
                        "pipeline_name": PIPELINE,
                        "layer": "BRONZE",
                        "code_version": code_version,
                        "config_hash": config,
                        "started_at": started,
                        "finished_at": audit.now(),
                        "run_status": status,
                        "rows_in": run.rows_received,
                        "rows_out": run.rows_loaded,
                    }
                ],
            )
    return {
        "run_id": run.run_id,
        "status": status,
        "released_files": len(entries),
        "new_files": len(run.loaded_files),
        "rows_loaded": run.rows_loaded,
        "batches": len(run.batches),
        "recovered_batch_records": run.recovered,
        "refused": sorted(run.refused, key=lambda r: r["source_file"]),
        "unreleased_files": unreleased(files, {entry["path"] for entry in entries}),
    }
