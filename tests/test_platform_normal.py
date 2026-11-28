"""The "normal" recipe (D-080 to D-085): the planned mix, fair transfers, no repeats, fair hint tests.

The largest dataset here is two "normal-half" parts: 4,000 customers and 80,000 payments, the size
the owner approved for testing on a laptop.
"""

import hashlib
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from aml_platform import model
from aml_platform.generator import writer
from aml_platform.generator.background import neighbour_partner
from aml_platform.generator.batches import build_batch
from aml_platform.generator.config import (
    NORMAL,
    NORMAL_HALF,
    RECIPES,
    ConfigError,
    GeneratorConfig,
)
from aml_platform.generator.population import (
    PARTY_MIX,
    PARTY_MIX_LEAN,
    build_cell,
    customer_is_business,
    paired_offices,
)
from aml_platform.generator.reference import build
from aml_platform.generator.scenarios.firms import _shell_like
from aml_platform.generator.seeded import stream
from aml_platform.generator.storage import read_rows
from aml_platform.quality import checks, leakage, loader
from aml_platform.quality.report import run_checks, save_results


# ── the recipe is the owner's planned mix ──
@pytest.mark.parametrize("recipe", [NORMAL, NORMAL_HALF])
def test_the_normal_recipes_follow_the_planned_mix(recipe):
    """Per 1,000 customers: 2,000 accounts, 20,000 payments, 50 past cases, 500 outside parties."""
    assert (recipe.accounts, recipe.payments) == (2 * recipe.customers, 20 * recipe.customers)
    assert recipe.payments / recipe.accounts == 10
    assert recipe.past_cases * 20 == recipe.customers
    groups_per_thousand = 1000 / recipe.customers_per_batch
    assert recipe.counterparties_per_batch * groups_per_thousand == 500
    recipe.validate()


def test_two_half_parts_are_the_size_of_one_normal_part():
    for name in ("customers", "accounts", "payments", "past_cases", "legacy_alerts"):
        assert 2 * getattr(NORMAL_HALF, name) == getattr(NORMAL, name), name
    assert (RECIPES["normal"], RECIPES["normal-half"]) == (NORMAL, NORMAL_HALF)


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"transfers": "anyone"}, "transfers must be"),
        ({"neighbour_share": 1.0}, "neighbour_share"),
        ({"neighbour_share": -0.1}, "neighbour_share"),
        ({"party_mix": "tiny"}, "party_mix must be"),
        ({"counterparties_per_batch": 124}, "at least 125"),
        ({"party_mix": "standard"}, "at least 150"),
    ],
)
def test_normal_settings_that_cannot_work_are_refused(changes, message):
    with pytest.raises(ConfigError, match=message):
        replace(NORMAL, **changes).validate()


def test_the_default_settings_are_still_the_old_behaviour():
    old = GeneratorConfig()
    assert (old.transfers, old.exact_business_quota, old.party_mix) == ("earlier", False, "standard")


# ── businesses and outside parties ──
def test_every_group_has_exactly_the_planned_number_of_companies():
    for group in range(32):
        places = range(group * 250, (group + 1) * 250)
        assert sum(customer_is_business(NORMAL, n) for n in places) == 12, group


def test_a_customers_type_can_be_known_without_building_its_group():
    """A batch pays accounts of other groups, so the type must come from the position alone."""
    cell = build_cell(NORMAL, build(NORMAL, model.typologies()), 3)
    for customer in cell.customers:
        assert customer.is_business == customer_is_business(NORMAL, customer.index)


def test_the_lean_list_of_outside_parties_has_every_kind():
    assert sum(row[2] for row in PARTY_MIX_LEAN) == 125
    assert {(r[0], r[1]) for r in PARTY_MIX_LEAN} == {(r[0], r[1]) for r in PARTY_MIX}
    assert {r[1] for r in PARTY_MIX_LEAN if r[4]} == {"IMPORT_EXPORT"}, "the trade patterns need these"


# ── enough companies for every pattern (D-086) ──
@pytest.mark.parametrize("sharing", [2, 3, 4, 5, 7])
def test_small_companies_that_share_an_office_are_put_at_least_two_together(sharing):
    traits = {n: ("CONSULTING", True, True) for n in range(sharing)}
    traits[99] = ("CONSULTING", False, True)  # a larger company is not placed
    traits[98] = ("CONSULTING", True, False)  # nor is one that shares no office
    placed = paired_offices(traits, ["a", "b", "c", "d"])
    assert set(placed) == set(range(sharing))
    assert min(Counter(placed.values()).values()) >= 2


@pytest.mark.parametrize("seed, batch", [(434, 10), (438, 16), (440, 14)])
def test_the_three_datasets_that_could_not_be_built_now_build(seed, batch):
    """Each failed with too few companies for the shell company pattern: none shared an office."""
    build_batch(replace(NORMAL_HALF, seed=seed), batch, parts=2)


