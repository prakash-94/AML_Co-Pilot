"""Stage 6C-3 (D-158): the full-size rehearsal program, on a small c6 dataset made in a temporary folder.

The chain, its stop rules and its refusals. The dataset here is the small dry-run recipe, locked for real; the checks
that only a development dataset may be rehearsed are lowered just enough to let it in.
"""

import json
import shutil
import time
from collections import namedtuple
from dataclasses import replace
from pathlib import Path

import pytest

from aml_platform import rehearsal, vault
from aml_platform.generator import manifest, writer
from aml_platform.generator.config import C6_DEV, C6_DRY, NORMAL_HALF

SMALL = replace(C6_DRY, payments=5000)
COMMIT = "0123456789abcdef0123456789abcdef01234567"
Usage = namedtuple("Usage", "total used free")


@pytest.fixture(scope="module")
def locked(tmp_path_factory):
    """One accepted, locked part of the small c6 dataset."""
    folder = tmp_path_factory.mktemp("rehearsal_data") / "data"
    writer.generate(SMALL, folder, parts=1, save_by="part")
    writer.accept_parts(folder, SMALL, 1, "CHK_TEST")
    manifest.lock_dataset(folder, SMALL, commit=COMMIT)
    return folder


@pytest.fixture(scope="module")
def rehearsed(locked, tmp_path_factory):
    """The whole rehearsal of it, once."""
    out = tmp_path_factory.mktemp("rehearsal_out") / "run"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rehearsal, "CYCLE", 1)
        patch.setattr(vault, "DEVELOPMENT_SEEDS", {"practice": SMALL.seed})
        patch.setattr(rehearsal, "DISK_FLOOR_BYTES", 0)
        done = rehearsal.run(locked, out, say=lambda line: None)
    return done, out


def test_the_whole_chain_passes_and_is_written_down(rehearsed):
    done, out = rehearsed
    assert (done["status"], done["problems"]) == ("PASSED", [])
    assert done["bronze"]["rows_loaded"] == done["bronze"]["released_rows"] == done["bronze"]["rows_compared_with_source"]
    assert done["bronze"]["second_load_added"] == 0 and done["bronze"]["value_check_proof_ok"] and done["bronze"]["late_releases"] == 1
    assert done["silver"]["rows"] > done["bronze"]["released_rows"] / 2 and done["silver"]["rows_held_in_quarantine"] == 0
    assert done["gold"]["tables"] == 18 and done["gold"]["second_calculator"]["rows"] > 0 and done["gold"]["cut_off"]["rows"] > 0
    assert done["lock_still_verifies"] and done["total_seconds"] > 0 and done["lowest_free_disk_gb"] > 0
    assert json.loads((out / "measurements.json").read_text(encoding="utf-8"))["status"] == "PASSED"


def test_it_runs_no_detection_and_leaves_the_data_as_it_was(rehearsed, locked):
    _, out = rehearsed
    assert not (out / "detection").exists()
    assert manifest.verify_lock(locked, SMALL) == []
    text = Path(rehearsal.__file__).read_text(encoding="utf-8")
    assert "aml_platform.detection" not in text and "answer_rows" not in text


@pytest.mark.parametrize(
    "change, found",
    [
        (lambda d: d["silver"].update(rows_held_in_quarantine=1), "quarantine"),
        (lambda d: d["bronze"].update(second_load_added=7), "exactly the released rows once"),
        (lambda d: d["bronze"].update(value_check_proof_ok=False), "value comparison"),
        (lambda d: d["gold"]["cut_off"].update(failed=["gold.x: 1 of 2"]), "gold cut_off"),
        (lambda d: d["gold"]["second_calculator"].update(rows=0), "judged nothing"),
        (lambda d: d["silver"].update(building_again_adds_nothing=False), "building again"),
    ],
)
def test_any_mandatory_result_that_is_wrong_fails_the_run(rehearsed, change, found):
    done = json.loads(json.dumps(rehearsed[0], default=str))
    change(done)
    assert any(found in problem for problem in rehearsal.problems(done))


