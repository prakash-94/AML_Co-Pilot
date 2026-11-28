"""Writes batches to Parquet files with checkpoints, so a stopped run can be restarted safely (D-059).

A dataset is one or more PARTS, each made with the same recipe (D-074). Adding a part only writes new
files. A part is SAVED when all its batches have receipts, and ACCEPTED when it has also passed the
checks; later steps must read accepted parts only (D-075). Finished parts are never rewritten.

Layout under the output folder (in Databricks the two areas are separate volumes, see storage.py):
    run_config.json                          settings and code fingerprint of this dataset
    landing/<feed>/batch=0001/part-0000.parquet   what detection may read (all columns are text)
    eval/<table>/batch=0001/part-0000.parquet     the answer key, kept apart
    _checkpoints/batch=0001.json             receipt, written LAST: row counts and fingerprints
    _accepted/part=0001.json                 written when a part passes the checks; never rewritten
    monitoring/pipeline_run/<run id>.parquet      one row per run of this program
"""

import hashlib
import json
import shutil
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from aml_platform import model
from aml_platform.generator.batches import LANDING, build_batch
from aml_platform.generator.config import GENERATOR_VERSION, ConfigError, GeneratorConfig
from aml_platform.generator.storage import (
    Layout,
    ParquetSink,
    parquet_bytes,
    read_rows,
    row_count,
    write_file,
)

__all__ = ["Layout", "OutputError", "generate", "parquet_bytes", "read_rows", "write_file"]

PACKAGE = Path(__file__).resolve().parents[1]
CHECKPOINTS = "_checkpoints"
ACCEPTED = "_accepted"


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


def sha256_file(path: Path) -> str:
    """Input: a file. Output: its fingerprint."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def columns_for(area: str, name: str) -> list[str]:
    """Input: an area and a feed or table name. Output: its columns from the approved model."""
    return model.feed_columns()[name] if area == LANDING else model.answer_columns(name)


def receipt_path(place, batch: int) -> Path:
    """Input: a dataset folder or Layout. Output: where the receipt of a batch lives."""
    return Layout.of(place).private / CHECKPOINTS / f"batch={batch:04d}.json"


def valid_receipt(place, batch: int, identity: dict) -> dict | None:
    """Output: the batch's receipt if it belongs to this run and every file is present and unchanged, else None."""
    layout = Layout.of(place)
    path = receipt_path(layout, batch)
    if not path.is_file():
        return None
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    if receipt.get("code") != identity["code"]:
        return None
    for relative, facts in receipt["files"].items():
        file = layout.path(relative)
        if not file.is_file() or sha256_file(file) != facts["sha256"]:
            return None
    return receipt


