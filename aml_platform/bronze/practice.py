"""The practice area: small files broken ON PURPOSE, loaded by the same code (D-093).

The real input is clean, so a check that never fails looks the same as one that cannot fail. These
made-up files go into the separate bronze_test schema, with their own release list, records and audit
trail. The loader and checks must report exactly the planted faults. Nothing here touches real data.
"""

import hashlib
import io
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from aml_platform.bronze import (
    MISSING_REQUIRED,
    OK,
    SCHEMA_MISMATCH,
    Places,
    checks,
    loader,
    release,
)
from aml_platform.generator.storage import parquet_bytes, write_file

FEEDS = ("ref_country", "location")
VOLUMES = ["bronze_test.files", "bronze_test.releases"]
NAME_COLUMN = "location_name"
DROPPED = "longitude"  # a column that may be empty, so leaving it out breaks only the file's shape


def _location(number: int, country: str = "AA", **changes) -> dict:
    """Output: one made-up location row."""
    row = {
        "location_id": f"PRACTICE-L{number}",
        "location_type": "BRANCH",
        "location_name": f"Practice place {number}",
        "city": "Practice city",
        "region": "Practice region",
        "country_code": country,
        "latitude": "1.0",
        "longitude": "2.0",
    }
    return {**row, **changes}


def _countries() -> list[dict]:
    """Output: the two made-up countries the practice locations point to."""
    return [
        {
            "country_code": code,
            "country_name": f"Practice {code}",
            "region": "Practice region",
            "jurisdiction_risk": "LOW",
        }
        for code in ("AA", "BB")
    ]


def _bytes(rows: list[dict]) -> bytes:
    """Output: rows as a Parquet file with every column as text."""
    return parquet_bytes(rows, list(rows[0]))


def _number_column() -> bytes:
    """Output: a Parquet file whose latitude column holds numbers instead of text."""
    row = _location(11)
    columns = {name: pa.array([value], type=pa.string()) for name, value in row.items()}
    columns["latitude"] = pa.array([1.5], type=pa.float64())
    buffer = io.BytesIO()
    pq.write_table(pa.table(columns), buffer)
    return buffer.getvalue()


def files() -> list[dict]:
    """Output: each practice file: its path, its contents and what the release list claims.

    "claim" overrides a fact in the release list, to imitate a list and a file that disagree.
    """
    without = {k: v for k, v in _location(7).items() if k != DROPPED}
    made = [
        ("ref_country", "0000/countries", _bytes(_countries()), 2, {}),
        # Row 2 is sent twice; row 3 points to a country that does not exist.
        ("location", "0000/good", _bytes([_location(1), _location(2, "BB"), _location(2, "BB"),
                                          _location(3, "ZZ")]), 4, {}),
        ("location", "0001/missing_value",
         _bytes([_location(4, location_name=None), _location(5, location_name="   ")]), 2, {}),
        ("location", "0002/extra_column", _bytes([{**_location(6), "surprise": "kept"}]), 1, {}),
        ("location", "0003/missing_column", _bytes([without]), 1, {}),
        ("location", "0004/damaged", b"this is not a parquet file", 1, {}),
        ("location", "0005/changed", _bytes([_location(8)]), 1, {"sha256": "0" * 64}),
        ("location", "0006/short", _bytes([_location(9)]), 2, {}),
        ("location", "0007/numbers", _number_column(), 1, {}),
        ("location", "0008/absent", None, 1, {"bytes": 10, "sha256": "1" * 64}),
        ("location", "0009/bad_name", _bytes([{**_location(10), "bad name": "x"}]), 1, {}),
    ]
    return [
        {"path": f"{feed}/batch={name}.parquet", "feed": feed, "content": content,
         "rows": rows, "claim": claim}
        for feed, name, content, rows, claim in made
    ]


