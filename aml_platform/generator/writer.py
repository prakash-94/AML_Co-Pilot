"""Writes batches to Parquet files with checkpoints, so a stopped run can be restarted safely (D-059).

A dataset is one or more PARTS, each made with the same recipe (D-074). Adding a part only writes new
files. A part is SAVED when all its batches have receipts, and ACCEPTED when it has also passed the
checks; later steps must read accepted parts only (D-075). Finished parts are never rewritten.

Layout under the output folder (in Databricks the two areas are separate volumes, see storage.py):
    run_config.json                          settings and code fingerprint of this dataset
    landing/<feed>/batch=0001/part-0000.parquet   what detection may read (all columns are text)
    eval/<table>/batch=0001/part-0000.parquet     the answer key, kept apart
    _checkpoints/batch=0001.json             receipt, written LAST: row counts and fingerprints

One SAVE covers one batch (the laptop's way) or one whole part (Databricks, where each saved table
costs about the same whatever its size, D-076). A save is then named after its first batch, in the
folders and the receipt. The rows, and the dataset fingerprint, are the same either way.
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
from aml_platform.generator.batches import LANDING, LATE, build_batch
from aml_platform.generator.config import ConfigError, GeneratorConfig, version_for
from aml_platform.generator.storage import (
    LATE_FILE,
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
MANIFEST_NAME = "dataset_manifest.json"  # what a locked dataset holds, file by file (see manifest.py)
LOCK_NAME = "DATASET_LOCK.json"  # present only when the dataset is locked
SAVE_BY = ("batch", "part")


class OutputError(RuntimeError):
    """The output folder cannot be used without risking existing data."""


def code_fingerprint() -> str:
    """Output: a short code that changes when the generator or the data model changes."""
    # The scenario templates are data that decides what is generated, so they are part of the code identity (D-150).
    files = sorted([*(PACKAGE / "generator").rglob("*.py"), *(PACKAGE / "generator").rglob("*.json"), PACKAGE / "model.py", model.SPEC_PATH])
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode() + path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def run_identity(cfg: GeneratorConfig, save_by: str = "batch") -> dict:
    """Output: everything that decides what the files will contain and how they are laid out."""
    return {
        "save_by": save_by,
        "settings": cfg.as_dict(),
        "code": code_fingerprint(),
        "generator_version": version_for(cfg),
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


def columns_for(area: str, name: str, data_model: str = "DM1") -> list[str]:
    """Input: an area, a feed or table name and the data model (DM1, the original, by default). Output: its columns from the approved model."""
    if area == LANDING:
        return model.feed_columns(data_model)[name]
    return model.answer_columns(name, data_model)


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
    """Output: the receipt named after a batch, or None when missing or unreadable (half-written)."""
    try:
        receipt = json.loads(receipt_path(place, batch).read_text(encoding="utf-8"))
        receipt["files"], _contents(receipt)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return receipt


def covered(receipt: dict) -> list[int]:
    """Input: a receipt. Output: the batches its files hold."""
    return receipt.get("batches") or [receipt["batch"]]


def _contents(receipt: dict) -> dict[str, str]:
    """Input: a receipt. Output: batch number (as text) -> fingerprint of that batch's rows."""
    return receipt.get("batch_content") or {str(receipt["batch"]): receipt["content_sha256"]}


def receipts_for(place, batches: list[int]) -> list[dict] | None:
    """Input: batch numbers in order. Output: the receipts that cover exactly them.

    None when one is missing or unreadable, or does not line up with the batches asked for.
    """
    found, position = [], 0
    while position < len(batches):
        receipt = _read_receipt(place, batches[position])
        if receipt is None:
            return None
        holds = covered(receipt)
        if holds != batches[position : position + len(holds)]:
            return None
        found.append(receipt)
        position += len(holds)
    return found


def _content_digest(receipts: list[dict]) -> str:
    """Output: one fingerprint of the rows, batch by batch, however they were grouped into saves."""
    digest = hashlib.sha256()
    for receipt in receipts:
        contents = _contents(receipt)
        for batch in covered(receipt):
            digest.update(contents[str(batch)].encode())
    return digest.hexdigest()