def read_identity(place) -> dict:
    """Input: a dataset folder or Layout. Output: what it was made with. Raises OutputError when that cannot be read."""
    layout = Layout.of(place)
    try:
        identity = json.loads((layout.private / "run_config.json").read_text(encoding="utf-8"))
        identity["settings"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise OutputError(
            f"{layout.private} has no readable run_config.json, so it is not a usable dataset folder."
        ) from error
    return identity


def started_parts(place, cfg: GeneratorConfig) -> int:
    """Output: the number of the last part that has any receipt, or 0 when there is none."""
    numbers = [
        int(path.stem.split("=")[1])
        for path in (Layout.of(place).private / CHECKPOINTS).glob("batch=*.json")
    ]
    if not numbers:
        return 0
    return cfg.locate(max(numbers))[0] + 1 if max(numbers) else 1


def batches_in_part(cfg: GeneratorConfig, part: int) -> list[int]:
    """Input: a part number from 1. Output: its batches. The reference batch 0 belongs to part 1."""
    return [*([0] if part == 1 else []), *cfg.part_batches(part)]


def _read_receipt(place, batch: int) -> dict | None:
    """Output: a batch's receipt, or None when it is missing or cannot be read (a half-written one)."""
    try:
        receipt = json.loads(receipt_path(place, batch).read_text(encoding="utf-8"))
        receipt["files"], receipt["content_sha256"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return receipt


def part_fingerprints(place, cfg: GeneratorConfig, part: int) -> dict | None:
    """Output: fingerprints of a part's rows and of its files as written, or None without all receipts."""
    content, files = hashlib.sha256(), hashlib.sha256()
    for batch in batches_in_part(cfg, part):
        receipt = _read_receipt(place, batch)
        if receipt is None:
            return None
        content.update(receipt["content_sha256"].encode())
        for relative, facts in sorted(receipt["files"].items()):
            files.update(f"{relative}:{facts['sha256']}".encode())
    return {"content_sha256": content.hexdigest(), "files_sha256": files.hexdigest()}


def accepted_parts(place) -> dict[int, dict]:
    """Output: part number -> its acceptance record. Raises OutputError for a record that cannot be read."""
    found = {}
    for path in sorted((Layout.of(place).private / ACCEPTED).glob("part=*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            found[int(record["part"])] = record
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise OutputError(f"the acceptance record {path.name} cannot be read.") from error
    return found


def _changed_since_accepted(place, cfg: GeneratorConfig, part: int, record: dict) -> bool:
    """Output: True when an accepted part's receipts are missing or differ from what was accepted."""
    now = part_fingerprints(place, cfg, part)
    return now is None or any(record.get(key) != value for key, value in now.items())


def verify_dataset(place, cfg: GeneratorConfig, parts: int | None = None) -> None:
    """Confirms the data files are exactly the ones the receipts describe.

    Input: a dataset, its recipe and how many parts it must hold (default: every part started).
    Raises OutputError for an unfinished part, for every missing, changed or unlisted file, and for an
    accepted part that has changed or gone. A review found that edited and added files were accepted,
    while the report still showed the original data fingerprint.
    """
    layout = Layout.of(place)
    parts = parts or max(1, started_parts(layout, cfg))
    problems, listed = [], set()
    for batch in range(cfg.batches * parts + 1):
        path = receipt_path(layout, batch)
        try:
            files = json.loads(path.read_text(encoding="utf-8"))["files"]
        except (OSError, ValueError, KeyError) as error:
            raise OutputError(
                f"batch {batch} has no readable receipt: the dataset is incomplete."
            ) from error
        for relative, facts in files.items():
            listed.add(relative)
            file = layout.path(relative)
            if not file.is_file():
                problems.append(f"missing: {relative}")
            elif sha256_file(file) != facts["sha256"]:
                problems.append(f"changed after it was written: {relative}")
    for file in layout.data_files():
        if layout.relative(file) not in listed:
            problems.append(f"not listed in any receipt: {layout.relative(file)}")
    for part, record in accepted_parts(layout).items():
        if _changed_since_accepted(layout, cfg, part, record):
            problems.append(f"accepted part {part} has changed or is missing")
    if problems:
        raise OutputError(
            "the data files do not match their receipts:\n  " + "\n  ".join(sorted(problems))
        )


def prepare_folder(place, identity: dict) -> None:
    """Creates the output folders or confirms they belong to this exact run.

    Raises OutputError for folders made with other settings or code, or ones this program did not make,
    so existing data is never overwritten.
    """
    layout = Layout.of(place)
    for folder in (layout.private, layout.landing):
        if folder.exists() and not folder.is_dir():
            raise OutputError(f"{folder} is a file, not a folder. Nothing was written.")
    if (layout.private / "run_config.json").is_file():
        if read_identity(layout) != identity:
            raise OutputError(
                f"{layout.private} was made with different settings or code. Choose a new, empty folder."
            )
        return
    for folder in (layout.private, layout.landing):
        if folder.exists() and any(folder.iterdir()):
            raise OutputError(
                f"{folder} is not empty and was not made by this generator. Nothing was written."
            )
    write_file(
        layout.private / "run_config.json",
        (json.dumps(identity, indent=1) + "\n").encode(),
        layout.atomic,
    )


def protect_finished_parts(
    place, cfg: GeneratorConfig, identity: dict, parts: int
) -> None:
    """Confirms that writing up to this many parts cannot change a finished part.

    Finished means accepted, or that a later part has been started, or that a later part is now being
    added to a part whose receipts are all there. Only an unfinished or unchecked newest part may be
    rebuilt. Raises OutputError, before anything is written.
    """
    accepted = accepted_parts(place)
    started = started_parts(place, cfg)
    held = max([started, *accepted])
    if parts < held:
        raise OutputError(
            f"this dataset already has {held} part(s). Parts are never removed: "
            f"ask for at least {held}."
        )
    finished = set(accepted) | set(range(1, started))
    if parts > started and started and part_fingerprints(place, cfg, started) is not None:
        finished.add(started)
    for part in sorted(finished):
        bad = [b for b in batches_in_part(cfg, part) if not valid_receipt(place, b, identity)]
        if bad or (
            part in accepted and _changed_since_accepted(place, cfg, part, accepted[part])
        ):
            raise OutputError(
                f"part {part} is finished and must never change, but it is missing files or has "
                f"changed (batches {bad}). Nothing was written."
            )


def accept_parts(place, cfg: GeneratorConfig, parts: int, check_run_id: str) -> list[int]:
    """Records parts that passed the checks. Output: the parts newly accepted.

    Call only after the checks of the whole dataset passed. Existing records are never rewritten.
    Raises OutputError when the files no longer match their receipts.
    """
    layout = Layout.of(place)
    verify_dataset(layout, cfg, parts)
    done, new = accepted_parts(layout), []
    for part in range(1, parts + 1):
        if part in done:
            continue
        record = {
            "part": part,
            **part_fingerprints(layout, cfg, part),
            "code": code_fingerprint(),
            "check_run_id": check_run_id,
            "accepted_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        write_file(
            layout.private / ACCEPTED / f"part={part:04d}.json",
            (json.dumps(record, indent=1) + "\n").encode(),
            layout.atomic,
        )
        new.append(part)
    return new


def _clear_batch(layout: Layout, batch: int) -> None:
    """Removes the leftovers of ONE unfinished batch from folders this run owns."""
    receipt_path(layout, batch).unlink(missing_ok=True)
    for area in (layout.landing, layout.private / "eval"):
        for folder in area.glob(f"*/batch={batch:04d}"):
            shutil.rmtree(folder)


def write_batch(
    cfg: GeneratorConfig,
    place,
    batch: int,
    identity: dict,
    fail_before_receipt: bool = False,
    sink=None,
) -> dict:
    """Builds and writes one batch, then its receipt. Output: the receipt.

    Raises OutputError when the files do not hold as many rows as were built. fail_before_receipt
    simulates a crash, to test restarting.
    """
    started = time.perf_counter()
    layout, sink = Layout.of(place), sink or ParquetSink()
    _clear_batch(layout, batch)
    tables = build_batch(cfg, batch, parts=cfg.locate(batch)[0] + 1 if batch else 1)
    files, digest = {}, hashlib.sha256()
    for (area, name), rows in sorted(tables.items()):
        folder = f"{area}/{name}/batch={batch:04d}"
        written = 0
        for relative in sink.write(layout, folder, rows, columns_for(area, name)):
            file = layout.path(relative)
            count = row_count(file)
            written += count
            files[relative] = {
                "rows": count,
                "bytes": file.stat().st_size,
                "sha256": sha256_file(file),
            }
        if written != len(rows):
            raise OutputError(f"{folder}: built {len(rows)} rows but the files hold {written}")
        # The fingerprint comes from the rows, not the file bytes, so different file writers can be compared.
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
    write_file(
        receipt_path(layout, batch), (json.dumps(receipt, indent=1) + "\n").encode(), layout.atomic
    )
    return receipt


def dataset_fingerprint(place, cfg: GeneratorConfig, parts: int | None = None) -> str:
    """Output: one fingerprint of all data rows. Two runs with equal fingerprints hold the same data.

    Covers the given number of parts (default: every part started). Raises FileNotFoundError when a
    batch has no receipt.
    """
    digest = hashlib.sha256()
    for batch in range(cfg.batches * (parts or max(1, started_parts(place, cfg))) + 1):
        digest.update(
            json.loads(receipt_path(place, batch).read_text(encoding="utf-8"))[
                "content_sha256"
            ].encode()
        )
    return digest.hexdigest()


def record_run(
    place,
    cfg: GeneratorConfig,
    run_id: str,
    started: datetime,
    status: str,
    rows_out: int,
    pipeline_name: str = "synthetic_generator",
    version: str | None = None,
) -> None:
    """Adds one monitoring.pipeline_run row. Earlier rows are never changed."""
    row = {
        "run_id": run_id,
        "pipeline_name": pipeline_name,
        "layer": "GENERATION",
        "code_version": version or code_version(),
        "config_hash": cfg.fingerprint(),
        "started_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "finished_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run_status": status,
        "rows_in": None,
        "rows_out": str(rows_out),
    }
    layout = Layout.of(place)
    write_file(
        layout.private / "monitoring" / "pipeline_run" / f"{run_id}.parquet",
        parquet_bytes([row], list(row)),
        layout.atomic,
    )


def generate(
    cfg: GeneratorConfig,
    place,
    stop_after: int | None = None,
    log=lambda message: None,
    sink=None,
    version: str | None = None,
    parts: int = 1,
) -> dict:
    """Writes every batch that is not already complete, up to the wanted number of parts.

    Input: a recipe, an output folder or Layout, optionally a number of batches after which to stop (to
    try restarting), a file writer (default: Parquet on this computer), the code version to record and
    how many parts the dataset must have. Asking for more parts than exist adds them.
    Output: a summary. Raises ConfigError, OutputError or GenerationError.
    """
    cfg.validate()
    if parts < 1:
        raise ConfigError("a dataset needs at least one part")
    layout, identity = Layout.of(place), run_identity(cfg)
    prepare_folder(layout, identity)
    protect_finished_parts(layout, cfg, identity, parts)
    run_id, started, clock = (
        "RUN_" + uuid.uuid4().hex[:16].upper(),
        datetime.now(UTC),
        time.perf_counter(),
    )
    written, skipped, rows_out, status = [], [], 0, "FAILED"
    # The run record goes under monitoring, which detection can read. It counts input-file rows only:
    # with the total, subtracting the input rows gave the number of answer-key rows (D-070).
    input_rows = 0
    try:
        for batch in range(cfg.batches * parts + 1):
            if valid_receipt(layout, batch, identity):
                skipped.append(batch)
                continue
            if stop_after is not None and len(written) >= stop_after:
                status = "PARTIAL"
                break
            receipt = write_batch(cfg, layout, batch, identity, sink=sink)
            written.append(batch)
            rows_out += sum(f["rows"] for f in receipt["files"].values())
            input_rows += sum(
                f["rows"]
                for name, f in receipt["files"].items()
                if name.startswith(f"{LANDING}/")
            )
            log(
                f"batch {batch}: {sum(f['rows'] for f in receipt['files'].values())} rows in {receipt['seconds']}s"
            )
        else:
            status = "SUCCEEDED"
    finally:
        record_run(layout, cfg, run_id, started, status, input_rows, version=version)
    complete = status == "SUCCEEDED"
    return {
        "run_id": run_id,
        "status": status,
        "parts": parts,
        "written": written,
        "skipped": skipped,
        "rows_written": rows_out,
        "seconds": round(time.perf_counter() - clock, 3),
        "fingerprint": dataset_fingerprint(layout, cfg, parts) if complete else None,
    }
