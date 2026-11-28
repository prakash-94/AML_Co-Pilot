"""The synthetic data generator: sizes, repeatability, safe restarting, file layout and refusal to overwrite."""

import ast
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from aml_platform import model
from aml_platform.generator import batches, writer
from aml_platform.generator.__main__ import main
from aml_platform.generator.batches import build_batch
from aml_platform.generator.config import ConfigError, GeneratorConfig
from aml_platform.generator.population import account_facts, build_cell
from aml_platform.generator.reference import build
from aml_platform.generator.scenarios import PATTERNS, plan
from aml_platform.generator.seeded import opaque_id

PILOT = GeneratorConfig()


@pytest.fixture(scope="module")
def pilot(tmp_path_factory):
    out = tmp_path_factory.mktemp("pilot")
    summary = writer.generate(PILOT, out)
    return out, summary


def rows_of(out: Path, area: str, name: str) -> list[dict]:
    return [
        row
        for path in sorted((out / area / name).glob("batch=*/*.parquet"))
        for row in writer.read_rows(path)
    ]


# ── settings and ids ──
@pytest.mark.parametrize(
    "changes",
    [
        {"customers": 1001},
        {"accounts": 999},
        {"accounts": 2001},
        {"payments": 10001},
        {"history_days": 150},
        {"illicit_per_typology": 0},
        {"lookalikes_per_illicit": 0},
        {"counterparties_per_batch": 100},
        {"locations": 5},
    ],
)
def test_settings_that_cannot_work_are_refused(changes):
    with pytest.raises(ConfigError):
        replace(PILOT, **changes).validate()


def test_settings_survive_saving_and_loading():
    assert GeneratorConfig.from_dict(json.loads(json.dumps(PILOT.as_dict()))) == PILOT
    assert PILOT.fingerprint() != replace(PILOT, seed=1).fingerprint()


def test_a_total_shared_over_batches_adds_up():
    assert sum(PILOT.share(150, b) for b in range(1, PILOT.batches + 1)) == 150


def test_ids_repeat_for_the_same_input_and_differ_otherwise():
    assert opaque_id(1, "ACC", 5) == opaque_id(1, "ACC", 5)
    assert len({opaque_id(seed, "ACC", n) for seed in (1, 2) for n in range(500)}) == 1000
    assert opaque_id(1, "ACC", 5).startswith("ACC_") and len(opaque_id(1, "ACC", 5)) == 20


def test_an_account_can_be_computed_without_building_its_batch():
    """This is what lets one batch pay an account in another batch."""
    ref = build(PILOT, model.typologies())
    for account in build_cell(PILOT, ref, 3).accounts.values():
        alone = account_facts(PILOT, account.index)
        assert (alone.account_id, alone.currency, alone.opened_day) == (
            account.account_id,
            account.currency,
            account.opened_day,
        )


# ── the pilot ──
def test_the_pilot_has_exactly_the_requested_sizes(pilot):
    out, summary = pilot
    assert summary["status"] == "SUCCEEDED"
    assert len(rows_of(out, "landing", "customer")) == 1000
    assert len(rows_of(out, "landing", "account")) == 2000
    assert len(rows_of(out, "landing", "payment_transaction")) == 10000


def test_every_feed_has_exactly_the_approved_columns_and_only_text(pilot):
    out, _ = pilot
    feeds = model.feed_columns()
    assert {p.name for p in (out / "landing").iterdir()} == set(feeds)
    for path in (out / "landing").glob("*/batch=*/*.parquet"):
        schema = pq.ParquetFile(path).schema_arrow
        assert schema.names == feeds[path.parts[-3]], path
        assert all(field.type == pa.string() for field in schema), path


def test_each_batch_has_its_exact_share_of_payments(pilot):
    out, _ = pilot
    for batch in range(1, PILOT.batches + 1):
        path = out / "landing" / "payment_transaction" / f"batch={batch:04d}" / "part-0000.parquet"
        assert len(writer.read_rows(path)) == PILOT.payments_per_batch


def test_the_answer_key_is_written_outside_the_landing_folder(pilot):
    out, _ = pilot
    assert {p.name for p in (out / "eval").iterdir()} >= set(model.ANSWER_TABLES)
    assert not any(p.name in model.ANSWER_TABLES for p in (out / "landing").iterdir())


