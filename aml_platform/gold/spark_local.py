"""Runs Gold's statements on REAL Spark on this computer, without Delta tables.

Tables are kept as in-memory temporary views and an INSERT rebuilds the view, so this is only for
small data (the practice world and tests). What it shows that the SQLite stand-in cannot: whether
Spark itself accepts every statement, with its strict rules (ANSI mode), as Databricks would.
It does not show Delta behaviour, permissions or speed. Needs the separate environment with
pyspark (local_data/spark_env) and Java 17.

    local_data/spark_env/Scripts/python.exe -m aml_platform.gold.spark_local
"""

import json
import os
import re
import sys

from aml_platform.cloud import DATASETS, MARKER

NAME = r"\b(aml_platform\w*)\.(\w+)\.(\w+)\b"


class Row(dict):
    """A result row with the method the platform uses."""

    def asDict(self):
        """Output: the row as a dictionary."""
        return dict(self)


class Answer:
    """The answer to a statement, with the method the platform uses."""

    def __init__(self, rows):
        """Input: dictionaries."""
        self.rows = [Row(r) for r in rows]

    def collect(self):
        """Output: the rows."""
        return self.rows


def _assigned(added, field):
    """Input: the rows being added and a table column. Output: that column converted as an INSERT would.

    Strict (ANSI) inserts convert between numbers but never turn text into a number, date or yes/no.
    Raises TypeError for such a conversion.
    """
    found = added.schema[field.name].dataType.typeName()
    wanted = field.dataType.typeName()
    if found == "string" and wanted != "string":
        raise TypeError(f"{field.name}: an insert would not turn text into {wanted}")
    return added[field.name].cast(field.dataType).alias(field.name)


def alias(name: str) -> str:
    """Input: catalog.schema.table. Output: the temporary view that stands for it."""
    return "__".join(name.split("."))


def translate(statement: str) -> str:
    """Output: the statement with every table name turned into its temporary view."""
    return re.sub(NAME, lambda m: "__".join(m.groups()), statement)


class SparkTables:
    """The part of a Databricks session Gold uses, on a real local Spark."""

    version = "real Spark on this computer"

    def __init__(self, spark):
        """Input: a real SparkSession."""
        self.spark = spark
        self.conf, self.udf = spark.conf, spark.udf
        self.catalogs = {d["catalog"]: MARKER for d in DATASETS.values()}
        self.present: dict[str, set] = {}
        self.rules: dict[str, list[str]] = {}

    def createDataFrame(self, data, schema):
        """Passes rows to Spark."""
        return self.spark.createDataFrame(data, schema)

    def _create(self, full: str, body: str) -> None:
        """Makes an empty temporary view with a table's columns."""
        listed = re.findall(r"`(\w+)` ([A-Z]+(?:\([0-9,]+\))?)", body)
        columns = ", ".join(f"`{n}` {kind}" for n, kind in listed)
        self.spark.createDataFrame([], columns).createOrReplaceTempView(alias(full))
        folder, table = full.rsplit(".", 1)
        self.present.setdefault(folder, set()).add(table)

    def _insert(self, full: str, names: str, query: str) -> None:
        """Adds a query's rows to a table's view, then checks the table's rules."""
        columns = [c.strip(" `") for c in names.split(",")]
        added = self.spark.sql(translate(query)).toDF(*columns)
        old = self.spark.table(alias(full))
        schema = old.schema
        rows = old.collect()
        new = added.select(*[_assigned(added, field) for field in schema if field.name in columns]).collect()
        for row in new:
            values = row.asDict()
            rows.append(tuple(values.get(field.name) for field in schema))
        self.spark.createDataFrame(rows, schema).createOrReplaceTempView(alias(full))
        for rule in self.rules.get(full, []):
            broken = self.spark.sql(
                f"SELECT count(*) AS n FROM {alias(full)} WHERE NOT coalesce(({rule}), false)"
            ).collect()[0]["n"]
            if broken:
                raise RuntimeError(f"{full}: rule broken by {broken} rows: {rule}")

    def _answer(self, statement: str) -> list[dict]:
        """Input: one statement. Output: its rows."""
        if statement == "SHOW CATALOGS":
            return [{"catalog": name} for name in self.catalogs]
        if found := re.fullmatch(r"DESCRIBE CATALOG EXTENDED (\S+)", statement):
            return [{"info_name": "Comment", "info_value": self.catalogs[found[1]]}]
        if re.match(r"CREATE (SCHEMA|VOLUME) IF NOT EXISTS ", statement):
            return []
        if found := re.fullmatch(r"SHOW TABLES IN (\S+)", statement):
            return [{"tableName": t} for t in self.present.get(found[1], ())]
        if found := re.match(r"CREATE TABLE (\S+) \((.*)\) USING DELTA", statement):
            self._create(found[1], found[2])
            return []
        if re.fullmatch(r"SHOW TBLPROPERTIES (\S+)", statement):
            return []
        if found := re.fullmatch(r"ALTER TABLE (\S+) ADD CONSTRAINT \S+ CHECK \((.*)\)", statement):
            self.rules.setdefault(found[1], []).append(found[2])
            return []
        if found := re.match(r"INSERT INTO (\S+) \(([^)]*)\) (.*)", statement, re.DOTALL):
            self._insert(found[1], found[2], found[3])
            return []
        return [row.asDict() for row in self.spark.sql(translate(statement)).collect()]

    def sql(self, statement: str) -> Answer:
        """Input: one statement. Output: its answer."""
        return Answer(self._answer(statement))


def session():
    """Output: a strict, UTC Spark session on this computer."""
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    os.environ.setdefault("PYSPARK_DRIVER_PYTHON", sys.executable)
    from pyspark.sql import SparkSession  # only in the separate Spark environment

    spark = (
        SparkSession.builder.master("local[2]")
        .config("spark.sql.ansi.enabled", "true")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "4")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("OFF")
    return spark


def practice() -> dict:
    """Runs the job's practice on real Spark: the hand-worked world and the second calculator, then
    the job's two other questions. Output: the verdict the job would give.
    """
    from aml_platform.cloud import job as cloud_job
    from aml_platform.gold import Places, job, tables
    from aml_platform.gold import practice as world

    spark = SparkTables(session())
    run_sql = cloud_job.sql_runner(spark)
    places = Places.practice(DATASETS["normal"]["catalog"])
    tables.provision(run_sql, places, world.SILVER)
    found = job.try_practice(spark, run_sql, places)
    # Here only to see that Spark accepts them; the practice has no Silver run to read.
    found["silver_rows_held_back"] = job.held_back(run_sql, places)
    found["facts_present"] = job.facts_present(run_sql, places, 1)
    found["patterns_present"] = job.patterns_present(run_sql, places, 1)
    return found


def main() -> int:
    """Output: 0 when real Spark gives every hand-worked value, else 1."""
    found = practice()
    sys.stdout.write(json.dumps(found, indent=1, default=str) + "\n")
    return 0 if found["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