def test_every_group_has_companies_that_could_be_shells():
    for seed in range(40, 48):
        cfg = replace(NORMAL_HALF, seed=seed)
        reference_data = build(cfg, model.typologies())
        for batch in range(1, 2 * cfg.batches + 1):
            cell = build_cell(cfg, reference_data, batch)
            found = sum(_shell_like(cell, c, "B") for c in cell.customers if c.is_business)
            assert found >= 2, (seed, batch, found)


# ── transfers between parts ──
def draws(parts: int, each: int = 60_000):
    """(part of the payer's batch, the other customer's part, True when money comes from the other)."""
    for part in range(parts):
        rng = stream(1, "test-partners", part)
        for number in range(each):
            own = part * NORMAL.customers + number % NORMAL.customers
            other, incoming = neighbour_partner(rng, NORMAL, part, own)
            assert other != own
            yield part, other // NORMAL.customers, incoming


def test_money_only_reaches_the_same_part_or_the_one_before():
    for part, other, incoming in draws(5, 4_000):
        assert other in (part, part - 1) and other >= 0
        assert not (incoming and other == part), "only money with the part before changes direction"


def test_about_one_transfer_in_five_crosses_to_the_part_before_half_in_each_direction():
    crossing = [incoming for part, other, incoming in draws(4) if part and other != part]
    inside = sum(1 for part, other, _ in draws(4) if part and other == part)
    assert len(crossing) / (len(crossing) + inside) == pytest.approx(0.2, abs=0.01)
    assert sum(crossing) / len(crossing) == pytest.approx(0.5, abs=0.01)


def test_no_part_receives_far_more_money_just_because_it_is_older():
    """With the old rule, part 1 of seven received 16.7 times as many transfers as part 7."""
    received = Counter()
    for part, other, incoming in draws(7):
        received[part if incoming else other] += 1
    assert max(received.values()) / min(received.values()) < 1.3, received


# ── a real two-part normal dataset ──
def file_hashes(out: Path) -> dict:
    return {
        p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in out.rglob("*")
        if p.is_file() and not {"monitoring", "_results"} & set(p.parts)
    }


@pytest.fixture(scope="module")
def grown(tmp_path_factory):
    """Part 1 made, checked and accepted; then part 2 added."""
    out = tmp_path_factory.mktemp("normal")
    writer.generate(NORMAL_HALF, out, parts=1)
    save_results(out, run_checks(out))
    before = file_hashes(out)
    writer.generate(NORMAL_HALF, out, parts=2)
    return out, before


@pytest.fixture(scope="module")
def outcome(grown):
    return run_checks(grown[0])


def landing(out: Path, name: str, batches=None) -> list[dict]:
    folders = (
        (out / "landing" / name).glob("batch=*")
        if batches is None
        else [out / "landing" / name / f"batch={b:04d}" for b in batches]
    )
    return [r for f in folders for p in f.glob("*.parquet") for r in read_rows(p)]


def test_adding_a_normal_part_changes_no_earlier_file(grown):
    out, before = grown
    after = file_hashes(out)
    assert all(after[name] == value for name, value in before.items())


def test_two_normal_parts_pass_every_check(outcome):
    assert outcome.usable and not outcome.failed_rules and not outcome.wrong_findings


def test_the_data_has_the_planned_counts(grown):
    out = grown[0]
    counted = {name: len(landing(out, name)) for name in ("customer", "account", "business")}
    assert (counted["customer"], counted["account"]) == (4000, 8000)
    assert len(landing(out, "payment_transaction")) == 80_000
    assert counted["business"] == pytest.approx(400, rel=0.15)
    assert len(landing(out, "counterparty")) == pytest.approx(2000, rel=0.03)


@pytest.mark.parametrize(
    "table, column",
    [
        ("customer", "customer_id"),
        ("account", "account_id"),
        ("payment_transaction", "transaction_id"),
        ("customer", "email"),
        ("customer", "phone_number"),
        ("customer", "national_id"),
    ],
)
def test_nothing_that_should_be_unique_is_repeated(grown, table, column):
    values = [r[column] for r in landing(grown[0], table) if r[column] is not None]
    assert len(values) == len(set(values))


def test_no_payment_is_written_twice_under_two_ids(grown):
    payments = landing(grown[0], "payment_transaction")
    details = {tuple(v for k, v in p.items() if k != "transaction_id") for p in payments}
    assert len(details) == len(payments)


def test_money_moves_both_ways_between_the_parts_without_touching_part_one_files(grown):
    out = grown[0]
    own = {
        p: {r["account_id"] for r in landing(out, "account", NORMAL_HALF.part_batches(p))}
        for p in (1, 2)
    }
    first = landing(out, "payment_transaction", NORMAL_HALF.part_batches(1))
    second = landing(out, "payment_transaction", NORMAL_HALF.part_batches(2))
    ends = lambda p: (p["originator_account_id"], p["beneficiary_account_id"])
    assert not [p for p in first if set(ends(p)) & own[2]]
    to_first = sum(ends(p)[0] in own[2] and ends(p)[1] in own[1] for p in second)
    from_first = sum(ends(p)[0] in own[1] and ends(p)[1] in own[2] for p in second)
    assert to_first > 0 and from_first > 0 and 0.7 < to_first / from_first < 1.4


