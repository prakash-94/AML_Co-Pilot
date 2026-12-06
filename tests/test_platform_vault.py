"""Seed and sealed-data management (D-140): a sealed seed is drawn at random, kept out of the repository,
never printed, and handed out only after a pushed freeze manifest."""

import json
import re

import pytest

from aml_platform import vault
from aml_platform.vault import VaultError


def test_the_vault_draws_distinct_unused_seeds_and_publishes_only_hashes(tmp_path, capsys):
    published = vault.init_sealed(tmp_path)
    assert set(published) == {"6C-C", "6C-D"} and all(re.fullmatch(r"[0-9a-f]{64}", h) for h in published.values())
    held = json.loads((tmp_path / "seeds" / "sealed_seeds.json").read_text(encoding="utf-8"))
    seeds = [d["seed"] for d in held.values()]
    assert len(set(seeds)) == 2 and not set(seeds) & vault.CONSUMED_SEEDS and not set(seeds) & set(vault.DEVELOPMENT_SEEDS.values())
    assert all(vault.SEED_RANGE[0] <= s < vault.SEED_RANGE[1] for s in seeds)
    for label, d in held.items():  # the published hash really commits to the kept seed
        assert published[label] == vault.commitment(label, d["seed"], d["nonce"])
    assert vault.commitments(tmp_path) == published
    assert {p.name for p in tmp_path.iterdir()} == set(vault.SUBFOLDERS)


def test_nothing_the_vault_prints_or_returns_to_a_caller_holds_a_seed(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("AML_VAULT", str(tmp_path))
    assert vault.main(["init"]) == 0
    printed = capsys.readouterr().out
    seeds = [str(d["seed"]) for d in json.loads((tmp_path / "seeds" / "sealed_seeds.json").read_text(encoding="utf-8")).values()]
    assert not any(s in printed for s in seeds) and printed.count("\n") == 2
    assert vault.main(["verify"]) == 0
    assert not any(s in capsys.readouterr().out for s in seeds)
    source = (vault.ROOT / "aml_platform" / "vault.py").read_text(encoding="utf-8")
    assert not re.search(r"write\(.*seed['\"\]]|print\(", source.replace('f"{label} {value}\\n"', ""))


def test_sealed_seeds_are_never_replaced(tmp_path):
    vault.init_sealed(tmp_path)
    before = (tmp_path / "seeds" / "sealed_seeds.json").read_text(encoding="utf-8")
    with pytest.raises(VaultError, match="never replaced"):
        vault.init_sealed(tmp_path)
    assert (tmp_path / "seeds" / "sealed_seeds.json").read_text(encoding="utf-8") == before


def git_answers(tracked=True, changed=False, pushed=True):
    """Output: a fake git for the unlock rule."""
    def run(*args):
        if args[0] == "ls-files":
            return (0 if tracked else 1), ""
        if args[0] == "status":
            return 0, "M x" if changed else ""
        return (0 if pushed else 1), ""
    return run


def test_a_sealed_seed_is_handed_out_only_after_a_pushed_unchanged_freeze_manifest(tmp_path):
    vault.init_sealed(tmp_path)
    for kwargs in ({"tracked": False}, {"changed": True}, {"pushed": False}):
        with pytest.raises(VaultError, match="stay closed"):
            vault.sealed_seed("6C-C", tmp_path, git_answers(**kwargs))
    seed = vault.sealed_seed("6C-C", tmp_path, git_answers())
    assert isinstance(seed, int) and seed not in vault.CONSUMED_SEEDS
    with pytest.raises(VaultError, match="not a sealed"):
        vault.sealed_seed("6C-A", tmp_path, git_answers())


def test_a_seed_of_an_earlier_dataset_is_refused_and_the_development_seeds_are_fresh():
    for used in (20261126, 31000001, 32000001, 33000001, 34000001, 35000001):
        with pytest.raises(VaultError):
            vault.check_seed(used)
    for label, seed in vault.DEVELOPMENT_SEEDS.items():
        vault.check_seed(seed)
        assert label.startswith("6C-") and seed not in vault.CONSUMED_SEEDS
    with pytest.raises(VaultError):
        vault.check_seed(61000001, extra_consumed=frozenset({61000001}))


def test_the_vault_is_outside_the_repository_by_default(monkeypatch):
    monkeypatch.delenv("AML_VAULT", raising=False)
    assert vault.ROOT not in vault.vault_folder().parents and vault.vault_folder() != vault.ROOT
