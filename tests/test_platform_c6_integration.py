"""Stage 6C-2 step 5 (D-150): the development templates inside the c6 data.

The recipes and population, the deterministic assignment of scenarios, the generated files of the small dry run, the
checker's rules, and the sharing audit. Everything is made in memory or in a temporary folder.
"""

import re
import shutil
import sqlite3
from collections import Counter
from dataclasses import replace
from datetime import date
from itertools import pairwise

import pytest

from aml_platform import model
from aml_platform.generator import reference, writer
from aml_platform.generator.activity import Ledger
from aml_platform.generator.batches import build_batch
from aml_platform.generator.c6 import interpreter, plan, vocabulary
from aml_platform.generator.c6.sharing import SPECIALISED, Claims, connected, relatives
from aml_platform.generator.config import C6_DEV, C6_DRY, HALF_PART, NORMAL_HALF, ConfigError
from aml_platform.generator.population import build_cell, customer_is_business, onboarding_day
from aml_platform.generator.reference import registration_identifier
from aml_platform.generator.scenarios.base import Context, Slot
from aml_platform.generator.seeded import stream
from aml_platform.quality import c6, checks, leakage, loader, report, sharing

DEV_B = replace(C6_DEV, seed=62000001)
TEMPLATES = plan.templates()


# ---------- the recipes and the population ----------


def test_the_c6_period_is_180_days_of_history_and_365_monitored_days():
    for cfg in (C6_DEV, C6_DRY):
        cfg.validate()
        assert (cfg.period_days, cfg.history_days, cfg.period_days - cfg.history_days) == (545, 180, 365)
        assert cfg.business_share == 0.125 and cfg.data_model == "DM2"
    assert NORMAL_HALF.period_days == 180 and NORMAL_HALF.history_days == 90 and NORMAL_HALF.business_share == 0.05


def test_a_c6_part_keeps_the_normal_recipes_payments_per_month():
    per_day = C6_DEV.payments / C6_DEV.period_days
    assert per_day == pytest.approx(NORMAL_HALF.payments / NORMAL_HALF.period_days, rel=0.001)
    assert C6_DEV.payments % C6_DEV.batches == 0


def test_the_scenario_plan_setting_belongs_to_c6_only():
    with pytest.raises(ConfigError):
        replace(NORMAL_HALF, scenario_plan="full").validate()
    with pytest.raises(ConfigError):
        replace(C6_DEV, scenario_plan="").validate()
    assert "scenario_plan" not in NORMAL_HALF.as_dict() and C6_DEV.as_dict()["scenario_plan"] == "full"


@pytest.mark.parametrize("cfg", [C6_DEV, DEV_B], ids=["seed_a", "seed_b"])
def test_exactly_one_customer_in_eight_is_a_company(cfg):
    counts = [sum(customer_is_business(cfg, i) for i in range(b * 250, (b + 1) * 250)) for b in range(24)]
    assert set(counts) == {31, 32} and sum(counts) == 750


