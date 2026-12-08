"""Generator versions, the c6 profile, dataset manifests and dataset locks (D-144).

The default recipes keep their saved settings, their configuration hashes and their answer-key version 0.1.0 exactly
as they were (the numbers below were recorded before the c6 profile existed, from the tagged baseline). The c6 profile
is a distinct, versioned profile. A locked dataset is read-only. The pinned pilot and half-size fingerprints are tested
in tests/test_platform_parts.py and are not repeated here.

A small c6 dataset (the dry-run recipe, 500 customers) is made once for the whole file.
"""

import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path

import pyarrow
import pytest

from aml_platform.generator import manifest, writer
from aml_platform.generator.__main__ import main
from aml_platform.generator.batches import build_batch
from aml_platform.generator.config import (
    C6_DEV,
    C6_DRY,
    GENERATOR_VERSION,
    GENERATOR_VERSION_C6,
    HALF_PART,
    NORMAL_HALF,
    RECIPES,
    ConfigError,
    GeneratorConfig,
    version_for,
)
from aml_platform.generator.writer import OutputError

# Recorded from the baseline, before the c6 profile existed: recipe -> (configuration hash, sha256 of its saved
# settings as JSON, sha256 of its run identity without the code fingerprint). Change them only with a decision.
DM1_RECIPE_HASHES = {
    "pilot": ("78035eab9cc2085a", "78035eab9cc2085a741599d0f33f10468ed0406c3b0626cacaa192c7c72d1f91", "09329d7c6a5dc6471b2d4a16e1a3b4b7c56b791a8b5d333b4a87e3bdb33920c7"),
    "half": ("bb35f77e7a7cb884", "bb35f77e7a7cb884ecd6192379b97efe1f2e51baffb4c128ef397ca3392dab9c", "44ad11925cbe534f8d9c59cdecf95a2d0efe609e2e1e69c63d35bdabeabd95a2"),
    "normal": ("c075ff236f940477", "c075ff236f9404778ca3898243207ad8268b621707436e7b71a7a853aaa512c0", "823358bed82ce740d18edb06674b39b908c36f36497cc7e8d7b0b7eeac420066"),
    "normal-half": ("bfce4e4bc54b245c", "bfce4e4bc54b245c1a356d6d99df3807af854167ef50d83235a93c464efe0e0b", "51b658681af8d7828ef497b05b9f7d42007d7d9a3517ab6a4f4659a47f7f83a2"),
}
COMMIT = "abc1234"  # a clean commit, standing in for the real one so the tests do not depend on the working tree


def sha(text: str) -> str:
    """Output: the sha256 of the text."""
    return hashlib.sha256(text.encode()).hexdigest()


def identity_without_code(cfg: GeneratorConfig) -> dict:
    """Output: the run identity of a recipe without its code fingerprint (which changes with every code edit)."""
    return {k: v for k, v in writer.run_identity(cfg).items() if k != "code"}


def snapshot(folder: Path) -> dict[str, str]:
    """Output: every file under a folder -> its sha256."""
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


# ---------- the default recipes are exactly what they were ----------


@pytest.mark.parametrize("name", sorted(DM1_RECIPE_HASHES))
def test_the_original_recipes_keep_their_settings_and_hashes(name):
    cfg = RECIPES[name]
    fingerprint, settings_sha, identity_sha = DM1_RECIPE_HASHES[name]
    assert cfg.profile == "v1" and cfg.data_model == "DM1"
    assert "profile" not in cfg.as_dict()
    assert cfg.fingerprint() == fingerprint
    assert sha(json.dumps(cfg.as_dict(), sort_keys=True)) == settings_sha
    assert sha(json.dumps(identity_without_code(cfg), sort_keys=True)) == identity_sha
    assert GeneratorConfig.from_dict(json.loads(json.dumps(cfg.as_dict()))) == cfg


def test_the_original_generator_still_reports_0_1_0_and_c6_reports_0_2_0():
    assert GENERATOR_VERSION == "0.1.0" and GENERATOR_VERSION_C6 == "0.2.0"
    for name in DM1_RECIPE_HASHES:
        assert version_for(RECIPES[name]) == "0.1.0"
        assert writer.run_identity(RECIPES[name])["generator_version"] == "0.1.0"
    for cfg in (C6_DEV, C6_DRY):
        assert version_for(cfg) == "0.2.0"
        assert writer.run_identity(cfg)["generator_version"] == "0.2.0"
        assert writer.run_identity(cfg)["settings"]["profile"] == "c6"