# ---------- the owner's two stop rules ----------


def test_the_run_must_stop_below_ten_gigabytes_or_after_four_hours():
    assert rehearsal.DISK_FLOOR_BYTES == 10 * 10**9 and rehearsal.TIME_LIMIT_SECONDS == 4 * 3600
    assert rehearsal.reason_to_stop(11 * 10**9, 3600) is None
    assert "free disk" in rehearsal.reason_to_stop(9 * 10**9, 1)
    assert "4 hours" in rehearsal.reason_to_stop(50 * 10**9, 4 * 3600 + 1)


def test_the_watch_reports_the_first_reason_and_remembers_the_lowest_free_disk(tmp_path, monkeypatch):
    free = iter([20 * 10**9, 15 * 10**9, 9 * 10**9])
    monkeypatch.setattr(rehearsal.shutil, "disk_usage", lambda folder: Usage(0, 0, next(free, 9 * 10**9)))
    monkeypatch.setattr(rehearsal, "WATCH_EVERY_SECONDS", 0.01)
    told: list[str] = []
    watch = rehearsal.Watch(tmp_path, told.append)
    watch.start()
    until = time.perf_counter() + 5
    while not told and time.perf_counter() < until:
        time.sleep(0.01)
    watch.stop()
    assert len(told) == 1 and "free disk" in told[0] and watch.lowest_free == 9 * 10**9


def test_a_run_that_starts_with_too_little_disk_does_nothing(locked, tmp_path, monkeypatch):
    monkeypatch.setattr(rehearsal, "CYCLE", 1)
    monkeypatch.setattr(vault, "DEVELOPMENT_SEEDS", {"practice": SMALL.seed})
    monkeypatch.setattr(rehearsal, "DISK_FLOOR_BYTES", 10**18)
    done = rehearsal.run(locked, tmp_path / "run", say=lambda line: None)
    assert done["status"] == "STOPPED" and "free disk" in done["stopped_because"] and "bronze" not in done
    assert not (tmp_path / "run" / "volumes").exists()


# ---------- what may be rehearsed ----------


@pytest.mark.parametrize(
    "cfg, parts, lock_problems, why",
    [
        (NORMAL_HALF, 3, [], "development seed"),
        (replace(C6_DEV, seed=123456789), 3, [], "development seed"),  # a seed like a sealed one
        (C6_DRY, 3, [], "development seed"),
        (C6_DEV, 1, [], "3 parts"),
        (C6_DEV, 4, [], "3 parts"),
        (C6_DEV, 3, ["a file changed"], "lock does not verify"),
    ],
)
def test_only_a_whole_locked_development_dataset_is_admitted(monkeypatch, tmp_path, cfg, parts, lock_problems, why):
    monkeypatch.setattr(rehearsal, "read_settings", lambda folder: cfg)
    monkeypatch.setattr(rehearsal.writer, "started_parts", lambda folder, recipe: parts)
    monkeypatch.setattr(rehearsal.manifest, "verify_lock", lambda folder, recipe: lock_problems)
    with pytest.raises(rehearsal.RefusedError, match=why):
        rehearsal.admit(tmp_path)


@pytest.mark.parametrize("seed", [61000001, 62000001])
def test_both_development_datasets_are_admitted(monkeypatch, tmp_path, seed):
    monkeypatch.setattr(rehearsal, "read_settings", lambda folder: replace(C6_DEV, seed=seed))
    monkeypatch.setattr(rehearsal.writer, "started_parts", lambda folder, recipe: 3)
    monkeypatch.setattr(rehearsal.manifest, "verify_lock", lambda folder, recipe: [])
    assert rehearsal.admit(tmp_path).seed == seed