def test_personal_values_are_visibly_made_up(pilot):
    out, _ = pilot
    customers = rows_of(out, "landing", "customer")
    assert all(
        c["email"].endswith("@example.com") and c["phone_number"].startswith("SYN-PH-")
        for c in customers
    )
    assert all(
        c["national_id"] is None or c["national_id"].startswith("SYN-ID-") for c in customers
    )
    assert all(
        r["ip_address_text"].startswith("2001:db8:") for r in rows_of(out, "landing", "ip_address")
    )
    assert all(
        r["country_code"] == "US" or r["country_code"].startswith("X")
        for r in rows_of(out, "landing", "ref_country")
    )


# ── repeatability ──
def test_the_same_seed_gives_the_same_data(pilot, tmp_path):
    again = writer.generate(PILOT, tmp_path / "again")
    assert again["fingerprint"] == pilot[1]["fingerprint"]


def test_the_data_is_the_same_in_a_separate_program_run(pilot, tmp_path):
    """Python orders some collections differently in each run; that must never change the data."""
    root = Path(__file__).resolve().parents[1]
    found = []
    for hash_seed in ("1", "2"):
        out = tmp_path / hash_seed
        subprocess.run(
            [sys.executable, "-m", "aml_platform.generator", "run", "--out", str(out)],
            cwd=root,
            check=True,
            capture_output=True,
            env={**os.environ, "PYTHONHASHSEED": hash_seed},
        )
        found.append(writer.dataset_fingerprint(out, PILOT))
    assert found == [pilot[1]["fingerprint"]] * 2


def test_another_seed_gives_other_data(pilot, tmp_path):
    other = writer.generate(replace(PILOT, seed=7), tmp_path / "other")
    assert other["fingerprint"] != pilot[1]["fingerprint"]


def test_a_batch_can_be_rebuilt_on_its_own(pilot):
    out, _ = pilot
    rebuilt = build_batch(PILOT, 3)[("landing", "payment_transaction")]
    path = out / "landing" / "payment_transaction" / "batch=0003" / "part-0000.parquet"
    assert rebuilt == writer.read_rows(path)


def test_a_batch_number_outside_the_plan_is_refused():
    with pytest.raises(ValueError):
        build_batch(PILOT, PILOT.batches + 1)


# ── safe restarting ──
def test_a_stopped_run_finishes_later_with_identical_data(pilot, tmp_path):
    out = tmp_path / "stopped"
    first = writer.generate(PILOT, out, stop_after=2)
    assert (first["status"], first["written"], first["fingerprint"]) == ("PARTIAL", [0, 1], None)
    second = writer.generate(PILOT, out)
    assert (second["status"], second["skipped"], second["written"]) == (
        "SUCCEEDED",
        [0, 1],
        [2, 3, 4],
    )
    assert second["fingerprint"] == pilot[1]["fingerprint"]


def test_a_crash_before_the_receipt_makes_that_batch_run_again(pilot, tmp_path):
    out = tmp_path / "crashed"
    writer.generate(PILOT, out, stop_after=2)
    with pytest.raises(KeyboardInterrupt):
        writer.write_batch(PILOT, out, 2, writer.run_identity(PILOT), fail_before_receipt=True)
    assert not writer.receipt_path(out, 2).exists()
    summary = writer.generate(PILOT, out)
    assert 2 in summary["written"] and summary["fingerprint"] == pilot[1]["fingerprint"]


@pytest.mark.parametrize("damage", ["change", "delete"])
def test_a_damaged_or_missing_file_is_rebuilt(pilot, tmp_path, damage):
    out = tmp_path / damage
    writer.generate(PILOT, out)
    victim = out / "landing" / "customer" / "batch=0002" / "part-0000.parquet"
    if damage == "change":
        victim.write_bytes(victim.read_bytes() + b"x")
    else:
        victim.unlink()
    summary = writer.generate(PILOT, out)
    assert summary["written"] == [2] and summary["fingerprint"] == pilot[1]["fingerprint"]


def test_running_again_when_finished_writes_nothing(pilot):
    out, _ = pilot
    summary = writer.generate(PILOT, out)
    assert summary["written"] == [] and summary["rows_written"] == 0


def test_a_folder_with_other_files_is_refused_and_left_alone(tmp_path):
    keep = tmp_path / "my_notes.txt"
    keep.write_text("do not touch")
    with pytest.raises(writer.OutputError):
        writer.generate(PILOT, tmp_path)
    assert keep.read_text() == "do not touch" and [p.name for p in tmp_path.iterdir()] == [
        "my_notes.txt"
    ]


