"""Stage 6C-2 step 7 (D-153): price history, the bank's calendar rhythm, wallets, unfinished stories and the statistical
validation of D-146. Built in memory or in temporary folders from the c6 recipes."""

import random
import sqlite3
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from types import SimpleNamespace

import numpy as np
import pytest

from aml_platform import model
from aml_platform.generator import posting, prices, reference, rhythm, writer
from aml_platform.generator.batches import build_batch
from aml_platform.generator.c6 import plan, vocabulary
from aml_platform.generator.c6.interpreter import Player
from aml_platform.generator.config import C6_DEV, C6_DRY, HALF_PART
from aml_platform.generator.population import build_cell
from aml_platform.quality import c6, loader, validation
from aml_platform.quality.leakage import auc

PAYMENTS = ("landing", "payment_transaction")
LATE = ("landing", "payment_transaction@late")


def day(text: str) -> date:
    """Output: the date of a time stamp."""
    return date.fromisoformat(text[:10])


@pytest.fixture(scope="module")
def batches():
    """Six development batches made in memory."""
    return [build_batch(C6_DEV, b, 3) for b in range(1, 7)]


def payments(batches) -> list[dict]:
    """Output: every payment of the batches, late ones included."""
    return [p for out in batches for key in (PAYMENTS, LATE) for p in out.get(key, [])]


def parties(batches, category: str) -> set[str]:
    """Output: ids of the outside parties of a category."""
    return {r["counterparty_id"] for out in batches for r in out[("landing", "counterparty")] if r["category_code"] == category}


def planted(batches) -> set[str]:
    """Output: ids of every scenario record."""
    return {r["record_id"] for out in batches for r in out[("eval", "scenario_record")]}


# ---------- commodity price history ----------


def test_every_goods_type_has_one_price_range_for_every_month_of_the_data():
    found = defaultdict(list)
    for r in prices.history_rows(C6_DEV):
        low, typical, high = (float(r[k]) for k in ("price_low", "price_typical", "price_high"))
        assert 0 < low <= typical <= high and r["currency_code"] == "USD"
        found[r["hs_code"]].append((date.fromisoformat(r["effective_from"]), date.fromisoformat(r["effective_to"])))
    assert set(found) == set(reference.COMMODITIES)
    for spans in found.values():
        assert spans[0][0] <= C6_DEV.period_start and spans[-1][1] == C6_DEV.period_end
        assert all(b[0] == a[1] + timedelta(days=1) for a, b in pairwise(spans))  # no gap, no overlap


def test_prices_drift_and_now_and_then_shock_the_same_way_every_time():
    rows = prices.history_rows(C6_DEV)
    shocks = [r for r in rows if r["provenance"] == prices.SHOCK]
    assert len(reference.COMMODITIES) <= len(shocks) <= 2 * len(reference.COMMODITIES)
    assert rows == prices.history_rows(C6_DEV)
    with pytest.raises(KeyError):
        prices.typical_on(C6_DEV, "990101", C6_DEV.period_end + timedelta(days=40))


def test_ordinary_invoices_are_priced_from_the_range_of_their_day_and_over_invoicing_is_far_above_it(batches):
    story = planted(batches)
    ratios = {True: [], False: []}
    for out in batches:
        for invoice in out[("landing", "trade_invoice")]:
            typical = prices.typical_on(C6_DEV, invoice["hs_code"], date.fromisoformat(invoice["issue_date"]))
            ratios[invoice["invoice_id"] in story].append(float(invoice["unit_price"]) / typical)
    assert ratios[False] and all(0.85 <= r <= 1.4 for r in ratios[False])
    assert max(ratios[True]) > 1.6  # an over-invoiced story is above anything an ordinary invoice reaches


def test_the_price_history_is_an_input_file_of_c6_only():
    assert len(build_batch(C6_DEV, 0)[("landing", "commodity_price_history")]) == len(prices.history_rows(C6_DEV))
    assert ("landing", "commodity_price_history") not in build_batch(HALF_PART, 0)


# ---------- the bank's calendar rhythm ----------


