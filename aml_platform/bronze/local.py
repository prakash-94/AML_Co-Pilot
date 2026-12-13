"""A stand-in for Databricks that RUNS the Bronze statements in SQLite, to build and test on this
computer. It is NOT Databricks: it shows the program's own logic, never that real Spark or Delta
accept a statement. That is first seen in a real, separately approved run.

What is really run: every SELECT and INSERT, including the status, fingerprint, repeat and link
logic. What is imitated: reading Parquet files, sha2, concat, concat_ws, to_json(struct(...)),
try_cast (values are kept as they are), CHECK rules (tested after each insert, undone when broken)
and the append-only setting (triggers refuse updates and deletes).

Rehearsal on a dataset made on this computer (copies it; the original is not touched):
    python -m aml_platform.bronze.local --data local_data/normal_6000 --out local_data/bronze_rehearsal
"""

import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import ClassVar

import pyarrow.parquet as pq

from aml_platform.bronze import STEPS
from aml_platform.cloud import DATASETS, MARKER, RETIRED_CATALOGS, VOLUMES

NAME = r"\b(aml_platform\w*)\.(\w+)\.(\w+)\b"


class StandInError(RuntimeError):
    """The stand-in was asked for something it does not know, or a rule of a table was broken."""


class Row(dict):
    """One result row, with the method Spark's rows have."""

    def asDict(self):
        """Output: the row as a dictionary."""
        return dict(self)


class Result:
    """The answer to a statement, with the method Spark's answers have."""

    def __init__(self, rows):
        """Input: dictionaries."""
        self.rows = [Row(r) for r in rows]

    def collect(self):
        """Output: the rows."""
        return self.rows


class Frame:
    """Rows handed to the session, as spark.createDataFrame returns them."""

    def __init__(self, session, rows, columns):
        """Input: the session, row tuples and column names."""
        self.session, self.rows, self.columns = session, rows, columns

    def createOrReplaceTempView(self, name):
        """Makes the rows readable under a name."""
        self.session.temporary(name, self.columns, self.rows)


def _text(value) -> str | None:
    """Output: a value as text, as every input column is; None stays None."""
    return None if value is None else str(value)


def append_only_triggers(full: str) -> dict[str, str]:
    """Output: trigger name -> the one definition that makes a table append-only here."""
    return {
        f"{full} no {change}": (
            f'CREATE TRIGGER "{full} no {change}" BEFORE {change} ON "{full}" '
            f"BEGIN SELECT RAISE(ABORT, 'this table is append-only'); END"
        )
        for change in ("UPDATE", "DELETE")
    }


