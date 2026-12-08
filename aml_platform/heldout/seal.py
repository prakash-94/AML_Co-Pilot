"""Seals the held-out files into the vault and detects any later change (D-154).

Each sealing makes a numbered revision folder in `<vault>/templates/` with a manifest of file hashes; earlier revisions
are kept. Only the manifest's own hash is meant to be written in the project. Only the `templates` folder of the vault is
read or written here, never the seeds.
"""

import hashlib
import json
import shutil
from pathlib import Path

from aml_platform.heldout import TYPOLOGIES, HeldOutError, check, file_name

MANIFEST = "manifest.json"


def revisions(vault: Path) -> list[Path]:
    """Output: the revision folders in the vault, oldest first."""
    return sorted((vault / "templates").glob("revision-[0-9][0-9]"))


def latest(vault: Path) -> Path:
    """Output: the newest revision. Raises HeldOutError when nothing has been sealed."""
    found = revisions(vault)
    if not found:
        raise HeldOutError("nothing has been sealed yet")
    return found[-1]


def digest(path: Path) -> str:
    """Output: the SHA-256 of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seal(writer_folder: Path, vault: Path, plays: int = check.PLAYS) -> dict:
    """Moves a complete, passing set of held-out files from the writer's folder into a new revision.

    Output: {"revision", "templates", "manifest_sha256"}. Raises HeldOutError, saying only how many have problems, when
    the set is incomplete or fails the check.
    """
    out = writer_folder / "out"
    counts, details = check.check(out, plays)
    if not check.passed(counts):
        check.write_report(writer_folder, details)
        raise HeldOutError(f"not sealed: {counts['passing']} of {counts['expected']} templates pass; details are in the writer's folder")
    target = vault / "templates" / f"revision-{len(revisions(vault)) + 1:02d}"
    target.mkdir(parents=True)
    names = [file_name(t) for t in TYPOLOGIES]
    for name in names:
        shutil.copyfile(out / name, target / name)
    files = {name: digest(target / name) for name in names}
    if any(files[name] != digest(out / name) for name in names):
        raise HeldOutError("a copy differs from its original; nothing was removed from the writer's folder")
    body = json.dumps({"revision": target.name, "templates": counts["found"], "files": files}, indent=1, sort_keys=True)
    (target / MANIFEST).write_text(body, encoding="utf-8")
    # nothing held-out stays outside the vault, including a report that may quote it
    for name in names:
        (out / name).unlink()
    (writer_folder / check.REPORT).unlink(missing_ok=True)
    return {"revision": target.name, "templates": counts["found"], "manifest_sha256": digest(target / MANIFEST)}


def verify(vault: Path) -> list[dict]:
    """Output: per revision, its manifest hash and how many files changed, went missing or were added since sealing."""
    out = []
    for folder in revisions(vault):
        manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
        present = {p.name for p in folder.glob("*.json")} - {MANIFEST}
        out.append({
            "revision": folder.name,
            "manifest_sha256": digest(folder / MANIFEST),
            "changed": sum(digest(folder / n) != h for n, h in manifest["files"].items() if n in present),
            "missing": len(set(manifest["files"]) - present),
            "added": len(present - set(manifest["files"])),
        })
    return out


def reopen(vault: Path, writer_folder: Path) -> int:
    """Copies the latest sealed files back into the writer's folder for a revision. Output: how many files.

    Raises HeldOutError when the writer's folder already holds files: they are never overwritten.
    """
    source, out = latest(vault), writer_folder / "out"
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise HeldOutError("the writer's folder already holds files; seal or remove them first")
    names = [file_name(t) for t in TYPOLOGIES]
    for name in names:
        shutil.copyfile(source / name, out / name)
    return len(names)
