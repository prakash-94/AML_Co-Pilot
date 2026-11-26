"""Writes batches to Parquet files with checkpoints, so a stopped run can be restarted safely (D-059).

Layout under the output folder:
    run_config.json                          settings and code fingerprint of this dataset
    landing/<feed>/batch=0001/part-0000.parquet   what detection may read (all columns are text)
    eval/<table>/batch=0001/part-0000.parquet     the answer key, kept apart
    _checkpoints/batch=0001.json             receipt, written LAST: row counts and fingerprints
    monitoring/pipeline_run/<run id>.parquet      one row per run of this program
"""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from aml_platform import model
from aml_platform.generator.batches import ANSWERS, LANDING, build_batch
from aml_platform.generator.config import GENERATOR_VERSION, GeneratorConfig

PACKAGE = Path(__file__).resolve().parents[1]
CHECKPOINTS = "_checkpoints"


class OutputError(RuntimeError):
    """The output folder cannot be used without risking existing data."""


def code_fingerprint() -> str:
    """Output: a short code that changes when the generator or the data model changes."""
    files = sorted([*(PACKAGE / "generator").rglob("*.py"), PACKAGE / "model.py", model.SPEC_PATH])
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode() + path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def run_identity(cfg: GeneratorConfig) -> dict:
    """Output: everything that decides what the files will contain."""
    return {
        "settings": cfg.as_dict(),
        "code": code_fingerprint(),
        "generator_version": GENERATOR_VERSION,
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
    }