def test_the_c6_recipes_are_the_approved_ones():
    assert RECIPES["c6-dev"] is C6_DEV and RECIPES["c6-dry"] is C6_DRY
    assert (C6_DEV.name, C6_DEV.seed, C6_DEV.profile, C6_DEV.data_model) == ("c6-dev", 61000001, "c6", "DM2")
    # D-150: exactly these settings differ from the recipe each one grew from
    differs = lambda one, base: {k for k in set(one.as_dict()) | set(base.as_dict()) if one.as_dict().get(k) != base.as_dict().get(k)}
    approved = {"name", "seed", "profile", "period_days", "history_days", "business_share", "counterparties_per_batch", "party_mix", "scenario_plan"}
    assert differs(C6_DEV, NORMAL_HALF) == approved | {"payments"}
    assert (C6_DRY.name, C6_DRY.profile, C6_DRY.data_model) == ("c6-dry", "c6", "DM2")
    assert differs(C6_DRY, HALF_PART) == approved | {"exact_business_quota", "transfers", "payments"} and C6_DRY.payments == 10000
    assert C6_DRY.seed not in (61000001, 62000001)  # a dry run is never a development dataset
    for cfg in (C6_DEV, C6_DRY):
        cfg.validate()
        assert GeneratorConfig.from_dict(json.loads(json.dumps(cfg.as_dict()))) == cfg
        assert cfg.fingerprint() not in {v[0] for v in DM1_RECIPE_HASHES.values()}


def test_an_unknown_profile_is_refused():
    with pytest.raises(ConfigError, match="profile"):
        replace(HALF_PART, profile="c7").validate()


def test_the_answer_key_says_0_1_0_for_the_default_profile_and_0_2_0_for_c6():
    old = build_batch(HALF_PART, 1)
    new = build_batch(C6_DRY, 1)
    assert {r["generator_version"] for r in old[("eval", "scenario")]} == {"0.1.0"}
    assert {r["generator_version"] for r in new[("eval", "scenario")]} == {"0.2.0"}


def test_the_default_profile_writes_no_dm2_column_or_table_and_c6_fills_the_ones_built_so_far():
    old = build_batch(HALF_PART, 1)
    new = build_batch(C6_DRY, 1)
    reference = build_batch(C6_DRY, 0)
    assert not {name for _, name in old} & {"scenario_template", "scenario_link", "watchlist_alias", "commodity_price_history"}
    assert "identifier_type" not in old[("landing", "watchlist_entry")][0]
    assert "arrived_late" not in old[("eval", "scenario_record")][0]
    # steps 5 to 7 (D-150 to D-153) fill aliases, templates, links, late flags and the price history
    assert new[("eval", "scenario_template")] and new[("eval", "scenario_link")]
    assert reference[("landing", "watchlist_alias")] and reference[("landing", "commodity_price_history")]
    assert any(r["identifier_type"] for r in reference[("landing", "watchlist_entry")])
    assert {r["arrived_late"] for r in new[("eval", "scenario_record")]} == {None, "true", "false"}  # None: not a payment
    # the DM1 columns of every table are the same, in the same order, under both profiles
    for key, rows in old.items():
        assert list(new[key][0])[: len(rows[0])] == list(rows[0]), key


def test_the_same_recipe_gives_different_rows_under_the_two_profiles():
    v1 = writer._build_unit(replace(C6_DRY, profile="v1", scenario_plan=""), [1])[1]
    c6 = writer._build_unit(C6_DRY, [1])[1]
    assert v1 != c6


# ---------- a finished c6 dataset, its manifest and its lock ----------


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """Output: (folder, summary) of one small finished c6 dataset. Treat it as read-only; tests copy it."""
    folder = tmp_path_factory.mktemp("c6_dry") / "dataset"
    summary = writer.generate(C6_DRY, folder)
    assert summary["status"] == "SUCCEEDED"
    return folder, summary


@pytest.fixture
def copy_of(made, tmp_path):
    """Output: a private copy of the finished dataset that a test may damage."""
    target = tmp_path / "copy"
    shutil.copytree(made[0], target)
    return target


