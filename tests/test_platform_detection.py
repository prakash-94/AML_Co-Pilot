"""The detection engine, stage 6A: rules, findings and scores, the fast path, and the scoring program.

Gold is built in the stand-in from made-up rows. Nothing here uses a network, a real answer key or
Databricks.
"""

import json
import re
from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from aml_platform import vault
from aml_platform.bronze import audit as bronze_audit
from aml_platform.cloud import DATASETS
from aml_platform.cloud import job as cloud_job
from aml_platform.cloud import launch as shared
from aml_platform.detection import (
    GOLD_READ,
    HIGH,
    HOLD_SCORE,
    SILVER_READ,
    STREAM,
    batch,
    local,
    record,
    screening,
    tier,
)
from aml_platform.detection.blocking import POLICY_VERSION, AuthoritativeMatch, BlockList
from aml_platform.detection.evaluation import diagnose, metrics, program
from aml_platform.detection.findings import Day, combined, episodes, findings
from aml_platform.detection.rules import (
    ALL_RULES,
    EVERY_RULE,
    EVIDENCE,
    INDICATOR_RULES,
    MissingFact,
    derive,
    derive_indicator,
    evaluate,
    layering,
    money_mule,
    structuring,
)
from aml_platform.detection.rules.base import FAMILIES
from aml_platform.detection.stream import engine as engine_module
from aml_platform.detection.stream import replay, state
from aml_platform.detection.stream.engine import ALLOW, BLOCK, HOLD, Engine
from aml_platform.detection.stream.state import Book, Payment
from aml_platform.gold import Places, load, practice, tables
from aml_platform.gold import local as gold_local

CATALOG = DATASETS["normal"]["catalog"]
PLACES = Places.practice(CATALOG)
NOW = "2026-12-06T10:00:00Z"
D = date(2026, 5, 20)


def facts(**given):
    """Output: account facts of a quiet account, with what is given."""
    plain = {name: 0 for name in batch.ACCOUNT_FACTS}
    plain.update(
        {"cash_conductors_30d": None, "account_age_days": 900, "shared_device_customers_30d": 0,
         "top_party_out_usd_30d": None, "customer_type": "INDIVIDUAL"}
    )
    return derive({**plain, **given})


# ── rules ──
def test_structuring_needs_three_deposits_just_under_the_limit():
    assert evaluate(structuring.ACCOUNT, facts(near_cash_count_90d=2, cash_places_30d=3)) is None
    found = evaluate(structuring.ACCOUNT, facts(near_cash_count_90d=3))
    assert found.score == 40 and [code for code, _, _ in found.reasons] == ["near_limit_deposits", "personal_account"]
    spread = evaluate(structuring.ACCOUNT, facts(near_cash_count_90d=3, cash_places_30d=2, cash_conductors_30d=2))
    assert spread.score == HOLD_SCORE and sum(p for _, _, p in spread.reasons) == spread.score
    everything = facts(near_cash_count_90d=9, cash_places_30d=4, cash_conductors_30d=4, in_usd_30d=10, rapid_out_usd_30d=9)
    assert evaluate(structuring.ACCOUNT, everything).score == 100


def test_a_business_that_deposits_cash_just_under_the_limit_is_not_judged_as_structuring():
    deposits = facts(near_cash_count_90d=9, cash_places_30d=4, cash_conductors_30d=4, customer_type="BUSINESS")
    assert evaluate(structuring.ACCOUNT, deposits) is None  # a shop's daily cash is ordinary for it (D-133)
    held = {"near_cash_count_90d": 9, "cash_places_30d": 4, "cash_conductors_30d": 4, "active_account_count": 3}
    assert evaluate(structuring.CUSTOMER, {**held, "customer_type": "BUSINESS"}) is None
    assert evaluate(structuring.CUSTOMER, {**held, "customer_type": "INDIVIDUAL"}) is not None


def test_structuring_across_a_customers_accounts_needs_more_than_one_account():
    held = {"near_cash_count_90d": 3, "cash_places_30d": 1, "cash_conductors_30d": None, "customer_type": "INDIVIDUAL"}
    assert evaluate(structuring.CUSTOMER, {**held, "active_account_count": 1}) is None
    assert evaluate(structuring.CUSTOMER, {**held, "active_account_count": 2}).score == 45


def test_cash_alone_cannot_reach_high_for_a_customer_but_cash_with_other_people_can():
    cash_only = {"near_cash_count_90d": 5, "cash_places_30d": 2, "cash_conductors_30d": None, "active_account_count": 2,
                 "customer_type": "INDIVIDUAL"}
    capped = evaluate(structuring.CUSTOMER, cash_only)
    assert capped.score == HIGH - 1 and capped.capped  # 35 + 10 + 10 + 15 = 70 without the cap
    helped = evaluate(structuring.CUSTOMER, {**cash_only, "cash_conductors_30d": 3})
    assert helped.score == 85 and not helped.capped  # the people are a kind of evidence cash does not give


def test_layering_needs_much_money_passed_on_quickly():
    assert evaluate(layering.ACCOUNT, facts(rapid_out_usd_30d=9_999, in_usd_30d=10_000)) is None
    assert evaluate(layering.ACCOUNT, facts(rapid_out_usd_30d=12_000, in_usd_30d=40_000)) is None  # most of it stayed
    assert evaluate(layering.ACCOUNT, facts(rapid_out_usd_30d=12_000, in_usd_30d=12_000)) is None  # speed and size alone
    found = evaluate(
        layering.ACCOUNT,
        facts(rapid_out_usd_30d=12_000, in_usd_30d=12_000, out_usd_30d=12_000, circles_2step_30d=1, cross_border_out_usd_30d=8_000),
    )
    assert found.score == 85 and found.indicators["circles_30d"] == 1


def test_layering_passes_money_through_it_does_not_spend_savings():
    moved = {"rapid_out_usd_30d": 12_000, "in_usd_30d": 12_000, "circles_2step_30d": 1}
    assert evaluate(layering.ACCOUNT, facts(**moved, out_usd_30d=18_000)) is not None  # 1.5 times what came in
    assert evaluate(layering.ACCOUNT, facts(**moved, out_usd_30d=18_001)) is None
    # a salary in, a large payment out and a big spend funded from savings: out is many times in (D-133)
    assert evaluate(layering.ACCOUNT, facts(rapid_out_usd_30d=60_000, in_usd_30d=12_000, out_usd_30d=96_000)) is None
    assert derive({"out_usd_30d": 5, "in_usd_30d": 0})["out_in_ratio_30d"] is None  # nothing came in


def test_ten_thousand_is_ordinary_for_a_business_and_not_for_a_person():
    moved = {"rapid_out_usd_30d": 12_000, "in_usd_30d": 12_000, "out_usd_30d": 12_000, "circles_2step_30d": 1}
    assert evaluate(layering.ACCOUNT, facts(**moved)).score == 65
    assert evaluate(layering.ACCOUNT, facts(**moved, customer_type="BUSINESS")) is None
    big = {**moved, "rapid_out_usd_30d": 120_000, "in_usd_30d": 120_000, "out_usd_30d": 120_000}
    assert evaluate(layering.ACCOUNT, facts(**big, customer_type="BUSINESS")).score == 65
    assert "rapid_out_peer_multiple_30d" not in derive({"rapid_out_usd_30d": 5})  # kind of customer unknown


def test_a_money_mule_is_a_person_with_several_payers_and_most_of_the_money_passed_on_to_one_or_two():
    base = {"senders_30d": 3, "rapid_out_usd_30d": 3_000, "out_usd_30d": 3_500, "in_usd_30d": 4_000, "recipients_30d": 1}
    assert evaluate(money_mule.ACCOUNT, facts(**{**base, "senders_30d": 2})) is None
    assert evaluate(money_mule.ACCOUNT, facts(**{**base, "customer_type": "BUSINESS"})) is None
    assert evaluate(money_mule.ACCOUNT, facts(**{**base, "in_usd_30d": 6_001})) is None  # less than half passed on
    assert evaluate(money_mule.ACCOUNT, facts(**base)) is None  # shape and speed alone are not a finding
    # paying many different people is ordinary spending, whatever else is true (D-133)
    spread = {**base, "recipients_30d": 3}
    assert evaluate(money_mule.ACCOUNT, facts(**spread, account_age_days=30, shared_device_customers_30d=2)) is None
    kept = evaluate(money_mule.ACCOUNT, facts(**{**base, "in_usd_30d": 6_000}, account_age_days=30))
    assert kept is not None  # exactly half is "most" for this rule
    young = evaluate(money_mule.ACCOUNT, facts(**base, account_age_days=30, shared_device_customers_30d=2))
    assert young.score == 100 and sum(p for _, _, p in young.reasons) == 105  # cut at 100
    both = evaluate(money_mule.ACCOUNT, facts(**base, account_age_days=30))
    assert both.score == 85 and not both.capped  # 40 + 20 (one payee) + 25 (young account)


def test_a_missing_fact_is_never_the_same_as_a_quiet_one():
    held = facts(near_cash_count_90d=4)
    del held["cash_places_30d"]
    with pytest.raises(MissingFact):
        evaluate(structuring.ACCOUNT, held)
    unknown_kind = facts(senders_30d=3)
    del unknown_kind["customer_type"]
    with pytest.raises(MissingFact):
        evaluate(money_mule.ACCOUNT, unknown_kind)


def test_a_share_of_nothing_is_empty_and_meets_no_condition():
    held = facts(in_usd_30d=0, rapid_out_usd_30d=0)
    assert held["passed_on_share_30d"] is None and evaluate(layering.ACCOUNT, held) is None
    assert "passed_on_share_30d" not in derive({"out_usd_30d": 1})


def test_every_rule_reads_only_facts_that_both_paths_work_out():
    account = set(facts())
    customer = {*batch.CUSTOMER_FACTS, "customer_type"}
    for rule in ALL_RULES:
        assert set(rule.facts) <= (account if rule.subject == "ACCOUNT" else customer), rule.rule_id
        assert rule.evidence in EVIDENCE and all(c.source and c.points >= 0 for c in rule.conditions)
        assert all(c.family in FAMILIES for c in rule.conditions), rule.rule_id
        assert rule.required and rule.rule_id and rule.window_days in (30, 90)
    assert len({r.rule_id for r in ALL_RULES}) == len(ALL_RULES)


@pytest.mark.parametrize("score, level", [(0, "LOW"), (39, "LOW"), (40, "MEDIUM"), (69, "MEDIUM"), (70, "HIGH"), (100, "HIGH")])
def test_score_tiers(score, level):
    assert tier(score) == level


def test_evidence_filters_pick_the_payments_their_rule_looks_for():
    sign = {"is_near_threshold_cash": False, "is_rapid_out": False, "direction": "IN", "is_cash": False}
    assert EVIDENCE["collected_and_passed_on"](sign) and not EVIDENCE["near_limit_cash"](sign)
    assert not EVIDENCE["collected_and_passed_on"]({**sign, "is_cash": True})
    assert EVIDENCE["passed_on_quickly"]({**sign, "is_rapid_out": True, "direction": "OUT"})


