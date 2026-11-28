"""Adding data in parts (D-074, D-075). Every dataset here stays at or below the approved pilot size."""

import hashlib
import json
import shutil
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from aml_platform import model
from aml_platform.cloud import DATASETS, job
from aml_platform.generator import writer
from aml_platform.generator.__main__ import main
from aml_platform.generator.batches import build_batch
from aml_platform.generator.config import HALF_PART, ConfigError, GeneratorConfig
from aml_platform.generator.population import account_facts, primary_account_index
from aml_platform.generator.scenarios import plan
from aml_platform.generator.storage import read_rows
from aml_platform.quality import leakage
from aml_platform.quality.report import render, run_checks, save_results

PILOT = GeneratorConfig()
# The pilot's data before parts existed. Change it only when the data is MEANT to change, with a
# decision in DECISIONS.md: it is the proof that adding parts did not alter existing data.
PILOT_FINGERPRINT = "bd91b055ffd131c75b76633ba6fa965f92d065e08c45e8c15b726babb8c61844"
# The half-size set, also recorded before parts existed.
HALF_FINGERPRINT = "c8379cde4ab99e9a70330ce4d0a0b7d60c963792e4ea8063a1876a5c61ef346e"
CODES = [code for code, _ in model.typologies()]


def file_hashes(out: Path) -> dict[str, str]:
    """Every file of a dataset except the run history, which gains a record on every run."""
    return {
        p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in out.rglob("*")
        if p.is_file() and "monitoring" not in p.parts
    }


def rows_of_part(out: Path, area: str, name: str, part: int) -> list[dict]:
    return [
        row
        for batch in HALF_PART.part_batches(part)
        for path in (out / area / name / f"batch={batch:04d}").glob("*.parquet")
        for row in read_rows(path)
    ]


@pytest.fixture(scope="module")
def grown(tmp_path_factory):
    """Part 1 made first, part 2 added afterwards. Keeps what part 1 looked like before."""
    out = tmp_path_factory.mktemp("grown")
    writer.generate(HALF_PART, out, parts=1)
    before = file_hashes(out)
    summary = writer.generate(HALF_PART, out, parts=2)
    return out, before, summary


@pytest.fixture
def copy(grown, tmp_path):
    """A two-part dataset that a test may damage."""
    target = tmp_path / "copy"
    shutil.copytree(grown[0], target)
    return target


@pytest.fixture(scope="module")
def two_part_outcome(grown):
    return run_checks(grown[0])


# ── nothing that exists changes ──
def test_the_pilot_made_as_one_part_is_still_exactly_the_same_data(tmp_path):
    summary = writer.generate(PILOT, tmp_path / "pilot")
    assert (summary["parts"], summary["fingerprint"]) == (1, PILOT_FINGERPRINT)


def test_adding_a_part_changes_no_existing_file(grown):
    out, before, summary = grown
    after = file_hashes(out)
    assert summary["written"] == list(HALF_PART.part_batches(2))
    assert all(after[name] == value for name, value in before.items())
    assert len(after) > len(before)


def test_the_fingerprint_covers_every_part(grown):
    """Comparing two-part runs with each other missed a fingerprint that stopped after part 1."""
    out, _, summary = grown
    assert writer.dataset_fingerprint(out, HALF_PART, parts=1) == HALF_FINGERPRINT
    assert summary["fingerprint"] != HALF_FINGERPRINT
    assert writer.dataset_fingerprint(out, HALF_PART) == summary["fingerprint"]


def test_two_parts_at_once_equal_one_part_and_then_another(grown, tmp_path):
    at_once = writer.generate(HALF_PART, tmp_path / "once", parts=2)
    assert at_once["fingerprint"] == grown[2]["fingerprint"]


def test_a_batch_never_depends_on_how_many_parts_are_planned():
    assert build_batch(HALF_PART, 3, parts=2) == build_batch(HALF_PART, 3, parts=50)


def test_a_batch_beyond_the_planned_parts_is_refused():
    with pytest.raises(ValueError, match="batch must be 0 to 4"):
        build_batch(HALF_PART, 5, parts=2)


# ── the parts fit together ──
def test_the_two_parts_together_pass_every_check(two_part_outcome):
    assert two_part_outcome.usable and two_part_outcome.parts == 2
    assert not two_part_outcome.failed_rules and not two_part_outcome.wrong_findings
    assert two_part_outcome.cfg.customers == 1000 and two_part_outcome.recipe == HALF_PART
    assert "The dataset has 2 parts" in render(two_part_outcome)


