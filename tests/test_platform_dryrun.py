"""Stage 6C-2 step 9 (D-156): the practice run that takes the small c6 data through the whole local chain.

The pure parts are tested with made-up rows. One smoke run uses 2,000 practice payments in a temporary folder: too few for
the data checker's sharing rule (that is recorded), enough to show the chain, Gold's proofs and the comparisons work.
No sealed data, no held-out template, nothing in Databricks.
"""

import json

import pytest

from aml_platform import dryrun

# ---------- the pure parts ----------


def test_a_table_hash_ignores_when_and_by_which_run_it_was_made_but_not_what_it_says():
    one = [{"a": 1, "b": "x", "_run_id": "R1", "built_at": "t1"}, {"a": 2, "b": "y", "_run_id": "R1", "built_at": "t1"}]
    other = [{"a": 2, "b": "y", "_run_id": "R2", "built_at": "t2"}, {"a": 1, "b": "x", "_run_id": "R2", "built_at": "t2"}]
    assert dryrun.content_hash(one) == dryrun.content_hash(other)
    assert dryrun.content_hash(one) != dryrun.content_hash([{"a": 1, "b": "x"}, {"a": 2, "b": "z"}])
    assert dryrun.content_hash(one) != dryrun.content_hash(one[:1])


def test_prices_judged_by_a_fixed_range_and_by_the_days_range_are_compared():
    fixed = {"G": (8.0, 12.0)}
    history = [{"hs_code": "G", "effective_from": "2026-01-01", "effective_to": "2026-01-31", "price_low": "13", "price_high": "17"},
               {"hs_code": "G", "effective_from": "2026-02-01", "effective_to": "2026-02-28", "price_low": "9", "price_high": "11"}]
    invoices = [
        {"invoice_id": "ordinary_in_a_shock_month", "issue_date": "2026-01-10", "hs_code": "G", "unit_usd": 15.0},
        {"invoice_id": "over_priced_story", "issue_date": "2026-02-10", "hs_code": "G", "unit_usd": 11.5},
        {"invoice_id": "no_rate", "issue_date": "2026-02-10", "hs_code": "G", "unit_usd": None},
        {"invoice_id": "no_range", "issue_date": "2027-01-01", "hs_code": "G", "unit_usd": 10.0},
    ]
    found = dryrun.compare_prices(invoices, fixed, history, story={"over_priced_story"})
    assert found["ordinary"] == {"could not be judged": 2, "disagree": 1, "fixed above / dated inside": 1, "judged": 1}
    assert found["scenario"] == {"disagree": 1, "fixed inside / dated above": 1, "judged": 1}
    assert dryrun.price_verdict(12.0, 8.0, 12.0) == "inside" and dryrun.price_verdict(7.9, 8.0, 12.0) == "below"


def test_past_rows_are_compared_by_subject_and_day_and_a_rewritten_day_is_counted():
    columns = dryrun.schema.table("account_window").key
    newest = tuple({"as_of_date": "2026-01-02"}.get(c, "A") for c in columns)
    older = tuple({"as_of_date": "2026-01-01"}.get(c, "A") for c in columns)
    same = dryrun.compare_past({"account_window": {older: "h1", newest: "h2"}}, {"account_window": {older: "h1"}})["account_window"]
    assert same == {"rows_in_both": 1, "changed": 0, "only_in_the_earlier_build": 1, "their_days": ["2026-01-02"]}
    rewritten = dryrun.compare_past({"account_window": {older: "h1"}}, {"account_window": {older: "h9"}})["account_window"]
    assert rewritten["changed"] == 1


def test_the_ids_named_anywhere_in_a_finding_are_found():
    assert dryrun.ids_in({"a": "x", "b": ["y", {"c": "z"}], "d": 3, "e": [], "f": {}}) == {"x", "y", "z"}


