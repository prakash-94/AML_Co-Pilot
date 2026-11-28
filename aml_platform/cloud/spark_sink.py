"""Saves one table of one save with the PySpark DataFrame API (D-068).

The rows are built by the same Python code as on a laptop. The driver holds the rows of one save at a
time: in Databricks that is one whole part (D-076). pyspark is not imported here: the session is
passed in.
"""

import json
import time

from aml_platform.generator.storage import Layout, read_rows
from aml_platform.generator.writer import OutputError


def _in_order(rows: list[dict]) -> list[str]:
    """Output: the rows as sorted text, so that two sets can be compared whatever order they are in."""
    return sorted(json.dumps(row, sort_keys=True) for row in rows)


class SparkSink:
    """Writes Parquet folders through a Spark session."""

    def __init__(self, spark):
        """Input: a Spark session."""
        self.spark = spark
        # Stopwatches, so a run shows where its writing time goes (D-076).
        self.seconds = {"spark_write": 0.0, "read_back": 0.0}

    def write(self, layout: Layout, folder: str, rows: list[dict], columns: list[str]) -> list[str]:
        """Input: the places, a folder name, rows and columns. Output: the names of the files written.

        Every column is text, as in Bronze. The "error" mode means Spark never replaces existing data. Its
        other documented name, "errorifexists", is refused by this workspace's Spark (see C-038).

        The files are read back and every value compared, because the dataset fingerprint comes from the
        rows BEFORE Spark saves them (see D-072). Raises OutputError on a different value. A different
        number of rows is reported by the caller.
        """
        target = layout.path(folder)
        schema = ", ".join(f"`{column}` STRING" for column in columns)
        built = [tuple(row[c] for c in columns) for row in rows]
        clock = time.perf_counter()
        frame = self.spark.createDataFrame(built, schema)
        frame.coalesce(1).write.mode("error").parquet(target.as_posix())
        self.seconds["spark_write"] += time.perf_counter() - clock
        clock = time.perf_counter()
        files = sorted(target.glob("*.parquet"))
        saved = [row for path in files for row in read_rows(path)]
        wanted = [dict(zip(columns, values, strict=True)) for values in built]
        differs = len(saved) == len(wanted) and _in_order(saved) != _in_order(wanted)
        self.seconds["read_back"] += time.perf_counter() - clock
        if differs:
            raise OutputError(f"{folder}: Spark saved values that differ from the ones built")
        return [layout.relative(path) for path in files]