def test_a_folder_made_with_other_settings_is_refused(tmp_path):
    writer.generate(PILOT, tmp_path / "d", stop_after=1)
    before = sorted(p.stat().st_mtime_ns for p in (tmp_path / "d" / "landing").rglob("*.parquet"))
    with pytest.raises(writer.OutputError):
        writer.generate(replace(PILOT, seed=99), tmp_path / "d")
    assert (
        sorted(p.stat().st_mtime_ns for p in (tmp_path / "d" / "landing").rglob("*.parquet"))
        == before
    )


def test_a_change_to_the_code_also_counts_as_a_different_run(tmp_path, monkeypatch):
    writer.generate(PILOT, tmp_path / "d", stop_after=1)
    monkeypatch.setattr(writer, "code_fingerprint", lambda: "something-else")
    with pytest.raises(writer.OutputError):
        writer.generate(PILOT, tmp_path / "d")


def test_every_run_adds_a_run_record_that_obeys_the_model(tmp_path):
    writer.generate(PILOT, tmp_path, stop_after=1)
    writer.generate(PILOT, tmp_path)
    runs = [
        writer.read_rows(p)[0] for p in (tmp_path / "monitoring" / "pipeline_run").glob("*.parquet")
    ]
    assert sorted(r["run_status"] for r in runs) == ["PARTIAL", "SUCCEEDED"]
    table = model.tables()["monitoring.pipeline_run"]
    assert all(set(r) == {c["name"] for c in table["columns"]} for r in runs)
    allowed = next(rule for rule in table["checks"] if rule.startswith("layer"))
    assert all(r["layer"] == "GENERATION" for r in runs) and "'GENERATION'" in allowed


# ── the plan of planted patterns ──
def test_the_plan_gives_every_typology_its_scenarios_with_matching_look_alikes():
    slots = [s for batch in plan(PILOT, [c for c, _ in model.typologies()]).values() for s in batch]
    assert len(slots) == 144 and set(PATTERNS) == {c for c, _ in model.typologies()}
    for code in PATTERNS:
        mine = [s for s in slots if s.typology == code]
        assert sum(s.illicit for s in mine) == 2 and sum(not s.illicit for s in mine) == 10
        assert {s.variant for s in mine if s.illicit} == {"A", "B"}


def test_the_batch_number_does_not_decide_which_scenarios_are_laundering():
    """Dealing in a fixed order once put every laundering scenario in the same two batches."""
    for seed in range(20):
        dealt = plan(replace(PILOT, seed=seed), [c for c, _ in model.typologies()])
        assert sum(any(s.illicit for s in slots) for slots in dealt.values()) >= 3, seed


@pytest.mark.parametrize("seed", [5, 15])
def test_seeds_that_once_failed_now_build(seed):
    """Seed 5 once had too few eligible companies; seed 15 once chose 'new' accounts that were not new."""
    for batch in range(1, PILOT.batches + 1):
        build_batch(replace(PILOT, seed=seed), batch)


def test_the_sizes_are_settings(tmp_path):
    """A smaller size than the pilot: growing beyond the pilot needs the owner's approval."""
    smaller = replace(
        PILOT,
        name="custom",
        customers=500,
        accounts=1000,
        payments=5000,
        illicit_per_typology=1,
        past_cases=25,
        legacy_alerts=75,
    )
    assert writer.generate(smaller, tmp_path)["status"] == "SUCCEEDED"
    assert len(rows_of(tmp_path, "landing", "customer")) == 500
    assert len(rows_of(tmp_path, "landing", "payment_transaction")) == 5000
    assert len(rows_of(tmp_path, "eval", "scenario")) == 12 * 6


# ── fairness between planted and normal data (found by planting bugs: no test noticed these) ──
def test_planting_patterns_changes_no_customer_fact(monkeypatch):
    """Design rule L4: facts are decided before patterns. A bug that re-rated laundering customers went unnoticed."""

    def facts_of(tables):
        customers = tables[("landing", "customer")]
        companies = {c["business_id"] for c in customers}
        keyed = {
            name: tables[("landing", name)]
            for name in ("customer", "kyc_profile", "account", "account_holder")
        }
        keyed["business"] = [
            b for b in tables[("landing", "business")] if b["business_id"] in companies
        ]
        return {
            name: sorted(sorted(row.items(), key=str).__repr__() for row in rows)
            for name, rows in keyed.items()
        }

    planted = facts_of(build_batch(PILOT, 2))
    monkeypatch.setattr(
        batches, "plan", lambda cfg, codes, part: {n: [] for n in cfg.part_batches(part)}
    )
    assert facts_of(build_batch(PILOT, 2)) == planted