def test_an_unlocked_dataset_and_an_existing_folder_are_refused(locked, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rehearsal, "CYCLE", 1)
    monkeypatch.setattr(vault, "DEVELOPMENT_SEEDS", {"practice": SMALL.seed})
    plain = tmp_path / "unlocked"
    writer.generate(SMALL, plain, parts=1, save_by="part")
    assert rehearsal.main(["--data", str(plain), "--out", str(tmp_path / "o1")]) == 2
    assert rehearsal.main(["--data", str(locked), "--out", str(tmp_path)]) == 2
    assert capsys.readouterr().out.count("refused:") == 2


# ---------- Gold again from a saved Silver (D-159, C-090) ----------


@pytest.fixture
def small_rules(monkeypatch):
    """The small dataset is let in as the development dataset, and the disk floor is lowered for the test machine."""
    monkeypatch.setattr(rehearsal, "CYCLE", 1)
    monkeypatch.setattr(vault, "DEVELOPMENT_SEEDS", {"practice": SMALL.seed})
    monkeypatch.setattr(rehearsal, "DISK_FLOOR_BYTES", 0)


@pytest.fixture(scope="module")
def regolded(locked, rehearsed, tmp_path_factory):
    """Gold built again from the saved Silver of the rehearsal, once: (measurements, the new folder)."""
    out = tmp_path_factory.mktemp("regold_out") / "run"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rehearsal, "CYCLE", 1)
        patch.setattr(vault, "DEVELOPMENT_SEEDS", {"practice": SMALL.seed})
        patch.setattr(rehearsal, "DISK_FLOOR_BYTES", 0)
        done = rehearsal.regold(locked, rehearsed[1], out, say=lambda line: None)
    return done, out


def test_gold_built_again_from_the_saved_silver_leaves_silver_exactly_as_it_was(regolded, rehearsed):
    done, out = regolded
    assert (done["status"], done["problems"]) == ("PASSED", [])
    assert done["silver_unchanged"] is True and done["lock_still_verifies"] is True
    assert done["bronze"] == rehearsed[0]["bronze"] and done["silver"] == rehearsed[0]["silver"]  # carried, not run again
    assert done["gold"]["tables"] == 18 and done["gold"]["cut_off"]["rows"] > 0 and done["gold"]["cut_off"]["failed"] == []
    assert {"restore_saved", "table_hashes_before", "gold_build", "gold_proofs", "table_hashes", "save_gold"} <= set(done["stages"])
    assert not {"bronze_load", "silver_build"} & set(done["stages"])
    assert json.loads((out / "measurements.json").read_text(encoding="utf-8"))["status"] == "PASSED"


def test_gold_built_again_with_unchanged_code_gives_the_same_gold_values(regolded, rehearsed):
    done, _ = regolded
    before = rehearsed[0]["hashes"]
    # the build log and the proof rows record when and under which run they were made, so only they may differ
    assert set(done["gold_tables_changed"]) <= {"gold.build_log", "gold.proof_activity"}
    assert all(done["hashes"][name] == before[name] for name in before if name.startswith("silver"))


def test_the_saved_run_is_left_untouched(regolded, rehearsed):
    saved = rehearsed[1] / "gold"
    assert sorted(p.name for p in saved.iterdir()) == ["silver_standin.db", "silver_standin.json"]
    assert regolded[1] != rehearsed[1] and (regolded[1] / "gold" / "silver_standin.db").exists()


def test_a_silver_table_that_is_not_as_the_earlier_run_recorded_fails_the_run(locked, rehearsed, tmp_path, small_rules):
    source = tmp_path / "source"
    shutil.copytree(rehearsed[1], source, ignore=shutil.ignore_patterns("volumes", "releases"))
    path = source / "measurements.json"
    earlier = json.loads(path.read_text(encoding="utf-8"))
    earlier["hashes"]["silver.customer"] = "0" * 16
    path.write_text(json.dumps(earlier), encoding="utf-8")
    done = rehearsal.regold(locked, source, tmp_path / "again", say=lambda line: None)
    assert done["status"] == "FAILED" and done["silver_unchanged"] is False
    assert "a Silver table is not as it was" in done["problems"]