# ── findings and scores ──
def held_on(day, score_facts, rule=structuring.ACCOUNT, complete=True):
    """Output: a rule that held on a day."""
    return Day(day, evaluate(rule, score_facts), "C1", "A1", complete)


def test_days_close_together_are_one_finding_and_distant_ones_two():
    weak, strong = facts(near_cash_count_90d=3), facts(near_cash_count_90d=5)
    days = [held_on(D + timedelta(days=41), weak), held_on(D, weak), held_on(D + timedelta(days=10), strong)]
    assert [len(group) for group in episodes(days)] == [2, 1]
    first, second = findings({("STR-A1", "A1"): days})
    assert (first.detected_on, first.window_end, first.window_start) == (D, D + timedelta(days=10), D - timedelta(days=89))
    assert first.score == 50 and first.first_score == 40 and second.detected_on == D + timedelta(days=41)


def test_a_finding_explains_itself_and_keeps_whether_its_data_was_complete():
    one = findings({("STR-A1", "A1"): [held_on(D, facts(near_cash_count_90d=3), complete=False)]})[0]
    assert "+40" in one.explanation and one.complete is False and one.customer_id == "C1"


def test_a_combined_score_counts_the_strongest_and_a_little_for_each_further_pattern():
    str_one = findings({("STR-A1", "A1"): [held_on(D, facts(near_cash_count_90d=3))]})
    layered = facts(rapid_out_usd_30d=20_000, in_usd_30d=20_000, out_usd_30d=20_000, circles_3step_30d=1)
    both = str_one + findings({("LAY-A1", "A1"): [held_on(D, layered, layering.ACCOUNT)]})
    score, level, reasons = combined(both)
    assert score == 65 + 10 and level == "HIGH" and sum(r["points"] for r in reasons) == score
    assert combined([replace(str_one[0], window_end=D + timedelta(days=n)) for n in range(3)])[0] == 40


def test_ids_are_the_same_for_the_same_thing():
    assert record.identifier("FND", "a", 1) == record.identifier("FND", "a", 1) != record.identifier("FND", "a", 2)


def test_the_detection_tables_keep_the_designed_columns_and_add_their_own():
    from aml_platform import model

    for name in record.TABLES:
        held = {c[0]: c[1] for c in record.description(name)[0]}
        assert all(held[c["name"]] == c["type"] for c in model.tables()[f"gold.{name}"]["columns"])
    assert {"customer_id", "account_id", "detected_on", "method"} <= {c[0] for c in record.description("typology_result")[0]}


# ── the fast path's memory ──
class Who:
    """Made-up holders: A1 and A2 belong to C1, B1 to C2; all opened long ago except N1."""

    def __init__(self):
        """Sets the holdings."""
        self.opened = {"A1": date(2020, 1, 1), "A2": date(2020, 1, 1), "B1": date(2020, 1, 1), "N1": date(2026, 5, 1)}
        self.mine = {"A1": "C1", "A2": "C1", "B1": "C2", "N1": "C3"}
        self.kind = {"C1": "INDIVIDUAL", "C2": "BUSINESS", "C3": "INDIVIDUAL"}

    def primary(self, account, day):
        """Output: the holder."""
        return self.mine.get(account)

    def owners(self, account, day):
        """Output: the holder as a list."""
        return [self.mine[account]] if account in self.mine else []

    def owned(self, customer, day):
        """Output: the customer's accounts."""
        return sorted(a for a, c in self.mine.items() if c == customer)


NUMBER = iter(range(1, 100_000))


def pay(day, hour, kind="WIRE", usd=100, src=None, dst=None, recorded=None, status="COMPLETED", reverses=None, **more):
    """Output: a made-up payment; outside parties are 'P' + the amount unless given."""
    when = date(2026, 5, 1) + timedelta(days=day)
    posted = when if recorded is None else date(2026, 5, 1) + timedelta(days=recorded)
    second = (when - date(1970, 1, 1)).days * 86_400 + hour * 3600
    posted_second = (posted - date(1970, 1, 1)).days * 86_400 + 23 * 3600
    cash = kind.startswith("CASH")
    parts = {
        "originator_party": None if src or cash else "OUTSIDE", "beneficiary_party": None if dst or cash else "OUTSIDE",
        "originator_country": "US", "beneficiary_country": "US", "location": "L1" if cash else None, "conductor": None,
    }
    parts.update(more)
    return Payment(
        f"T{next(NUMBER)}", second, when, posted_second, posted, kind, usd * 100, src, dst,
        parts["originator_party"], parts["beneficiary_party"], parts["originator_country"],
        parts["beneficiary_country"], parts["location"], parts["conductor"], status, reverses,
    )


def deposit(day, usd=8_000, account="A1", **more):
    """Output: a cash deposit."""
    return pay(day, 10, "CASH_DEPOSIT", usd, dst=account, **more)


def booked(*payments):
    """Output: a memory holding these payments."""
    book = Book(Who())
    for one in payments:
        book.add(one)
    return book


def on(day):
    """Output: the date of a made-up day number."""
    return date(2026, 5, 1) + timedelta(days=day)


def test_memory_counts_near_limit_deposits_places_and_people():
    book = booked(deposit(0, conductor="x"), deposit(1, location="L2", conductor="y"), deposit(2, 10_000), deposit(3, 6_999))
    found = book.account_facts("A1", on(3))
    assert (found["near_cash_count_90d"], found["cash_places_30d"], found["cash_conductors_30d"]) == (2, 2, 2)


def test_memory_forgets_what_leaves_the_window():
    book = booked(deposit(0), deposit(1))
    assert book.account_facts("A1", on(89))["near_cash_count_90d"] == 2
    assert book.account_facts("A1", on(90))["near_cash_count_90d"] == 1
    book.add(deposit(200))
    assert len(book.sides["A1"]) == 1


def test_money_out_soon_after_money_in_counts_unless_the_money_was_taken_back():
    came = pay(0, 8, usd=9_000, dst="A1")
    went = pay(1, 8, usd=9_000, src="A1")
    assert booked(came, went).account_facts("A1", on(1))["rapid_out_usd_30d"] == 9_000
    undone = pay(1, 7, usd=9_000, src="A1", reverses=came.transaction_id)
    assert booked(came, undone, went).account_facts("A1", on(1))["rapid_out_usd_30d"] == 0
    slow = pay(5, 8, usd=9_000, src="A1")
    assert booked(came, slow).account_facts("A1", on(5))["rapid_out_usd_30d"] == 0


def test_money_in_recorded_later_the_same_day_still_counts():
    went = pay(1, 20, usd=500, src="A1")
    came = pay(1, 8, usd=500, dst="A1")
    book = booked(went)
    assert book.account_facts("A1", on(1))["rapid_out_usd_30d"] == 0
    book.add(came)
    assert book.account_facts("A1", on(1))["rapid_out_usd_30d"] == 500


def test_a_reversal_that_arrives_before_its_payment_still_undoes_it():
    came = pay(0, 8, usd=9_000, dst="A1")
    book = booked(pay(0, 9, usd=9_000, src="A1", reverses=came.transaction_id), came)
    assert book.account_facts("A1", on(0))["in_usd_30d"] == 0


def test_money_that_comes_back_in_two_or_three_transfers_is_a_loop():
    two = booked(pay(0, 8, "INTERNAL_TRANSFER", src="A1", dst="B1"), pay(1, 8, "INTERNAL_TRANSFER", src="B1", dst="A1"))
    assert two.account_facts("A1", on(1))["circles_2step_30d"] == 1
    assert two.account_facts("A1", on(0))["circles_2step_30d"] == 0
    three = booked(
        pay(0, 8, "INTERNAL_TRANSFER", src="A1", dst="B1"), pay(1, 8, "INTERNAL_TRANSFER", src="B1", dst="N1"),
        pay(2, 8, "INTERNAL_TRANSFER", src="N1", dst="A1"),
    )
    assert three.account_facts("A1", on(2))["circles_3step_30d"] == 1


def test_a_search_that_hits_its_limit_leaves_the_loops_unknown(monkeypatch):
    monkeypatch.setattr(state, "WORK_LIMIT", 1)
    moves = [pay(0, h, "INTERNAL_TRANSFER", src="B1", dst="N1") for h in (9, 10, 11)]
    book = booked(pay(0, 8, "INTERNAL_TRANSFER", src="A1", dst="B1"), *moves)
    found = book.account_facts("A1", on(0))
    assert "circles_2step_30d" not in found
    with pytest.raises(MissingFact):
        evaluate(layering.ACCOUNT, found)


def test_a_long_quiet_account_that_wakes_and_new_parties_are_seen():
    book = booked(pay(0, 8, dst="A1", originator_party="old"))
    book.add(pay(70, 8, dst="A1", originator_party="new"))
    found = book.account_facts("A1", on(70))
    assert found["dormant_returns_30d"] == 1 and found["new_parties_30d"] == 1 and found["senders_30d"] == 1


def test_customers_sharing_a_device_are_counted_while_both_uses_are_recent():
    book = booked()
    book.session("C1", "D", on(0))
    book.session("C2", "D", on(5))
    assert book.shared_device_customers("C1", on(5)) == 1
    assert book.shared_device_customers("C1", on(40)) == 0


def test_taking_a_payment_out_again_leaves_the_memory_as_before():
    book = booked(deposit(0), pay(0, 8, usd=700, dst="A1"))
    before = book.account_facts("A1", on(2))
    for extra in (deposit(2, conductor="z"), pay(2, 9, usd=700, src="A1"), pay(2, 9, usd=1, dst="A1", reverses="T1")):
        book.add(extra)()
        assert book.account_facts("A1", on(2)) == before


def test_a_rejected_or_unrecorded_payment_leaves_no_mark():
    book = booked(deposit(0, status="REJECTED"))
    assert book.sides["A1"] == []


# ── the fast path's decisions ──
def test_ordinary_payments_are_allowed():
    found = Engine(booked()).decide(pay(0, 8, usd=50, dst="A1"))
    assert (found.verdict, found.score, found.complete) == (ALLOW, 0, True) and found.microseconds > 0


def test_the_deposit_that_completes_a_high_pattern_is_held_with_its_reasons():
    engine = Engine(booked())
    engine.decide(deposit(0, conductor="x"))
    assert engine.decide(deposit(1, location="L2", conductor="y")).verdict == ALLOW
    third = engine.decide(deposit(2, conductor="x"))
    assert third.verdict == HOLD and third.score >= HOLD_SCORE and "STR-A1" in third.reasons[0]


def test_a_payment_that_is_not_part_of_the_pattern_is_not_held_for_it():
    engine = Engine(booked(deposit(0, conductor="x"), deposit(1, location="L2", conductor="y"), deposit(2)))
    assert engine.decide(pay(3, 8, usd=20, src="A1")).verdict == ALLOW