def test_pay_arrives_on_working_days_near_the_end_of_a_month(batches):
    firms, story = parties(batches, "PAYROLL"), planted(batches)
    salaries = [p for p in payments(batches) if p["originator_counterparty_id"] in firms and p["transaction_id"] not in story
                and p["transaction_type"] == "ACH" and p["reversal_of_transaction_id"] is None]
    assert salaries
    good = [day(p["event_ts"]).day >= rhythm.PAY_FROM_DAY and posting.business_day(day(p["event_ts"])) for p in salaries]
    assert sum(good) / len(good) > 0.97  # a month whose end is not open yet is the exception


def test_bills_fall_early_in_the_month_on_working_days(batches):
    billers = parties(batches, "UTILITIES")
    bills = [p for p in payments(batches) if p["beneficiary_counterparty_id"] in billers and p["transaction_type"] == "ACH"]
    good = [day(p["event_ts"]).day <= rhythm.BILL_DAYS[1] + 5 and posting.business_day(day(p["event_ts"])) for p in bills]
    assert bills and sum(good) / len(good) > 0.97


def test_transfers_avoid_closed_days_and_cards_do_not(batches):
    story = planted(batches)
    closed = defaultdict(list)
    for p in payments(batches):
        if p["transaction_id"] not in story:
            closed[p["transaction_type"]].append(not posting.business_day(day(p["event_ts"])))
    share = {k: sum(v) / len(v) for k, v in closed.items()}
    assert share["WIRE"] < 0.12 and share["CHECK"] < 0.18 and share["CARD_PURCHASE"] > 0.22


def test_story_payments_follow_the_same_calendar_as_everyone_elses(batches):
    story = planted(batches)
    mine = [p for p in payments(batches) if p["transaction_id"] in story]
    cash = [int(p["event_ts"][11:13]) for p in mine if p["transaction_type"] == "CASH_DEPOSIT"]
    assert cash and all(rhythm.CASH_HOURS[0] <= h <= rhythm.CASH_HOURS[1] for h in cash)  # never an hour only stories use
    for kind in ("WIRE", "ACH"):
        closed = [not posting.business_day(day(p["event_ts"])) for p in mine if p["transaction_type"] == kind]
        assert closed and sum(closed) / len(closed) < 0.10, kind


def test_a_story_never_sends_money_on_before_it_arrives_because_of_the_calendar():
    ctx = SimpleNamespace(cfg=C6_DEV, id="SCN_TEST", ledger=SimpleNamespace(day_of=lambda m: (m.date() - C6_DEV.period_start).days))
    player = Player.__new__(Player)
    player.ctx, player.arrivals, player.clock = ctx, {}, random.Random(1)
    saturday = next(C6_DEV.period_start + timedelta(days=d) for d in range(200, 260) if (C6_DEV.period_start + timedelta(days=d)).weekday() == 5)
    came = datetime.combine(saturday, time(10))
    arrived = datetime.combine(saturday + timedelta(days=2), time(15))
    player.arrivals["A1"] = [(came, arrived)]
    out = player.in_rhythm("CASH_WITHDRAWAL", SimpleNamespace(account_id="A1", account_type="CHECKING"), came + timedelta(hours=3))
    assert out > arrived  # the template had it leave after it came, so it still does


def test_cash_is_handed_in_during_business_hours_and_some_personal_payments_are_in_the_evening(batches):
    story = planted(batches)
    ordinary = [p for p in payments(batches) if p["transaction_id"] not in story]
    cash = [int(p["event_ts"][11:13]) for p in ordinary if p["transaction_type"] == "CASH_DEPOSIT"]
    assert cash and all(rhythm.CASH_HOURS[0] <= h <= rhythm.CASH_HOURS[1] for h in cash)
    cards = [int(p["event_ts"][11:13]) for p in ordinary if p["transaction_type"] == "CARD_PURCHASE"]
    assert 0.25 < sum(h >= 18 for h in cards) / len(cards) < 0.60


def test_the_rhythm_changes_when_never_how_many(batches):
    for out in batches:
        assert len(out[PAYMENTS]) + len(out.get(LATE, [])) == C6_DEV.payments_per_batch