def test_gold_is_not_rebuilt_from_another_datasets_run_or_into_an_existing_folder(locked, rehearsed, tmp_path, small_rules):
    other = tmp_path / "other"
    shutil.copytree(rehearsed[1], other, ignore=shutil.ignore_patterns("volumes", "releases"))
    path = other / "measurements.json"
    earlier = json.loads(path.read_text(encoding="utf-8"))
    earlier["fingerprint"] = "f" * 64
    path.write_text(json.dumps(earlier), encoding="utf-8")
    with pytest.raises(rehearsal.RefusedError, match="not of this dataset"):
        rehearsal.regold(locked, other, tmp_path / "new", say=lambda line: None)
    with pytest.raises(ValueError, match="already exists"):
        rehearsal.regold(locked, rehearsed[1], tmp_path, say=lambda line: None)
    assert not (tmp_path / "new").exists()


def test_the_command_line_builds_gold_again_only_when_asked_and_refuses_an_unlocked_dataset(locked, rehearsed, tmp_path, small_rules, capsys):
    plain = tmp_path / "unlocked"
    writer.generate(SMALL, plain, parts=1, save_by="part")
    assert rehearsal.main(["--data", str(plain), "--out", str(tmp_path / "o"), "--gold-from", str(rehearsed[1])]) == 2
    assert "refused:" in capsys.readouterr().out


# ---------- The past-day proof on every month end, one fresh session each (D-160, C-088) ----------


def test_each_shard_takes_every_nth_month_end_and_together_the_shards_cover_all():
    from aml_platform import proofmatrix

    days = [f"2026-{m:02d}-28" for m in range(1, 8)]
    parts = [proofmatrix.shard_of(days, (i, 3)) for i in (1, 2, 3)]
    assert parts[0] == days[0::3] and sorted(day for part in parts for day in part) == days
    with pytest.raises(ValueError, match="does not exist"):
        proofmatrix.shard_of(days, (4, 3))


def test_every_month_end_of_a_saved_gold_is_proved_in_a_fresh_session(locked, rehearsed, tmp_path, small_rules):
    from aml_platform import proofmatrix

    done = proofmatrix.run(locked, rehearsed[1], tmp_path / "proofs", say=lambda line: None)
    assert done["status"] == "PASSED" and sorted(done["days"]) == done["month_ends_in_gold"] == done["chosen"]
    assert all(d["failed"] == [] and d["rows_checked"] > 0 for d in done["days"].values())
    saved = json.loads((tmp_path / "proofs" / "proofs.json").read_text(encoding="utf-8"))
    assert saved["status"] == "PASSED" and saved["fingerprint"] == rehearsed[0]["fingerprint"]
    assert sorted(p.name for p in (rehearsed[1] / "gold").iterdir()) == ["silver_standin.db", "silver_standin.json"]


def test_a_chosen_day_that_is_not_a_month_end_or_another_datasets_run_is_refused(locked, rehearsed, tmp_path, small_rules):
    from aml_platform import proofmatrix

    with pytest.raises(ValueError, match="not month ends"):
        proofmatrix.run(locked, rehearsed[1], tmp_path / "a", days=["2026-05-02"], say=lambda line: None)
    other = tmp_path / "other"
    shutil.copytree(rehearsed[1], other, ignore=shutil.ignore_patterns("volumes", "releases"))
    path = other / "measurements.json"
    earlier = json.loads(path.read_text(encoding="utf-8"))
    earlier["fingerprint"] = "f" * 64
    path.write_text(json.dumps(earlier), encoding="utf-8")
    with pytest.raises(rehearsal.RefusedError, match="not of this dataset"):
        proofmatrix.run(locked, other, tmp_path / "b", say=lambda line: None)
    with pytest.raises(ValueError, match="already exists"):
        proofmatrix.run(locked, rehearsed[1], tmp_path, say=lambda line: None)