def listed(party, kind="CUSTOMER", identifier="NATIONAL_ID", entry="W9", start=None, end=None):
    """Output: an authoritative identifier match for a party."""
    return AuthoritativeMatch(entry, kind, party, identifier, start, end)


def test_only_an_authoritative_identifier_match_is_blocked_and_it_leaves_no_trace_in_live_use():
    engine = Engine(booked(), blocked=BlockList([listed("BAD", "COUNTERPARTY")]), keep_held=False)
    found = engine.decide(pay(0, 8, usd=5, src="A1", beneficiary_party="BAD"))
    assert found.verdict == BLOCK and "identifier match" in found.reasons[0] and engine.book.sides["A1"] == []
    assert found.audit[0]["policy"] == POLICY_VERSION and found.audit[0]["entry_id"] == "W9"
    assert found.audit[0]["identifier_type"] == "NATIONAL_ID" and found.audit[0]["transaction_id"] == found.transaction_id
    holder = Engine(booked(), blocked=BlockList([listed("C1")])).decide(pay(0, 8, usd=5, src="A1"))
    assert holder.verdict == BLOCK


def test_a_block_list_and_the_fast_path_refuse_names_scores_and_ids_that_are_not_identifier_matches():
    """Regression for the blocking policy (D-143): a similarity result can never reach the blocking code."""
    for wrong in (frozenset({"BAD"}), {"BAD": 0.99}, ["BAD"], [("BAD", 1.0)]):
        with pytest.raises(TypeError):
            BlockList(wrong)
        with pytest.raises(TypeError):
            Engine(booked(), blocked=wrong)
    for name_kind in ("NAME", "ALIAS", "FUZZY_NAME", "SIMILARITY"):
        with pytest.raises(ValueError):
            listed("C1", identifier=name_kind)
    with pytest.raises(ValueError):
        listed("C1", kind="WALLET")
    with pytest.raises(ValueError):
        AuthoritativeMatch("", "CUSTOMER", "C1", "NATIONAL_ID")


def test_a_party_is_blocked_only_on_the_days_the_list_entry_was_in_force():
    window = BlockList([listed("C1", start=on(5), end=on(9))])
    engine = Engine(booked(), blocked=window)
    assert engine.decide(pay(4, 8, usd=5, src="A1")).verdict != BLOCK  # not yet listed
    assert engine.decide(pay(5, 8, usd=5, src="A1")).verdict == BLOCK  # the first day
    assert engine.decide(pay(8, 8, usd=5, src="A1")).verdict == BLOCK
    assert engine.decide(pay(9, 8, usd=5, src="A1")).verdict != BLOCK  # the day it came off the list


def test_nothing_that_compares_names_is_used_by_the_blocking_code():
    folder = shared.ROOT / "aml_platform" / "detection"
    for name in ("stream/engine.py", "stream/replay.py"):
        text = (folder / name).read_text(encoding="utf-8")
        assert not re.search(r"closeness|score_on|jaro|CLOSE_|CONFIRMED_MATCH|POSSIBLE_MATCH|match_score", text, re.IGNORECASE), name
    blocking = (folder / "blocking.py").read_text(encoding="utf-8")
    assert not re.search(r"import .*(screening|closeness)|score_on|jaro|similarity_score", blocking)
    assert not hasattr(screening.Links, "confirmed_customers")  # the name-based list of D-136 is gone


def test_in_live_use_a_held_payment_does_not_count_until_released():
    engine = Engine(booked(deposit(0, conductor="x"), deposit(1, location="L2", conductor="y")), keep_held=False)
    assert engine.decide(deposit(2)).verdict == HOLD
    assert engine.book.account_facts("A1", on(2))["near_cash_count_90d"] == 2


def test_when_the_facts_cannot_be_worked_out_the_payment_is_held_not_cleared():
    found = Engine(booked()).decide(pay(0, 8, usd=5, dst="UNKNOWN"))
    assert found.verdict == HOLD and found.complete is False and "facts are missing" in found.reasons[-1]


def test_a_reversal_is_not_judged():
    came = pay(0, 8, usd=5, dst="A1")
    engine = Engine(booked(came))
    assert engine.decide(pay(1, 8, usd=5, src="A1", reverses=came.transaction_id)).verdict == ALLOW


def test_times_are_summarised_in_milliseconds():
    found = replay.timing([1000.0, 2000.0, 3000.0, 4000.0])
    assert found["decisions"] == 4 and found["median_ms"] == 3.0 and found["slowest_ms"] == 4.0
    assert replay.timing([])["decisions"] == 0


# ── both paths on a Gold built from the made-up practice world ──
def with_structuring(real):
    """Output: the practice rows with three deposits just under the limit into the business account."""
    found = real()
    found["customer"] += [practice._customer("C3")]
    found["account"] += [practice._account("A8")]
    found["account_holder"] += [practice._holder("A8", "C3")]
    # the same deposits are made into a business account (A3, S1 to S3: ordinary for a business, not
    # judged) and into a person's account (A8, T1 to T3, in two places: structuring)
    found["payment_transaction"] += [
        practice._pay(name, day, "09:00:00", "CASH_DEPOSIT", usd, beneficiary_account_id=account, location_id=place,
                      conductor_token=who, originator_country_code=None)
        for account, place, rows in (
            ("A3", "L1", (("S1", "2026-05-26", "8000.00", "w1"), ("S2", "2026-05-27", "8500.00", "w2"),
                          ("S3", "2026-05-28", "9000.00", "w1"))),
            ("A8", "L1", (("T1", "2026-05-26", "8000.00", "w1"), ("T3", "2026-05-28", "9000.00", "w1"))),
            ("A8", "L2", (("T2", "2026-05-27", "8500.00", "w2"),)),
        )
        for name, day, usd, who in rows
    ]
    return found


def with_planted(real):
    """Output: the practice rows with one planted case of each pattern of stage 6A: structuring, and
    two new accounts of customer C2, one passing a large sum abroad, one young one collecting.
    """
    found = with_structuring(real)
    found["account"] += [practice._account("A6"), {**practice._account("A7"), "opened_date": "2026-05-01"}]
    found["account_holder"] += [practice._holder("A6", "C2"), practice._holder("A7", "C2")]
    found["payment_transaction"] += [
        practice._pay("Y1", "2026-05-26", "09:00:00", "WIRE", "20000.00", originator_counterparty_id="CP1",
                      originator_country_code="XX", beneficiary_account_id="A6"),
        practice._pay("Y2", "2026-05-26", "15:00:00", "WIRE", "18000.00", originator_account_id="A6",
                      beneficiary_counterparty_id="CP1", beneficiary_country_code="XX"),
        *(
            practice._pay(f"M{n}", "2026-05-27", f"{hour}:00:00", "WIRE", "1500.00",
                          originator_counterparty_id=party, beneficiary_account_id="A7")
            for n, hour, party in ((1, "08", "CP2"), (2, "09", "CP3"), (3, "10", "CP4"))
        ),
        practice._pay("M4", "2026-05-27", "12:00:00", "WIRE", "4000.00", originator_account_id="A7",
                      beneficiary_counterparty_id="CP1"),
    ]
    return found


NAMES = {"C1": "Maria Lopez", "C2": "John Smith", "C3": "Ahmed Khan"}  # CB1 is the company "Practice BZ1"
LIST = (  # (entry, listed name, type, listed on, taken off)
    ("W1", "SMITH, JOHN", "PERSON", "2020-01-01", None),  # the same name in another order
    ("W2", "Ahmad Khann", "PERSON", "2020-01-01", None),  # a close spelling
    ("W3", "Practice BZ1 Ltd.", "ORGANIZATION", "2026-05-15", None),  # listed in the middle of the month
    ("W4", "Maria Lopez", "PERSON", "2026-05-10", None),  # C1, who also owns the company BZ1 of customer CB1
    ("W5", "Practice BZ2 Inc", "ORGANIZATION", "2020-01-01", None),  # the outside company CP2, which pays C2
    ("W6", "Ahmed Khan", "PERSON", "2018-01-01", "2019-01-01"),  # the same as C3, but taken off long ago
)


def add_names(spark):
    """Adds the three Silver tables the screening step reads (names are made up) to the practice area."""
    full = lambda name: f"{CATALOG}.gold_test.{name}"
    for name, columns, rows in (
        ("customer_pii", ("customer_id", "full_name"), [(c, n) for c, n in NAMES.items()]),
        ("watchlist_entry", ("watchlist_entry_id", "listed_name", "entry_type", "listed_date", "delisted_date"), list(LIST)),
    ):
        spark.db.execute(f'CREATE TABLE "{full(name)}" ({", ".join(f"{c} TEXT" for c in columns)})')
        spark.db.executemany(f'INSERT INTO "{full(name)}" VALUES ({", ".join("?" for _ in columns)})', rows)
        spark.columns[full(name)] = [(c, "STRING") for c in columns]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """A saved stand-in holding the practice Gold with the planted cases."""
    folder = tmp_path_factory.mktemp("gold")
    real = practice.rows
    practice.rows = lambda: with_planted(real)
    try:
        spark = local.DetectionSpark(folder / "volumes")
        run_sql = cloud_job.sql_runner(spark)
        tables.provision(run_sql, PLACES, practice.SILVER)
        practice.insert_rows(spark, run_sql, PLACES)
        add_names(spark)
        number = load.build(spark, run_sql, PLACES, "GLD_DET", NOW)["build"]
        gold_local.save(spark, folder)
    finally:
        practice.rows = real
    return folder, number


@pytest.fixture
def session(built, tmp_path):
    """Output: (session, SQL runner, build) on a private copy."""
    spark = local.DetectionSpark(tmp_path)
    gold_local.restore(spark, built[0])
    return spark, cloud_job.sql_runner(spark), built[1]