def test_a_transfer_drawn_on_a_closed_day_mostly_moves_to_the_next_working_day():
    rng = np.random.default_rng(1)

    class Draw:
        """Random numbers in the form the rhythm asks for."""

        def random(self):
            return float(rng.random())

    saturday = next(d for d in range(200, 220) if C6_DEV.day(d).weekday() == 5)
    moved = [rhythm.settle(C6_DEV, Draw(), "WIRE", saturday, 0, C6_DEV.period_days - 1) for _ in range(400)]
    assert 0.75 < sum(posting.business_day(C6_DEV.day(d)) for d in moved) / len(moved) < 0.95
    assert all(d >= saturday for d in moved)
    assert rhythm.settle(C6_DEV, Draw(), "CARD_PURCHASE", saturday, 0, C6_DEV.period_days - 1) == saturday


# ---------- a story's wallet is the customer's own wallet ----------


def test_a_story_about_own_wallets_takes_a_customer_who_already_has_one():
    ref = reference.build(C6_DEV, model.typologies())
    cell = build_cell(C6_DEV, ref, 1)
    template = plan.templates()[("CRYPTO_CYCLING", "T1")]
    assert plan.needs_wallet(template) and not plan.needs_wallet(plan.templates()[("STRUCTURING", "T1")])
    rng = np.random.default_rng(2)

    class Draw:
        """Random numbers in the form the planner asks for."""

        def randint(self, a, b):
            return int(rng.integers(a, b + 1))

        def sample(self, pool, n):
            return [pool[i] for i in rng.choice(len(pool), n, replace=False)]

        def shuffle(self, pool):
            rng.shuffle(pool)

    for _ in range(20):
        found = plan.choose(C6_DEV, cell, template, Draw(), set())
        assert found and all(p.wallets for p in found[0])


def test_the_wallets_stories_use_are_mostly_used_ordinarily_too(batches):
    story = planted(batches)
    owned = {w["wallet_id"] for out in batches for w in out[("landing", "crypto_wallet")] if w["owner_customer_id"]}
    used = {True: set(), False: set()}
    for out in batches:
        for e in out[("landing", "crypto_event")]:
            used[e["crypto_event_id"] in story].update(w for w in (e["from_wallet_id"], e["to_wallet_id"]) if w in owned)
    assert used[True] and len(used[True] - used[False]) / len(used[True]) < 0.35  # every one of them before step 7


# ---------- stories still running when the data ends ----------


def test_about_one_story_in_ten_is_unfinished_laundering_and_look_alike_alike():
    items = [i for part in (1, 2, 3) for i in plan.part_items(C6_DEV, part)]
    for illicit in (True, False):
        mine = [i for i in items if i.illicit == illicit]
        assert 0.08 <= sum(i.unfinished for i in mine) / len(mine) <= 0.12
    for i in items:
        if i.unfinished:
            assert plan.can_be_unfinished(plan.templates()[(i.typology, i.template)])


def test_a_story_about_new_accounts_or_a_very_short_one_is_never_cut():
    assert not plan.can_be_unfinished(plan.templates()[("MONEY_MULE", "T1")])
    short = [k for k, t in plan.templates().items() if vocabulary.span_days(t) < plan.UNFINISHED_MIN_DAYS]
    assert short and not any(plan.can_be_unfinished(plan.templates()[k]) for k in short)


def test_an_unfinished_story_stops_at_the_end_of_the_data_and_the_answer_key_says_so(batches):
    flags = {r["scenario_id"]: r["unfinished"] == "true" for out in batches for r in out[("eval", "scenario_template")]}
    assert 0 < sum(flags.values()) < 0.2 * len(flags)
    by_id = {p["transaction_id"]: p for p in payments(batches)}
    ends, spans = {}, {}
    for out in batches:
        for scenario in out[("eval", "scenario")]:
            ends[scenario["scenario_id"]] = date.fromisoformat(scenario["end_date"])
        for record in out[("eval", "scenario_record")]:
            if record["record_type"] == "TRANSACTION":
                spans.setdefault(record["scenario_id"], []).append(day(by_id[record["record_id"]]["event_ts"]))
    assert all(max(found) <= C6_DEV.period_end for found in spans.values())
    late_enders = [ends[s] for s, cut in flags.items() if cut]
    assert min(late_enders) >= C6_DEV.period_end - timedelta(days=150)