def test_shards_are_merged_and_a_day_nobody_proved_is_listed(locked, rehearsed, tmp_path, small_rules):
    from aml_platform import proofmatrix

    every = proofmatrix.run(locked, rehearsed[1], tmp_path / "all", days=None, say=lambda line: None)["month_ends_in_gold"]
    first = proofmatrix.run(locked, rehearsed[1], tmp_path / "one", days=every[:1], say=lambda line: None)
    merged = proofmatrix.merge([tmp_path / "one"])
    assert list(merged["days"]) == every[:1] == list(first["days"]) and merged["missing"] == every[1:]
    assert proofmatrix.merge([tmp_path / "all"])["missing"] == []


def test_every_month_end_of_the_f2_tables_is_proved_in_a_fresh_session(locked, with_f2, tmp_path, small_rules):
    from aml_platform import proofmatrix

    done = proofmatrix.run(locked, with_f2[1], tmp_path / "f2proofs", say=lambda line: None, f2=True)
    assert done["status"] == "PASSED" and done["tables"] == "F2" and sorted(done["days"]) == done["month_ends_in_gold"]
    assert all(d["failed"] == [] and d["rows_checked"] > 0 for d in done["days"].values())


def test_the_command_line_refuses_an_unlocked_dataset(locked, tmp_path, small_rules, capsys):
    from aml_platform import proofmatrix

    plain = tmp_path / "unlocked"
    writer.generate(SMALL, plain, parts=1, save_by="part")
    assert proofmatrix.main(["--data", str(plain), "--from", str(tmp_path), "--out", str(tmp_path / "o")]) == 2
    assert "refused:" in capsys.readouterr().out


# ---------- Gold F2 group 4a built and proved from a saved Gold (D-161) ----------


@pytest.fixture(scope="module")
def with_f2(locked, rehearsed, tmp_path_factory):
    """F2 built and proved on the saved Gold of the rehearsal, once: (measurements, the new folder)."""
    from aml_platform import f2rehearsal

    out = tmp_path_factory.mktemp("f2_out") / "run"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rehearsal, "CYCLE", 1)
        patch.setattr(vault, "DEVELOPMENT_SEEDS", {"practice": SMALL.seed})
        patch.setattr(rehearsal, "DISK_FLOOR_BYTES", 0)
        done = f2rehearsal.run(locked, rehearsed[1], out, say=lambda line: None)
    return done, out


def test_f2_is_built_checked_and_proved_and_every_earlier_table_is_exactly_as_it_was(with_f2, rehearsed):
    done, out = with_f2
    assert (done["status"], done["problems"]) == ("PASSED", [])
    assert done["earlier_tables_unchanged"] is True and done["lock_still_verifies"] is True
    assert done["migrations"] == {"applied": ["M001", "M002", "M003", "M004"], "applying_again_adds_nothing": True}
    f2 = done["f2"]
    assert f2["fingerprint"].startswith(f2["f1_fingerprint"] + "-")  # exactly which builds were used
    assert f2["building_again_adds_nothing"] and f2["rows_total"] > 0 and all(f2["rows"].values())
    assert f2["checks"]["failed"] == [] and f2["checks"]["run"] > 50
    assert f2["second_calculator"]["failed"] == [] and f2["second_calculator"]["run"] >= 6
    cut = f2["cut_at_four_payments"]  # recorded beside the checks, and never a reason to fail (D-170)
    assert set(cut) == {"four_payment_paths", "paths_with_a_further_link", "report_rows"}
    assert 0 <= cut["paths_with_a_further_link"] <= min(cut["four_payment_paths"], cut["report_rows"])
    assert f2["cut_off"] and all(day["rows"] > 0 and day["failed"] == [] for day in f2["cut_off"].values())
    assert sorted(p.name for p in (rehearsed[1] / "gold").iterdir()) == ["silver_standin.db", "silver_standin.json"]
    assert (out / "gold" / "silver_standin.db").exists() and json.loads((out / "measurements.json").read_text())["status"] == "PASSED"


