"""A stand-in for Databricks that RUNS the Silver statements in SQLite, to build and test on this
computer. It is NOT Databricks: it shows the program's own logic, never that real Spark or Delta
accept a statement. That is first seen in a real, separately approved run.

It extends the Bronze stand-in (aml_platform/bronze/local.py) with what Silver needs: the typing and
token functions (the very same Python functions the job registers in Databricks), temporary views,
and the date functions to_date and date_add. Numbers are stored as numbers and times as UTC text.

Rehearsal on a dataset made on this computer (copies it; the original is not touched):
    python -m aml_platform.silver.local --data local_data/normal_6000 --out local_data/silver_rehearsal
"""

import argparse
import inspect
import json
import re
import secrets
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from aml_platform.bronze.local import LocalSpark, StandInError, copy_as_volumes


def plain(value):
    """Input: what a function returned. Output: the same as a value SQLite stores and compares."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


class Functions:
    """The part of a Spark session's udf object that Silver uses."""

    def __init__(self, session):
        """Input: the stand-in session the functions are made for."""
        self.session = session

    def register(self, name: str, function, return_type: str) -> None:
        """Makes a Python function callable from SQL, as Spark does (the return type is not needed)."""
        arguments = [
            p for p in inspect.signature(function).parameters.values() if p.default is p.empty
        ]
        self.session.db.create_function(
            name, len(arguments), lambda *given: plain(function(*given)), deterministic=True
        )


class Settings:
    """The part of a Spark session's conf object that Silver uses."""

    def __init__(self):
        """Starts with nothing set."""
        self.values: dict[str, str] = {}

    def set(self, key: str, value: str) -> None:
        """Remembers a setting. The stand-in always works in UTC."""
        self.values[key] = value


class SilverSpark(LocalSpark):
    """The part of a Spark session that Bronze and Silver use."""

    def __init__(self, volumes: Path):
        """Input: the folder that plays /Volumes."""
        super().__init__(volumes)
        self.udf, self.conf = Functions(self), Settings()
        self.db.create_function("to_date", 1, self._to_date, deterministic=True)
        self.db.create_function("date_add", 2, self._date_add, deterministic=True)
        self.db.create_function("try_to_timestamp", 1, self._try_to_timestamp, deterministic=True)

    @staticmethod
    def _to_date(value):
        """Stands in for Spark's to_date of a UTC time written as text."""
        return None if value is None else str(value)[:10]

    @staticmethod
    def _try_to_timestamp(value):
        """Stands in for Spark's try_to_timestamp in a UTC session: text to a UTC time, or nothing."""
        if value is None:
            return None
        try:
            moment = datetime.fromisoformat(str(value))
        except ValueError:
            return None
        return plain(moment if moment.tzinfo else moment.replace(tzinfo=UTC))

    @staticmethod
    def _date_add(day, days):
        """Stands in for Spark's date_add."""
        if day is None:
            return None
        return (date.fromisoformat(str(day)) + timedelta(days=int(days))).isoformat()

    def _translate(self, statement: str) -> str:
        """Output: the statement as SQLite understands it. SQLite's CAST never fails, so try_cast is CAST."""
        return super()._translate(statement).replace("try_cast(", "CAST(")

    def _answer(self, statement: str) -> list[dict]:
        """Input: one statement. Output: its rows. Knows temporary views in addition to Bronze's set."""
        if found := re.fullmatch(r"CREATE OR REPLACE TEMP VIEW (\w+) AS (SELECT .*)", statement, re.DOTALL):
            self.db.execute(f'DROP VIEW IF EXISTS temp."{found[1]}"')
            self.db.execute(f'CREATE TEMP VIEW "{found[1]}" AS {self._translate(found[2])}')
            return []
        return super()._answer(statement)


def rehearse(data: Path, out: Path) -> dict:
    """Runs Bronze and Silver in the stand-in on a copy of a dataset, in the order of a real build.

    Bronze step 1, Silver, Bronze step 2, Silver again (adds only the new rows), Bronze's check, then
    Silver's value check.
    Output: step -> summary.
    """
    from aml_platform.bronze import job as bronze_job
    from aml_platform.bronze import launch as bronze_launch
    from aml_platform.silver import job as silver_job
    from aml_platform.silver import launch as silver_launch

    if out.exists():
        raise StandInError(f"{out} already exists. Choose a new folder.")
    volumes = out / "volumes"
    copy_as_volumes(data, volumes)
    session, done = SilverSpark(volumes), {}
    key = secrets.token_hex(16)  # made up for this rehearsal only, never saved
    plan = [
        ("bronze1", bronze_job, bronze_launch),
        ("silver_a", silver_job, silver_launch),
        ("bronze2", bronze_job, bronze_launch),
        ("silver_b", silver_job, silver_launch),
        ("verify", bronze_job, bronze_launch),
        ("silver_verify", silver_job, silver_launch),
    ]
    for name, job, launch in plan:
        step = "verify" if name == "silver_verify" else "silver" if name.startswith("silver") else name
        arguments = ["--step", step, "--volumes-root", str(volumes), "--code-version", "rehearsal"]
        if job is silver_job:
            summary = job.main(arguments, spark=session, key=key)
            done[name] = {**summary, "problems": launch.problems(step, summary, final=name == "silver_b")}
        else:
            summary = job.main(arguments, spark=session)
            done[name] = {**summary, "problems": launch.problems(step, summary)}
    (out / "rehearsal.json").write_text(json.dumps(done, indent=1, default=str), encoding="utf-8")
    return done


def main(argv: list[str] | None = None) -> int:
    """Runs the rehearsal. Output: 0 when no step has a problem, else 1."""
    options = argparse.ArgumentParser(prog="python -m aml_platform.silver.local")
    options.add_argument("--data", type=Path, required=True, help="a dataset made on this computer")
    options.add_argument("--out", type=Path, required=True, help="a new folder for the rehearsal")
    args = options.parse_args(argv)
    done = rehearse(args.data, args.out)
    for step, summary in done.items():
        sys.stdout.write(f"{step} (stand-in): problems: {summary['problems'] or 'none'}\n")
    return 0 if not any(s["problems"] for s in done.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