# What must come out. Rows: 4 + 2 + 1 + 1 locations and 2 countries load; six files are refused.
REFUSED = [
    ("0004/damaged", "UNREADABLE"),
    ("0005/changed", "CHECKSUM_MISMATCH"),
    ("0006/short", "ROW_COUNT_MISMATCH"),
    ("0007/numbers", "NOT_TEXT_COLUMN"),
    ("0008/absent", "MISSING_FILE"),
    ("0009/bad_name", "UNSAFE_COLUMN_NAME"),
]
EXPECTED = {
    "loaded_rows": {"location": 8, "ref_country": 2},
    "second_load_rows": 0,
    "refused": [f"location/batch={name}.parquet: {kind}" for name, kind in REFUSED],
    "statuses": {OK: 4, MISSING_REQUIRED: 2, SCHEMA_MISMATCH: 2},
    "rescued": ['{"surprise":"kept"}'],
    # rule -> failing rows (or files). Seven claimed rows were refused, hence the row count.
    "failed_checks": {
        "bronze_test.location_raw row_count": 7,
        "bronze_test.location_raw each_released_file_loaded_once": 6,
        "bronze_test.location_raw every_row_status_ok": 4,
        "bronze_test.location_raw identical_source_rows": 1,
        "bronze_test.location_raw repeated_source_id": 1,
        f"bronze_test.location_raw required:{NAME_COLUMN}": 2,
        "bronze_test.location_raw link:country_code->ref_country": 1,
    },
    "append_only_refuses_changes": True,
}


def write_files(folder: Path, releases: Path, atomic: bool) -> None:
    """Writes the practice files and their release list. A file already there is never rewritten."""
    entries = []
    for item in files():
        target = folder / item["path"]
        content = item["content"]
        if content is not None:
            if not target.is_file():
                write_file(target, content, atomic)
            content = target.read_bytes()
        facts = {
            "bytes": len(content or b""),
            "sha256": hashlib.sha256(content or b"").hexdigest(),
            **item["claim"],
        }
        entries.append({"path": item["path"], "feed": item["feed"], "rows": item["rows"], **facts})
    listed = releases / release.name_of(1)
    if not listed.is_file():
        body = {"release_format": release.FORMAT, "part": 1, "source_files": entries}
        write_file(listed, (json.dumps(body, indent=1) + "\n").encode(), atomic)


def _refuses_changes(run_sql, table: str) -> bool:
    """Output: True when the table refuses an update. Tried on a practice table only."""
    try:
        run_sql(f"UPDATE {table} SET batch_id = 'changed' WHERE ingestion_status = '{OK}'")
    except Exception:  # noqa: BLE001 - any refusal counts; success is the failure here
        return True
    return False


def self_test(spark, run_sql, places: Places, folder: Path, releases: Path, atomic: bool) -> dict:
    """Loads the practice files twice and checks the result.

    Output: {"ok": bool, "expected": {...}, "found": {...}}. ok is True only when exactly the planted
    faults were reported. Safe to run again: loaded files are skipped and the answers stay the same.
    """
    write_files(folder, releases, atomic)
    first = loader.load(spark, run_sql, places, folder, releases, "practice", feeds=FEEDS)
    second = loader.load(spark, run_sql, places, folder, releases, "practice", feeds=FEEDS)
    results = checks.run(run_sql, places, release.read_releases(releases), folder, FEEDS)
    table = places.table("location")
    count = lambda query: run_sql(query)
    statuses = {
        r["ingestion_status"]: int(r["n"])
        for r in count(f"SELECT ingestion_status, count(*) AS n FROM {table} GROUP BY ingestion_status")
    }
    rescued = count(f"SELECT rescued_data FROM {table} WHERE rescued_data IS NOT NULL")
    found = {
        "loaded_rows": {
            feed: int(count(f"SELECT count(*) AS n FROM {places.table(feed)}")[0]["n"])
            for feed in sorted(FEEDS)
        },
        "second_load_rows": second["rows_loaded"],
        "refused": [f"{r['source_file']}: {r['error_type']}" for r in first["refused"]],
        "statuses": statuses,
        "rescued": sorted(r["rescued_data"] for r in rescued),
        "failed_checks": {f"{r.table} {r.rule_id}": r.rows_failed for r in results if not r.passed},
        "append_only_refuses_changes": _refuses_changes(run_sql, table),
    }
    return {"ok": found == EXPECTED, "expected": EXPECTED, "found": found}