def test_the_f2_program_refuses_another_datasets_run_an_existing_folder_and_an_unlocked_dataset(locked, rehearsed, tmp_path, small_rules, capsys):
    from aml_platform import f2rehearsal

    other = tmp_path / "other"
    shutil.copytree(rehearsed[1], other, ignore=shutil.ignore_patterns("volumes", "releases"))
    path = other / "measurements.json"
    earlier = json.loads(path.read_text(encoding="utf-8"))
    earlier["fingerprint"] = "f" * 64
    path.write_text(json.dumps(earlier), encoding="utf-8")
    with pytest.raises(rehearsal.RefusedError, match="not of this dataset"):
        f2rehearsal.run(locked, other, tmp_path / "new", say=lambda line: None)
    with pytest.raises(ValueError, match="already exists"):
        f2rehearsal.run(locked, rehearsed[1], tmp_path, say=lambda line: None)
    plain = tmp_path / "unlocked"
    writer.generate(SMALL, plain, parts=1, save_by="part")
    assert f2rehearsal.main(["--data", str(plain), "--from", str(rehearsed[1]), "--out", str(tmp_path / "o")]) == 2
    assert "refused:" in capsys.readouterr().out


@pytest.mark.parametrize(
    "change, found",
    [
        (lambda d: d.update(earlier_tables_unchanged=False), "not exactly as it was"),
        (lambda d: d["migrations"].update(applying_again_adds_nothing=False), "applying the migrations again"),
        (lambda d: d["f2"].update(building_again_adds_nothing=False), "added rows"),
        (lambda d: d["f2"]["checks"].update(failed=["x"]), "f2 checks"),
        (lambda d: d["f2"]["second_calculator"].update(run=0), "judged nothing"),
        (lambda d: next(iter(d["f2"]["cut_off"].values())).update(failed=["y"]), "cut_off"),
        (lambda d: next(iter(d["f2"]["cut_off"].values())).update(rows=0), "judged nothing"),
    ],
)
def test_any_mandatory_f2_result_that_is_wrong_fails_the_run(with_f2, change, found):
    from aml_platform import f2rehearsal

    done = json.loads(json.dumps(with_f2[0], default=str))
    change(done)
    assert any(found in problem for problem in f2rehearsal.problems(done))


def test_the_f2_program_refuses_a_saved_gold_that_holds_old_way_f2_tables_and_changes_nothing(
    locked, rehearsed, tmp_path, capsys
):
    from aml_platform import f2rehearsal
    from aml_platform.cloud import job as cloud_job
    from aml_platform.gold import local
    from aml_platform.gold.local import GoldSpark
    from tests.test_platform_f2_migration import make_f2_the_old_way

    old = tmp_path / "old_rehearsal"  # as group 4a left a rehearsal: F2 tables made the old way
    shutil.copytree(rehearsed[1], old, ignore=shutil.ignore_patterns("volumes", "releases", "gold"))
    session = GoldSpark(tmp_path / "work")
    local.restore(session, rehearsed[1] / "gold")
    make_f2_the_old_way(cloud_job.sql_runner(session), rehearsal.GOLD)
    (old / "gold").mkdir()
    local.save(session, old / "gold")

    def files() -> dict[str, bytes]:
        """Output: every file of the saved rehearsal, with its content."""
        found = (p for p in old.rglob("*") if p.is_file())
        return {p.relative_to(old).as_posix(): p.read_bytes() for p in found}

    before = files()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rehearsal, "CYCLE", 1)
        patch.setattr(rehearsal, "DISK_FLOOR_BYTES", 0)
        patch.setattr(vault, "DEVELOPMENT_SEEDS", {"practice": SMALL.seed})
        with pytest.raises(rehearsal.RefusedError, match="was not changed.*already exist"):
            f2rehearsal.run(locked, old, tmp_path / "new", say=lambda line: None)
        again = ["--data", str(locked), "--from", str(old), "--out", str(tmp_path / "two")]
        assert f2rehearsal.main(again) == 2
    assert "refused:" in capsys.readouterr().out
    assert files() == before  # the saved rehearsal was only read
    for folder in ("new", "two"):
        state = json.loads((tmp_path / folder / "measurements.json").read_text(encoding="utf-8"))
        assert state["status"] == "ERROR" and "already exist" in state["error"]
        assert "migrations" not in state and "f2" not in state  # nothing was applied or built
        assert not (tmp_path / folder / "gold").exists()  # and nothing was saved


