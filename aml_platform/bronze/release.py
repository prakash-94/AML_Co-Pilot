"""The release list: which input files passed the checks and may be loaded (D-090).

publish() runs on the data-maker's side. It reads the private acceptance records and receipts and
writes, for each accepted part, the names, sizes, row counts and fingerprints of that part's INPUT
files. It writes nothing about the answers, so the loader never needs the private area. A release is
never rewritten.

read_releases() is what the loader uses. A release list is a file, so its contents are checked before
any of them reaches a SQL statement.
"""

import json
import re
from pathlib import Path

from aml_platform.bronze import contract
from aml_platform.generator import writer
from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.storage import LANDING_PREFIX, LATE_FILE, Layout, write_file

FORMAT = 1
DEFAULT_MODEL = "DM1"  # a release list that names no data model is DM1
ENTRY_KEYS = {"path", "feed", "rows", "bytes", "sha256"}
# feed/batch=0000/file.parquet and nothing else: no "..", no other folder, no quote or backtick.
PATH = re.compile(r"([a-z_]+)/batch=[0-9]{4}/[A-Za-z0-9_][A-Za-z0-9_.=-]*\.parquet")


class ReleaseError(RuntimeError):
    """A release cannot be published, or a release list cannot be trusted."""


def name_of(part: int) -> str:
    """Output: the file name of a part's release."""
    return f"part={part:04d}.json"


def late_name_of(part: int) -> str:
    """Output: the file name of the release of a part's late arrivals (c6 data only, D-152)."""
    return f"late-part={part:04d}.json"


def _is_late(relative: str) -> bool:
    """Output: True for a file of rows that arrive after the cut-off."""
    return relative.rsplit("/", 1)[-1] == LATE_FILE


def _entries(layout: Layout, cfg: GeneratorConfig, part: int, accepted: dict, late: bool = False) -> list[dict]:
    """Output: one entry per input file of an accepted, unchanged part: its ordinary files, or (late) the files of its
    late arrivals. Raises ReleaseError."""
    now = writer.part_fingerprints(layout, cfg, part)
    if now is None or any(accepted.get(key) != value for key, value in now.items()):
        raise ReleaseError(f"part {part} no longer matches what was accepted. Nothing was published.")
    found = []
    for receipt in writer.receipts_for(layout, writer.batches_in_part(cfg, part)):
        for relative, facts in receipt["files"].items():
            if not relative.startswith(LANDING_PREFIX) or _is_late(relative) != late:
                continue
            file = layout.path(relative)
            if not file.is_file() or writer.sha256_file(file) != facts["sha256"]:
                raise ReleaseError(f"{relative} is missing or changed. Nothing was published.")
            path = relative.removeprefix(LANDING_PREFIX)
            found.append(
                {
                    "path": path,
                    "feed": path.split("/")[0],
                    "rows": facts["rows"],
                    "bytes": facts["bytes"],
                    "sha256": facts["sha256"],
                }
            )
    return sorted(found, key=lambda entry: entry["path"])


