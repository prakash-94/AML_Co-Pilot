"""Collects the reviewer's report: strict form, counts for the builder, revision requests for the writer (D-154).

The report may hold only a typology, a held-out id, an overlap level and axes, so nothing of a template can travel in it.
The people who build the system see counts per typology. A revision request names a template id and axes, never a
development template.
"""

import json
import shutil
from collections import Counter
from pathlib import Path

from aml_platform.heldout import SETS, TYPOLOGIES, HeldOutError, seal

LEVELS = ("none", "partial", "high")
AXES = ("shape", "speed", "accounts", "hides_by")
REPORT = "overlap.json"
NOTES = "notes.md"
REQUESTS = "revision_requests.json"


def read_report(path: Path) -> list[dict]:
    """Input: the reviewer's report. Output: its entries. Raises HeldOutError (counts only) unless it holds exactly one
    entry per held-out template with only the allowed words."""
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as error:
        raise HeldOutError(f"the report cannot be read: {type(error).__name__}") from None
    if not isinstance(entries, list):
        raise HeldOutError("the report is not a list")
    bad = sum(not _allowed(entry) for entry in entries)
    if bad:
        raise HeldOutError(f"{bad} entries use keys or words that are not allowed")
    keys = [(e["typology"], e["id"]) for e in entries]
    wanted = {(t, i) for t in TYPOLOGIES for i in SETS}
    if len(keys) != len(set(keys)) or set(keys) != wanted:
        raise HeldOutError(f"the report must judge each of the {len(wanted)} held-out templates once; it holds {len(set(keys) & wanted)}")
    return entries


def _allowed(entry: object) -> bool:
    """Output: whether one entry has exactly the four keys and only listed words."""
    if not isinstance(entry, dict) or set(entry) != {"typology", "id", "overlap", "axes"}:
        return False
    axes = entry["axes"]
    return (
        entry["typology"] in TYPOLOGIES and entry["id"] in SETS and entry["overlap"] in LEVELS
        and isinstance(axes, list) and all(a in AXES for a in axes) and (entry["overlap"] != "none" or not axes)
    )


def collect(reviewer_folder: Path, vault: Path, writer_folder: Path) -> dict[str, dict[str, int]]:
    """Moves the report into the vault beside the revision it judged, asks the writer to revise every `high` one, and
    removes the held-out copies from the reviewer's folder. Output: typology -> how many were none, partial and high."""
    report = reviewer_folder / "report"
    entries = read_report(report / REPORT)
    sealed = seal.latest(vault)
    kept = vault / "templates" / f"review-of-{sealed.name}"
    if kept.exists():
        raise HeldOutError("this revision already has a review; seal a new revision before another one")
    kept.mkdir()
    for name in (REPORT, NOTES):
        if (report / name).exists():
            shutil.move(str(report / name), kept / name)
    requests = [{k: e[k] for k in ("typology", "id", "axes")} for e in entries if e["overlap"] == "high"]
    (writer_folder / REQUESTS).write_text(json.dumps(requests, indent=1), encoding="utf-8")
    shutil.rmtree(reviewer_folder / "heldout", ignore_errors=True)
    (reviewer_folder / "signature_overlap.json").unlink(missing_ok=True)
    return {t: {level: Counter(e["overlap"] for e in entries if e["typology"] == t)[level] for level in LEVELS} for t in TYPOLOGIES}