def test_planned_links_never_involve_an_unfinished_story():
    placed, links = plan.plan_part(C6_DEV, 1)
    unfinished = {s.item.number for found in placed.values() for s in found if s.item.unfinished}
    assert unfinished and not [k for found in links.values() for k in found if {k.first, k.second} & unfinished]


# ---------- the area under the curve, and how a range is judged ----------


def test_the_area_under_the_curve_handles_ties_extremes_and_uneven_groups():
    assert auc([1, 1, 1, 1], [True, False, True, False])[0] == 0.5
    assert auc([4, 3, 2, 1], [True, True, False, False])[0] == 1.0
    assert auc([1, 2, 3, 4], [True, True, False, False])[0] == 0.0
    assert auc([2, 2, 1], [True, False, False])[0] == 0.75
    assert auc([5, *range(1000)], [True, *[False] * 1000])[0] == pytest.approx(0.0055, abs=0.0001)
    with pytest.raises(ValueError):
        auc([1, 2], [False, False])


@pytest.mark.parametrize(
    "low, high, expected",
    [(-0.05, 0.08, "PASS"), (0.12, 0.30, "FAIL"), (-0.30, -0.12, "FAIL"), (0.05, 0.15, "INCONCLUSIVE"), (-0.2, 0.2, "INCONCLUSIVE")],
)
def test_a_range_passes_fails_or_is_inconclusive(low, high, expected):
    assert validation.judge(low, high, 0.10) == expected


def test_payments_per_customer_pass_when_the_groups_are_alike_and_fail_when_one_is_much_busier():
    rng = np.random.default_rng(3)
    ordinary = rng.poisson(60, 5000).tolist()
    alike = {f.name: f for f in validation.compare_volume(rng.poisson(60, 900).tolist(), ordinary, "x")}
    assert all(f.verdict == "PASS" for f in alike.values())
    busier = {f.name: f for f in validation.compare_volume(rng.poisson(84, 900).tolist(), ordinary, "x")}
    assert busier["mean"].verdict == busier["median"].verdict == "FAIL" and busier["mean"].limit == 0.10
    assert validation.VOLUME_LIMITS == {"mean": 0.10, "median": 0.10, "p90": 0.15, "p99": 0.25}


# ---------- the grouped leakage test ----------


def test_groups_are_never_on_both_sides_of_a_split_and_a_split_is_repeatable():
    groups = [[0, 1], [2], [3, 4, 5], [6], [7, 8], [9]]
    train, test = validation.split(groups, 10, 7)
    assert sorted([*train, *test]) == list(range(10)) and len(train) >= 7
    for g in groups:
        assert set(g) <= set(train) or set(g) <= set(test)
    again = validation.split(groups, 10, 7)
    assert list(again[0]) == list(train)
    assert validation.SPLIT_SEEDS == tuple(range(1, 21)) and validation.AUC_LIMIT == 0.60


def made_up_facts(rows: int, share_of_companies: dict) -> tuple:
    """Output: (facts, customers, labels) for made-up customers whose type depends on their label as asked."""
    rng = np.random.default_rng(4)
    labels = [bool(rng.random() < 0.3) for _ in range(rows)]
    customers = [f"CUS_{rng.integers(10**9):010d}" for _ in range(rows)]
    table = {
        c: {"customer_id": c, "customer_type": "BUSINESS" if rng.random() < share_of_companies[y] else "INDIVIDUAL",
            "business_id": None, "street_address": c}
        for c, y in zip(customers, labels, strict=True)
    }
    facts = validation.Facts(
        {"customer": list(table.values()), "digital_session": [], "account_holder": [], "business_ownership": []},
        {"scenario_entity": [], "scenario_link": []},
        {c: ("batch=0001", int(rng.integers(250))) for c in customers}, table, {f"ACC_{c}": c for c in customers}, {}, set(),
    )
    return facts, customers, labels