def test_a_refusal_is_recorded_with_its_reason():
    def broken():
        raise ValueError("not for this data")

    assert dryrun.refusal(broken) == "ValueError: not for this data"
    assert dryrun.refusal(lambda: {"status": "SILVER_INCOMPLETE"}) == "ran: status SILVER_INCOMPLETE"


def test_a_practice_run_is_never_larger_than_the_dry_run_and_never_overwrites(tmp_path):
    with pytest.raises(ValueError, match="owner's approval"):
        dryrun.run(tmp_path / "big", payments=dryrun.C6_DRY.payments + 1)
    (tmp_path / "there").mkdir()
    with pytest.raises(ValueError, match="already exists"):
        dryrun.run(tmp_path / "there")
    assert dryrun.C6_DRY.seed not in (61000001, 62000001)  # practice data, not a development dataset


def test_two_runs_are_compared_by_data_tables_and_findings(tmp_path):
    base = {"dataset": {"fingerprint": "f"}, "hashes": {"gold.a": "1", "gold.b": "2"}, "detection": {"findings_hash": "h"}}
    for name, changes in (("one", {}), ("two", {"hashes": {"gold.a": "1", "gold.b": "9"}})):
        (tmp_path / name).mkdir()
        (tmp_path / name / "measurements.json").write_text(json.dumps({**base, **changes}), encoding="utf-8")
    assert dryrun.compare(tmp_path / "one", tmp_path / "two") == {
        "same_dataset": True, "tables_compared": 2, "tables_differing": ["gold.b"], "same_findings": True}


def test_the_memory_reading_is_a_number_or_honestly_nothing():
    found = dryrun.peak_memory_mb()
    assert found is None or found > 10


# ---------- the whole chain on a tiny size ----------


@pytest.fixture(scope="module")
def smoke(tmp_path_factory):
    """One practice run of 2,000 payments."""
    return dryrun.run(tmp_path_factory.mktemp("dryrun") / "run", payments=2000, say=lambda line: None)


def test_the_chain_runs_and_records_that_this_size_does_not_pass_the_data_checker(smoke):
    assert smoke["checker"]["usable"] is False and smoke["checker"]["released_for_timing_although_it_failed"] is True
    assert smoke["checker"]["separation_passed"] == smoke["checker"]["separation"]
    assert smoke["bronze_first"]["status"] == "SUCCEEDED" and smoke["bronze_late"]["rows_loaded"] > 0
    assert smoke["silver"]["checks_failed"] == [] and smoke["silver"]["value_checks_failed"] == []
    assert smoke["silver"]["rows_held_in_quarantine"] == 0
    assert smoke["reproducibility"]["second_generation_same_fingerprint"] is True


def test_golds_own_checks_and_second_calculator_agree_on_the_new_data(smoke):
    gold = smoke["gold"]
    assert gold["tables"] == 18 and gold["building_again_adds_nothing"] is True
    assert gold["checks"]["run"] > 300 and gold["checks"]["failed"] == []
    assert gold["second_calculator"]["rows"] > 0 and gold["second_calculator"]["failed"] == []
    again = gold["cut_off_on_a_day_with_payments"]
    assert again["rows"] > 0 and again["failed"] == []


def test_late_data_does_not_rewrite_a_past_day(smoke):
    for table, found in smoke["late_data"]["past_days"].items():
        assert found["rows_in_both"] > 0 and found["changed"] == 0, table
        assert len(found["their_days"]) <= 1, table  # only the earlier build's newest day


def test_detection_runs_unscored_and_the_dm1_job_steps_refuse_this_data(smoke):
    assert smoke["detection"]["slow_path"]["status"] == "SUCCEEDED" and smoke["detection"]["fast_path"]["not_fully_judged"] == 0
    assert "precision" not in json.dumps(smoke["detection"]) and "recall" not in json.dumps(smoke["detection"])
    assert "SILVER_INCOMPLETE" in smoke["job_wrappers"]["gold job step gold2"]
    assert smoke["job_wrappers"]["bronze job step bronze1"].startswith("ReleaseError")