# ---------- Which F2 build a proof uses (stage 6C-4 step S3) ----------


def saved_copy(source, folder, change):
    """A copy of a saved rehearsal whose stand-in database has been changed by `change(session, run_sql)`."""
    from aml_platform.cloud import job as cloud_job
    from aml_platform.gold import local
    from aml_platform.gold.local import GoldSpark

    shutil.copytree(source, folder, ignore=shutil.ignore_patterns("volumes", "releases", "gold"))
    session = GoldSpark(folder.parent / f"{folder.name}_work")
    local.restore(session, source / "gold")
    change(session, cloud_job.sql_runner(session))
    (folder / "gold").mkdir()
    local.save(session, folder / "gold")
    return folder


def test_an_f2_proof_chooses_one_build_at_the_start_and_writes_down_exactly_which(
    locked, with_f2, tmp_path, small_rules, monkeypatch
):
    from aml_platform import proofmatrix

    chosen, used = [], []
    real_choice, real_proof = proofmatrix.lifecycle.proof_build, proofmatrix.f2_checks.cut_off

    def choose(*args):
        chosen.append(real_choice(*args))
        return chosen[-1]

    def prove(run_sql, places, number, f1_build, day):
        used.append((number, f1_build))
        return real_proof(run_sql, places, number, f1_build, day)

    monkeypatch.setattr(proofmatrix.lifecycle, "proof_build", choose)
    monkeypatch.setattr(proofmatrix.f2_checks, "cut_off", prove)
    done = proofmatrix.run(locked, with_f2[1], tmp_path / "p", shard=(1, 9), say=lambda line: None, f2=True)
    days = done["chosen"]
    assert len(chosen) == 1 and len(days) > 1 and used == [(chosen[0].f2_build, chosen[0].f1_build)] * len(days)
    said = json.loads((tmp_path / "p" / "proofs.json").read_text(encoding="utf-8"))["f2_build"]
    built = with_f2[0]["f2"]
    assert (said["f1_build"], said["f2_build"]) == (built["f1_build"], built["build"])
    assert (said["f1_fingerprint"], said["f2_fingerprint"]) == (built["f1_fingerprint"], built["fingerprint"])
    assert said["purpose"] == "historical proof" and done["status"] == "PASSED"


def test_a_withdrawn_build_is_not_proved(locked, with_f2, tmp_path, small_rules, capsys):
    from aml_platform import proofmatrix
    from aml_platform.gold.f2 import lifecycle

    def withdraw(session, run_sql):
        built = with_f2[0]["f2"]["build"]
        assert lifecycle.roll_back(session, run_sql, rehearsal.GOLD, built, "test", "2026-12-11 00:00:00") == "rolled_back"

    source = saved_copy(with_f2[1], tmp_path / "withdrawn", withdraw)
    with pytest.raises(lifecycle.NoProofBuild):
        proofmatrix.run(locked, source, tmp_path / "p", say=lambda line: None, f2=True)
    args = ["--data", str(locked), "--from", str(source), "--out", str(tmp_path / "q"), "--f2"]
    assert proofmatrix.main(args) == 2 and "refused:" in capsys.readouterr().out