def part_fingerprints(place, cfg: GeneratorConfig, part: int) -> dict | None:
    """Output: fingerprints of a part's rows and of its files as written, or None without all receipts."""
    receipts = receipts_for(place, batches_in_part(cfg, part))
    if receipts is None:
        return None
    files = hashlib.sha256()
    for receipt in receipts:
        for relative, facts in sorted(receipt["files"].items()):
            files.update(f"{relative}:{facts['sha256']}".encode())
    return {"content_sha256": _content_digest(receipts), "files_sha256": files.hexdigest()}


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
    wanted = list(range(cfg.batches * parts + 1))
    position = 0
    while position < len(wanted):
        receipt = _read_receipt(layout, wanted[position])
        holds = covered(receipt) if receipt else []
        if not holds or holds != wanted[position : position + len(holds)]:
            raise OutputError(
                f"batch {wanted[position]} has no readable receipt: the dataset is incomplete."
            )
        position += len(holds)
        for relative, facts in receipt["files"].items():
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


def read_lock(place) -> dict | None:
    """Input: a dataset folder or Layout. Output: its lock record, or None when the dataset is not locked. Raises OutputError when a lock file exists but cannot be read."""
    path = Layout.of(place).private / LOCK_NAME
    if not path.is_file():
        return None
    try:
        lock = json.loads(path.read_text(encoding="utf-8"))
        lock["manifest_sha256"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise OutputError(f"{path} is not a readable lock file. Nothing was changed.") from error
    return lock


def lock_problems(place, lock: dict, code: str, cfg: GeneratorConfig | None = None) -> list[str]:
    """Input: a dataset, its lock, the generator's code fingerprint now and (optionally) the settings now.

    Output: every way the dataset or the code differs from what was locked (empty when nothing does): changed
    code identity, changed settings, a changed manifest, a changed run identity, and every missing, modified or
    unlisted data file. It only reads.
    """
    layout = Layout.of(place)
    problems = []
    if lock.get("code_fingerprint") != code:
        problems.append(f"the generator code is not the code that made this dataset (locked with {lock.get('code_fingerprint')}, now {code})")
    if cfg is not None:
        if lock.get("config_hash") != cfg.fingerprint():
            problems.append(f"the settings differ from the locked settings (locked {lock.get('config_hash')}, now {cfg.fingerprint()})")
        if lock.get("generator_version") != version_for(cfg):
            problems.append(f"the generator version differs (locked {lock.get('generator_version')}, now {version_for(cfg)})")
    manifest_path = layout.private / MANIFEST_NAME
    try:
        manifest_bytes = manifest_path.read_bytes()
        manifest = json.loads(manifest_bytes)
        files = manifest["files"]
    except (OSError, ValueError, KeyError, TypeError):
        return [*problems, f"{MANIFEST_NAME} is missing or unreadable"]
    if hashlib.sha256(manifest_bytes).hexdigest() != lock["manifest_sha256"]:
        problems.append(f"{MANIFEST_NAME} changed after the lock")
    try:
        if sha256_file(layout.private / "run_config.json") != manifest.get("identity_sha256"):
            problems.append("run_config.json changed after the lock")
    except OSError:
        problems.append("run_config.json is missing")
    for relative, facts in files.items():
        file = layout.path(relative)
        if not file.is_file():
            problems.append(f"missing: {relative}")
        elif sha256_file(file) != facts["sha256"]:
            problems.append(f"changed after the lock: {relative}")
    listed = set(files)
    problems.extend(f"not in the manifest: {layout.relative(f)}" for f in sorted(layout.data_files()) if layout.relative(f) not in listed)
    return problems


def refuse_if_locked(place, cfg: GeneratorConfig, identity: dict) -> None:
    """Raises OutputError when the folder holds a locked dataset. A locked dataset is read-only: it is never written to,
    resumed, extended or repaired, whatever the settings. The message says why this run differs, if it does.
    """
    lock = read_lock(place)
    if lock is None:
        return
    problems = lock_problems(place, lock, identity["code"], cfg)
    detail = "".join(f"\n  {p}" for p in problems) or " (this code and these settings match the lock, but a locked dataset is still never written to)"
    raise OutputError(
        f"{Layout.of(place).private} is a locked dataset and is read-only. Nothing was written. "
        f"Make a new, empty output folder, or check this one with the verify command.{detail}"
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
        batches = batches_in_part(cfg, part)
        receipts = receipts_for(place, batches)
        if receipts is None:
            bad = [b for b in batches if not valid_receipt(place, b, identity)]
        else:
            bad = [
                b
                for r in receipts
                if not valid_receipt(place, r["batch"], identity)
                for b in covered(r)
            ]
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
    if read_lock(layout) is not None and any(part not in done for part in range(1, parts + 1)):
        raise OutputError(f"{layout.private} is a locked dataset and is read-only: no part can be accepted now.")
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


def save_units(cfg: GeneratorConfig, parts: int, save_by: str) -> list[list[int]]:
    """Output: the batches of each save, in order."""
    if save_by == "part":
        return [batches_in_part(cfg, part) for part in range(1, parts + 1)]
    return [[batch] for batch in range(cfg.batches * parts + 1)]


def _build_unit(cfg: GeneratorConfig, batches: list[int]) -> tuple[dict, dict[str, str]]:
    """Output: (area, name) -> the rows of all these batches, and each batch's own row fingerprint.

    All of a save's rows are held in memory at once.
    """
    collected, contents = {}, {}
    for batch in batches:
        tables = build_batch(cfg, batch, parts=cfg.locate(batch)[0] + 1 if batch else 1)
        digest = hashlib.sha256()
        for (area, name), rows in sorted(tables.items()):
            # The fingerprint comes from the rows, not the file bytes, so writers can be compared.
            digest.update(f"{area}/{name}".encode() + json.dumps(rows, sort_keys=True).encode())
            collected.setdefault((area, name), []).extend(rows)
        contents[str(batch)] = digest.hexdigest()
    return collected, contents


def write_unit(
    cfg: GeneratorConfig,
    place,
    batches: list[int],
    identity: dict,
    fail_before_receipt: bool = False,
    sink=None,
) -> dict:
    """Builds and saves these batches, one save per table, then their one receipt. Output: the receipt.

    Raises OutputError when the files do not hold as many rows as were built. fail_before_receipt
    simulates a crash, to test restarting.
    """
    started = time.perf_counter()
    layout, sink = Layout.of(place), sink or ParquetSink()
    for batch in batches:
        _clear_batch(layout, batch)
    tables, contents = _build_unit(cfg, batches)
    built = time.perf_counter()
    first, files, saving, measuring = batches[0], {}, 0.0, 0.0
    for (area, name), rows in sorted(tables.items()):
        feed = name.removesuffix(LATE)
        folder = f"{area}/{feed}/batch={first:04d}"
        written = 0
        clock = time.perf_counter()
        # late arrivals go beside the ordinary file, never into it; only the c6 profile has any (D-152)
        named = {} if feed == name else {"file": LATE_FILE}
        saved = sink.write(layout, folder, rows, columns_for(area, feed, cfg.data_model), **named)
        saving += time.perf_counter() - clock
        clock = time.perf_counter()
        for relative in saved:
            file = layout.path(relative)
            count = row_count(file)
            written += count
            files[relative] = {
                "rows": count,
                "bytes": file.stat().st_size,
                "sha256": sha256_file(file),
            }
        measuring += time.perf_counter() - clock
        if written != len(rows):
            raise OutputError(f"{folder}: built {len(rows)} rows but the files hold {written}")
    if fail_before_receipt:
        raise KeyboardInterrupt("simulated stop before the receipt was written")
    receipt = {
        "batch": first,
        "code": identity["code"],
        "files": files,
        **(
            {"content_sha256": contents[str(first)]}
            if len(batches) == 1
            else {"batches": batches, "batch_content": contents}
        ),
        "saves": len(tables),
        "seconds": round(time.perf_counter() - started, 3),
        "timings": {
            "build": round(built - started, 3),
            "save": round(saving, 3),
            "measure_files": round(measuring, 3),
        },
    }
    write_file(
        receipt_path(layout, first), (json.dumps(receipt, indent=1) + "\n").encode(), layout.atomic
    )
    return receipt


def write_batch(
    cfg: GeneratorConfig,
    place,
    batch: int,
    identity: dict,
    fail_before_receipt: bool = False,
    sink=None,
) -> dict:
    """Builds and saves one batch on its own. Output: the receipt. See write_unit."""
    return write_unit(cfg, place, [batch], identity, fail_before_receipt, sink)


def dataset_fingerprint(place, cfg: GeneratorConfig, parts: int | None = None) -> str:
    """Output: one fingerprint of all data rows. Two runs with equal fingerprints hold the same data.

    Covers the given number of parts (default: every part started). Raises FileNotFoundError when a
    batch has no receipt.
    """
    last = cfg.batches * (parts or max(1, started_parts(place, cfg)))
    receipts = receipts_for(place, list(range(last + 1)))
    if receipts is None:
        raise FileNotFoundError("a batch has no readable receipt")
    return _content_digest(receipts)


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
    save_by: str = "batch",
) -> dict:
    """Writes every batch that is not already complete, up to the wanted number of parts.

    Input: a recipe, an output folder or Layout, optionally a number of batches after which to stop (to
    try restarting), a file writer (default: Parquet on this computer), the code version to record,
    how many parts the dataset must have, and whether one save holds a batch or a whole part. Asking
    for more parts than exist adds them. A stop can only fall between two saves.
    Output: a summary. Raises ConfigError, OutputError or GenerationError.
    """
    cfg.validate()
    if parts < 1:
        raise ConfigError("a dataset needs at least one part")
    if save_by not in SAVE_BY:
        raise ConfigError(f"save_by must be one of {', '.join(SAVE_BY)}")
    layout, identity = Layout.of(place), run_identity(cfg, save_by)
    refuse_if_locked(layout, cfg, identity)
    prepare_folder(layout, identity)
    protect_finished_parts(layout, cfg, identity, parts)
    run_id, started, clock = (
        "RUN_" + uuid.uuid4().hex[:16].upper(),
        datetime.now(UTC),
        time.perf_counter(),
    )
    written, skipped, rows_out, status = [], [], 0, "FAILED"
    saves, stages = 0, {"build": 0.0, "save": 0.0, "measure_files": 0.0}
    # The run record goes under monitoring, which detection can read. It counts input-file rows only:
    # with the total, subtracting the input rows gave the number of answer-key rows (D-070).
    input_rows = 0
    try:
        for batches in save_units(cfg, parts, save_by):
            receipt = valid_receipt(layout, batches[0], identity)
            if receipt and covered(receipt) == batches:
                skipped.extend(batches)
                continue
            if stop_after is not None and len(written) >= stop_after:
                status = "PARTIAL"
                break
            receipt = write_unit(cfg, layout, batches, identity, sink=sink)
            written.extend(batches)
            saves += receipt["saves"]
            for stage, seconds in receipt["timings"].items():
                stages[stage] += seconds
            count = sum(f["rows"] for f in receipt["files"].values())
            rows_out += count
            input_rows += sum(
                f["rows"]
                for name, f in receipt["files"].items()
                if name.startswith(f"{LANDING}/")
            )
            label = f"batch {batches[0]}" + (f" to {batches[-1]}" if len(batches) > 1 else "")
            log(f"{label}: {count} rows in {receipt['seconds']}s, {receipt['saves']} saves")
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
        "saves": saves,
        "stage_seconds": {stage: round(seconds, 3) for stage, seconds in stages.items()},
        "seconds": round(time.perf_counter() - clock, 3),
        "fingerprint": dataset_fingerprint(layout, cfg, parts) if complete else None,
    }