def test_planted_payments_are_mixed_among_normal_ones(pilot):
    """Design rule L2. Without shuffling, planted payments would sit together at the top of every file."""
    out, _ = pilot
    planted = {
        r["record_id"]
        for r in rows_of(out, "eval", "scenario_record")
        if r["record_type"] == "TRANSACTION"
    }
    for batch in range(1, PILOT.batches + 1):
        rows = writer.read_rows(
            out / "landing" / "payment_transaction" / f"batch={batch:04d}" / "part-0000.parquet"
        )
        places = [n / len(rows) for n, row in enumerate(rows) if row["transaction_id"] in planted]
        assert len(places) > 100 and 0.4 < sum(places) / len(places) < 0.6, batch


def test_laundering_customers_are_not_picked_from_one_end_of_a_batch(pilot):
    """A planted bug that always gave laundering stories the first eligible customers went unnoticed."""
    out, _ = pilot
    ref = build(PILOT, model.typologies())
    position = {
        c.customer_id: (c.index % PILOT.customers_per_batch) / PILOT.customers_per_batch
        for batch in range(1, PILOT.batches + 1)
        for c in build_cell(PILOT, ref, batch).customers
    }
    illicit = {
        r["scenario_id"] for r in rows_of(out, "eval", "scenario") if r["is_illicit"] == "true"
    }
    members = {True: [], False: []}
    for row in rows_of(out, "eval", "scenario_entity"):
        if row["entity_type"] == "CUSTOMER":
            members[row["scenario_id"] in illicit].append(position[row["entity_id"]])
    for places in members.values():
        assert 0.35 < sum(places) / len(places) < 0.65


# ── files must be exactly what the receipts say (a review found edits were accepted) ──
@pytest.mark.parametrize("damage", ["edited", "added", "removed"])
def test_check_refuses_files_that_do_not_match_their_receipts(pilot, tmp_path, damage, capsys):
    out = tmp_path / "d"
    writer.generate(PILOT, out)
    victim = out / "landing" / "payment_transaction" / "batch=0001" / "part-0000.parquet"
    if damage == "edited":
        rows = writer.read_rows(victim)
        rows[0]["reference_text"] = "edited after generation"  # still passes every data rule
        victim.write_bytes(writer.parquet_bytes(rows, list(rows[0])))
    elif damage == "added":
        extra = out / "landing" / "payment_transaction" / "batch=0099" / "part-0000.parquet"
        extra.parent.mkdir()
        extra.write_bytes(victim.read_bytes())
    else:
        victim.unlink()
    assert main(["check", "--out", str(out)]) == 2
    assert "do not match their receipts" in capsys.readouterr().out
    assert not (out / "reports").exists()


# ── mistakes get a message, not a crash ──
def test_too_few_payments_for_the_planted_patterns_is_explained(tmp_path, capsys):
    assert main(["run", "--out", str(tmp_path / "d"), "--payments", "1000"]) == 2
    assert "Ask for more payments" in capsys.readouterr().out


@pytest.mark.parametrize("command", ["run", "check"])
def test_a_damaged_settings_file_is_explained(tmp_path, capsys, command):
    (tmp_path / "run_config.json").write_text("{not json")
    assert main([command, "--out", str(tmp_path)]) == 2
    assert "no readable run_config.json" in capsys.readouterr().out


def test_an_output_path_that_is_a_file_is_refused_and_left_alone(tmp_path, capsys):
    target = tmp_path / "notes.txt"
    target.write_text("keep")
    assert main(["run", "--out", str(target)]) == 2
    assert "is a file, not a folder" in capsys.readouterr().out and target.read_text() == "keep"


def test_a_file_held_by_another_copy_is_explained(tmp_path, capsys, monkeypatch):
    def busy(*args, **kwargs):
        raise PermissionError("the file is being used by another process")

    monkeypatch.setattr("aml_platform.generator.__main__.generate", busy)
    assert main(["run", "--out", str(tmp_path)]) == 2
    assert "Run only one copy per output folder" in capsys.readouterr().out


# ── command line ──
def test_the_command_line_reports_a_refused_folder(tmp_path, capsys):
    (tmp_path / "other.txt").write_text("x")
    assert main(["run", "--out", str(tmp_path)]) == 2
    assert "not made by this generator" in capsys.readouterr().out


def test_checking_a_folder_that_is_not_a_dataset_fails_cleanly(tmp_path):
    assert main(["check", "--out", str(tmp_path)]) == 2


def test_every_platform_function_is_documented():
    missing = []
    for path in (Path(__file__).resolve().parents[1] / "aml_platform").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        missing += [
            f"{path.name}:{n.name}"
            for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef | ast.ClassDef) and not ast.get_docstring(n)
        ]
    assert missing == []