@pytest.mark.parametrize(
    "feed, column",
    [
        ("customer", "customer_id"),
        ("account", "account_id"),
        ("payment_transaction", "transaction_id"),
        ("counterparty", "counterparty_id"),
        ("device", "device_id"),
        ("investigation_case_history", "case_id"),
        ("watchlist_entry", "watchlist_entry_id"),
    ],
)
def test_no_id_is_repeated_between_parts(grown, feed, column):
    first = {r[column] for r in rows_of_part(grown[0], "landing", feed, 1)}
    second = {r[column] for r in rows_of_part(grown[0], "landing", feed, 2)}
    assert first and second and not first & second


def test_money_reaches_earlier_parts_but_earlier_parts_never_point_forward(grown):
    out = grown[0]
    own = {
        p: {r["account_id"] for r in rows_of_part(out, "landing", "account", p)} for p in (1, 2)
    }

    def touching(part: int, other: int) -> int:
        return sum(
            bool({r["originator_account_id"], r["beneficiary_account_id"]} & own[other])
            for r in rows_of_part(out, "landing", "payment_transaction", part)
        )

    assert touching(1, 2) == 0 and touching(2, 1) > 0


def test_accounts_of_a_later_part_can_be_computed_from_their_position_alone(grown):
    saved = {r["account_id"] for r in rows_of_part(grown[0], "landing", "account", 2)}
    computed = {
        account_facts(HALF_PART, n).account_id
        for n in range(HALF_PART.accounts, 2 * HALF_PART.accounts)
    }
    assert computed == saved
    assert primary_account_index(HALF_PART, HALF_PART.customers) == HALF_PART.accounts


def test_every_part_has_exactly_the_recipe(grown):
    out = grown[0]
    wanted = {
        "customer": HALF_PART.customers,
        "account": HALF_PART.accounts,
        "payment_transaction": HALF_PART.payments,
        "investigation_case_history": HALF_PART.past_cases,
        "legacy_alert": HALF_PART.legacy_alerts,
    }
    for part in (1, 2):
        found = {name: len(rows_of_part(out, "landing", name, part)) for name in wanted}
        assert found == wanted, part
        stories = Counter(
            (s["typology_code"], s["is_illicit"])
            for s in rows_of_part(out, "eval", "scenario", part)
        )
        assert stories == {
            (code, illicit): 1 if illicit == "true" else 5
            for code in CODES
            for illicit in ("true", "false")
        }


def test_story_numbers_continue_and_both_variants_are_used_across_parts():
    first, second = (plan(HALF_PART, CODES, part) for part in (1, 2))
    slots = lambda dealt: [s for batch in dealt.values() for s in batch]
    assert sorted(first) == [1, 2] and sorted(second) == [3, 4]
    assert not {s.number for s in slots(first)} & {s.number for s in slots(second)}
    assert {s.variant for s in slots(first) + slots(second)} == {"A", "B"}


def test_the_hint_tests_start_blocking_by_the_size_of_the_whole_dataset():
    """With the size of one part, they would never start blocking however many parts were added."""
    assert not leakage.enforced(PILOT.whole_dataset(9))
    assert leakage.enforced(PILOT.whole_dataset(10))
    assert PILOT.whole_dataset(1) == PILOT


# ── stopping and starting again ──
def test_a_stop_while_adding_a_part_then_restart_gives_the_same_data(grown, tmp_path):
    out = tmp_path / "stopped"
    writer.generate(HALF_PART, out, parts=1)
    partial = writer.generate(HALF_PART, out, parts=2, stop_after=1)
    assert (partial["status"], partial["written"], partial["fingerprint"]) == ("PARTIAL", [3], None)
    finished = writer.generate(HALF_PART, out, parts=2)
    assert finished["written"] == [4]
    assert finished["fingerprint"] == grown[2]["fingerprint"]
    writer.verify_dataset(out, HALF_PART, parts=2)


def test_a_crash_before_a_receipt_while_adding_loses_and_doubles_nothing(grown, tmp_path):
    out = tmp_path / "crashed"
    writer.generate(HALF_PART, out, parts=1)
    with pytest.raises(KeyboardInterrupt):
        writer.write_batch(
            HALF_PART, out, 3, writer.run_identity(HALF_PART), fail_before_receipt=True
        )
    summary = writer.generate(HALF_PART, out, parts=2)
    assert summary["written"] == [3, 4] and summary["fingerprint"] == grown[2]["fingerprint"]
    writer.verify_dataset(out, HALF_PART, parts=2)