def publish(layout: Layout, cfg: GeneratorConfig, releases: Path, up_to: int, late: bool = False) -> dict:
    """Publishes every part from 1 to up_to that is not published yet.

    Input: the dataset's places, its recipe, the releases folder, the last part to release and whether to publish the
    parts' late arrivals too (a later release, beside the earlier ones; they are never changed).
    Output: {"published": [parts written now], "files": {part: file count}}, and with late "late": [parts whose late
    arrivals were published now]. Raises ReleaseError for a part that was not accepted or has changed, and for an
    existing release that says otherwise.
    """
    accepted = writer.accepted_parts(layout)
    wanted = {}
    for part in range(1, up_to + 1):
        if part not in accepted:
            raise ReleaseError(f"part {part} has not passed the checks. Nothing was published.")
        for after in (False, True) if late else (False,):
            entries = _entries(layout, cfg, part, accepted[part], after)
            if after and not entries:
                continue  # nothing arrived late in this part
            body = {"release_format": FORMAT, "part": part, "source_files": entries}
            if cfg.data_model != DEFAULT_MODEL:  # a DM1 release stays exactly as it always was
                body["data_model"] = cfg.data_model
            wanted[(part, after)] = (len(entries), (json.dumps(body, indent=1) + "\n").encode())
    target_of = lambda part, after: releases / (late_name_of(part) if after else name_of(part))
    # Every list is judged before anything is written.
    for key, (_, content) in wanted.items():
        target = target_of(*key)
        if target.is_file() and target.read_bytes() != content:
            raise ReleaseError(f"the release of part {key[0]} exists and differs. It is never rewritten.")
    published = {False: [], True: []}
    for (part, after), (_, content) in wanted.items():
        target = target_of(part, after)
        if not target.is_file():
            write_file(target, content, layout.atomic)
            published[after].append(part)
    result = {"published": published[False], "files": {part: found[0] for (part, after), found in wanted.items() if not after}}
    return {**result, "late": published[True]} if late else result


def check_entry(entry: object, data_model: str = DEFAULT_MODEL) -> dict:
    """Input: one entry of a release list and the data model. Output: it, when safe to use. Raises ReleaseError."""
    if not isinstance(entry, dict) or set(entry) != ENTRY_KEYS:
        raise ReleaseError("a release entry does not have exactly the expected fields.")
    found = PATH.fullmatch(entry["path"]) if isinstance(entry["path"], str) else None
    if not found or found[1] != entry["feed"] or entry["feed"] not in contract.feeds(data_model):
        raise ReleaseError(f"a release names a file that is not an input file: {entry['path']!r}")
    numbers_ok = all(type(entry[k]) is int and entry[k] >= 0 for k in ("rows", "bytes"))
    if not numbers_ok or not re.fullmatch(r"[0-9a-f]{64}", str(entry["sha256"])):
        raise ReleaseError(f"the release facts of {entry['path']} are not usable.")
    return entry


def read_releases(releases: Path, data_model: str = DEFAULT_MODEL) -> list[dict]:
    """Input: the releases folder and the data model the caller loads. Output: every released file, each with its part number.

    Under DM2 each entry also says so. Raises ReleaseError when the lists are missing a part, unreadable, repeated,
    unsafe, or made for another data model than the caller's (a DM2 release is never read as DM1, nor the reverse).
    """
    paths = sorted(releases.glob("part=*.json"))
    if [p.name for p in paths] != [name_of(n) for n in range(1, len(paths) + 1)]:
        raise ReleaseError("the release lists are not numbered 1, 2, 3 with none missing.")
    # Late arrivals come after every part's own list: they are a later release of rows the earlier lists did not hold.
    after = sorted(releases.glob("late-part=*.json"))
    numbered = [(n, path) for n, path in enumerate(paths, 1)]
    for path in after:
        match = re.fullmatch(r"late-part=([0-9]{4})\.json", path.name)
        if not match or not 1 <= int(match[1]) <= len(paths):
            raise ReleaseError(f"{path.name} is not the late release of a released part.")
        numbered.append((int(match[1]), path))
    found, seen = [], set()
    for number, path in numbered:
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
            valid = body["release_format"] == FORMAT and body["part"] == number
            entries = list(body["source_files"])
            made_for = body.get("data_model", DEFAULT_MODEL)
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ReleaseError(f"{path.name} cannot be read.") from error
        if not valid or not entries:
            raise ReleaseError(f"{path.name} is empty or is not the list it is named after.")
        if made_for != data_model:
            raise ReleaseError(f"{path.name} was made for data model {made_for}, but data model {data_model} is being loaded.")
        for entry in entries:
            check_entry(entry, data_model)
            if entry["path"] in seen:
                raise ReleaseError(f"{entry['path']} is released twice.")
            seen.add(entry["path"])
            found.append({**entry, "part": number, **({"data_model": data_model} if data_model != DEFAULT_MODEL else {})})
    return found