@pytest.fixture
def locked(copy_of):
    """Output: a private copy that is locked."""
    manifest.lock_dataset(copy_of, C6_DRY, commit=COMMIT)
    return copy_of


def test_a_c6_dataset_writes_its_version_and_profile(made):
    identity = writer.read_identity(made[0])
    assert (identity["generator_version"], identity["settings"]["profile"]) == ("0.2.0", "c6")


def test_the_manifest_holds_the_approved_metadata_and_every_files_checksum(made):
    folder, summary = made
    record = manifest.build_manifest(folder, C6_DRY, 1, COMMIT)
    assert (record["generator_version"], record["data_model"], record["profile"]) == ("0.2.0", "DM2", "c6")
    assert (record["git_commit"], record["seed"], record["seed_commitment"]) == (COMMIT, C6_DRY.seed, None)
    assert record["config_hash"] == C6_DRY.fingerprint() and record["settings"] == C6_DRY.as_dict()
    assert record["code_fingerprint"] == writer.code_fingerprint()
    assert record["dependencies"] == {"python": record["dependencies"]["python"], "pyarrow": pyarrow.__version__}
    assert record["dependencies"]["python"].count(".") == 2
    assert record["dataset_fingerprint"] == summary["fingerprint"] and record["parts"] == 1
    layout = writer.Layout.of(folder)
    on_disk = sorted(layout.relative(f) for f in layout.data_files())
    assert sorted(record["files"]) == on_disk and on_disk
    for relative, facts in record["files"].items():
        data = layout.path(relative).read_bytes()
        assert facts["sha256"] == hashlib.sha256(data).hexdigest() and facts["bytes"] == len(data)


def test_the_manifest_is_reproducible_and_holds_no_time(made):
    first = manifest.manifest_text(manifest.build_manifest(made[0], C6_DRY, 1, COMMIT))
    again = manifest.manifest_text(manifest.build_manifest(made[0], C6_DRY, 1, COMMIT))
    assert first == again
    assert not any(word in first.lower() for word in ("locked_at", "created", "timestamp"))


def test_a_sealed_manifest_names_the_commitment_and_never_the_seed(made):
    record = manifest.build_manifest(made[0], C6_DRY, 1, COMMIT, sealed_commitment="6C-C")
    text = manifest.manifest_text(record)
    assert record["seed"] is None and record["seed_commitment"] == "6C-C" and "seed" not in record["settings"]
    assert str(C6_DRY.seed) not in text


def test_a_c6_manifest_differs_from_a_default_manifest_of_the_same_sizes(made):
    record = manifest.build_manifest(made[0], C6_DRY, 1, COMMIT)
    assert record["config_hash"] != HALF_PART.fingerprint()
    assert (record["data_model"], record["profile"]) != ("DM1", "v1")


def test_locking_writes_the_manifest_and_a_lock_that_matches_it(locked):
    layout = writer.Layout.of(locked)
    lock = writer.read_lock(locked)
    assert lock["manifest_sha256"] == hashlib.sha256((layout.private / writer.MANIFEST_NAME).read_bytes()).hexdigest()
    assert (lock["generator_version"], lock["data_model"], lock["profile"], lock["git_commit"], lock["parts"]) == ("0.2.0", "DM2", "c6", COMMIT, 1)
    assert lock["code_fingerprint"] == writer.code_fingerprint() and lock["config_hash"] == C6_DRY.fingerprint()
    assert manifest.verify_lock(locked, C6_DRY) == []
    assert main(["verify", "--out", str(locked)]) == 0


def test_a_dataset_can_be_locked_only_once(locked):
    with pytest.raises(OutputError, match="already locked"):
        manifest.lock_dataset(locked, C6_DRY, commit=COMMIT)


@pytest.mark.parametrize("commit", ["unknown", "abc1234+uncommitted", ""])
def test_only_a_clean_known_commit_can_be_locked(copy_of, commit):
    with pytest.raises(OutputError, match="clean"):
        manifest.lock_dataset(copy_of, C6_DRY, commit=commit)
    assert writer.read_lock(copy_of) is None


def test_a_dataset_made_with_other_settings_cannot_be_locked_with_these(copy_of):
    with pytest.raises(OutputError, match="settings"):
        manifest.lock_dataset(copy_of, replace(C6_DRY, seed=1), commit=COMMIT)