@pytest.mark.parametrize("batch", [2, 3])
def test_a_half_written_receipt_is_repaired_even_while_adding(grown, tmp_path, batch):
    """Batch 2 ends part 1 and batch 3 starts part 2. A crash can cut either receipt short."""
    out = tmp_path / "half"
    writer.generate(HALF_PART, out, parts=2, stop_after=batch + 1)
    receipt = writer.receipt_path(out, batch)
    receipt.write_text(receipt.read_text()[:30])
    summary = writer.generate(HALF_PART, out, parts=2)
    if batch == 3:
        assert summary["written"] == [3, 4]
    assert summary["fingerprint"] == grown[2]["fingerprint"]


def test_a_stop_right_between_two_parts_continues_with_the_second(grown, tmp_path):
    out = tmp_path / "between"
    writer.generate(HALF_PART, out, parts=2, stop_after=3)
    assert writer.started_parts(out, HALF_PART) == 1
    assert writer.generate(HALF_PART, out, parts=2)["fingerprint"] == grown[2]["fingerprint"]


# ── finished parts never change ──
def damage(out: Path, batch: int, how: str) -> None:
    victim = next((out / "landing" / "customer" / f"batch={batch:04d}").glob("*.parquet"))
    if how == "change":
        victim.write_bytes(victim.read_bytes() + b"x")
    else:
        victim.unlink()


@pytest.mark.parametrize("how", ["change", "delete"])
def test_a_damaged_earlier_part_is_refused_and_nothing_is_written(copy, how):
    damage(copy, 1, how)
    before = file_hashes(copy)
    with pytest.raises(writer.OutputError, match="part 1 is finished and must never change"):
        writer.generate(HALF_PART, copy, parts=2)
    assert file_hashes(copy) == before


def test_adding_on_top_of_a_damaged_complete_part_is_refused(tmp_path):
    out = tmp_path / "one"
    writer.generate(HALF_PART, out, parts=1)
    damage(out, 2, "change")
    before = file_hashes(out)
    with pytest.raises(writer.OutputError, match="must never change"):
        writer.generate(HALF_PART, out, parts=2)
    assert file_hashes(out) == before


def test_a_newest_part_that_was_never_accepted_may_be_rebuilt(grown, copy):
    damage(copy, 4, "change")
    summary = writer.generate(HALF_PART, copy, parts=2)
    assert summary["written"] == [4] and summary["fingerprint"] == grown[2]["fingerprint"]


def test_asking_for_fewer_parts_than_exist_is_refused(copy):
    with pytest.raises(writer.OutputError, match="Parts are never removed"):
        writer.generate(HALF_PART, copy, parts=1)


def test_zero_parts_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="at least one part"):
        writer.generate(HALF_PART, tmp_path / "none", parts=0)


@pytest.mark.parametrize(
    "changes", [{"payments": 6000}, {"seed": 7}, {"past_cases": 30}, {"business_share": 0.1}]
)
def test_the_recipe_of_a_dataset_cannot_change_when_adding(copy, changes):
    with pytest.raises(writer.OutputError, match="different settings or code"):
        writer.generate(replace(HALF_PART, **changes), copy, parts=3)


def test_a_dataset_with_an_unfinished_part_cannot_be_checked(tmp_path):
    out = tmp_path / "unfinished"
    writer.generate(HALF_PART, out, parts=2, stop_after=4)
    with pytest.raises(writer.OutputError, match="incomplete"):
        run_checks(out)


# ── saved is not the same as accepted ──
def check_and_save(out: Path, **options):
    outcome = run_checks(out)
    save_results(out, outcome, **options)
    return outcome


def test_nothing_is_accepted_before_the_checks_run(grown):
    assert writer.accepted_parts(grown[0]) == {}


def test_parts_that_pass_the_checks_are_accepted_once(copy):
    outcome = check_and_save(copy)
    accepted = writer.accepted_parts(copy)
    assert sorted(accepted) == [1, 2]
    assert accepted[1]["check_run_id"].startswith("CHK_") and outcome.usable
    records = {p.name: p.read_bytes() for p in (copy / writer.ACCEPTED).iterdir()}
    check_and_save(copy)
    assert {p.name: p.read_bytes() for p in (copy / writer.ACCEPTED).iterdir()} == records