def test_customers_keep_joining_through_the_monitored_year():
    days = [onboarding_day(C6_DEV, i) for i in range(6000)]
    monitored = [d for d in days if d >= C6_DEV.history_days]
    assert 0.12 <= len(monitored) / len(days) <= 0.22
    months = Counter((d - C6_DEV.history_days) // 30 for d in monitored)
    assert all(months[m] > 0 for m in range(10))  # no month without newcomers
    assert max(days) <= C6_DEV.period_days - 45
    assert days == [onboarding_day(C6_DEV, i) for i in range(6000)]  # the same every time
    assert max(onboarding_day(NORMAL_HALF, i) for i in range(2000)) <= 60  # the first generator is as it was


# ---------- which scenarios a part holds, and who plays them ----------


@pytest.fixture(scope="module", params=[C6_DEV, DEV_B], ids=["seed_a", "seed_b"])
def planned(request):
    """The plan of all three parts of one development dataset, with its populations."""
    cfg = request.param
    ref = reference.build(cfg, model.typologies())
    parts = {p: plan.plan_part(cfg, p) for p in (1, 2, 3)}
    cells = {b: build_cell(cfg, ref, b) for p in (1, 2, 3) for b in cfg.part_batches(p)}
    return cfg, parts, cells


def scenarios(planned):
    """Output: (batch, Placed) for every scenario of the dataset."""
    return [(b, s) for placed, _ in planned[1].values() for b, found in placed.items() for s in found]


def test_a_dataset_holds_20_laundering_and_40_look_alike_stories_of_every_typology(planned):
    counts = Counter((s.item.typology, s.item.illicit) for _, s in scenarios(planned))
    assert len(scenarios(planned)) == 720
    assert {counts[(t, True)] for t in vocabulary.TYPOLOGY_CODES} == {20}
    assert {counts[(t, False)] for t in vocabulary.TYPOLOGY_CODES} == {40}
    per_template = Counter((s.item.typology, s.item.template) for _, s in scenarios(planned))
    assert {n for (_, t), n in per_template.items() if t[0] == "T"} == {5}
    assert {n for (_, t), n in per_template.items() if t[0] == "L"} == {8}


def test_every_part_holds_the_same_number_of_each_typology_and_batches_are_even(planned):
    cfg, parts, _ = planned
    for part, (placed, _) in parts.items():
        found = Counter(s.item.typology for b in placed for s in placed[b])
        assert set(found.values()) == {20}, part
        assert {len(v) for v in placed.values()} == {30}
    assert [i.number for i in plan.part_items(cfg, 2)] == list(range(240, 480))
    counts = Counter((i.typology, i.illicit) for p in (4, 5, 6) for i in plan.part_items(cfg, p))
    assert set(counts.values()) == {20, 40}  # the pattern repeats for later parts


def test_the_scenario_number_says_nothing_about_what_it_is():
    items = plan.part_items(C6_DEV, 1)
    first, last = items[:80], items[-80:]
    assert 10 < sum(i.illicit for i in first) < 45 and 10 < sum(i.illicit for i in last) < 45
    assert len({i.typology for i in first}) == 12


def test_the_plan_is_the_same_every_time_and_never_depends_on_how_many_parts_there_are():
    plan.plan_part.cache_clear()
    once = plan.plan_part(C6_DEV, 2)
    plan.plan_part.cache_clear()
    again = plan.plan_part(C6_DEV, 2)
    assert once == again
    plan.plan_part.cache_clear()
    plan.plan_part(C6_DEV, 1)
    assert plan.plan_part(C6_DEV, 2) == once


def test_a_customer_plays_one_scenario_and_is_of_the_kind_the_template_asks(planned):
    _, _, cells = planned
    seen = set()
    for batch, s in scenarios(planned):
        template = TEMPLATES[(s.item.typology, s.item.template)]
        cell = cells[batch]
        people = [cell.customers[i - cell.customers[0].index] for i in s.people]
        rule = vocabulary.ELIGIBILITY[template["customers"]["type"]]
        assert all(rule(cell, p, "A") for p in people), (s.item.typology, s.item.template)
        assert not seen & set(s.people)
        seen |= set(s.people)


def test_every_story_fits_inside_the_monitored_year(planned):
    cfg = planned[0]
    for _, s in scenarios(planned):
        template = TEMPLATES[(s.item.typology, s.item.template)]
        first, last = plan.start_window(cfg, template)
        if s.item.unfinished:  # deliberately still running at the end (D-153): it starts inside the year, near its end
            assert cfg.history_days + 2 <= s.start < cfg.period_days - 1
            assert s.start + vocabulary.span_days(template) >= cfg.period_days - 1
            continue
        assert cfg.history_days + 2 == first <= s.start <= last
        assert s.start + vocabulary.span_days(template) < cfg.period_days - 4


def test_accounts_are_open_before_a_story_and_new_account_stories_use_new_accounts(planned):
    _, _, cells = planned
    for batch, s in scenarios(planned):
        template = TEMPLATES[(s.item.typology, s.item.template)]
        cell = cells[batch]
        people = [cell.customers[i - cell.customers[0].index] for i in s.people]
        ages = [s.start - p.primary.opened_day for p in people]
        if template["customers"]["type"] == "recent_joiner":
            window = template["customers"].get("window_days", 30)
            assert all(3 <= a <= plan.NEW_ACCOUNT_DELAY[1] + window for a in ages), ages
        else:
            assert all(s.start - a.opened_day >= plan.SETTLED_DAYS for p in people for a in p.accounts)


def test_connected_customers_never_play_stories_of_different_typologies(planned):
    _, _, cells = planned
    played = {i: s.item.typology for _, s in scenarios(planned) for i in s.people}
    together = 0
    for cell in cells.values():
        for index, others in relatives(cell).items():
            for other in others:
                if index in played and other in played:
                    together += 1
                    assert played[index] == played[other], (index, other)
    assert together > 0  # relatives still play together within one typology: the ties are kept, not removed


def test_relatives_are_found_through_every_kind_of_tie_and_along_chains():
    ref = reference.build(C6_DEV, model.typologies())
    cell = build_cell(C6_DEV, ref, 1)
    found = relatives(cell)
    assert all(index in found[other] for index, others in found.items() for other in others)  # a tie goes both ways
    position = {c.customer_id: c.index for c in cell.customers}
    joint = [h for h in cell.holders if h["holder_role"] != "PRIMARY"]
    owner_of = {a.account_id: a.owner_index for a in cell.accounts.values()}
    assert joint and all(position[h["customer_id"]] in found[owner_of[h["account_id"]]] for h in joint)
    company = {c.business.business_id: c.index for c in cell.customers if c.business}
    owned = [o for o in cell.ownership if o["business_id"] in company and o["owner_customer_id"] in position]
    assert owned and all(position[o["owner_customer_id"]] in found[company[o["business_id"]]] for o in owned)
    pairs = [(a, b) for a in cell.customers for b in cell.customers if a.index < b.index]
    for ties_of in (lambda c: {d.device_id for d in c.devices}, lambda c: {i.ip_id for i in c.ips}, lambda c: {c.address}):
        shared = [(a, b) for a, b in pairs if ties_of(a) & ties_of(b)]
        assert shared and all(b.index in found[a.index] for a, b in shared)
    assert all(found[other] - {index} == others - {other} for index, others in found.items() for other in others)  # whole chains


def test_a_chain_of_ties_is_one_group():
    assert sorted(map(sorted, connected([{1, 2}, {2, 3}, {7, 8}]))) == [[1, 2, 3], [7, 8]]


def test_a_later_seeded_draw_is_used_only_when_the_first_leaves_a_story_without_customers():
    ref = reference.build(C6_DRY, model.typologies())
    cells = [build_cell(C6_DRY, ref, b) for b in C6_DRY.part_batches(1)]
    items = plan.part_items(C6_DRY, 1)
    first = plan.place_once(C6_DRY, cells, items, 1, 0)
    chosen = plan.place(C6_DRY, cells, items, 1)
    assert not chosen[1] and chosen == plan.place(C6_DRY, cells, items, 1)  # complete, and the same every time
    assert (chosen == first) == (not first[1])
    full = reference.build(C6_DEV, model.typologies())
    dev = [build_cell(C6_DEV, full, b) for b in C6_DEV.part_batches(1)]
    assert plan.place(C6_DEV, dev, plan.part_items(C6_DEV, 1), 1) == plan.place_once(C6_DEV, dev, plan.part_items(C6_DEV, 1), 1, 0)


def test_planned_links_are_few_join_two_typologies_and_use_each_scenario_once(planned):
    _, parts, _ = planned
    ends = []
    for placed, links in parts.values():
        by_number = {s.item.number: s.item for found in placed.values() for s in found}
        for batch, found in links.items():
            numbers = {s.item.number for s in placed[batch]}
            for link in found:
                assert {link.first, link.second} <= numbers and link.first < link.second
                assert by_number[link.first].typology != by_number[link.second].typology
                assert link.entity_type in ("BUSINESS", "COUNTERPARTY", "DEVICE", "WALLET")
                ends += [link.first, link.second]
    assert len(ends) == len(set(ends)) and 24 <= len(ends) <= 72


def test_a_scenario_that_finds_no_customers_is_reported_not_invented():
    ref = reference.build(C6_DEV, model.typologies())
    cells = [build_cell(C6_DEV, ref, b) for b in C6_DEV.part_batches(1)]
    for cell in cells:
        cell.customers = [c for c in cell.customers if not c.is_business]
    _, missed = plan.place(C6_DEV, cells, plan.part_items(C6_DEV, 1), 1)
    assert missed and all(
        TEMPLATES[(i.typology, i.template)]["customers"]["type"] in ("company", "trader", "shell_like", "cash_business", "any")
        for i in missed
    )


def test_customer_type_alone_does_not_tell_scenario_customers_apart(planned):
    _, _, cells = planned
    used = {i: s.item.illicit for _, s in scenarios(planned) for i in s.people}
    groups = {"scenario": [], "ordinary": [], True: [], False: []}
    for cell in cells.values():
        for c in cell.customers:
            groups["scenario" if c.index in used else "ordinary"].append(c.is_business)
            if c.index in used:
                groups[used[c.index]].append(c.is_business)
    share = {k: sum(v) / len(v) for k, v in groups.items()}
    # for a yes/no clue the area under the curve is exactly one half plus half the gap between the two shares
    assert 0.5 + abs(share["scenario"] - share["ordinary"]) / 2 <= 0.60
    assert 0.5 + abs(share[True] - share[False]) / 2 <= 0.60


# ---------- entity types stay legally right ----------


def test_the_stories_re_expressed_for_individuals_use_no_company():
    for key in (("CASH_INTENSIVE", "T3"), ("CASH_INTENSIVE", "L1"), ("CASH_INTENSIVE", "L3"), ("CASH_INTENSIVE", "L5"), ("STRUCTURING", "L4")):
        assert TEMPLATES[key]["customers"] == {"type": "sole_trader", "count": 1}, key
        assert not any(s["op"] in ("invoice", "ownership", "control_link") for s in TEMPLATES[key]["steps"])
    for key in (("SANCTIONS_EVASION", "T2"), ("SANCTIONS_EVASION", "L3"), ("SANCTIONS_EVASION", "L5")):
        assert TEMPLATES[key]["customers"]["type"] == "person"
    assert TEMPLATES[("SHELL_COMPANY", "T3")]["customers"] == {"type": "company", "count": 3}
    for key in (("SHELL_COMPANY", "T4"), ("SHELL_COMPANY", "L5")):
        assert TEMPLATES[key]["customers"]["count"] == 1 and TEMPLATES[key]["actors"]["sister"]["kind"] == "new_party"


def test_a_sole_trader_is_a_self_employed_individual_with_business_income():
    ref = reference.build(C6_DEV, model.typologies())
    cell = build_cell(C6_DEV, ref, 1)
    found = [c for c in cell.customers if vocabulary.ELIGIBILITY["sole_trader"](cell, c, "A")]
    assert found and all(not c.is_business and c.business is None and c.source_of_funds == "Business income" for c in found)


def test_slow_stories_last_at_least_60_days_and_none_more_than_180():
    slow = {k: vocabulary.span_days(t) for k, t in TEMPLATES.items() if t["hides_by"] == "slow"}
    assert len(slow) == 4 and all(v >= 60 for v in slow.values())
    assert max(vocabulary.span_days(t) for t in TEMPLATES.values()) <= vocabulary.MAX_OFFSET_DAYS == 180


@pytest.mark.parametrize(
    "change, expected",
    [
        (lambda t: t["steps"][0].update(span=[190, 200]), "template.steps: runs_past_the_latest_day"),
        (lambda t: t["expect"].update(span_days=[20, 140]), "template.hides_by: slow_story_is_too_short"),
    ],
)
def test_the_vocabulary_holds_the_new_limits(change, expected):
    import copy

    template = copy.deepcopy(TEMPLATES[("CASH_INTENSIVE", "T2")])
    change(template)
    assert expected in vocabulary.lines(template)


# ---------- outside parties: who may use what ----------


def test_a_specialised_party_serves_one_typology_and_a_busy_one_stays_open():
    claims = Claims()
    claims.take_pooled("CPY_1", "HAWALA", "IMPORT_EXPORT")
    claims.take_pooled("CPY_2", "HAWALA", "UTILITIES")
    assert claims.free("CPY_1", "HAWALA") and not claims.free("CPY_1", "LAYERING")
    assert claims.free("CPY_2", "LAYERING")
    claims.reserved.add("CPY_2")
    assert not claims.free("CPY_2", "HAWALA")
    assert "IMPORT_EXPORT" in SPECIALISED and "GENERAL_RETAIL" not in SPECIALISED


def test_only_meaningful_entities_are_linked():
    assert plan.share_key({"kind": "exchange", "shareable": True}) is None
    assert plan.share_key({"kind": "party", "category": "UTILITIES", "shareable": True}) is None
    assert plan.share_key({"kind": "party", "category": "ART", "shareable": True}) == ("party", "ART", None, None)
    assert plan.share_key({"kind": "wallet", "category": "UNKNOWN", "owner": 0, "shareable": True}) is None
    assert plan.share_key({"kind": "device", "shareable": True}) == ("device",)


def test_a_list_entry_for_a_company_carries_the_companys_registration_number():
    ref = reference.build(C6_DEV, model.typologies())
    cell = build_cell(C6_DEV, ref, 1)
    company = next(c for c in cell.customers if c.is_business)
    import copy

    template = copy.deepcopy(TEMPLATES[("SANCTIONS_EVASION", "T3")])
    ledger = Ledger(cell)
    context = Context(ledger, Slot(1, "SANCTIONS_EVASION", True, "A", "EASY"), [company])
    context.start = 300
    interpreter.run(context, template)
    entry = ledger.watchlist[-1]
    assert entry["identifier_type"] == "COMPANY_REGISTRATION"
    assert entry["identifier_value"] == registration_identifier(C6_DEV, company.business.business_id)


def test_a_new_owner_never_takes_a_company_past_100_percent():
    ref = reference.build(C6_DEV, model.typologies())
    cell = build_cell(C6_DEV, ref, 1)
    companies = [c for c in cell.customers if c.is_business][:3]
    ledger = Ledger(cell)
    context = Context(ledger, Slot(1, "SHELL_COMPANY", True, "A", "EASY"), companies)
    context.start = 300
    interpreter.run(context, TEMPLATES[("SHELL_COMPANY", "T3")])
    for company in companies:
        held = [float(r["ownership_percent"]) for r in cell.ownership
                if r["business_id"] == company.business.business_id and r["role"] == "OWNER" and r["valid_to"] is None]
        assert sum(held) <= 100.0001


# ---------- the generated dry run ----------


@pytest.fixture(scope="module")
def dry(tmp_path_factory):
    """The small c6 dataset written to files once."""
    folder = tmp_path_factory.mktemp("c6_dry_step5")
    writer.generate(C6_DRY, folder)
    return folder


@pytest.fixture(scope="module")
def data(dry):
    """The dry run loaded under DM2."""
    return loader.load(dry, "DM2")


def copy_of(data):
    """Output: a private copy of the loaded data, for a test that damages it."""
    db = sqlite3.connect(":memory:")
    data.db.backup(db)
    db.row_factory = sqlite3.Row
    db.create_function("to_date", 1, lambda value: None if value is None else str(value)[:10])
    return loader.Dataset(db=db, landing=data.landing, data_model="DM2")


def test_the_checker_passes_the_dry_run(dry):
    result = report.run_checks(dry)
    assert [(r.table, r.rule_id, r.rows_failed) for r in result.failed_rules] == []
    assert result.usable
    assert {r.rule_id for r in result.rules} >= {
        "linked_scenarios_within_the_cap", "a_new_account_story_uses_new_accounts", "no_incidental_sharing_between_typologies",
        "every_scenario_names_its_template", "related_customers_play_one_typology",
    }


def test_every_template_is_in_the_dry_run_and_the_answer_key_names_it(data):
    rows = data.rows(
        "SELECT s.typology_code, s.is_illicit, t.template_code, t.template_set FROM eval_scenario s JOIN eval_scenario_template t USING (scenario_id)"
    )
    assert len(rows) == 108
    assert {(r["typology_code"], r["template_code"]) for r in rows} == set(TEMPLATES)
    assert all(bool(r["is_illicit"]) == (r["template_code"][0] == "T") for r in rows)


def test_the_new_input_files_are_filled_and_every_link_resolves(data):
    businesses = data.landing["business"]
    assert businesses and all(b["registration_identifier"].startswith("SYN-REG-") for b in businesses)
    assert len({b["registration_identifier"] for b in businesses}) == len({b["business_id"] for b in businesses})
    entries = {e["watchlist_entry_id"]: e for e in data.landing["watchlist_entry"]}
    aliases = data.landing["watchlist_alias"]
    assert aliases and all(a["watchlist_entry_id"] in entries for a in aliases)
    assert all(entries[a["watchlist_entry_id"]]["alias_group_id"] for a in aliases)
    assert all(e["program_code"] and e["program_name"] for e in entries.values())
    assert all((e["identifier_type"] is None) == (e["identifier_value"] is None) for e in entries.values())


def test_a_listed_identifier_of_a_story_matches_a_customer_and_ordinary_ones_match_nobody(data):
    numbers = {c["national_id"] for c in data.landing["customer"] if c["national_id"]}
    listed = [e for e in data.landing["watchlist_entry"] if e["identifier_type"] == "NATIONAL_ID"]
    matching = [e for e in listed if e["identifier_value"] in numbers]
    assert len(matching) == 2  # the two identifier stories of the dry run (templates T3 and T4)
    assert len(listed) > len(matching)  # ordinary entries have identifiers too, so having one marks nothing


def test_the_input_files_never_name_a_scenario_or_a_template(data):
    ids = {r["scenario_id"] for r in data.rows("SELECT scenario_id FROM eval_scenario")}
    signatures = {r["signature"] for r in data.rows("SELECT signature FROM eval_scenario_template")}
    for feed, rows in data.landing.items():
        for row in rows:
            assert not (set(row) & {"scenario_id", "template_code", "template_set", "signature", "typology_code"}) or feed == "ref_typology", feed
            assert not any(v in ids or v in signatures for v in row.values() if v), feed
            assert not any(re.fullmatch(r"DEVELOPMENT_(TEMPLATE|FAMILY)", str(v)) for v in row.values()), feed


def two_story_customers(data) -> tuple[str, str]:
    """Output: one customer of a structuring story and one of a hawala story."""
    rows = data.rows(
        "SELECT e.entity_id, s.typology_code FROM eval_scenario_entity e JOIN eval_scenario s USING (scenario_id) WHERE e.entity_type = 'CUSTOMER' "
        "AND s.typology_code IN ('STRUCTURING', 'HAWALA') GROUP BY s.typology_code"
    )
    return rows[0]["entity_id"], rows[1]["entity_id"]


@pytest.mark.parametrize("tie", ["joint account", "chain through an ordinary customer", "same street address", "owns the other's company"])
def test_connected_customers_in_the_files_play_one_typology_and_the_check_notices_when_not(data, tie):
    groups, across = sharing.related_across_typologies(data)
    assert groups > 0 and across == 0
    damaged = copy_of(data)
    first, second = two_story_customers(damaged)
    account = lambda c: damaged.one("SELECT account_id FROM silver_account_holder WHERE customer_id = ? AND holder_role = 'PRIMARY' LIMIT 1", c)
    joint = lambda a, c: damaged.db.execute("INSERT INTO silver_account_holder (account_id, customer_id, holder_role) VALUES (?, ?, 'JOINT')", (a, c))
    if tie == "joint account":
        joint(account(first), second)
    elif tie == "same street address":
        damaged.db.execute("UPDATE silver_restricted_customer_pii SET street_address = 'one street' WHERE customer_id IN (?, ?)", (first, second))
    elif tie == "owns the other's company":
        company = damaged.one("SELECT business_id FROM silver_customer WHERE business_id IS NOT NULL LIMIT 1")
        damaged.db.execute("UPDATE silver_customer SET business_id = ? WHERE customer_id = ?", (company, first))
        damaged.db.execute(
            "INSERT INTO silver_business_ownership (ownership_id, business_id, owner_customer_id, role) VALUES ('OWN_TEST', ?, ?, 'OWNER')",
            (company, second),
        )
    else:
        middle = damaged.one("SELECT customer_id FROM silver_customer WHERE customer_id NOT IN (SELECT entity_id FROM eval_scenario_entity) LIMIT 1")
        joint(account(first), middle)
        joint(account(second), middle)
    assert sharing.related_across_typologies(damaged)[1] >= 1
    assert next(r for r in c6.rules(damaged) if r.rule_id == "related_customers_play_one_typology").rows_failed >= 1


def test_the_planned_links_are_exactly_the_intentional_sharing_found(data):
    links = data.rows("SELECT * FROM eval_scenario_link")
    for k in (3, 5):
        found = sharing.audit(data, k)
        assert found.intentional == len(links) == 5
        assert found.shared == found.intentional + found.ordinary + found.incidental
    assert sharing.audit(data, 3).incidental == 0


def test_the_audit_finds_incidental_sharing_when_there_is_some(data):
    damaged = copy_of(data)
    damaged.db.execute("DELETE FROM eval_scenario_link")
    assert sharing.audit(damaged, 3).intentional == 0
    assert sharing.audit(damaged, 3).incidental + sharing.audit(damaged, 3).ordinary == sharing.audit(damaged, 3).shared
    assert sharing.audit(damaged, 3).incidental >= 1  # a linked entity nobody else uses is now unexplained


@pytest.mark.parametrize(
    "damage, rule",
    [
        ("UPDATE eval_scenario_link SET linked_scenario_id = scenario_id", "link_joins_two_typologies"),
        ("UPDATE eval_scenario_link SET link_entity_id = 'CPY_NOBODY'", "linked_entity_is_in_both_scenarios"),
        ("UPDATE silver_account SET opened_date = '2019-01-01'", "a_new_account_story_uses_new_accounts"),
        ("DELETE FROM eval_scenario_template WHERE rowid = 1", "every_scenario_names_its_template"),
    ],
)
def test_the_c6_rules_notice_broken_data(data, damage, rule):
    damaged = copy_of(data)
    damaged.db.execute(damage)
    assert next(r for r in c6.rules(damaged) if r.rule_id == rule).rows_failed > 0


def test_too_many_links_break_the_cap(data):
    damaged = copy_of(data)
    ids = [r["scenario_id"] for r in damaged.rows("SELECT scenario_id FROM eval_scenario")][:20]
    damaged.db.executemany(
        "INSERT INTO eval_scenario_link (link_id, scenario_id, linked_scenario_id, link_entity_type, link_entity_id) VALUES (?, ?, ?, 'WALLET', 'W')",
        [(f"LNK_{i}", a, b) for i, (a, b) in enumerate(pairwise(ids))],
    )
    assert next(r for r in c6.rules(damaged) if r.rule_id == "linked_scenarios_within_the_cap").rows_failed > 0


def invoice_failures(data) -> int:
    """Output: how many payments fail the invoice-parties rule as the checker runs it for this data model."""
    return next(r for r in checks.pipeline_rules(data) if r.rule_id == "invoice_payment_is_between_its_parties").rows_failed


BETWEEN_TWO_ACCOUNTS = "invoice_id IS NOT NULL AND originator_account_id IS NOT NULL AND beneficiary_account_id IS NOT NULL"


def test_an_invoice_between_two_customers_is_accepted_and_a_stranger_is_not(data):
    assert data.one(f"SELECT count(*) FROM silver_payment_transaction WHERE {BETWEEN_TWO_ACCOUNTS}") == 3
    assert invoice_failures(data) == 0  # the circle of three customer companies
    damaged = copy_of(data)
    stranger = damaged.one("SELECT account_id FROM silver_account_holder h JOIN silver_customer c USING (customer_id) WHERE c.business_id IS NULL LIMIT 1")
    damaged.db.execute(f"UPDATE silver_payment_transaction SET beneficiary_account_id = ? WHERE {BETWEEN_TWO_ACCOUNTS}", (stranger,))
    assert invoice_failures(damaged) == 3


def test_the_first_generators_data_are_still_judged_by_its_own_invoice_rule(data):
    first = copy_of(data)
    first.data_model = "DM1"  # the same rows, judged as first-generator data: two accounts were never allowed there
    assert invoice_failures(first) == 3
    assert "originator_account_id IS NULL OR" not in checks.PIPELINE_QUERIES.get(
        "invoice_payment_is_between_its_parties", checks.GENERATOR_QUERIES.get("invoice_payment_is_between_its_parties"))[1]


def look_alike_check(folder, cfg):
    """Output: the checker's look-alikes-per-laundering-story result for a recipe, on a freshly loaded dataset."""
    return next(c for c in leakage.shortcuts(loader.load(folder, "DM2"), cfg) if c.check_name == "look_alike_coverage")


def test_c6_is_asked_for_two_look_alikes_per_laundering_story_and_the_first_generator_still_for_five(dry):
    assert leakage.LOOK_ALIKES_NEEDED == {"v1": 5.0, "c6": 2.0}
    c6_check, first = look_alike_check(dry, C6_DRY), look_alike_check(dry, HALF_PART)
    assert (c6_check.max_allowed, first.max_allowed) == (2.0, 5.0)
    # the dry run holds every template once, 5 look-alikes to 4 laundering stories: below what a full dataset gives
    assert c6_check.metric_value == first.metric_value == 1.25 and not c6_check.passed


def test_a_full_development_plan_gives_exactly_two_look_alikes_per_laundering_story():
    counts = Counter((i.typology, i.illicit) for part in (1, 2, 3) for i in plan.part_items(C6_DEV, part))
    assert {counts[(t, False)] / counts[(t, True)] for t in vocabulary.TYPOLOGY_CODES} == {2.0}


# ---------- how amounts look (D-151) ----------


def amount_shares(batches: list[dict]) -> dict:
    """Input: generated batches. Output: (group, shape) -> share, for monitored payments of scenarios and of everyone else."""
    found, total = Counter(), Counter()
    for out in batches:
        planted = {r["record_id"] for r in out[("eval", "scenario_record")] if r["record_type"] == "TRANSACTION"}
        watch = C6_DEV.day(C6_DEV.history_days).isoformat()
        for payment in out[("landing", "payment_transaction")]:
            if payment["event_ts"][:10] < watch:
                continue
            group = "scenario" if payment["transaction_id"] in planted else "other"
            cents = round(float(payment["amount"]) * 100)
            total[group] += 1
            found[(group, "no cents")] += cents % 100 == 0
            found[(group, "whole hundreds")] += cents % 10000 == 0
    return {key: found[key] / total[key[0]] for key in found}


@pytest.fixture(scope="module", params=[C6_DEV, DEV_B], ids=["seed_a", "seed_b"])
def dev_batches(request):
    """Six batches of one development dataset, made in memory."""
    return [build_batch(request.param, batch, 3) for batch in range(1, 7)]


def test_scenario_amounts_look_like_ordinary_amounts(dev_batches):
    shares = amount_shares(dev_batches)
    # before the fix 59% of scenario payments had no cents against 6%
    assert abs(shares[("scenario", "no cents")] - shares[("other", "no cents")]) <= 0.03
    assert abs(shares[("scenario", "whole hundreds")] - shares[("other", "whole hundreds")]) <= 0.01
    assert 0.04 <= shares[("scenario", "no cents")] <= 0.11


def test_a_template_amount_has_cents_except_a_small_share_and_stays_in_its_range():
    ref = reference.build(C6_DRY, model.typologies())
    cell = build_cell(C6_DRY, ref, 1)
    context = Context(Ledger(cell), Slot(1, "STRUCTURING", True, "A", "EASY"), [cell.customers[0]])
    player = interpreter.Player(context, TEMPLATES[("STRUCTURING", "T1")])
    drawn = [player.amount([7000, 9900]) for _ in range(2000)]
    assert all(7000 <= value <= 9900 and round(value, 2) == value for value in drawn)
    assert 0.05 <= sum(value == int(value) for value in drawn) / len(drawn) <= 0.10


def test_a_savings_circle_agrees_one_amount_which_differs_between_circles():
    template = TEMPLATES[("HAWALA", "L2")]
    ref = reference.build(C6_DRY, model.typologies())
    cell = build_cell(C6_DRY, ref, 1)
    amounts = []
    for number in range(1, 7):
        context = Context(Ledger(cell), Slot(number, "HAWALA", False, "A", "EASY"), [cell.customers[1]])
        context.start = 300
        out = interpreter.run(context, template)
        paid_in = {p["_usd"] for p in out.payments if p["beneficiary_account_id"]}
        assert len(paid_in) == 1 and 150 <= next(iter(paid_in)) <= 450
        amounts.append(next(iter(paid_in)))
    assert len(set(amounts)) == 6


@pytest.mark.parametrize("form, problem", [({"agreed": [1, 5]}, None), ({"agreed": 5}, "bad_form"), ({"agreed": [5, 1]}, "bad_range")])
def test_the_vocabulary_knows_an_agreed_amount(form, problem):
    assert vocabulary.number_problem(form) == problem


def test_new_account_stories_in_the_files_use_accounts_a_few_weeks_old(data):
    ages = c6.new_account_ages(data)
    assert ages and all(3 <= age <= limit <= 75 for age, limit in ages)


def test_scenarios_happen_after_the_history_and_across_the_monitored_year(data):
    starts = [date.fromisoformat(str(r["start_date"])) for r in data.rows("SELECT start_date FROM eval_scenario")]
    watch = C6_DRY.day(C6_DRY.history_days)
    assert min(starts) >= date.fromordinal(watch.toordinal() - 30)  # a list entry may be dated before its story
    assert (max(starts) - min(starts)).days > 250


# ---------- the same inputs give the same data ----------


def test_the_same_recipe_and_batch_give_identical_rows():
    plan.plan_part.cache_clear()
    first = build_batch(C6_DRY, 1, 1)
    plan.plan_part.cache_clear()
    assert build_batch(C6_DRY, 1, 1) == first


def test_a_batch_does_not_change_when_more_parts_are_planned():
    assert build_batch(C6_DRY, 1, 1) == build_batch(C6_DRY, 1, 3)


def test_changing_a_template_file_changes_the_code_fingerprint(tmp_path, monkeypatch):
    folder = tmp_path / "generator" / "c6" / "templates_dev"
    folder.mkdir(parents=True)
    (tmp_path / "generator" / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "model.py").write_text("y = 1\n", encoding="utf-8")
    shutil.copy(model.SPEC_PATH, tmp_path / "model_spec.py")
    (folder / "t.json").write_text("[1]\n", encoding="utf-8")
    monkeypatch.setattr(writer, "PACKAGE", tmp_path)
    before = writer.code_fingerprint()
    (folder / "t.json").write_text("[2]\n", encoding="utf-8")
    assert writer.code_fingerprint() != before


def test_streams_for_registration_numbers_leave_everything_else_alone():
    ref = reference.build(C6_DEV, model.typologies())
    one = build_cell(C6_DEV, ref, 1)
    registration_identifier(C6_DEV, one.businesses[0].business_id)
    assert stream(C6_DEV.seed, "registration", "x").random() == stream(C6_DEV.seed, "registration", "x").random()
    assert build_cell(C6_DEV, ref, 1).businesses[0] == one.businesses[0]
