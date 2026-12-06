"""Seed and sealed-data management for stage 6C (D-140).

Development seeds are plain numbers written in the documents. The sealed seeds are drawn at random,
kept in a vault folder OUTSIDE the repository, and never printed: only a hash commitment of each
(label, seed and a random nonce) is published, so that at the final evaluation the seeds can be shown
to have been fixed in advance. The code hands a sealed seed out only after a freeze manifest has been
committed and pushed (the same rule as the scoring program, D-123). Nothing here prints a seed.

Vault layout (a folder next to the repository, never inside it, never committed):
    seeds/sealed_seeds.json        the sealed seeds and their nonces
    templates/                      held-out scenario templates written by the independent agent
    data/                           the sealed datasets, once they are made
    answer_key_checksums/           checksums of the sealed answer-key files, taken when they are made
"""

import hashlib
import json
import os
import secrets
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUBFOLDERS = ("seeds", "templates", "data", "answer_key_checksums")
DEVELOPMENT_SEEDS = {"6C-A": 61000001, "6C-B": 62000001}
SEALED_LABELS = ("6C-C", "6C-D")
# Seeds of datasets already made or used (stages 2 to 6B). New datasets may never reuse one.
CONSUMED_SEEDS = frozenset({20261126, 31000001, 32000001, 33000001, 34000001, 35000001})
FREEZE_MANIFEST = "docs/platform/FREEZE_MANIFEST.json"
REMOTE = "origin/production-hardening"
SEED_RANGE = (100_000_000, 999_999_999)


class VaultError(RuntimeError):
    """A vault operation is refused."""


def vault_folder() -> Path:
    """Output: the vault folder: the AML_VAULT variable if set, else a folder next to the repository."""
    return Path(os.environ.get("AML_VAULT") or ROOT.parent / "AML_vault")


def commitment(label: str, seed: int, nonce: str) -> str:
    """Output: the hash that is published instead of the seed."""
    return hashlib.sha256(f"{label}:{seed}:{nonce}".encode()).hexdigest()


def check_seed(seed: int, extra_consumed: frozenset = frozenset()) -> None:
    """Raises VaultError when a seed was already used by an earlier dataset."""
    if seed in CONSUMED_SEEDS or seed in extra_consumed:
        raise VaultError("that seed belongs to a dataset that was already made")


def init_sealed(folder: Path | None = None, labels: tuple[str, ...] = SEALED_LABELS) -> dict[str, str]:
    """Draws the sealed seeds and keeps them in the vault. Output: label -> commitment (never a seed).

    Raises VaultError when the vault already holds seeds: they are never replaced.
    """
    folder = folder or vault_folder()
    target = folder / "seeds" / "sealed_seeds.json"
    if target.exists():
        raise VaultError("the vault already holds sealed seeds; they are never replaced")
    for name in SUBFOLDERS:
        (folder / name).mkdir(parents=True, exist_ok=True)
    taken = set(DEVELOPMENT_SEEDS.values())
    drawn: dict[str, dict] = {}
    for label in labels:
        while True:
            seed = SEED_RANGE[0] + secrets.randbelow(SEED_RANGE[1] - SEED_RANGE[0])
            if seed not in CONSUMED_SEEDS and seed not in taken:
                break
        taken.add(seed)
        drawn[label] = {"seed": seed, "nonce": secrets.token_hex(16)}
    target.write_text(json.dumps(drawn), encoding="utf-8")
    return {label: commitment(label, d["seed"], d["nonce"]) for label, d in drawn.items()}


def commitments(folder: Path | None = None) -> dict[str, str]:
    """Output: label -> commitment, recomputed from the vault (for checking what was published)."""
    held = json.loads(((folder or vault_folder()) / "seeds" / "sealed_seeds.json").read_text(encoding="utf-8"))
    return {label: commitment(label, d["seed"], d["nonce"]) for label, d in held.items()}


def git(*args: str) -> tuple[int, str]:
    """Output: (exit code, output) of one git command in the repository."""
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)
    return done.returncode, done.stdout.strip()


def unlocked(run_git=git) -> bool:
    """Output: whether a freeze manifest is committed, unchanged and pushed (so sealed data may be opened)."""
    if run_git("ls-files", "--error-unmatch", FREEZE_MANIFEST)[0]:
        return False
    if run_git("status", "--porcelain", "--", FREEZE_MANIFEST)[1]:
        return False
    return run_git("merge-base", "--is-ancestor", "HEAD", REMOTE)[0] == 0


def sealed_seed(label: str, folder: Path | None = None, run_git=git) -> int:
    """Output: a sealed seed. Raises VaultError unless the freeze manifest is committed and pushed."""
    if label not in SEALED_LABELS:
        raise VaultError(f"{label} is not a sealed dataset")
    if not unlocked(run_git):
        raise VaultError("the sealed seeds stay closed until a freeze manifest is committed and pushed")
    held = json.loads(((folder or vault_folder()) / "seeds" / "sealed_seeds.json").read_text(encoding="utf-8"))
    return int(held[label]["seed"])


def main(argv: list[str] | None = None) -> int:
    """`python -m aml_platform.vault init` draws the sealed seeds and prints only their commitments."""
    import sys

    args = argv if argv is not None else sys.argv[1:]
    if args == ["init"]:
        for label, value in init_sealed().items():
            sys.stdout.write(f"{label} {value}\n")
        return 0
    if args == ["verify"]:
        for label, value in commitments().items():
            sys.stdout.write(f"{label} {value}\n")
        return 0
    sys.stdout.write("usage: python -m aml_platform.vault init | verify\n")
    return 2


if __name__ == "__main__":
    import sys

    sys.exit(main())