def test_most_companies_are_not_part_of_any_story(grown):
    """With parts of 1,000 customers, half of all companies were in a planted story."""
    out = grown[0]
    companies = {
        r["customer_id"] for r in landing(out, "customer") if r["customer_type"] == "BUSINESS"
    }
    members = [
        r
        for p in (out / "eval" / "scenario_entity").rglob("*.parquet")
        for r in read_rows(p)
        if r["entity_type"] == "CUSTOMER"
    ]
    assert len(companies & {m["entity_id"] for m in members}) / len(companies) < 0.40


# ── the three new "no two customers share" rules ──
@pytest.mark.parametrize(
    "column, rule",
    [
        ("email_token", "no_two_customers_share_an_email"),
        ("phone_token", "no_two_customers_share_a_phone_number"),
        ("national_id_token", "no_two_customers_share_a_national_id"),
    ],
)
def test_a_shared_personal_value_is_caught(grown, column, rule):
    data = loader.load(grown[0])
    data.db.execute(
        f"UPDATE silver_restricted_customer_pii SET {column} = 'tok_same' WHERE rowid IN "
        f"(SELECT rowid FROM silver_restricted_customer_pii WHERE {column} IS NOT NULL LIMIT 2)"
    )
    result = next(r for r in checks.pipeline_rules(data) if r.rule_id == rule)
    assert result.rows_failed == 1 and not result.passed


# ── the two hint tests measured within the right group (D-085) ──
@pytest.fixture(scope="module")
def loaded(grown):
    data = loader.load(grown[0])
    ids, values = leakage.facts(data)
    return data, ids, values


def by_name(results) -> dict:
    return {r.feature_name: r for r in results}


def test_monthly_volume_is_measured_for_individuals_and_for_companies(loaded):
    data, ids, values = loaded
    found = by_name(leakage.ranking_checks(data, ids, values, leakage._illicit_customers(data)))
    assert "expected_monthly_volume" not in found
    for group in ("individuals", "companies"):
        assert f"measured among {group} only" in found[f"expected_monthly_volume_{group}"].note


def test_volume_that_only_tells_companies_from_people_is_not_called_a_hint(loaded):
    """Every company gets a high value and every person a low one: nothing inside a group differs."""
    data, ids, _ = loaded
    companies = {
        r[0]
        for r in data.rows("SELECT customer_id FROM silver_customer WHERE customer_type = 'BUSINESS'")
    }
    made_up = {"expected_monthly_volume": {c: 100 if c in companies else 1 for c in ids}}
    bad = set(sorted(companies)[:20]) | {c for c in ids if c not in companies and c.endswith("A")}
    found = leakage.ranking_checks(data, ids, made_up, bad)
    assert [r.metric_value for r in found] == [0.5, 0.5] and all(r.passed for r in found)


@pytest.mark.parametrize("group", ["individuals", "companies"])
def test_a_real_volume_hint_inside_a_group_is_still_caught(loaded, group):
    data, ids, _ = loaded
    companies = {
        r[0]
        for r in data.rows("SELECT customer_id FROM silver_customer WHERE customer_type = 'BUSINESS'")
    }
    members = [c for c in ids if (c in companies) == (group == "companies")]
    bad = set(members[:30])
    bad |= {c for c in ids if (c in companies) != (group == "companies")} & set(ids[:200])
    made_up = {"expected_monthly_volume": {c: 100 if c in bad else 1 for c in ids}}
    found = by_name(leakage.ranking_checks(data, ids, made_up, bad))
    assert not found[f"expected_monthly_volume_{group}"].passed


def test_joining_date_leaves_out_only_the_money_mule_launderers(loaded):
    data, ids, _ = loaded
    bad = leakage._illicit_customers(data)
    mules = leakage._illicit_customers_of(data, "MONEY_MULE")
    assert mules and mules < bad
    only_mules = {"onboarding_date": {c: 100 if c in mules else 1 for c in ids}}
    found = leakage.ranking_checks(data, ids, only_mules, bad)[0]
    assert found.passed and found.metric_value == 0.5 and "MONEY_MULE" in found.note
    other = {"onboarding_date": {c: 100 if c in bad - mules else 1 for c in ids}}
    assert not leakage.ranking_checks(data, ids, other, bad)[0].passed


def test_a_group_that_cannot_be_measured_is_never_reported_as_clear(loaded):
    data, ids, values = loaded
    found = leakage.ranking_checks(data, ids, {"past_case_count": values["past_case_count"]}, set())
    assert not found[0].passed and "could NOT be measured" in found[0].note


def test_being_a_company_is_still_watched_on_its_own():
    assert "is_a_business" in leakage.RULES


def test_every_saved_hint_test_has_its_own_name(outcome):
    """eval.leakage_check is keyed on check name and feature name."""
    keys = [(c.check_name, c.feature_name) for c in outcome.shortcuts]
    assert len(keys) == len(set(keys))