def code_version() -> str:
    """Output: the git commit in use, marked when there are uncommitted changes, or 'unknown'."""
    try:
        run = lambda *args: (
            subprocess.run(
                ["git", *args], cwd=PACKAGE, capture_output=True, text=True, check=True
            ).stdout
        )
        return run("rev-parse", "--short", "HEAD").strip() + (
            "+uncommitted" if run("status", "--porcelain").strip() else ""
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def write_atomically(path: Path, data: bytes) -> None:
    """Writes a file so it is either complete or absent. Raises OSError when the disk refuses."""
    path.parent.mkdir(parents=True, exist_ok=True)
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


def sha256_file(path: Path) -> str:
    """Input: a file. Output: its fingerprint."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def columns_for(area: str, name: str) -> list[str]:
    """Input: an area and a feed or table name. Output: its columns from the approved model."""
    return model.feed_columns()[name] if area == LANDING else model.answer_columns(name)


def receipt_path(out: Path, batch: int) -> Path:
    """Output: where the receipt of a batch lives."""
    return out / CHECKPOINTS / f"batch={batch:04d}.json"


def valid_receipt(out: Path, batch: int, identity: dict) -> dict | None:
    """Output: the batch's receipt if it belongs to this run and every file is present and unchanged, else None."""
    path = receipt_path(out, batch)
    if not path.is_file():
        return None
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    if receipt.get("code") != identity["code"]:
        return None
    for relative, facts in receipt["files"].items():
        file = out / relative
        if not file.is_file() or sha256_file(file) != facts["sha256"]:
            return None
    return receipt


def read_identity(out: Path) -> dict:
    """Input: a dataset folder. Output: what it was made with. Raises OutputError when that cannot be read."""
    try:
        identity = json.loads((out / "run_config.json").read_text(encoding="utf-8"))
        identity["settings"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise OutputError(
            f"{out} has no readable run_config.json, so it is not a usable dataset folder."
        ) from error
    return identity


def verify_dataset(out: Path, cfg: GeneratorConfig) -> None:
    """Confirms the data files are exactly the ones the receipts describe.

    Raises OutputError naming every missing, changed or unlisted file. A review found that edited and
    added files were accepted, while the report still showed the original data fingerprint.
    """
    problems, listed = [], set()
    for batch in range(cfg.batches + 1):
        path = receipt_path(out, batch)
        try:
            files = json.loads(path.read_text(encoding="utf-8"))["files"]
        except (OSError, ValueError, KeyError) as error:
            raise OutputError(
                f"batch {batch} has no readable receipt: the dataset is incomplete."
            ) from error
        for relative, facts in files.items():
            listed.add(relative)
            file = out / relative
            if not file.is_file():
                problems.append(f"missing: {relative}")
            elif sha256_file(file) != facts["sha256"]:
                problems.append(f"changed after it was written: {relative}")
    for area in (LANDING, ANSWERS):
        for file in (out / area).glob("*/batch=*/*.parquet"):
            relative = file.relative_to(out).as_posix()
            if relative not in listed:
                problems.append(f"not listed in any receipt: {relative}")
    if problems:
        raise OutputError(
            "the data files do not match their receipts:\n  " + "\n  ".join(sorted(problems))
        )


def prepare_folder(out: Path, identity: dict) -> None:
    """Creates the output folder or confirms it belongs to this exact run.

    Raises OutputError for a folder made with other settings or code, or one this program did not make,
    so existing data is never overwritten.
    """
    if out.exists() and not out.is_dir():
        raise OutputError(f"{out} is a file, not a folder. Nothing was written.")
    config = out / "run_config.json"
    if config.is_file():
        if read_identity(out) != identity:
            raise OutputError(
                f"{out} was made with different settings or code. Choose a new, empty folder."
            )
        return
    if out.exists() and any(out.iterdir()):
        raise OutputError(
            f"{out} is not empty and was not made by this generator. Nothing was written."
        )
    write_atomically(config, (json.dumps(identity, indent=1) + "\n").encode())


def _clear_batch(out: Path, batch: int) -> None:
    """Removes the leftovers of ONE unfinished batch from a folder this run owns."""
    receipt_path(out, batch).unlink(missing_ok=True)
    for area in (LANDING, ANSWERS):
        for folder in (out / area).glob(f"*/batch={batch:04d}"):
            shutil.rmtree(folder)


def write_batch(
    cfg: GeneratorConfig, out: Path, batch: int, identity: dict, fail_before_receipt: bool = False
) -> dict:
    """Builds and writes one batch, then its receipt. Output: the receipt.

    fail_before_receipt simulates a crash, to test restarting.
    """
    started = time.perf_counter()
    _clear_batch(out, batch)
    tables = build_batch(cfg, batch)
    files, digest = {}, hashlib.sha256()
    for (area, name), rows in sorted(tables.items()):
        data = parquet_bytes(rows, columns_for(area, name))
        relative = f"{area}/{name}/batch={batch:04d}/part-0000.parquet"
        write_atomically(out / relative, data)
        files[relative] = {
            "rows": len(rows),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        digest.update(f"{area}/{name}".encode() + json.dumps(rows, sort_keys=True).encode())
    if fail_before_receipt:
        raise KeyboardInterrupt("simulated stop before the receipt was written")
    receipt = {
        "batch": batch,
        "code": identity["code"],
        "files": files,
        "content_sha256": digest.hexdigest(),
        "seconds": round(time.perf_counter() - started, 3),
    }
    write_atomically(receipt_path(out, batch), (json.dumps(receipt, indent=1) + "\n").encode())
    return receipt


def dataset_fingerprint(out: Path, cfg: GeneratorConfig) -> str:
    """Output: one fingerprint of all data rows. Two runs with equal fingerprints hold the same data.

    Raises FileNotFoundError when a batch has no receipt.
    """
    digest = hashlib.sha256()
    for batch in range(cfg.batches + 1):
        digest.update(
            json.loads(receipt_path(out, batch).read_text(encoding="utf-8"))[
                "content_sha256"
            ].encode()
        )
    return digest.hexdigest()


def record_run(
    out: Path,
    cfg: GeneratorConfig,
    run_id: str,
    started: datetime,
    status: str,
    rows_out: int,
    pipeline_name: str = "synthetic_generator",
) -> None:
    """Adds one monitoring.pipeline_run row. Earlier rows are never changed."""
    row = {
        "run_id": run_id,
        "pipeline_name": pipeline_name,
        "layer": "GENERATION",
        "code_version": code_version(),
        "config_hash": cfg.fingerprint(),
        "started_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "finished_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run_status": status,
        "rows_in": None,
        "rows_out": str(rows_out),
    }
    write_atomically(
        out / "monitoring" / "pipeline_run" / f"{run_id}.parquet", parquet_bytes([row], list(row))
    )


def generate(
    cfg: GeneratorConfig, out: Path, stop_after: int | None = None, log=lambda message: None
) -> dict:
    """Writes every batch that is not already complete.

    Input: settings, output folder, and optionally a number of batches after which to stop (to try restarting).
    Output: a summary. Raises ConfigError, OutputError or GenerationError.
    """
    cfg.validate()
    identity = run_identity(cfg)
    prepare_folder(out, identity)
    run_id, started, clock = (
        "RUN_" + uuid.uuid4().hex[:16].upper(),
        datetime.now(UTC),
        time.perf_counter(),
    )
    written, skipped, rows_out, status = [], [], 0, "FAILED"
    try:
        for batch in range(cfg.batches + 1):
            if valid_receipt(out, batch, identity):
                skipped.append(batch)
                continue
            if stop_after is not None and len(written) >= stop_after:
                status = "PARTIAL"
                break
            receipt = write_batch(cfg, out, batch, identity)
            written.append(batch)
            rows_out += sum(f["rows"] for f in receipt["files"].values())
            log(
                f"batch {batch}: {sum(f['rows'] for f in receipt['files'].values())} rows in {receipt['seconds']}s"
            )
        else:
            status = "SUCCEEDED"
    finally:
        record_run(out, cfg, run_id, started, status, rows_out)
    complete = status == "SUCCEEDED"
    return {
        "run_id": run_id,
        "status": status,
        "written": written,
        "skipped": skipped,
        "rows_written": rows_out,
        "seconds": round(time.perf_counter() - clock, 3),
        "fingerprint": dataset_fingerprint(out, cfg) if complete else None,
    }