def test_the_slow_path_records_the_planted_case_with_its_payments_and_scores(session):
    spark, run_sql, number = session
    summary = batch.run(spark, run_sql, PLACES, number, NOW)
    assert summary["status"] == "SUCCEEDED" and summary["findings_by_rule"]["STR-A1"] == 1
    rows = run_sql(f"SELECT * FROM {PLACES.table('typology_result')} WHERE `detector_id` = 'STR-A1'")[0]
    assert (rows["account_id"], rows["customer_id"], rows["typology_code"]) == ("A8", "C3", "STRUCTURING")
    # a person's three near-limit deposits (40), two cash places (15), two depositors (15); little of the
    # money came in to be passed on, so the "moved on" signal does not hold. The business that made the
    # same deposits (A3) has no structuring finding.
    assert run_sql(f"SELECT count(*) AS n FROM {PLACES.table('typology_result')} WHERE `account_id` = 'A3' AND `detector_id` = 'STR-A1'")[0]["n"] == 0
    assert str(rows["detected_on"])[:10] == "2026-05-28" and rows["signal_strength"] == 70
    held = json.loads(rows["supporting_indicators"])
    assert held["near_cash_count_90d"] == 3 and held["cash_places_30d"] == 2 and held["passed_on_share_30d"] < 0.5
    assert held["score_when_first_seen"] == 70
    assert json.loads(rows["incomplete_reasons"]) and not rows["inputs_complete"]  # the data is a month old
    found = run_sql(f"SELECT `evidence_id` FROM {PLACES.table('typology_evidence')} WHERE `result_id` = '{rows['result_id']}'")
    assert {r["evidence_id"] for r in found} == {"T1", "T2", "T3"}
    scores = run_sql(f"SELECT * FROM {PLACES.table('risk_score')} WHERE `subject_id` IN ('C3', 'A8', 'T3')")
    assert {r["subject_type"] for r in scores} == {"CUSTOMER", "ACCOUNT", "TRANSACTION"}
    assert all(r["score"] >= 70 and r["tier"] == "HIGH" and json.loads(r["reasons"]) for r in scores)
    assert bronze_audit.verify(run_sql, PLACES, STREAM) == (1, 0)


def test_the_planted_layering_and_money_mule_cases_get_their_hand_worked_scores(session):
    spark, run_sql, number = session
    batch.run(spark, run_sql, PLACES, number, NOW)
    columns = "`detector_id`, `detected_on`, `signal_strength`, `result_id`"
    of = lambda account: run_sql(
        f"SELECT {columns} FROM {PLACES.table('typology_result')} WHERE `account_id` = '{account}'"
    )
    # passed on 18,000 (20), all of it (20), all abroad (20)
    (layered,) = of("A6")
    assert (layered["detector_id"], str(layered["detected_on"])[:10], layered["signal_strength"]) == ("LAY-A1", "2026-05-26", 60)
    # a person's account (0), three payers (15), nearly all of it passed on (20), 4,500 in (5), one payee (20),
    # 26 days old (25), shared device (20), four new parties (10): 115, cut at 100
    (collected,) = of("A7")
    assert (collected["detector_id"], str(collected["detected_on"])[:10], collected["signal_strength"]) == ("MUL-A1", "2026-05-27", 100)
    behind = lambda row: {r["evidence_id"] for r in run_sql(
        f"SELECT `evidence_id` FROM {PLACES.table('typology_evidence')} WHERE `result_id` = '{row['result_id']}'"
    )}
    assert behind(layered) == {"Y2"} and behind(collected) == {"M1", "M2", "M3", "M4"}


def test_the_fast_path_holds_the_collected_money_as_it_leaves_and_not_the_middle_score(session):
    _, run_sql, number = session
    stopped = replay.replay(run_sql, PLACES, number)["stopped"]
    assert stopped.get("M4") == HOLD and "Y2" not in stopped and not {"M1", "M2", "M3"} & set(stopped)


def test_the_slow_path_knows_the_kind_of_every_customer_it_judges(session):
    _, run_sql, number = session
    kinds = {c: facts["customer_type"] for c, _, facts, _ in
             batch.customer_days(run_sql, PLACES, number, batch.Reference(run_sql, PLACES))}
    assert kinds["C3"] == "INDIVIDUAL" and kinds["CB1"] == "BUSINESS" and None not in kinds.values()


def test_running_the_same_detection_again_adds_nothing(session):
    spark, run_sql, number = session
    batch.run(spark, run_sql, PLACES, number, NOW)
    count = lambda: run_sql(f"SELECT count(*) AS n FROM {PLACES.table('typology_result')}")[0]["n"]
    before = count()
    assert batch.run(spark, run_sql, PLACES, number, NOW)["status"] == "ALREADY_DONE" and count() == before


def test_detection_reads_only_its_listed_tables_and_never_the_answer_key(session):
    spark, run_sql, number = session
    spark.statements.clear()
    batch.run(spark, run_sql, PLACES, number, NOW)
    replay.replay(run_sql, PLACES, number)
    for statement in spark.statements:
        assert not re.search(r"\.(eval|bronze|silver_restricted)\.|scenario", statement), statement[:120]
        for name in re.findall(rf"FROM {CATALOG}\.gold_test\.(\w+)", statement):
            allowed = {*GOLD_READ, *SILVER_READ, *record.TABLES, "build_log", "pipeline_run", "platform_event"}
            assert name in allowed, name
    for table in ("customer_pii", "customer_sensitive_profile", "kyc_profile"):
        with pytest.raises(KeyError):
            batch.silver(run_sql, PLACES, table, "*")
    with pytest.raises(KeyError):
        batch.gold(run_sql, PLACES, "customer_sensitive_profile", number, "*")


def test_only_the_scoring_package_knows_the_answer_key():
    folder = shared.ROOT / "aml_platform" / "detection"
    for path in folder.rglob("*.py"):
        if "evaluation" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"detection\.evaluation|from aml_platform\.detection import .*evaluation", text), path.name
        assert not re.search(r"scenario_entity|scenario_record|\.eval\.|is_illicit|ground_truth", text), path.name


def test_the_fast_path_memory_equals_gold_on_every_day_of_the_practice_world(session):
    _, run_sql, number = session
    found = replay.replay(run_sql, PLACES, number)
    assert found["parity"]["facts_compared"] > 200 and found["parity"]["different"] == 0, found["parity"]["examples"]
    assert found["stopped"].get("T3") == HOLD and "S3" not in found["stopped"] and found["timing"]["decisions"] == len(found["judged"]) + 2


@pytest.mark.parametrize(
    "name, wrong",
    [
        ("usable", lambda self, day: self.payment.recorded <= day),  # forgets reversals
        ("is_near_limit", lambda self: self.payment.kind == "CASH_DEPOSIT"),
    ],
)
def test_a_mistake_in_the_memory_is_caught_by_comparing_with_gold(session, monkeypatch, name, wrong):
    _, run_sql, number = session
    monkeypatch.setattr(state.Side, name, wrong)
    assert replay.replay(run_sql, PLACES, number)["parity"]["different"] > 0


def test_what_was_first_seen_by_a_day_does_not_depend_on_later_days(session):
    _, run_sql, number = session
    reference = batch.Reference(run_sql, PLACES)
    everything, _ = batch.detect(run_sql, PLACES, number, reference)
    real_gold = batch.gold

    def until(run_sql, places, table, build, columns):
        """Gold as if nothing after 28 May existed."""
        rows = real_gold(run_sql, places, table, build, columns)
        return [r for r in rows if "as_of_date" not in r or str(r["as_of_date"])[:10] <= "2026-05-28"]

    batch.gold = until
    try:
        early, _ = batch.detect(run_sql, PLACES, number, reference)
    finally:
        batch.gold = real_gold
    first_seen = lambda found: {(f.rule_id, f.subject_id, f.detected_on, f.first_score) for f in found if f.detected_on <= date(2026, 5, 28)}
    assert first_seen(early) == first_seen(everything) and first_seen(early)


def test_the_local_run_writes_what_scoring_needs_and_never_overwrites(built, tmp_path):
    summary = local.run(built[0], tmp_path / "out", places=PLACES)
    assert summary["slow_path"]["status"] == "SUCCEEDED" and summary["fast_path"]["parity"]["different"] == 0
    saved = json.loads((tmp_path / "out" / "findings.json").read_text(encoding="utf-8"))
    assert saved["findings"] and all(f["transaction_ids"] for f in saved["findings"] if f["detector_id"] == "STR-A1")
    people = json.loads((tmp_path / "out" / "for_scoring.json").read_text(encoding="utf-8"))
    assert "C3" in people["customers"] and people["owners"]["A8"] == ["C3"]
    # the planted money mule (C2) and structuring (C3) reach a combined HIGH, and so does C1, whose name is
    # the same as a listed one; the company CB1, listed on 15 May, does too
    assert {"C1", "C2", "C3"} <= set(people["high_customers"])
    assert json.loads((tmp_path / "out" / "fast_decisions.json").read_text(encoding="utf-8"))["judged"]
    with pytest.raises(RuntimeError, match="already exists"):
        local.run(built[0], tmp_path / "out", places=PLACES)


def test_the_version_changes_with_the_code_that_decides_and_not_with_line_endings(tmp_path):
    for name in batch.DEFINING:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"a = 1\n")
    first = batch.version(tmp_path)
    (tmp_path / batch.DEFINING[0]).write_bytes(b"a = 1\r\n")
    assert batch.version(tmp_path) == first
    (tmp_path / "rules/layering.py").write_bytes(b"a = 2\n")
    assert batch.version(tmp_path) != first


# ── the scoring program, on a made-up answer key ──
def story(name, typology="STRUCTURING", illicit=True, split="DEVELOPMENT", start="2026-05-01", end="2026-05-10"):
    """Output: a made-up story. The flag is text, as the answer key stores it."""
    return {"scenario_id": name, "typology_code": typology, "is_illicit": str(illicit), "data_split": split, "start_date": start, "end_date": end}


def part(scenario, kind, ident, role="SUBJECT"):
    """Output: one entity of a made-up story."""
    return {"scenario_id": scenario, "entity_type": kind, "entity_id": ident, "entity_role": role}


KEY = (
    [story("S1"), story("S2", split="HOLDOUT"), story("L1", illicit=False)],
    [part("S1", "CUSTOMER", "c1"), part("S2", "ACCOUNT", "a2"), part("L1", "CUSTOMER", "c3"), part("S1", "CUSTOMER", "c9", "SHARED_RESOURCE")],
    [{"scenario_id": "S1", "record_type": "TRANSACTION", "record_id": "t1"}, {"scenario_id": "S2", "record_type": "TRANSACTION", "record_id": "t2"}],
)
OWNERS = {"a1": ["c1"], "a2": ["c2"], "a3": ["c3"]}
PEOPLE = {"c1", "c2", "c3", "c4", "c5", "c9"}


def finding(customer, account=None, start="2026-04-01", end="2026-05-05", payments=(), typology="STRUCTURING", strength=80.0):
    """Output: a saved finding."""
    return {"customer_id": customer, "account_id": account, "window_start": start, "window_end": end, "typology_code": typology,
            "transaction_ids": list(payments), "signal_strength": strength}


def test_the_confusion_matrix_and_scores():
    found = metrics.confusion({"a", "b"}, {"a", "c"}, {"a", "b", "c", "d"})
    assert (found["true_positives"], found["false_positives"], found["false_negatives"], found["true_negatives"]) == (1, 1, 1, 1)
    assert found["precision"] == found["recall"] == found["f1"] == found["false_positive_rate"] == 0.5
    empty = metrics.confusion(set(), set(), {"a"})
    assert empty["precision"] is None and empty["recall"] is None and empty["f1"] is None