def test_an_unfinished_dataset_cannot_be_locked(tmp_path):
    folder = tmp_path / "partial"
    assert writer.generate(C6_DRY, folder, stop_after=1)["status"] == "PARTIAL"
    with pytest.raises(OutputError):
        manifest.lock_dataset(folder, C6_DRY, commit=COMMIT)
    assert writer.read_lock(folder) is None


def test_an_unlocked_dataset_has_nothing_to_verify(copy_of):
    with pytest.raises(OutputError, match="not locked"):
        manifest.verify_lock(copy_of)


def test_a_locked_dataset_is_never_written_to_even_with_the_same_code_and_settings(locked):
    before = snapshot(locked)
    with pytest.raises(OutputError, match="locked"):
        writer.generate(C6_DRY, locked)
    with pytest.raises(OutputError, match="locked"):
        writer.generate(C6_DRY, locked, parts=2)  # not even to add a part
    assert snapshot(locked) == before


def test_a_locked_dataset_refuses_changed_settings_and_says_so(locked):
    before = snapshot(locked)
    with pytest.raises(OutputError, match="settings differ"):
        writer.generate(replace(C6_DRY, seed=2), locked)
    assert snapshot(locked) == before


def test_a_locked_dataset_refuses_a_changed_code_identity_and_says_so(locked, monkeypatch):
    monkeypatch.setattr(writer, "code_fingerprint", lambda: "0" * 16)
    before = snapshot(locked)
    with pytest.raises(OutputError, match="generator code is not the code"):
        writer.generate(C6_DRY, locked)
    assert snapshot(locked) == before
    assert any("generator code" in p for p in manifest.verify_lock(locked, C6_DRY))


def test_a_missing_file_is_found_and_refused(locked):
    layout = writer.Layout.of(locked)
    victim = min(layout.data_files())
    name = layout.relative(victim)
    victim.unlink()
    assert f"missing: {name}" in manifest.verify_lock(locked, C6_DRY)
    with pytest.raises(OutputError, match="missing"):
        writer.generate(C6_DRY, locked)
    assert not victim.exists()  # nothing was repaired


def test_a_modified_file_is_found_by_its_checksum_and_refused(locked):
    layout = writer.Layout.of(locked)
    victim = min(layout.data_files())
    name = layout.relative(victim)
    victim.write_bytes(victim.read_bytes() + b"x")
    assert f"changed after the lock: {name}" in manifest.verify_lock(locked, C6_DRY)
    with pytest.raises(OutputError, match="changed after the lock"):
        writer.generate(C6_DRY, locked)
    assert main(["verify", "--out", str(locked)]) == 1


def test_a_file_added_to_a_locked_dataset_is_found(locked):
    layout = writer.Layout.of(locked)
    source = min(layout.data_files())
    extra = source.parent.parent / "batch=0099" / source.name
    extra.parent.mkdir(parents=True)
    shutil.copy(source, extra)
    assert any(p.startswith("not in the manifest") for p in manifest.verify_lock(locked, C6_DRY))


def test_a_changed_manifest_or_run_identity_is_found(locked):
    layout = writer.Layout.of(locked)
    path = layout.private / writer.MANIFEST_NAME
    path.write_text(path.read_text(encoding="utf-8").replace('"parts": 1', '"parts": 9'), encoding="utf-8")
    assert any("changed after the lock" in p and writer.MANIFEST_NAME in p for p in manifest.verify_lock(locked, C6_DRY))
    config = layout.private / "run_config.json"
    config.write_text(config.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert any("run_config.json changed" in p for p in manifest.verify_lock(locked, C6_DRY))


def test_no_part_can_be_accepted_on_a_locked_dataset(locked):
    with pytest.raises(OutputError, match="locked"):
        writer.accept_parts(locked, C6_DRY, 1, "CHK_TEST")


def test_the_lock_command_refuses_a_dirty_tree_and_locks_a_clean_one(copy_of, monkeypatch):
    monkeypatch.setattr(writer, "code_version", lambda: COMMIT + "+uncommitted")
    assert main(["lock", "--out", str(copy_of)]) == 2
    assert writer.read_lock(copy_of) is None
    monkeypatch.setattr(writer, "code_version", lambda: COMMIT)
    assert main(["lock", "--out", str(copy_of)]) == 0
    assert writer.read_lock(copy_of)["git_commit"] == COMMIT
    assert main(["verify", "--out", str(copy_of)]) == 0
