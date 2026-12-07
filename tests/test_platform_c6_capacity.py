"""The capacity worksheet (D-149, D-150): the demand of the plan, the supply of the population, the placement and the document.

The worksheet builds the population of a development recipe in memory (about five seconds); nothing is written and no
payment is made. A sealed or any other seed is refused.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from aml_platform.generator.c6 import capacity, vocabulary
from aml_platform.generator.config import C6_DEV, C6_DRY

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = vocabulary.load_folder()


@pytest.fixture(scope="module")
def sheet():
    """Output: the worksheet of the c6-dev recipe with two what-ifs."""
    return capacity.worksheet(C6_DEV, 3, (0.05, 0.15))


# ---------- the demand, worked out by hand ----------


def test_the_plan_is_720_scenarios_240_laundering_and_480_look_alike():
    rows = capacity.needs(TEMPLATES)
    assert capacity.totals(rows)["scenarios"] == 720
    assert sum(r.scenarios for r in rows if r.kind_of_set == "DEVELOPMENT_TEMPLATE") == 240
    assert sum(r.scenarios for r in rows if r.kind_of_set == "DEVELOPMENT_FAMILY") == 480
    assert all(v["scenarios"] == 60 for v in capacity.by_typology(rows).values())


def test_scenarios_are_shared_evenly_over_templates_and_families():
    rows = capacity.needs(TEMPLATES)
    assert {r.scenarios for r in rows if r.template[0] == "T"} == {5} and {r.scenarios for r in rows if r.template[0] == "L"} == {8}
    assert capacity.split(20, 4) == [5, 5, 5, 5] and capacity.split(40, 5) == [8] * 5 and capacity.split(10, 4) == [3, 3, 2, 2]


def test_layering_needs_118_to_143_customers_worked_out_from_the_templates():
    # 5 x 3 (three-hop chain) + 5 x 6..10 (scatter-gather) + 5 x 3..4 (round trip) + 5 x 2 (cross-border hop)
    # + 8 x 1 (salary) + 8 x 2 (parent and child) + 8 x 1 + 8 x 1 + 8 x 1 (savings, payroll processor, reseller)
    low = 5 * 3 + 5 * 6 + 5 * 3 + 5 * 2 + 8 * 1 + 8 * 2 + 8 * 1 + 8 * 1 + 8 * 1
    high = 5 * 3 + 5 * 10 + 5 * 4 + 5 * 2 + 8 * 1 + 8 * 2 + 8 * 1 + 8 * 1 + 8 * 1
    found = capacity.by_typology(capacity.needs(TEMPLATES))["LAYERING"]
    assert (found["customers_min"], found["customers_max"]) == (low, high) == (118, 143)
    assert found["customers_min"] <= found["customers_avg"] <= found["customers_max"]


def test_a_template_that_takes_one_customer_each_needs_as_many_customers_as_scenarios():
    found = capacity.by_typology(capacity.needs(TEMPLATES))["STRUCTURING"]
    assert found["customers_min"] == found["customers_avg"] == found["customers_max"] == 60


def test_the_demand_by_kind_adds_up_to_the_whole():
    rows = capacity.needs(TEMPLATES)
    parts = capacity.by_kind(rows)
    assert sum(v["scenarios"] for v in parts.values()) == 720
    assert sum(v["customers_avg"] for v in parts.values()) == pytest.approx(capacity.totals(rows)["customers_avg"])


# ---------- the supply, the placement and the sharing ----------


def test_the_plan_needs_about_a_seventh_of_the_customers_and_the_rest_stay_ordinary(sheet):
    assert sheet["customers"] == 6000 and sheet["batches"] == 24 and sheet["per_batch"] == 250
    assert 800 <= sheet["totals"]["customers_avg"] <= 1000 < sheet["customers"] / 4


def test_every_customer_kind_has_a_pool_and_the_scarce_kinds_are_the_company_kinds(sheet):
    pools = sheet["pools"]
    assert set(pools) == set(vocabulary.ELIGIBILITY)
    assert pools["any"]["total"] == 6000
    assert max(pools[k]["total"] for k in ("company", "shell_like", "trader", "cash_business")) < pools["person"]["total"] / 6


def test_the_worksheet_reports_that_a_five_percent_share_of_companies_leaves_scenarios_without_customers(sheet):
    five = sheet["what_if"][0.05]
    unplaced = sum(five["unplaced"].values())
    assert five["placed"] + unplaced == 720 and unplaced > 0
    kinds = {BY[key] for key in five["unplaced"]}
    assert kinds <= {"company", "shell_like", "trader", "cash_business"}  # only company kinds ever run short


BY = {(t["typology"], t["id"]): t["customers"]["type"] for t in TEMPLATES}


def test_a_larger_share_of_companies_places_every_scenario_as_a_what_if(sheet):
    what = sheet["what_if"][0.15]
    assert what["placed"] == 720 and not what["unplaced"]
    assert capacity.enough(sheet) and sheet["placement"]["placed"] == 720  # and so does the approved 12.5% (D-150)
    assert sheet["business_share"] == C6_DEV.business_share  # the recipe itself was not changed


def test_the_outside_parties_the_templates_ask_for_exist_in_every_batch(sheet):
    assert sheet["party_needs"] and all(sheet["party_supply"][k] >= n for k, n in sheet["party_needs"].items())


def test_the_sharing_budget_is_72_scenarios_36_links_and_names_only_the_four_entity_types(sheet):
    s = sheet["sharing"]
    assert (s["cap_scenarios"], s["cap_pairs"], s["scenarios"]) == (72, 36, 720)
    assert 72 <= s["scenarios_able"] <= 720
    assert set(s["by_entity_type"]) <= {"BUSINESS", "COUNTERPARTY", "DEVICE", "WALLET"}  # never a customer or an account


def test_the_approved_share_keeps_customer_type_inside_the_limit(sheet):
    clue = sheet["clue"]
    assert clue["scenario_vs_ordinary"] <= 0.60 and clue["laundering_vs_look_alike"] <= 0.60
    assert sheet["what_if"][0.05]["clue"]["scenario_vs_ordinary"] > clue["scenario_vs_ordinary"]


def test_a_yes_or_no_clue_is_measured_by_the_gap_between_the_two_shares():
    placement = {"types": {"laundering": [True, False, False, False], "look_alike": [True, True, False, False], "ordinary": [False] * 8}}
    clue = capacity.type_clue(placement)
    assert clue["laundering_vs_look_alike"] == pytest.approx(0.5 + (0.5 - 0.25) / 2)
    assert clue["scenario_vs_ordinary"] == pytest.approx(0.5 + 0.375 / 2)


def test_placing_scenarios_is_repeatable(sheet):
    again = capacity.worksheet(C6_DEV, 3)
    assert again["placement"]["placed"] == sheet["placement"]["placed"] and again["placement"]["unplaced"] == sheet["placement"]["unplaced"]


def test_only_development_seeds_may_be_used():
    assert capacity.DEVELOPMENT_SEEDS == (61000001, 62000001)
    for seed in (C6_DRY.seed, 71000001, 20261126, 1):
        with pytest.raises(capacity.SealedSeedRefused):
            capacity.population(replace(C6_DEV, seed=seed), 1)
    assert len(capacity.population(replace(C6_DEV, seed=62000001), 1)) == 8


def test_the_worksheet_writes_nothing_to_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    capacity.population(C6_DEV, 1)
    assert list(tmp_path.iterdir()) == []


def test_the_committed_worksheet_is_what_the_code_gives():
    committed = (ROOT / "docs" / "platform" / "PHASE6C_CAPACITY_WORKSHEET.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert committed == capacity.document() + "\n" or committed == capacity.document()