def test_a_clue_that_gives_the_answer_away_fails_the_test_and_a_harmless_one_passes():
    facts, customers, labels = made_up_facts(1200, {True: 0.8, False: 0.1})
    found = {f.name: f for f in validation.leakage(facts, customers, labels, "x", resamples=20)}
    assert found["customer_type"].verdict == found["all clues together"].verdict == "FAIL" and found["customer_type"].value > 0.8
    assert found["row_position"].verdict == "PASS"
    facts, customers, labels = made_up_facts(1200, {True: 0.12, False: 0.12})
    found = {f.name: f for f in validation.leakage(facts, customers, labels, "x", resamples=20)}
    assert all(f.verdict == "PASS" for f in found.values())
    assert set(found) == {*validation.CLUES, "all clues together"}


def test_too_few_of_one_kind_makes_the_result_inconclusive_never_a_pass():
    facts, customers, labels = made_up_facts(60, {True: 0.1, False: 0.1})
    labels = [n < 8 for n in range(60)]
    found = validation.leakage(facts, customers, labels, "x", resamples=5)
    assert found and all(f.verdict == "INCONCLUSIVE" for f in found)


# ---------- the validation and the checker on the dry run ----------


@pytest.fixture(scope="module")
def dry(tmp_path_factory):
    """The small c6 dataset written once."""
    folder = tmp_path_factory.mktemp("c6_step7") / "dataset"
    writer.generate(C6_DRY, folder)
    return folder


def test_the_validation_reports_every_section_and_never_judges_what_has_no_limit(dry):
    figures = validation.validate(dry)
    sections = {f.section for f in figures}
    assert {"payments per customer, pooled", "clues: scenario against ordinary customers", "clues: laundering against look-alike customers",
            "payments: one property", "payments: online sessions", "timing by payment type", "entities only stories use"} <= sections
    for f in figures:
        assert (f.limit is None) == (f.verdict == "INFORMATION")
    text = validation.render(figures, "t")
    assert "Judged figures:" in text and "FAIL" in text or "PASS" in text


def copy_of(folder):
    """Output: a freshly loaded copy of a dataset."""
    return loader.load(folder, "DM2")


def test_the_new_rules_pass_on_the_dry_run(dry):
    found = {r.rule_id: r for r in c6.rules(copy_of(dry))}
    for rule in ("every_invoice_date_has_one_price_range", "price_ranges_never_overlap", "an_ordinary_invoice_is_priced_near_its_days_range",
                 "at_most_about_one_story_in_ten_is_unfinished", "no_answer_key_value_in_any_input_file",
                 "cash_is_handed_in_during_business_hours"):
        assert found[rule].rows_failed == 0 and found[rule].rows_checked > 0, rule


@pytest.mark.parametrize(
    "damage, rule",
    [
        ("DELETE FROM silver_commodity_price_history", "every_invoice_date_has_one_price_range"),
        ("UPDATE silver_commodity_price_history SET effective_from = '2000-01-01'", "price_ranges_never_overlap"),
        ("UPDATE silver_trade_invoice SET unit_price = unit_price * 3", "an_ordinary_invoice_is_priced_near_its_days_range"),
        ("UPDATE eval_scenario_template SET unfinished = 1", "at_most_about_one_story_in_ten_is_unfinished"),
    ],
)
def test_the_new_rules_notice_broken_data(dry, damage, rule):
    data = copy_of(dry)
    data.db.execute(damage)
    assert next(r for r in c6.rules(data) if r.rule_id == rule).rows_failed > 0


@pytest.mark.parametrize("value", ["T3", "L1", "0.2.0", "DEVELOPMENT_TEMPLATE", None])
def test_any_answer_key_value_in_an_input_file_is_refused(dry, value):
    data = copy_of(dry)
    if value is None:  # a scenario id
        value = data.one("SELECT scenario_id FROM eval_scenario LIMIT 1")
    data.landing["payment_transaction"][0] = {**data.landing["payment_transaction"][0], "reference_text": value}
    assert next(r for r in c6.rules(data) if r.rule_id == "no_answer_key_value_in_any_input_file").rows_failed >= 1


def test_the_story_flags_are_stored_as_the_data_model_says(dry):
    data = copy_of(dry)
    assert data.one("SELECT count(*) FROM eval_scenario_template WHERE unfinished IS NULL") == 0
    assert Counter(r["unfinished"] for r in data.rows("SELECT unfinished FROM eval_scenario_template"))[1] > 0
    assert isinstance(data.db, sqlite3.Connection)