class LocalSpark:
    """The part of a Spark session that Bronze uses."""

    version = "sqlite stand-in"
    # How a column type is stored. Numbers must be stored as numbers, or a rule such as amount > 0
    # would compare text with a number and always pass.
    KINDS: ClassVar[dict[str, str]] = {
        "BIGINT": "INTEGER",
        "INT": "INTEGER",
        "DOUBLE": "REAL",
        "DECIMAL": "NUMERIC",
        "BOOLEAN": "INTEGER",
    }

    def __init__(self, volumes: Path):
        """Input: the folder that plays /Volumes. The test catalog already exists, as in Databricks."""
        self.volumes = Path(volumes)
        ours = {dataset["catalog"]: MARKER for dataset in DATASETS.values()}
        self.catalogs = {"workspace": "", "system": "", **ours}
        self.catalogs.update({name: MARKER for name in RETIRED_CATALOGS})
        self.statements: list[str] = []
        self.columns: dict[str, list[tuple[str, str]]] = {}
        self.rules: dict[str, dict[str, str]] = {}
        self.schemas: set[str] = set()
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.db.create_function("sha2", 2, self._sha2, deterministic=True)
        # Spark's versions return nothing when any part is missing; not every SQLite has these.
        self.db.create_function("concat", -1, self._concat, deterministic=True)
        self.db.create_function("concat_ws", -1, self._concat_ws, deterministic=True)
        self.loaded = 0

    @staticmethod
    def _sha2(value, bits):
        """Stands in for Spark's sha2 with 256 bits. Output: the fingerprint as text."""
        assert bits == 256
        return None if value is None else hashlib.sha256(str(value).encode()).hexdigest()

    @staticmethod
    def _concat(*values):
        """Stands in for Spark's concat: nothing when any part is missing."""
        return None if any(v is None for v in values) else "".join(map(str, values))

    @staticmethod
    def _concat_ws(separator, *values):
        """Stands in for Spark's concat_ws: joins the parts that are present."""
        return separator.join(str(v) for v in values if v is not None)

    def temporary(self, name: str, columns: list[str], rows: list[tuple]) -> None:
        """Creates or replaces a temporary table of text columns."""
        listed = ", ".join(f'"{c}"' for c in columns)
        marks = ", ".join("?" for _ in columns)
        self.db.execute(f'DROP TABLE IF EXISTS temp."{name}"')
        self.db.execute(f'CREATE TEMP TABLE "{name}" ({listed})')
        self.db.executemany(f'INSERT INTO temp."{name}" VALUES ({marks})', rows)

    def createDataFrame(self, data, schema):
        """Input: row tuples and a 'name STRING, ...' schema. Output: a Frame."""
        return Frame(self, list(data), re.findall(r"`([^`]+)` STRING", schema))

    def _parquet(self, match) -> str:
        """Loads a Parquet file named in a statement into a temporary table. Output: its name."""
        table = pq.ParquetFile(match[1]).read()
        self.loaded += 1
        name = f"parquet_{self.loaded}"
        rows = [tuple(_text(v) for v in row.values()) for row in table.to_pylist()]
        self.temporary(name, table.column_names, rows)
        return f'"{name}"'

    def _translate(self, statement: str) -> str:
        """Output: the statement as SQLite understands it."""
        statement = re.sub(r"parquet\.`([^`]+)`", self._parquet, statement)
        statement = re.sub(r"try_cast\((`[^`]*`|'[^']*') AS [A-Z]+(?:\([0-9,]+\))?\)", r"\1", statement)
        statement = re.sub(
            r"to_json\(struct\(([^()]*)\)\)",
            lambda m: "json_object("
            + ", ".join(f"'{c.strip().split('.')[-1].strip('`')}', {c.strip()}" for c in m[1].split(","))
            + ")",
            statement,
        )
        return re.sub(NAME, r'"\1.\2.\3"', statement)

    def _run(self, statement: str) -> list[dict]:
        """Input: one statement. Output: its rows as dictionaries, from SQLite."""
        cursor = self.db.execute(self._translate(statement))
        names = [column[0] for column in cursor.description or []]
        return [dict(zip(names, row)) for row in cursor.fetchall()]

    def _create_table(self, found, statement: str) -> list[dict]:
        """Creates a table. Raises StandInError when it already exists."""
        full, body = found[1], found[2]
        if full in self.columns:
            raise StandInError(f"{full} already exists")
        listed = re.findall(r"`(\w+)` ([A-Z]+(?:\([0-9,]+\))?)( NOT NULL)?", body)
        columns = ", ".join(
            f'"{n}" {self.KINDS.get(k.split("(")[0], "TEXT")}{empty}' for n, k, empty in listed
        )
        self.db.execute(f'CREATE TABLE "{full}" ({columns})')
        self.columns[full], self.rules[full] = [(n, k) for n, k, _ in listed], {}
        if "'delta.appendOnly' = 'true'" in statement:
            for definition in append_only_triggers(full).values():
                self.db.execute(definition)
        return []

    def _insert(self, full: str, statement: str) -> list[dict]:
        """Runs an INSERT as one change: undone completely when a CHECK rule is broken."""
        self.db.execute("SAVEPOINT one_insert")
        try:
            self._run(statement)
            for name, rule in self.rules[full].items():
                broken = self.db.execute(
                    f'SELECT count(*) FROM "{full}" WHERE NOT coalesce(({rule}), 0)'
                ).fetchone()[0]
                if broken:
                    raise StandInError(f"{full}: CHECK rule {name} broken by {broken} rows")
        except Exception:
            self.db.execute("ROLLBACK TO one_insert")
            self.db.execute("RELEASE one_insert")
            raise
        self.db.execute("RELEASE one_insert")
        return []

    def _answer(self, statement: str) -> list[dict]:
        """Input: one statement. Output: its rows. Raises StandInError if unknown."""
        if statement == "SHOW CATALOGS":
            return [{"catalog": name} for name in self.catalogs]
        if found := re.fullmatch(r"DESCRIBE CATALOG EXTENDED (\S+)", statement):
            return [{"info_name": "Comment", "info_value": self.catalogs[found[1]]}]
        if found := re.fullmatch(r"CREATE SCHEMA IF NOT EXISTS (\S+)", statement):
            self.schemas.add(found[1])
            return []
        if found := re.fullmatch(r"CREATE VOLUME IF NOT EXISTS (\S+)", statement):
            self.volumes.joinpath(*found[1].split(".")).mkdir(parents=True, exist_ok=True)
            return []
        if found := re.fullmatch(r"SHOW TABLES IN (\S+)", statement):
            return [
                {"tableName": t.rsplit(".", 1)[1]}
                for t in self.columns
                if t.rsplit(".", 1)[0] == found[1]
            ]
        if found := re.match(r"CREATE TABLE (\S+) \((.*)\) USING DELTA", statement):
            return self._create_table(found, statement)
        if found := re.fullmatch(r"SHOW TBLPROPERTIES (\S+)", statement):
            full = found[1]
            shown = [
                {"key": f"delta.constraints.{name}", "value": rule}
                for name, rule in self.rules[full].items()
            ]
            # Here the append-only setting is two triggers. Only their exact definitions on this
            # table count: another trigger of the same name may let an edit through.
            held = dict(
                self.db.execute(
                    "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND tbl_name = ?",
                    (full,),
                )
            )
            if all(held.get(name) == sql for name, sql in append_only_triggers(full).items()):
                shown.append({"key": "delta.appendOnly", "value": "true"})
            return shown
        if found := re.fullmatch(r"ALTER TABLE (\S+) ADD CONSTRAINT (\S+) CHECK \((.*)\)", statement):
            self.rules[found[1]][found[2]] = found[3]
            return []
        if found := re.fullmatch(r"ALTER TABLE (\S+) ADD COLUMNS \((.*)\)", statement):
            for name, kind in re.findall(r"`(\w+)` ([A-Z]+(?:\([0-9,]+\))?)", found[2]):
                self.db.execute(f'ALTER TABLE "{found[1]}" ADD COLUMN "{name}" {self.KINDS.get(kind.split("(")[0], "TEXT")}')
                self.columns[found[1]].append((name, kind))
            return []
        if found := re.fullmatch(r"ALTER TABLE (\S+) DROP COLUMNS \((.*)\)", statement):
            gone = re.findall(r"`(\w+)`", found[2])
            # SQLite checks every view before it removes a column, and a working view left over from a
            # build may no longer read. They are temporary and made again at each use.
            for (view,) in self.db.execute("SELECT name FROM sqlite_temp_master WHERE type = 'view'").fetchall():
                self.db.execute(f'DROP VIEW temp."{view}"')
            for name in gone:
                self.db.execute(f'ALTER TABLE "{found[1]}" DROP COLUMN "{name}"')
            self.columns[found[1]] = [c for c in self.columns[found[1]] if c[0] not in gone]
            return []
        if found := re.fullmatch(r"DROP TABLE IF EXISTS (\S+)", statement):
            if found[1] in self.columns:
                self.db.execute(f'DROP TABLE "{found[1]}"')
                del self.columns[found[1]]
                self.rules.pop(found[1], None)
            return []
        if found := re.fullmatch(r"DESCRIBE TABLE (\S+)", statement):
            return [{"col_name": n, "data_type": k.lower()} for n, k in self.columns[found[1]]]
        if found := re.match(r"INSERT INTO (\S+) ", statement):
            return self._insert(found[1], statement)
        if statement.startswith(("SELECT ", "UPDATE ")):
            return self._run(statement)
        raise StandInError(f"unexpected statement: {statement[:200]}")

    def sql(self, statement: str) -> Result:
        """Input: one statement. Output: its answer. Unknown statements raise StandInError."""
        self.statements.append(statement)
        return Result(self._answer(statement))