def test_shards_that_proved_different_f2_builds_are_not_merged(tmp_path):
    from aml_platform import proofmatrix

    for name, number in (("a", 1), ("b", 2)):
        (tmp_path / name).mkdir()
        build_said = {"f1_build": 1, "f1_fingerprint": "x", "f2_build": number, "f2_fingerprint": "y"}
        found = {"days": {}, "month_ends_in_gold": [], "f2_build": build_said}
        (tmp_path / name / "proofs.json").write_text(json.dumps(found), encoding="utf-8")
    assert proofmatrix.merge([tmp_path / "a", tmp_path / "a"])["missing"] == []
    with pytest.raises(ValueError, match="different F2 builds"):
        proofmatrix.merge([tmp_path / "a", tmp_path / "b"])


def test_a_result_saved_before_m003_can_still_be_proved_and_is_not_touched(
    locked, rehearsed, tmp_path, small_rules, monkeypatch
):
    from aml_platform import proofmatrix
    from aml_platform.bronze import tables as bronze_tables
    from aml_platform.gold import local
    from aml_platform.gold.f2 import build, lifecycle, schema
    from aml_platform.migrations import REGISTRY, MigrationError
    from tests.test_platform_f2_migration import make_f2_the_old_way

    log = rehearsal.GOLD.table(schema.LOG_NAME)

    def as_group_4a_left_it(session, run_sql):
        make_f2_the_old_way(run_sql, rehearsal.GOLD)
        f1 = lifecycle.f1_fingerprint(run_sql, rehearsal.GOLD, 1)
        line = {"build": 1, "f1_build": 1, "fingerprint": f"{f1}-{'0' * 16}", "feature_set_version": "F2",
                "at": "2026-12-09 00:00:00"}
        columns = list(schema.LOG_COLUMNS)  # the six columns of that time: no note
        bronze_tables.append(session, run_sql, log, columns, [{**line, "status": "STARTED"}])
        inputs = build.Inputs(run_sql, rehearsal.GOLD, 1)
        build._fill(session, run_sql, rehearsal.GOLD, inputs, 1, "G4A", line["at"], lambda said: None)
        bronze_tables.append(session, run_sql, log, columns, [{**line, "status": "SUCCEEDED"}])

    old = saved_copy(rehearsed[1], tmp_path / "legacy", as_group_4a_left_it)

    def files() -> dict[str, bytes]:
        """Output: every file of the saved result, with its content."""
        return {p.name: p.read_bytes() for p in (old / "gold").iterdir()}

    before, sessions, real = files(), [], local.restore

    def restore(session, folder):
        sessions.append(session)
        real(session, folder)

    monkeypatch.setattr(proofmatrix.local, "restore", restore)
    done = proofmatrix.run(locked, old, tmp_path / "p", say=lambda line: None, f2=True)
    assert done["status"] == "PASSED" and all(d["rows_checked"] > 0 for d in done["days"].values())
    said = done["f2_build"]
    assert (said["purpose"], said["f2_code_current"], said["f1_code_current"]) == ("historical proof", False, True)
    assert files() == before and len(sessions) == 1 + len(done["days"])
    for session in sessions:
        assert not any(name.endswith(REGISTRY) for name in session.columns)  # no migration table was made
        assert [n for n, _ in session.columns[log]] == [n for n, _, _ in schema.LOG_COLUMNS]  # no note column
    from aml_platform.cloud import job as cloud_job

    with pytest.raises(MigrationError, match="apply the migrations"):  # and it is not current for serving
        lifecycle.serving_build(cloud_job.sql_runner(sessions[-1]), rehearsal.GOLD, 1)