def test_scoring_counts_stories_customers_look_alikes_and_payments_by_half():
    truth = metrics.Truth(*KEY, OWNERS)
    found = [finding("c1", payments=("t1", "x")), finding("c3"), finding(None, "a2", "2026-07-01", "2026-07-02")]
    result = metrics.score(truth, found, PEOPLE, OWNERS, ("STRUCTURING",), "ALL")
    assert result["stories"] == {"laundering": 2, "found": 1, "recall": 0.5}  # S2's finding came too late
    assert result["customers"]["true_positives"] == 2 and result["customers"]["false_positives"] == 1
    assert result["look_alike_customers"] == {"judged": 1, "flagged": 1, "share_flagged": 1.0}
    assert result["payments"]["right"] == 1 and result["payments"]["precision"] == 0.5
    held = metrics.score(truth, found, PEOPLE, OWNERS, ("STRUCTURING",), "HOLDOUT")
    assert held["customers"]["true_positives"] == 1 and held["stories"]["laundering"] == 1
    assert sum(held["customers"][k] for k in ("true_positives", "false_positives", "false_negatives", "true_negatives")) == len(PEOPLE) - 1


@pytest.mark.parametrize("value, wanted", [(True, True), (False, False), ("True", True), ("False", False), ("true", True), ("0", False), ("1", True), (" no ", False)])
def test_yes_and_no_are_read_from_text_as_they_are_stored(value, wanted):
    assert metrics.truthy(value) is wanted


def test_a_yes_or_no_that_cannot_be_read_stops_the_scoring():
    with pytest.raises(ValueError, match="cannot read"):
        metrics.truthy("maybe")
    with pytest.raises(ValueError, match="cannot read"):
        metrics.truthy(None)


def test_an_innocent_look_alike_stored_as_the_text_false_is_not_laundering():
    truth = metrics.Truth(*KEY, OWNERS)
    assert truth.of(("STRUCTURING",), "ALL", True) == ["S1", "S2"]
    assert truth.of(("STRUCTURING",), "ALL", False) == ["L1"]


def test_only_findings_that_reached_high_are_kept_for_the_high_view():
    kept = metrics.only_high([finding("c1", strength=69.0), finding("c2", strength=70.0), finding("c3", strength=100.0)], 70)
    assert [f["customer_id"] for f in kept] == ["c2", "c3"]


def test_the_combined_high_customers_are_scored_against_the_laundering_people():
    truth = metrics.Truth(*KEY, OWNERS)
    found = metrics.combined_customers(truth, {"c1", "c4"}, PEOPLE, ("STRUCTURING",), "DEVELOPMENT")
    assert (found["true_positives"], found["false_positives"], found["false_negatives"]) == (1, 1, 0)
    assert metrics.combined_customers(truth, set(), PEOPLE, ("STRUCTURING",), "ALL")["recall"] == 0.0


def test_a_shared_thing_is_not_a_laundering_customer():
    truth = metrics.Truth(*KEY, OWNERS)
    assert "c9" not in truth.customers["S1"]


def test_payments_stopped_before_going_are_scored():
    truth = metrics.Truth(*KEY, OWNERS)
    found = metrics.held_payments(truth, {"t1": HOLD, "z": HOLD}, ["t1", "t2", "z", "y"], ("STRUCTURING",), "ALL")
    assert (found["laundering_payments_judged"], found["of_them_stopped"]) == (2, 1)
    assert (found["other_payments_judged"], found["of_them_stopped_wrongly"]) == (2, 1)


def pretend_git(changed="", pushed=True):
    """Output: a git that answers as told."""

    def run(*args):
        """Output: (code, text)."""
        if args[0] == "status":
            return 0, changed
        if args[0] == "rev-parse":
            return 0, "abc123"
        return (0 if pushed else 1), ""

    return run


@pytest.mark.parametrize("git, reason", [(pretend_git(" M x"), "not committed"), (pretend_git(pushed=False), "push it first")])
def test_scoring_is_refused_until_the_rules_are_saved_on_github(git, reason):
    with pytest.raises(program.NotAllowed, match=reason):
        program.frozen(git)


def folders(tmp_path, version):
    """Writes a results folder and a made-up dataset's answer key. Output: (run, data)."""
    run, data = tmp_path / "run", tmp_path / "data"
    run.mkdir()
    (run / "findings.json").write_text(json.dumps({"detector_version": version, "findings": [finding("c1", payments=("t1",))]}), encoding="utf-8")
    (run / "for_scoring.json").write_text(
        json.dumps({"customers": sorted(PEOPLE), "owners": OWNERS, "high_customers": ["c1"]}), encoding="utf-8"
    )
    (run / "fast_decisions.json").write_text(json.dumps({"detector_version": version, "stopped": {"t1": HOLD}, "judged": ["t1", "t2"]}), encoding="utf-8")
    for name, rows in zip(("scenario", "scenario_entity", "scenario_record"), KEY, strict=True):
        folder = data / "eval" / name
        folder.mkdir(parents=True)
        pq.write_table(pa.Table.from_pylist(rows), folder / "part.parquet")
    return run, data


def test_the_scoring_program_prints_totals_and_never_ids(tmp_path, capsys):
    run, data = folders(tmp_path, batch.version())
    assert program.main(["--run", str(run), "--data", str(data)], run_git=pretend_git()) == 0
    shown = capsys.readouterr().out
    assert "| STRUCTURING | ALL | 1 of 2 |" in shown and "says nothing about a real bank" in shown
    assert "Findings at HIGH only" in shown and "combined risk score is HIGH" in shown
    assert not re.search(r"\bc1\b|\bt1\b|\bS1\b", shown)
    saved = json.loads((run / "evaluation.json").read_text(encoding="utf-8"))
    assert saved["commit"] == "abc123" and saved["fast_path_payments"]["ALL"]["of_them_stopped"] == 1


def test_findings_made_by_other_code_are_not_scored(tmp_path, capsys):
    run, data = folders(tmp_path, "D1-other")
    assert program.main(["--run", str(run), "--data", str(data)], run_git=pretend_git()) == 2
    assert "other code" in capsys.readouterr().out and not (run / "evaluation.json").exists()


def test_a_missing_answer_key_is_not_a_perfect_score(tmp_path):
    _, data = folders(tmp_path, batch.version())
    with pytest.raises(program.NotAllowed, match="not in"):
        program.read(data / "nowhere", "scenario")


# ── faults found while reviewing stage 6A ──
def test_a_run_keeps_the_name_of_the_code_it_loaded(session, monkeypatch):
    spark, run_sql, number = session
    monkeypatch.setattr(batch, "version", lambda folder=None: "D1-edited-meanwhile")
    assert batch.run(spark, run_sql, PLACES, number, NOW)["detector_version"] == batch.LOADED


def test_the_fast_path_code_is_part_of_the_version():
    assert {"stream/engine.py", "stream/replay.py", "stream/state.py"} <= set(batch.DEFINING)
    folder = shared.ROOT / "aml_platform" / "detection"
    deciding = {p.relative_to(folder).as_posix() for p in folder.rglob("*.py") if "evaluation" not in p.parts}
    # practice6c.py is a made-up world for tests: it decides nothing
    assert deciding - {"local.py", "record.py", "practice6c.py"} == set(batch.DEFINING)


def test_decisions_made_by_other_code_are_not_scored(tmp_path, capsys):
    run, data = folders(tmp_path, batch.version())
    held = {"detector_version": "D1-other", "stopped": {}, "judged": []}
    (run / "fast_decisions.json").write_text(json.dumps(held), encoding="utf-8")
    assert program.main(["--run", str(run), "--data", str(data)], run_git=pretend_git()) == 2
    assert "fast path" in capsys.readouterr().out


def test_a_listed_joint_holder_is_blocked_too():
    class Joint(Who):
        def owners(self, account, day):
            """Output: two holders."""
            return [self.mine[account], "JOINT1"]

    found = Engine(Book(Joint()), blocked=BlockList([listed("JOINT1")])).decide(pay(0, 8, usd=5, src="A1"))
    assert found.verdict == BLOCK


def test_a_session_after_the_payment_was_recorded_is_not_yet_known():
    book = booked()
    later = [(100, on(0), "C1", "D"), (200, on(0), "C2", "D")]
    position = replay.feed(book, later, 0, lambda s: s[0] <= 150)
    assert position == 1 and book.shared_device_customers("C1", on(0)) == 0
    assert replay.feed(book, later, position, lambda s: s[1] <= on(0)) == 2
    assert book.shared_device_customers("C1", on(0)) == 1


def test_finishing_a_run_that_stopped_half_way_writes_nothing_twice(session, monkeypatch):
    spark, run_sql, number = session
    real = record.append

    def stops(spark, run_sql, full, columns, rows):
        """Fails when the findings themselves are about to be written."""
        if full.endswith("typology_result"):
            raise OSError("the connection was lost")
        real(spark, run_sql, full, columns, rows)

    monkeypatch.setattr(record, "append", stops)
    with pytest.raises(OSError, match="lost"):
        batch.run(spark, run_sql, PLACES, number, NOW)
    monkeypatch.setattr(record, "append", real)
    assert batch.run(spark, run_sql, PLACES, number, NOW)["status"] == "SUCCEEDED"
    for table, key in (("risk_score", "`score_id`"), ("typology_evidence", "`result_id`, `evidence_id`")):
        rows = run_sql(f"SELECT {key}, count(*) AS n FROM {PLACES.table(table)} GROUP BY {key} HAVING count(*) > 1")
        assert rows == [], table


def test_when_the_latest_money_in_was_taken_back_the_one_before_counts():
    older, newer = pay(0, 8, usd=900, dst="A1"), pay(1, 8, usd=900, dst="A1")
    undone = pay(1, 9, usd=900, src="A1", reverses=newer.transaction_id)
    went = pay(1, 20, usd=900, src="A1")
    book = booked(older, newer, undone, went)
    out = next(s for s in book.sides["A1"] if s.payment is went)
    assert book.hours_since_inflow(out, on(1)) == 36.0


def test_a_busy_account_is_not_searched_once_for_every_payment_pair(monkeypatch):
    moves = [
        pay(i % 3, 8, usd=5, dst="A1") if i % 2 else pay(i % 3, 9, usd=5, src="A1") for i in range(2000)
    ]
    book = booked(*sorted(moves, key=lambda p: p.recorded_second))
    looked = []
    real = state.Side.usable
    monkeypatch.setattr(state.Side, "usable", lambda self, day: looked.append(1) or real(self, day))
    book.account_facts("A1", on(2))
    assert len(looked) < 3 * len(moves)  # every pair would be about a million


# ── gaps found by breaking the code on purpose ──
class Holds:
    """Made-up Silver for batch.Reference: C1 owned A1 until 10 May."""

    def __call__(self, statement):
        """Output: the rows of the table the statement names."""
        if "account_holder" in statement:
            return [{"account_id": "A1", "customer_id": "C1", "holder_role": "PRIMARY",
                     "valid_from": "2020-01-01", "valid_to": "2026-05-10"}]
        if ".customer" in statement:
            return [{"customer_id": "C1", "customer_type": "INDIVIDUAL"}]
        return [{"account_id": "A1", "opened_date": "2020-01-01"}]


