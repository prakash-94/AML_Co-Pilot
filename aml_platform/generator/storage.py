"""Where a dataset's files go, and how one table's rows are written.

On this computer everything sits in one folder. In Databricks the input files and the private files
(answer key, restart receipts, run settings, run records) go to different volumes: receipts say how many
answer rows each batch has, so they must not sit where detection can read or write (D-066).
"""

import io
import os
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

LANDING_PREFIX = "landing/"
ON_TIME_FILE = "part-0000.parquet"
LATE_FILE = "late-0000.parquet"  # rows the bank records after the cut-off (D-152)


@dataclass(frozen=True)
class Layout:
    """The two places of one dataset.

    landing holds one folder per feed. private holds eval/, _checkpoints/, monitoring/ and run_config.json.
    atomic is False where swapping a finished file into place is not relied on (Databricks volumes).
    """

    landing: Path
    private: Path
    atomic: bool = True

    @classmethod
    def of(cls, place) -> "Layout":
        """Input: a Layout, or one folder for everything. Output: a Layout."""
        if isinstance(place, Layout):
            return place
        return cls(Path(place) / "landing", Path(place))

    def path(self, relative: str) -> Path:
        """Input: a name used in receipts, such as 'landing/feed/...' or 'eval/...'. Output: the real path."""
        if relative.startswith(LANDING_PREFIX):
            return self.landing / relative.removeprefix(LANDING_PREFIX)
        return self.private / relative

    def relative(self, file: Path) -> str:
        """Input: a data file. Output: its name as used in receipts. Raises ValueError outside the dataset."""
        if file.is_relative_to(self.landing):
            return LANDING_PREFIX + file.relative_to(self.landing).as_posix()
        return file.relative_to(self.private).as_posix()

    def data_files(self) -> list[Path]:
        """Output: every data file of both areas that sits in a batch folder."""
        return [
            *self.landing.glob("*/batch=*/*.parquet"),
            *(self.private / "eval").glob("*/batch=*/*.parquet"),
        ]


def write_file(path: Path, data: bytes, atomic: bool = True) -> None:
    """Writes a file. With atomic it is either complete or absent. Raises OSError when the disk refuses.

    Without atomic, a half-written receipt is unreadable, so its batch is simply written again.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if not atomic:
        path.write_bytes(data)
        return
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def parquet_bytes(rows: list[dict], columns: list[str]) -> bytes:
    """Input: rows and column names. Output: a Parquet file in which every column is text."""
    table = pa.table({c: pa.array([row[c] for row in rows], type=pa.string()) for c in columns})
    buffer = io.BytesIO()
    pq.write_table(table, buffer, compression="snappy")
    return buffer.getvalue()


def read_rows(path: Path) -> list[dict]:
    """Input: one Parquet file. Output: its rows."""
    return pq.ParquetFile(path).read().to_pylist()


def row_count(path: Path) -> int:
    """Input: one Parquet file. Output: how many rows it holds, read from the file itself."""
    return pq.ParquetFile(path).metadata.num_rows


class ParquetSink:
    """Writes one table of one batch as a single Parquet file, using this computer's libraries."""

    def write(self, layout: Layout, folder: str, rows: list[dict], columns: list[str], file: str = ON_TIME_FILE) -> list[str]:
        """Input: the places, a folder name, rows, columns and the file's name. Output: the names of the files written."""
        relative = f"{folder}/{file}"
        write_file(layout.path(relative), parquet_bytes(rows, columns), layout.atomic)
        return [relative]