def copy_as_volumes(data: Path, volumes: Path) -> None:
    """Copies a dataset folder into the places a Databricks dataset has. The original is not touched."""
    base = volumes / DATASETS["normal"]["catalog"]
    shutil.copytree(data / "landing", base / "landing" / VOLUMES["landing"])
    shutil.copytree(
        data, base / "eval" / VOLUMES["eval"], ignore=shutil.ignore_patterns("landing", "reports")
    )


def rehearse(data: Path, out: Path) -> dict:
    """Runs both Bronze steps in the stand-in on a copy of a dataset. Output: step -> summary."""
    from aml_platform.bronze import job, launch

    if out.exists():
        raise StandInError(f"{out} already exists. Choose a new folder.")
    volumes = out / "volumes"
    copy_as_volumes(data, volumes)
    session, done = LocalSpark(volumes), {}
    for step in STEPS:
        summary = job.main(
            ["--step", step, "--volumes-root", str(volumes), "--code-version", "rehearsal"],
            spark=session,
        )
        done[step] = {**summary, "problems": launch.problems(step, summary)}
    (out / "rehearsal.json").write_text(json.dumps(done, indent=1), encoding="utf-8")
    return done


def main(argv: list[str] | None = None) -> int:
    """Runs the rehearsal. Output: 0 when both steps have no problem, else 1."""
    options = argparse.ArgumentParser(prog="python -m aml_platform.bronze.local")
    options.add_argument("--data", type=Path, required=True, help="a dataset made on this computer")
    options.add_argument("--out", type=Path, required=True, help="a new folder for the rehearsal")
    args = options.parse_args(argv)
    done = rehearse(args.data, args.out)
    for step, summary in done.items():
        sys.stdout.write(f"{step} (stand-in): problems: {summary['problems'] or 'none'}\n")
    return 0 if not any(s["problems"] for s in done.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