def test_a_holding_that_ended_no_longer_counts():
    reference = batch.Reference(Holds(), PLACES)
    assert reference.owners("A1", date(2026, 5, 9)) == ["C1"] and reference.owned("C1", date(2026, 5, 9)) == ["A1"]
    assert reference.owners("A1", date(2026, 5, 10)) == [] and reference.primary("A1", date(2026, 5, 10)) is None


def test_the_evidence_leaves_out_what_was_undone_or_not_yet_recorded_by_the_end():
    found = findings({("STR-A1", "A1"): [held_on(D, facts(near_cash_count_90d=3))]})[0]

    def sign(number, known=D, undone=None):
        """Output: a made-up payment sign."""
        return {"transaction_id": number, "event_date": D, "as_of_date": known, "reversed_on": undone,
                "is_near_threshold_cash": True}

    signs = {"A1": [
        sign("kept"), sign("undone_later", undone=str(D + timedelta(days=1))),
        sign("undone", undone=str(D)), sign("recorded_later", known=D + timedelta(days=1)),
    ]}
    assert batch.evidence(found, signs, Who()) == ["kept", "undone_later"]


@pytest.mark.parametrize("subject_rule, complete", [("STR-A1", False), ("LAY-A1", True)])
def test_a_rule_looking_back_90_days_needs_90_days_of_data(subject_rule, complete):
    held, unjudged = defaultdict(list), defaultdict(int)
    both = facts(near_cash_count_90d=3, rapid_out_usd_30d=20_000, in_usd_30d=20_000, out_usd_30d=20_000, circles_2step_30d=1)
    batch.judge("ACCOUNT", both, D, "C1", "A1", (True, False), held, unjudged)
    assert held[(subject_rule, "A1")][0].complete is complete


def test_a_rule_that_cannot_be_judged_is_counted_and_not_taken_as_quiet():
    held, unjudged = defaultdict(list), defaultdict(int)
    partial = facts(near_cash_count_90d=3)
    del partial["cash_places_30d"]
    batch.judge("ACCOUNT", partial, D, "C1", "A1", (True, True), held, unjudged)
    assert unjudged["STR-A1"] == 1 and ("STR-A1", "A1") not in held


def test_money_that_came_back_in_a_transfer_taken_back_the_same_day_is_no_loop():
    first = pay(0, 8, "INTERNAL_TRANSFER", src="A1", dst="B1")
    back = pay(1, 8, "INTERNAL_TRANSFER", src="B1", dst="A1")
    undone = pay(1, 9, "INTERNAL_TRANSFER", src="A1", dst="B1", reverses=back.transaction_id)
    assert booked(first, back).account_facts("A1", on(1))["circles_2step_30d"] == 1
    assert booked(first, back, undone).account_facts("A1", on(1))["circles_2step_30d"] == 0


def test_the_engine_module_names_its_three_verdicts():
    assert (engine_module.ALLOW, engine_module.HOLD, engine_module.BLOCK) == ("ALLOW", "HOLD", "BLOCK")


