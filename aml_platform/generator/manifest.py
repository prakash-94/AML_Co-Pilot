"""Dataset manifests and locks (D-144).

A manifest is the full record of one finished dataset: which generator version, data model and profile made it, from
which Git commit, with which seed and settings, with which library versions, and the size and SHA-256 checksum of
every data file. It holds no time, so making it twice from the same files gives the same bytes.

A lock freezes a dataset: it stores the manifest's own checksum, the generator's code fingerprint and the settings'
hash. A locked dataset is read-only. The generator refuses to write to, resume, extend or repair it, and `verify_lock`
reports a changed code identity, changed settings, a missing file, a modified checksum or an unlisted file.

A sealed dataset's manifest keeps the vault's commitment id and never the seed.
"""

import hashlib
import json
import sys
from datetime import UTC, datetime

import pyarrow

from aml_platform.generator import writer
from aml_platform.generator.config import GeneratorConfig, version_for
from aml_platform.generator.storage import Layout, row_count, write_file

MANIFEST_VERSION = 1


def dependency_versions() -> dict[str, str]:
    """Output: the versions of the programs that decide what the data files hold (Python and the Parquet library)."""
    return {"python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}", "pyarrow": pyarrow.__version__}


def _clean_commit(commit: str) -> bool:
    """Input: a commit as code_version() writes it. Output: True when it names a real commit with no uncommitted changes."""
    return bool(commit) and commit != "unknown" and "uncommitted" not in commit


def build_manifest(place, cfg: GeneratorConfig, parts: int, commit: str, sealed_commitment: str | None = None) -> dict:
    """Input: a finished dataset, its settings, its number of parts, the Git commit and (for a sealed dataset) the vault's commitment id.

    Output: the manifest. It only reads. Raises OutputError when the dataset is not complete or its files do not match their receipts.
    """
    layout = Layout.of(place)
    writer.verify_dataset(layout, cfg, parts)
    try:
        fingerprint = writer.dataset_fingerprint(layout, cfg, parts)
    except FileNotFoundError as error:
        raise writer.OutputError("the dataset is not complete: a batch has no receipt") from error
    settings = cfg.as_dict()
    if sealed_commitment:
        settings.pop("seed")  # a sealed seed is secret; the commitment id stands in for it
    files = {}
    for file in sorted(layout.data_files()):
        files[layout.relative(file)] = {"rows": row_count(file), "bytes": file.stat().st_size, "sha256": writer.sha256_file(file)}
    return {
        "manifest_version": MANIFEST_VERSION,
        "dataset_name": cfg.name,
        "generator_version": version_for(cfg),
        "data_model": cfg.data_model,
        "profile": cfg.profile,
        "git_commit": commit,
        "seed": None if sealed_commitment else cfg.seed,
        "seed_commitment": sealed_commitment,
        "config_hash": cfg.fingerprint(),
        "settings": settings,
        "code_fingerprint": writer.code_fingerprint(),
        "dependencies": dependency_versions(),
        "parts": parts,
        "dataset_fingerprint": fingerprint,
        "identity_sha256": writer.sha256_file(layout.private / "run_config.json"),
        "files": files,
    }


def manifest_text(manifest: dict) -> str:
    """Input: a manifest. Output: its exact text (sorted keys, Unix line endings), the text whose checksum the lock holds."""
    return json.dumps(manifest, indent=1, sort_keys=True) + "\n"


def lock_dataset(place, cfg: GeneratorConfig, commit: str | None = None, sealed_commitment: str | None = None) -> dict:
    """Locks a finished dataset: writes its manifest and its lock file. Output: the lock record.

    Input: the dataset, its settings, the Git commit (default: the commit in use) and, for a sealed dataset, the vault's
    commitment id. Raises OutputError when the dataset is already locked, is not complete, does not match its receipts
    or settings, or when the commit is unknown or has uncommitted changes (a lock names the code that made the data).
    """
    layout = Layout.of(place)
    if writer.read_lock(layout) is not None:
        raise writer.OutputError(f"{layout.private} is already locked. A lock is never replaced.")
    commit = writer.code_version() if commit is None else commit  # an empty commit given on purpose is refused below, not replaced
    if not _clean_commit(commit):
        raise writer.OutputError(f"a dataset can be locked only from a clean, known commit (the code is at {commit!r}). Commit first.")
    identity = writer.read_identity(layout)
    if identity["settings"] != cfg.as_dict():
        raise writer.OutputError("these settings are not the ones the dataset was made with, so it cannot be locked with them")
    parts = writer.started_parts(layout, cfg)
    manifest = build_manifest(layout, cfg, parts, commit, sealed_commitment)
    text = manifest_text(manifest)
    write_file(layout.private / writer.MANIFEST_NAME, text.encode("utf-8"), layout.atomic)
    lock = {
        "lock_version": MANIFEST_VERSION,
        "manifest_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "code_fingerprint": manifest["code_fingerprint"],
        "config_hash": manifest["config_hash"],
        "generator_version": manifest["generator_version"],
        "data_model": manifest["data_model"],
        "profile": manifest["profile"],
        "git_commit": commit,
        "parts": parts,
        "locked_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    write_file(layout.private / writer.LOCK_NAME, (json.dumps(lock, indent=1, sort_keys=True) + "\n").encode("utf-8"), layout.atomic)
    return lock


def verify_lock(place, cfg: GeneratorConfig | None = None) -> list[str]:
    """Input: a dataset folder and, optionally, the settings it should have. Output: every way it differs from its lock (empty when it matches).

    It only reads. Raises OutputError when the dataset is not locked.
    """
    lock = writer.read_lock(place)
    if lock is None:
        raise writer.OutputError(f"{Layout.of(place).private} is not locked, so there is nothing to verify.")
    return writer.lock_problems(place, lock, writer.code_fingerprint(), cfg)