def test_adding_a_part_keeps_the_earlier_acceptance_and_does_not_accept_the_new_one(tmp_path):
    out = tmp_path / "grow"
    writer.generate(HALF_PART, out, parts=1)
    check_and_save(out)
    first = writer.accepted_parts(out)[1]
    writer.generate(HALF_PART, out, parts=2)
    assert writer.accepted_parts(out) == {1: first}
    check_and_save(out)
    assert sorted(writer.accepted_parts(out)) == [1, 2]
    assert writer.accepted_parts(out)[1] == first


def test_a_dataset_that_fails_a_check_gets_no_part_accepted(copy, monkeypatch):
    outcome = run_checks(copy)
    monkeypatch.setattr(type(outcome), "usable", property(lambda self: False))
    save_results(copy, outcome)
    assert writer.accepted_parts(copy) == {}


def test_a_caller_with_another_failed_check_can_hold_back_acceptance(copy):
    check_and_save(copy, accept=False)
    assert writer.accepted_parts(copy) == {}


def test_a_changed_accepted_part_is_never_rebuilt_and_fails_the_check(copy):
    check_and_save(copy)
    damage(copy, 4, "change")  # the newest part, which could be rebuilt before it was accepted
    with pytest.raises(writer.OutputError, match="must never change"):
        writer.generate(HALF_PART, copy, parts=2)
    with pytest.raises(writer.OutputError, match="changed after it was written"):
        run_checks(copy)


def test_a_part_rewritten_with_new_receipts_is_still_caught(copy):
    """Matching receipts are not enough: the acceptance record remembers what was accepted."""
    check_and_save(copy)
    path = writer.receipt_path(copy, 4)
    receipt = json.loads(path.read_text())
    receipt["content_sha256"] = "0" * 64
    path.write_text(json.dumps(receipt))
    with pytest.raises(writer.OutputError, match="accepted part 2 has changed or is missing"):
        run_checks(copy)


def test_an_accepted_part_that_disappears_completely_is_noticed(copy):
    check_and_save(copy)
    for batch in HALF_PART.part_batches(2):
        writer.receipt_path(copy, batch).unlink()
        for folder in copy.glob(f"*/*/batch={batch:04d}"):
            shutil.rmtree(folder)
    with pytest.raises(writer.OutputError, match="accepted part 2 has changed or is missing"):
        run_checks(copy)
    with pytest.raises(writer.OutputError, match="Parts are never removed"):
        writer.generate(HALF_PART, copy, parts=1)


def test_an_unreadable_acceptance_record_is_not_ignored(copy):
    check_and_save(copy)
    (copy / writer.ACCEPTED / "part=0001.json").write_text("{cut")
    with pytest.raises(writer.OutputError, match="cannot be read"):
        run_checks(copy)


def test_acceptance_is_not_kept_where_the_input_files_are(copy):
    check_and_save(copy)
    assert not list((copy / "landing").rglob("part=*.json"))


# ── in Databricks (pretend Spark) ──
def test_in_databricks_a_failed_spark_check_stops_acceptance(tmp_path, monkeypatch):
    from test_platform_cloud import FakeSpark

    # The quick "half" test recipe: what matters here is whether the part is accepted.
    monkeypatch.setitem(DATASETS["normal"], "recipe", "half")

    good, bad = tmp_path / "good", tmp_path / "bad"
    for volumes, failing in ((good, {}), (bad, {("silver_account", "`account_id`"): 3})):
        spark = FakeSpark(volumes)
        spark.failing = failing
        job.main(["--step", "normal1", "--volumes-root", str(volumes)], spark=spark)
    catalog = DATASETS["normal"]["catalog"]
    assert sorted(writer.accepted_parts(job.layout_for(str(good), catalog))) == [1]
    assert writer.accepted_parts(job.layout_for(str(bad), catalog)) == {}


# ── the command line ──
def test_the_command_line_adds_a_part_and_says_what_was_accepted(tmp_path, capsys):
    out = str(tmp_path / "cli")
    assert main(["run", "--out", out, "--recipe", "half", "--parts", "1"]) == 0
    assert main(["run", "--out", out, "--recipe", "half", "--parts", "2"]) == 0
    assert "wrote batches [3, 4]" in capsys.readouterr().out
    assert main(["check", "--out", out, "--report", str(tmp_path / "r.md")]) == 0
    assert "parts: 2 | accepted: [1, 2]" in capsys.readouterr().out
    assert main(["run", "--out", out, "--recipe", "half", "--parts", "1"]) == 2
    assert "Parts are never removed" in capsys.readouterr().out