# ── the root-cause report, on development data only (D-133) ──
def write_config(folder, seed):
    """Writes a dataset's run_config.json the way the generator does."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run_config.json").write_text(json.dumps({"settings": {"seed": seed}}), encoding="utf-8")
    return folder


def test_the_root_cause_report_refuses_every_dataset_that_is_not_a_development_set(tmp_path, capsys):
    assert diagnose.development_name(write_config(tmp_path / "a", 20261126)) == "A"
    assert diagnose.development_name(write_config(tmp_path / "b", 31000001)) == "B"
    for label, seed in vault.DEVELOPMENT_SEEDS.items():  # the c6 development sets (D-158)
        assert diagnose.development_name(write_config(tmp_path / label, seed)) == label
    assert set(diagnose.DEVELOPMENT_SEEDS) == {20261126, 31000001, *vault.DEVELOPMENT_SEEDS.values()}
    for sealed in (32000001, 33000001, 34000001, 35000001, 1):  # the sealed sets, and any other seed
        with pytest.raises(program.NotAllowed, match="development list"):
            diagnose.development_name(write_config(tmp_path / str(sealed), sealed))
    with pytest.raises(program.NotAllowed, match="seed cannot be checked"):
        diagnose.development_name(tmp_path / "nowhere")
    refused = diagnose.main(["--gold", str(tmp_path), "--data", str(tmp_path / str(32000001))])
    assert refused == 2 and "not diagnosed" in capsys.readouterr().out


def story_key(*stories):
    """Output: a made-up answer key from (name, pattern, illicit, customer) tuples."""
    return (
        [story(n, t, i) for n, t, i, _ in stories],
        [part(n, "CUSTOMER", c) for n, _, _, c in stories],
        [],
    )


def test_a_flagged_customer_is_told_apart_as_laundering_look_alike_other_pattern_or_ordinary():
    key = story_key(("S1", "STRUCTURING", True, "c1"), ("S2", "STRUCTURING", False, "c2"),
                    ("M1", "MONEY_MULE", True, "c3"), ("M2", "MONEY_MULE", False, "c4"))
    truth = metrics.Truth(*key, {})
    kinds = {c: diagnose.kind_of(truth, "STRUCTURING", c) for c in ("c1", "c2", "c3", "c4", "c5")}
    assert kinds == {"c1": "laundering", "c2": "look_alike", "c3": "other_pattern_laundering",
                     "c4": "other_pattern_look_alike", "c5": "ordinary"}


def test_the_root_cause_table_counts_each_customer_once_for_each_combination_of_signs():
    truth = metrics.Truth(*story_key(("S1", "STRUCTURING", True, "c1")), {"A1": ["c1"], "A2": ["c9"]})
    own = held_on(D, facts(near_cash_count_90d=9, cash_places_30d=2), structuring.ACCOUNT)
    bad = findings({("STR-A1", "A1"): [replace(own, account_id="A1", customer_id="c1")]})
    bad += findings({("STR-A1", "A2"): [replace(own, account_id="A2", customer_id="c9"),
                                         replace(own, day=D + timedelta(days=60), account_id="A2", customer_id="c9")]})
    found = diagnose.table(bad, truth, {"A1": ["c1"], "A2": ["c9"]})
    (signs, counts), = [(k, v) for k, v in found["STR-A1"].items() if v.get("laundering")]
    assert counts["laundering"] == 1 and "HIGH" in signs
    assert sum(v.get("ordinary", 0) for v in found["STR-A1"].values()) == 1  # two findings of the same customer count once
    seen = diagnose.profile(bad, truth, {"A1": ["c1"], "A2": ["c9"]})["STR-A1"]["near_cash_count_90d"]
    assert seen["laundering"] == (1, 9.0, 9.0, 9.0) and seen["ordinary"][0] == 2


# ── stage 6B: the nine other patterns, judged from the pattern values at each month end ──
def ifacts(**given):
    """Output: the pattern values of a quiet customer, with what is given, as the rules read them."""
    plain = {name: 0 for name in batch.INDICATOR_FACTS}
    plain.update(
        {"customer_type": "INDIVIDUAL", "business_age_days": None, "business_employee_count": None,
         "cash_vs_business_expected_ratio": None, "max_price_to_reference_ratio_90d": None,
         "shipped_to_invoiced_ratio_90d": None, "out_in_ratio_30d": None, "rapid_out_share_30d": None,
         "newest_account_age_days": 900, "watchlist_match_score": 0.0, "owner_watchlist_score": 0.0,
         "listed_counterparty_score": 0.0, "listed_counterparty_usd_90d": 0}
    )
    return derive_indicator({**plain, **given})


def test_the_frozen_rules_of_stage_6a_are_exactly_what_was_scored_on_the_sealed_datasets():
    """The owner froze the rules and limits of detector D3 (D-133, D-134). Changing any condition, limit,
    point or kind of evidence changes this fingerprint and fails here until a new decision says so."""
    import hashlib

    rows = [
        [r.rule_id, r.typology, r.subject, r.window_days, r.evidence, r.corroboration, r.feed,
         [[c.code, c.fact, c.operator, c.limit, c.points, c.family] for c in r.required],
         [[c.code, c.fact, c.operator, c.limit, c.points, c.family] for c in r.supporting]]
        for r in ALL_RULES
    ]
    assert hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:16] == "3186a02d80dce0a7"


def test_the_twelve_patterns_each_have_a_rule_and_the_nine_new_ones_read_the_month_end_values():
    assert {r.typology for r in EVERY_RULE} == {
        "STRUCTURING", "LAYERING", "MONEY_MULE", "FUNNEL_ACCOUNT", "SHELL_COMPANY", "TRADE_BASED", "CASH_INTENSIVE",
        "CRYPTO_CYCLING", "REAL_ESTATE", "LUXURY_ASSET", "HAWALA", "SANCTIONS_EVASION",
    }
    assert len({r.rule_id for r in EVERY_RULE}) == len(EVERY_RULE) and set(ALL_RULES) | set(INDICATOR_RULES) == set(EVERY_RULE)
    known = set(ifacts())
    for rule in INDICATOR_RULES:
        assert rule.feed == "INDICATOR" and rule.subject == "CUSTOMER" and set(rule.facts) <= known, rule.rule_id
        assert rule.evidence in EVIDENCE and all(c.source and c.family in FAMILIES and c.points >= 0 for c in rule.conditions)
        assert rule.corroboration in ("FINDING", "HIGH", "NONE") and rule.window_days in (30, 90)
    assert all(r.feed == "WINDOW" for r in ALL_RULES)  # the fast path judges these and none of the others


def run_rule(rule, **given):
    """Output: what a rule says about a quiet customer with these values."""
    return evaluate(rule, ifacts(**given))


def test_a_funnel_account_gets_cash_from_several_regions_and_passes_it_on_fast():
    from aml_platform.detection.rules import funnel

    base = {"cash_regions_30d": 3, "rapid_out_share_30d": 0.5, "recipients_30d": 4}
    assert run_rule(funnel.CUSTOMER, **base) is None  # no second kind of evidence, no finding
    assert run_rule(funnel.CUSTOMER, cash_regions_30d=2, rapid_out_share_30d=1.0, senders_30d=9) is None
    found = run_rule(funnel.CUSTOMER, **{**base, "recipients_30d": 1}, senders_30d=6, cash_in_usd_30d=4_000, cash_places_30d=4)
    assert found.score == 25 + 20 + 15 + 15 + 10 + 10  # 95: the reasons add up to the score
    assert sum(p for _, _, p in found.reasons) == found.score


def test_a_funnel_pays_few_payees_and_a_company_with_many_staff_is_not_a_shell():
    from aml_platform.detection.rules import funnel, shell

    everything = {"cash_regions_30d": 5, "rapid_out_share_30d": 1.0, "senders_30d": 9, "cash_in_usd_30d": 40_000,
                  "cash_places_30d": 5, "cash_conductors_30d": 6}
    assert run_rule(funnel.CUSTOMER, **everything, recipients_30d=3) is None  # paying many people is spending (D-137)
    assert run_rule(funnel.CUSTOMER, **everything, recipients_30d=2).score == 100  # cut at 100
    base = {"customer_type": "BUSINESS", "rapid_out_share_30d": 0.9, "business_age_days": 100, "same_address_businesses": 1}
    assert run_rule(shell.CUSTOMER, **base, business_employee_count=4) is None  # real staff
    assert run_rule(shell.CUSTOMER, **base) is None  # staff not declared is not "few staff"
    assert run_rule(shell.CUSTOMER, **base, business_employee_count=3) is not None


def test_a_shell_company_is_a_new_company_with_few_staff_passing_money_on():
    from aml_platform.detection.rules import shell

    base = {"customer_type": "BUSINESS", "rapid_out_share_30d": 0.9}
    assert run_rule(shell.CUSTOMER, **base) is None
    assert run_rule(shell.CUSTOMER, **{**base, "customer_type": "INDIVIDUAL"}, business_age_days=30) is None
    found = run_rule(shell.CUSTOMER, **base, business_age_days=200, business_employee_count=2, same_address_businesses=1, high_risk_owner_businesses=1)
    assert found.score == 20 + 25 + 20 + 15 + 20 and not found.capped  # money 20, young 25, staff 20, address 15, owner 20
    assert run_rule(shell.CUSTOMER, **base, business_age_days=366) is None  # a year is not new


def test_a_trade_finding_needs_a_price_far_out_of_line_and_two_more_signs_reach_high():
    from aml_platform.detection.rules import trade

    business = {"customer_type": "BUSINESS", "invoices_90d": 4}
    assert run_rule(trade.CUSTOMER, **business) is None
    # priced "above the normal range" but only slightly (ordinary companies were up to 1.35 times), or part shipped
    assert run_rule(trade.CUSTOMER, **business, invoices_priced_above_range_90d=1, max_price_to_reference_ratio_90d=1.49) is None
    assert run_rule(trade.CUSTOMER, **business, shipped_to_invoiced_ratio_90d=0.5) is None
    assert run_rule(trade.CUSTOMER, customer_type="BUSINESS", max_price_to_reference_ratio_90d=2.0) is None  # no invoices counted
    one = run_rule(trade.CUSTOMER, **business, max_price_to_reference_ratio_90d=1.5)
    assert one.score == 35 and not one.capped  # a finding by itself: the data has no second kind of evidence for prices
    two = run_rule(trade.CUSTOMER, **business, max_price_to_reference_ratio_90d=1.5, invoices_priced_above_range_90d=1)
    assert two.score == 65
    assert run_rule(trade.CUSTOMER, **business, max_price_to_reference_ratio_90d=1.5, invoices_priced_above_range_90d=1, shipped_to_invoiced_ratio_90d=0.5).score == 90


def test_a_cash_business_is_judged_by_its_cash_against_what_it_declared():
    from aml_platform.detection.rules import cash_business

    base = {"customer_type": "BUSINESS", "cash_vs_business_expected_ratio": 2.5}
    assert run_rule(cash_business.CUSTOMER, **base) is None
    assert run_rule(cash_business.CUSTOMER, **{**base, "cash_vs_business_expected_ratio": 2.49}, rapid_out_share_30d=1.0) is None
    assert run_rule(cash_business.CUSTOMER, **{**base, "customer_type": "INDIVIDUAL"}, rapid_out_share_30d=1.0) is None
    found = run_rule(cash_business.CUSTOMER, **base, rapid_out_share_30d=0.6, near_threshold_cash_count_30d=2, cash_share_30d=0.9)
    assert found.score == 35 + 20 + 15 + 10


def test_crypto_cycling_needs_crypto_bought_and_then_sent_on():
    from aml_platform.detection.rules import crypto

    assert derive_indicator({"crypto_bought_usd_90d": 9_000, "crypto_sent_out_usd_90d": 4_000})["crypto_pass_usd_90d"] == 4_000
    assert "crypto_pass_usd_90d" not in derive_indicator({"crypto_bought_usd_90d": 9_000})
    assert run_rule(crypto.CUSTOMER, crypto_bought_usd_90d=50_000, crypto_swaps_90d=5) is None  # nothing sent on
    assert run_rule(crypto.CUSTOMER, crypto_sent_out_usd_90d=50_000, crypto_swaps_90d=5) is None  # nothing bought here
    assert run_rule(crypto.CUSTOMER, crypto_bought_usd_90d=9_999, crypto_sent_out_usd_90d=9_999, crypto_to_mixing_usd_90d=1) is None
    assert run_rule(crypto.CUSTOMER, crypto_bought_usd_90d=26_000, crypto_sent_out_usd_90d=26_000) is None  # one kind of evidence
    found = run_rule(crypto.CUSTOMER, crypto_bought_usd_90d=26_000, crypto_sent_out_usd_90d=26_000, cross_border_out_usd_30d=26_000, rapid_out_share_30d=0.9)
    assert found.score == 30 + 20 + 10
    mixing = run_rule(crypto.CUSTOMER, crypto_bought_usd_90d=26_000, crypto_sent_out_usd_90d=26_000, crypto_swaps_90d=2, crypto_to_mixing_usd_90d=100)
    assert mixing.score == 30 + 20 + 40


def test_property_and_luxury_payments_must_be_large_and_beyond_what_is_expected():
    from aml_platform.detection.rules import assets

    house = {"real_estate_out_usd_90d": 50_000, "asset_out_vs_expected_ratio": 3.0}
    assert run_rule(assets.REAL_ESTATE, **house) is None  # needs a second kind of evidence
    assert run_rule(assets.REAL_ESTATE, **{**house, "asset_out_vs_expected_ratio": 2.9}, cash_in_usd_30d=9_000) is None
    assert run_rule(assets.REAL_ESTATE, **{**house, "real_estate_out_usd_90d": 49_999}, cash_in_usd_30d=9_000) is None
    assert run_rule(assets.REAL_ESTATE, **house, cash_in_usd_30d=5_000).score == 30 + 20 + 15
    pooled = run_rule(assets.REAL_ESTATE, **house, senders_30d=3, out_in_ratio_30d=1.0)  # several payers, a balanced month
    assert pooled.score == 30 + 20 + 10 + 5 and not pooled.capped  # worth little: both are common among ordinary buyers
    car = {"luxury_out_usd_90d": 15_000, "asset_out_vs_expected_ratio": 1.5}
    assert run_rule(assets.LUXURY, **car) is None
    assert run_rule(assets.LUXURY, **car, senders_30d=5, out_in_ratio_30d=1.0) is None  # not counted for luxury
    assert run_rule(assets.LUXURY, **car, cash_in_usd_30d=5_000).score == 30 + 20 + 15
    assert run_rule(assets.LUXURY, **car, high_risk_out_usd_30d=4_999) is None
    assert run_rule(assets.LUXURY, **{**car, "luxury_out_usd_90d": 14_999}, cash_in_usd_30d=5_000) is None
    assert run_rule(assets.LUXURY, **{**car, "asset_out_vs_expected_ratio": 1.49}, cash_in_usd_30d=5_000) is None


def test_hawala_needs_money_service_payments_and_a_second_kind_of_sign():
    from aml_platform.detection.rules import hawala

    assert derive_indicator({"money_service_in_usd_30d": 1_000, "money_service_out_usd_30d": 2_000})["money_service_flow_usd_30d"] == 3_000
    only = {"money_service_out_usd_30d": 6_000}
    assert run_rule(hawala.CUSTOMER, **only) is None and run_rule(hawala.CUSTOMER, **only, rapid_out_share_30d=1.0) is None
    assert run_rule(hawala.CUSTOMER, money_service_out_usd_30d=5_999, senders_30d=9, cross_border_out_usd_30d=9_000) is None
    found = run_rule(hawala.CUSTOMER, money_service_in_usd_30d=3_000, money_service_out_usd_30d=3_000, senders_30d=5, cross_border_out_usd_30d=6_000)
    assert found.score == 30 + 15 + 20


def test_a_close_name_alone_is_a_finding_and_the_same_name_is_high():
    from aml_platform.detection.rules import sanctions

    assert run_rule(sanctions.NAME, watchlist_match_score=0.94) is None  # a common name that only looks like a listed one
    close = run_rule(sanctions.NAME, watchlist_match_score=0.95)
    same = run_rule(sanctions.NAME, watchlist_match_score=0.97)
    assert close.score == 60 and same.score == 90 and not same.capped  # a confirmed match needs nothing else
    money = {"high_risk_out_usd_30d": 25_000}
    assert run_rule(sanctions.MONEY, high_risk_out_usd_30d=24_999, high_risk_owner_businesses=1) is None
    assert run_rule(sanctions.MONEY, **money) is None and run_rule(sanctions.MONEY, **money, high_risk_owner_businesses=1).score == 55
    assert run_rule(sanctions.OWNER, owner_watchlist_score=0.94) is None and run_rule(sanctions.OWNER, owner_watchlist_score=0.95).score == 50
    assert run_rule(sanctions.COUNTERPARTY, listed_counterparty_score=0.92) is None  # no payments yet
    paid = run_rule(sanctions.COUNTERPARTY, listed_counterparty_score=0.92, listed_counterparty_usd_90d=1_000)
    assert paid.score == 60 and run_rule(sanctions.COUNTERPARTY, listed_counterparty_score=0.91, listed_counterparty_usd_90d=1_000) is None
    unscreened = ifacts()
    del unscreened["watchlist_match_score"]
    with pytest.raises(MissingFact):  # without screening, "no match" is not known (D-006)
        evaluate(sanctions.NAME, unscreened)


def test_the_evidence_filters_of_the_new_patterns_pick_their_payments():
    sign = {"direction": "OUT", "is_cash": False, "other_party_category": None, "other_party_type": None,
            "is_cross_border": False, "is_high_risk_country": False}
    assert EVIDENCE["property_payments"]({**sign, "other_party_category": "REAL_ESTATE"}) and not EVIDENCE["property_payments"](sign)
    assert EVIDENCE["luxury_payments"]({**sign, "other_party_category": "JEWELLERY"}) and not EVIDENCE["luxury_payments"]({**sign, "other_party_category": "REAL_ESTATE"})
    assert EVIDENCE["money_service_payments"]({**sign, "other_party_type": "MONEY_SERVICE", "direction": "IN"})
    assert EVIDENCE["money_service_payments"]({**sign, "is_cross_border": True}) and not EVIDENCE["money_service_payments"](sign)
    assert EVIDENCE["high_risk_payments"]({**sign, "is_high_risk_country": True}) and not EVIDENCE["high_risk_payments"]({**sign, "direction": "IN", "is_high_risk_country": True})
    assert EVIDENCE["cash_in"]({**sign, "is_cash": True, "direction": "IN"}) and not EVIDENCE["cash_in"]({**sign, "is_cash": True})
    assert not EVIDENCE["none"]({**sign, "is_cash": True})


# ── name screening (D-122) ──
def test_names_are_cleaned_and_compared_the_way_the_note_says():
    assert screening.clean("Café  Müller, Ltd.") == "CAFE MULLER" and screening.clean("O'Brien & Sons Inc.") == "O BRIEN SONS"
    assert screening.clean("LTD") == "LTD" and screening.clean(None) == ""  # a name that is only an ending stays
    assert round(screening.jaro_winkler("MARTHA", "MARHTA"), 4) == 0.9611 and round(screening.jaro_winkler("DIXON", "DICKSONX"), 4) == 0.8133
    assert screening.closeness("JOHN SMITH", "SMITH JOHN") == (0.99, "REORDERED")
    assert screening.closeness("A B", "A B") == (1.0, "EXACT")
    assert screening.closeness("MARIA LOPEZ", "PETER NOVAK")[0] < 0.88
    found = screening.match({"c1": "JOHN SMITH", "c2": "PETER NOVAK", "c3": ""}, {"e1": "SMITH JOHN", "e2": "JOHN SMYTH"})
    assert [(s, e) for s, e, _, _ in found] == [("c1", "e1"), ("c1", "e2")]


def test_screening_saves_ids_and_scores_never_a_name_and_runs_once(session):
    spark, run_sql, _ = session
    first = screening.run(spark, run_sql, PLACES, NOW)
    assert first["saved"] == first["matches"] >= 6 and screening.has_run(run_sql, PLACES)
    assert screening.run(spark, run_sql, PLACES, NOW)["saved"] == 0  # the same pairs are not saved again
    rows = run_sql(f"SELECT * FROM {PLACES.table('screening_match')}")
    assert {r["subject_type"] for r in rows} == {"CUSTOMER", "BUSINESS", "COUNTERPARTY"}
    seen = " ".join(str(v) for r in rows for v in r.values()).upper()
    assert not any(name.upper() in seen for name in (*NAMES.values(), "SMITH", "KHAN", "PRACTICE", "LOPEZ"))
    by = {(r["subject_type"], r["subject_id"], r["watchlist_entry_id"]): (float(r["match_score"]), r["match_basis"]) for r in rows}
    assert by[("CUSTOMER", "C2", "W1")] == (99.0, "REORDERED") and by[("BUSINESS", "BZ1", "W3")] == (100.0, "EXACT")
    assert by[("COUNTERPARTY", "CP2", "W5")] == (100.0, "EXACT") and ("CUSTOMER", "C3", "W2") in by
    assert by[("CUSTOMER", "C3", "W2")][0] < 97  # close, not the same


def test_a_match_reaches_a_customer_by_their_own_name_their_owner_or_a_company_they_deal_with(session):
    spark, run_sql, _ = session
    screening.run(spark, run_sql, PLACES, NOW)
    links = screening.Links(run_sql, PLACES, batch.Reference(run_sql, PLACES))
    month_end, early = date(2026, 5, 31), date(2026, 5, 9)
    assert links.facts("C2", month_end)["watchlist_match_score"] == 0.99
    before = links.facts("CB1", early)  # the company "BZ1" is only close to the listed "BZ2": not the same
    assert before["watchlist_match_score"] == before["owner_watchlist_score"] == 0.9667 and before["listed_counterparty_usd_90d"] == 0
    late = links.facts("CB1", month_end)  # its company was listed on 15 May, and its owner C1 on 10 May
    assert late["watchlist_match_score"] == 1.0 and late["owner_watchlist_score"] == 1.0
    assert links.facts("CB1", date(2026, 5, 12))["watchlist_match_score"] == 0.9667  # its own entry is not listed yet
    assert links.facts("CB1", date(2026, 5, 12))["owner_watchlist_score"] == 1.0
    assert links.facts("C3", month_end)["watchlist_match_score"] < 0.97  # the exact entry was taken off in 2019
    paid = links.facts("C2", month_end)  # CP2 paid 1,500 into C2's account A7 on 27 May
    assert paid["listed_counterparty_score"] == 1.0 and paid["listed_counterparty_usd_90d"] == 1_500
    assert links.facts("C2", date(2026, 5, 26))["listed_counterparty_usd_90d"] == 0  # not yet paid
    assert links.facts("C2", date(2026, 9, 1))["listed_counterparty_usd_90d"] == 0  # more than 90 days ago
    assert links.entries("C2", month_end) == ["W1", "W3", "W5"]  # "BZ2" is also close to the entry for "BZ1"
    assert links.entries("C1", month_end) == ["W4"]


def add_identifiers(spark, run_sql):
    """Gives the practice list and some parties identifier tokens (made-up values, as keyed tokens would be)."""
    full = lambda name: f"{CATALOG}.gold_test.{name}"
    run_sql(f"ALTER TABLE {full('watchlist_entry')} ADD COLUMNS (`identifier_type` STRING, `identifier_token` STRING)")
    run_sql(f"ALTER TABLE {full('customer_pii')} ADD COLUMNS (`national_id_token` STRING)")
    run_sql(f"ALTER TABLE {full('business')} ADD COLUMNS (`registration_id_token` STRING)")
    entries = {
        "W1": ("NATIONAL_ID", "ID-LISTED-1"),  # the same name as C2, but another identifier
        "W2": ("NATIONAL_ID", "ID-LISTED-2"),  # equal to C3's identifier; its name is only close
        "W3": ("COMPANY_REGISTRATION", "REG-1"),  # the company BZ1 of customer CB1, listed on 15 May
        "W4": ("COMPANY_REGISTRATION", "ID-OF-C1"),  # right token, wrong kind: C1's is a personal one
        "W5": ("COMPANY_REGISTRATION", "REG-2"),  # the outside company CP2
        "W6": ("NATIONAL_ID", "ID-LISTED-2"),  # the same token, but taken off the list in 2019
    }
    for entry, (kind, token) in entries.items():
        spark.db.execute(f'UPDATE "{full("watchlist_entry")}" SET identifier_type = ?, identifier_token = ? WHERE watchlist_entry_id = ?', (kind, token, entry))
    for customer, token in {"C1": "ID-OF-C1", "C2": "ID-OTHER", "C3": "ID-LISTED-2"}.items():
        spark.db.execute(f'UPDATE "{full("customer_pii")}" SET national_id_token = ? WHERE customer_id = ?', (token, customer))
    for business, token in {"BZ1": "REG-1", "BZ2": "REG-2"}.items():
        spark.db.execute(f'UPDATE "{full("business")}" SET registration_id_token = ? WHERE business_id = ?', (token, business))


def test_a_close_or_identical_name_never_blocks_but_an_identifier_match_does(session):
    """Regression for the blocking policy (D-143), on the practice world."""
    spark, run_sql, number = session
    screening.run(spark, run_sql, PLACES, NOW)
    # names alone: C2 is a reordered match (0.99), CB1 an exact one (1.0), C3 a close one; none is authoritative
    assert screening.authoritative_matches(run_sql, PLACES) == []  # the data holds no identifiers yet
    assert replay.replay(run_sql, PLACES, number, screening.authoritative_block_list(run_sql, PLACES))["verdicts"].get(BLOCK) is None
    add_identifiers(spark, run_sql)
    found = screening.authoritative_matches(run_sql, PLACES)
    assert {(m.entry_id, m.party_type, m.party_id, m.identifier_type) for m in found} == {
        ("W2", "CUSTOMER", "C3", "NATIONAL_ID"), ("W6", "CUSTOMER", "C3", "NATIONAL_ID"),
        ("W3", "CUSTOMER", "CB1", "COMPANY_REGISTRATION"), ("W5", "COUNTERPARTY", "CP2", "COMPANY_REGISTRATION"),
    }  # not C2 (same name, other identifier), not C1 (a token of the wrong kind)
    stopped = replay.replay(run_sql, PLACES, number, screening.authoritative_block_list(run_sql, PLACES))["stopped"]
    blocked = {t for t, v in stopped.items() if v == BLOCK}
    assert {"T1", "T2", "T3", "S1", "S2", "S3", "M1"} <= blocked  # C3 (since 2020), CB1 (after 15 May), CP2's payment
    assert not blocked & {"P05", "Q01", "Q02"}  # CB1's payments before its company was listed
    assert not blocked & {"M2", "M3", "M4", "Y1", "Y2"}  # C2's other payments: a name, even identical, never blocks


def test_only_the_screening_step_reads_names():
    folder = shared.ROOT / "aml_platform" / "detection"
    for path in folder.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        reads = re.search(r"full_name|legal_name|listed_name|customer_pii", text)
        if path.name != "__init__.py":  # the package file only lists which tables the screening step may read
            assert bool(reads) == (path.name == "screening.py"), path.name


def test_the_pattern_rules_read_the_month_end_values_and_say_when_screening_has_not_run(session):
    spark, run_sql, number = session
    reference = batch.Reference(run_sql, PLACES)
    _, not_judged = batch.detect(run_sql, PLACES, number, reference)
    assert not_judged.get("SAN-N1", 0) > 0  # unknown is not "no match"
    screening.run(spark, run_sql, PLACES, NOW)
    screened, not_judged = batch.detect(run_sql, PLACES, number, reference)
    assert "SAN-N1" not in not_judged
    names = [f for f in screened if f.rule_id == "SAN-N1"]
    assert {"C2", "CB1", "C1"} <= {f.customer_id for f in names}
    assert all(f.score >= 60 and f.subject_type == "CUSTOMER" and f.account_id is None for f in names)
    assert {f.customer_id for f in screened if f.rule_id == "SAN-O1"} == {"CB1"}  # the owner C1 is listed
    assert "C2" in {f.customer_id for f in screened if f.rule_id == "SAN-C1"}  # a listed company paid C2


def test_a_sanctions_finding_cites_the_list_entries_and_the_run_records_everything(session):
    spark, run_sql, number = session
    screening.run(spark, run_sql, PLACES, NOW)
    summary = batch.run(spark, run_sql, PLACES, number, NOW)
    assert summary["status"] == "SUCCEEDED" and summary["findings_by_rule"].get("SAN-N1", 0) >= 1
    cited = run_sql(
        f"SELECT e.`evidence_id`, r.`subject_id` FROM {PLACES.table('typology_evidence')} e JOIN {PLACES.table('typology_result')} r "
        "ON r.`result_id` = e.`result_id` WHERE e.`evidence_type` = 'WATCHLIST'"
    )
    assert {(r["subject_id"], r["evidence_id"]) for r in cited} >= {("C2", "W1"), ("C2", "W5"), ("CB1", "W4")}
    assert bronze_audit.verify(run_sql, PLACES, STREAM)[1] == 0
