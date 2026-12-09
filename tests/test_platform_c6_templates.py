"""The interpreter plays the development templates (D-149): every one of the 108, in a small test world, deterministically,
keeping the evidence it promises, with hand-checked payment-by-payment sequences for the first template of each typology.

The test world is the population of one batch of customers and outside parties (nothing is written to disk). Nothing here
uses Databricks, a dataset or a held-out template.
"""

import json
from itertools import pairwise
from pathlib import Path

import pytest

from aml_platform import model
from aml_platform.generator import reference
from aml_platform.generator.activity import GenerationError, Ledger
from aml_platform.generator.c6 import interpreter, plan, signature, vocabulary
from aml_platform.generator.config import C6_DRY
from aml_platform.generator.population import build_cell
from aml_platform.generator.reference import HOME_COUNTRY
from aml_platform.generator.scenarios.base import Context, Slot
from aml_platform.generator.seeded import stream

ROOT = Path(__file__).resolve().parents[1]
CFG = C6_DRY  # the small c6 recipe: 545 days, 12.5% companies (D-150)
TEMPLATES = vocabulary.load_folder()
KEYS = [(t["typology"], t["id"]) for t in TEMPLATES]
BY_KEY = dict(zip(KEYS, TEMPLATES, strict=True))
DIFFICULTY = {1: "EASY", 2: "HARD", 3: "MEDIUM"}


def world():
    """Output: the population of one batch of the c6 test recipe (built in memory, deterministic)."""
    return build_cell(CFG, reference.build(CFG, model.typologies()), 1)


@pytest.fixture(scope="module")
def cell():
    """Output: one shared population. Tests that need an untouched one build their own with world()."""
    return world()


def play(cell_, template: dict, number: int = 1):
    """Input: a population, a template and a scenario number. Output: (context, outcome) of one run in a fresh ledger."""
    ledger = Ledger(cell_)
    rng = stream(CFG.seed, "test", template["typology"], template["id"], number)
    # chosen as the generator chooses them: the story fits the period and its accounts are open (D-150)
    people, start = next(found for found in (plan.choose(CFG, cell_, template, rng, set()) for _ in range(50)) if found)
    ctx = Context(ledger, Slot(number, template["typology"], template["id"][0] == "T", "A", DIFFICULTY[number]), people)
    ctx.start = start
    ledger.scenario_id = ctx.id  # as the batch writer does, so the answer key collects the records
    outcome = interpreter.run(ctx, template)
    ledger.scenario_id = None
    return ctx, outcome


def public(rows: list[dict]) -> list[dict]:
    """Output: the rows without their private working fields (the ones the files never hold)."""
    return [{k: v for k, v in row.items() if not k.startswith("_")} for row in rows]


# ---------- every template, every difficulty ----------


@pytest.mark.parametrize("key", KEYS, ids=[f"{a}-{b}" for a, b in KEYS])
def test_every_template_plays_and_keeps_its_promises(cell, key):
    template = BY_KEY[key]
    for number in (1, 2, 3):  # an easy, a hard and a medium scenario
        _, out = play(cell, template, number)
        assert interpreter.check(out, template["expect"]) == [], (number, DIFFICULTY[number])


def test_every_payment_of_every_template_is_inside_the_period_and_a_real_movement_of_money(cell):
    for key in KEYS:
        ctx, out = play(cell, BY_KEY[key], 1)
        for p in out.payments:
            assert 0 <= p["_day"] < CFG.period_days and p["_usd"] > 0 and float(p["amount"]) > 0
            assert p["originator_account_id"] or p["originator_counterparty_id"] or p["transaction_type"] == "CASH_DEPOSIT"
            assert p["beneficiary_account_id"] or p["beneficiary_counterparty_id"] or p["transaction_type"] == "CASH_WITHDRAWAL"
        days = [p["_day"] for p in out.payments]
        assert min(days) >= ctx.start - 1 or key[0] == "SANCTIONS_EVASION"


def test_a_scenario_gives_a_scenario_row_and_answer_key_entities_for_both_kinds(cell):
    for key in (("STRUCTURING", "T1"), ("STRUCTURING", "L1"), ("TRADE_BASED", "T4"), ("SANCTIONS_EVASION", "L2")):
        ctx, out = play(cell, BY_KEY[key], 1)
        row, entities, records = ctx.answer_rows()
        assert row["typology_code"] == key[0] and row["generator_version"] == "0.2.0"
        assert row["is_illicit"] == ("true" if key[1][0] == "T" else "false")
        assert entities and {e["entity_role"] for e in entities} <= set(vocabulary.ROLES)
        assert len(records) >= len(out.payments)


def test_look_alike_families_leave_the_same_kinds_of_record_as_the_templates_they_resemble(cell):
    for code in vocabulary.TYPOLOGY_CODES:
        kinds = {}
        for key in KEYS:
            if key[0] == code:
                _, out = play(cell, BY_KEY[key], 1)
                kinds[key[1][0]] = kinds.get(key[1][0], set()) | {p["transaction_type"] for p in out.payments}
        assert kinds["T"] & kinds["L"], code  # they move money the same ways


# ---------- determinism ----------


@pytest.mark.parametrize("key", [("STRUCTURING", "T3"), ("LAYERING", "T2"), ("TRADE_BASED", "T2"), ("CRYPTO_CYCLING", "T2"), ("SANCTIONS_EVASION", "T4"), ("MONEY_MULE", "L1")])
def test_the_same_template_seed_and_scenario_always_give_the_same_activity(key):
    first, second = play(world(), BY_KEY[key], 2)[1], play(world(), BY_KEY[key], 2)[1]
    for name in ("payments", "invoices", "shipments", "crypto_events", "watchlist", "aliases", "ownership"):
        assert public(getattr(first, name)) == public(getattr(second, name)), name


def test_a_different_scenario_number_gives_different_activity(cell):
    one, two = play(cell, BY_KEY[("STRUCTURING", "T1")], 1)[1], play(cell, BY_KEY[("STRUCTURING", "T1")], 2)[1]
    assert [p["amount"] for p in one.payments] != [p["amount"] for p in two.payments]


def test_a_scenario_with_too_few_customers_is_refused_not_invented():
    thin = world()
    thin.customers = [c for c in thin.customers if not c.is_business]  # no companies at all
    with pytest.raises(GenerationError, match="need"):
        interpreter.choose_people(thin, BY_KEY[("TRADE_BASED", "T1")], stream(1, "x"))


def test_customers_who_must_have_joined_close_together_did():
    template = BY_KEY[("MONEY_MULE", "T2")]
    cell_ = world()
    for number in range(8):
        people = interpreter.choose_people(cell_, template, stream(CFG.seed, "window", number))
        opened = [p.primary.opened_day for p in people]
        assert 5 <= len(people) <= 12 and max(opened) - min(opened) <= template["customers"]["window_days"]


# ---------- hand-checked payment-by-payment sequences, the first template of each typology ----------
# Each sequence was worked out from the template's story and the spec's catalogue before any run.


def run_t1(cell_, typology: str):
    """Output: (context, outcome, the payments in time order) of the first template of a typology."""
    ctx, out = play(cell_, BY_KEY[(typology, "T1")], 1)
    return ctx, out, sorted(out.payments, key=lambda p: p["_moment"])


def test_structuring_t1_is_cash_deposits_into_one_account_then_one_wire_away(cell):
    _, _, found = run_t1(cell, "STRUCTURING")
    *deposits, wire = found
    assert 3 <= len(deposits) <= 8 and all(p["transaction_type"] == "CASH_DEPOSIT" and 7000 <= p["_usd"] <= 9900 for p in deposits)
    assert len({p["beneficiary_account_id"] for p in deposits}) == 1 and len({p["location_id"] for p in deposits}) == 1  # one account, one place
    assert wire["transaction_type"] == "WIRE" and wire["originator_account_id"] == deposits[0]["beneficiary_account_id"] and wire["_moment"] > deposits[-1]["_moment"]
    assert 0.75 * sum(p["_usd"] for p in deposits) <= wire["_usd"] <= 0.93 * sum(p["_usd"] for p in deposits) + 1


def test_layering_t1_passes_through_three_accounts_in_72_hours_keeping_one_to_three_percent(cell):
    _, _, found = run_t1(cell, "LAYERING")
    assert [(p["transaction_type"], bool(p["originator_account_id"]), bool(p["beneficiary_account_id"])) for p in found] == [
        ("WIRE", False, True), ("INTERNAL_TRANSFER", True, True), ("INTERNAL_TRANSFER", True, True), ("WIRE", True, False)]
    assert found[0]["beneficiary_account_id"] == found[1]["originator_account_id"] and found[1]["beneficiary_account_id"] == found[2]["originator_account_id"]
    assert found[2]["beneficiary_account_id"] == found[3]["originator_account_id"] and len({p["beneficiary_account_id"] for p in found[:3]}) == 3
    assert (found[3]["_moment"] - found[0]["_moment"]).total_seconds() <= 72 * 3600
    for before, after in pairwise(found):
        assert 0.96 <= after["_usd"] / before["_usd"] <= 0.995


def test_money_mule_t1_is_a_new_account_paid_by_several_people_then_forwarded_within_a_day(cell):
    ctx, _, found = run_t1(cell, "MONEY_MULE")
    *inflow, forward = found
    account = ctx.people[0].primary
    assert ctx.people[0].primary.opened_day >= -75 and 3 <= len(inflow) <= 6  # a recent joiner, three to six payers
    assert all(p["transaction_type"] == "ACH" and p["beneficiary_account_id"] == account.account_id for p in inflow)
    assert len({p["originator_counterparty_id"] for p in inflow}) == len(inflow)
    assert forward["transaction_type"] == "WIRE" and forward["originator_account_id"] == account.account_id
    assert (forward["_moment"] - inflow[-1]["_moment"]).total_seconds() <= 24 * 3600
    assert 0.9 * sum(p["_usd"] for p in inflow) - 1 <= forward["_usd"] <= 0.95 * sum(p["_usd"] for p in inflow) + 1


def test_funnel_t1_is_cash_from_many_regions_then_one_transfer_abroad(cell):
    _, _, found = run_t1(cell, "FUNNEL_ACCOUNT")
    *cash, wire = found
    assert 10 <= len(cash) <= 20 and all(p["transaction_type"] == "CASH_DEPOSIT" for p in cash)
    assert len({p["conductor_id_number"] for p in cash}) >= 6 and len({p["location_id"] for p in cash}) >= 4
    assert wire["transaction_type"] == "WIRE" and wire["beneficiary_country_code"] != HOME_COUNTRY


def test_shell_t1_moves_money_in_and_out_abroad_within_days_through_a_small_company(cell):
    ctx, _, found = run_t1(cell, "SHELL_COMPANY")
    assert ctx.people[0].business.employees <= 3 and [p["transaction_type"] for p in found] == ["WIRE"] * 4
    assert [bool(p["beneficiary_account_id"]) for p in found] == [True, False, True, False]
    for money_in, money_out in ((found[0], found[1]), (found[2], found[3])):
        assert 0 < (money_out["_moment"] - money_in["_moment"]).days <= 4 and 0.9 <= money_out["_usd"] / money_in["_usd"] <= 0.97


def test_trade_t1_pays_in_full_for_goods_at_twice_to_four_and_a_half_times_the_usual_price(cell):
    from aml_platform.generator.reference import COMMODITIES

    _, out, found = run_t1(cell, "TRADE_BASED")
    assert len(out.invoices) == len(out.shipments) == len(found) == 2
    for invoice, shipment, payment in zip(out.invoices, out.shipments, found, strict=True):
        usual = COMMODITIES[invoice["hs_code"]][2]
        assert 2.0 <= float(invoice["unit_price"]) / usual <= 4.7 and shipment["invoice_id"] == invoice["invoice_id"]
        assert float(shipment["shipped_quantity"]) == float(invoice["quantity"])  # the whole order arrives
        assert payment["invoice_id"] == invoice["invoice_id"] and abs(payment["_usd"] - float(invoice["total_amount"])) < 0.02


def test_cash_t1_deposits_three_to_five_times_the_declared_level_then_sends_most_abroad(cell):
    ctx, _, found = run_t1(cell, "CASH_INTENSIVE")
    *deposits, wire = found
    declared = ctx.people[0].business.expected_cash
    assert all(p["transaction_type"] == "CASH_DEPOSIT" and p["_usd"] <= 7600 for p in deposits)  # each stays small
    assert 2.95 <= sum(p["_usd"] for p in deposits) / declared <= 5.05
    assert wire["transaction_type"] == "WIRE" and 0.7 <= wire["_usd"] / sum(p["_usd"] for p in deposits) <= 0.85 + 0.001


def test_crypto_t1_goes_bank_to_exchange_to_wallet_to_mixer_to_wallet_to_exchange_to_bank(cell):
    _, out, found = run_t1(cell, "CRYPTO_CYCLING")
    assert [p["transaction_type"] for p in found] == ["WIRE", "CRYPTO_ONRAMP", "CRYPTO_OFFRAMP"]
    events = sorted(out.crypto_events, key=lambda e: e["event_ts"])
    assert [e["event_type"] for e in events] == ["BUY", "TRANSFER", "TRANSFER", "SELL"]
    wallets = {w.wallet_id: w for w in cell.wallets}
    route = [events[1]["to_wallet_id"], events[2]["from_wallet_id"], events[2]["to_wallet_id"]]
    assert [wallets[w].category for w in route] == ["MIXING_SERVICE", "MIXING_SERVICE", "UNKNOWN"]
    assert events[0]["linked_transaction_id"] == found[1]["transaction_id"] and events[3]["linked_transaction_id"] == found[2]["transaction_id"]


def test_real_estate_t1_is_several_people_paying_in_beyond_income_then_one_purchase(cell):
    ctx, _, found = run_t1(cell, "REAL_ESTATE")
    *pool, purchase = found
    income = ctx.people[0].income
    assert 3 <= len(pool) <= 6 and len({p["originator_counterparty_id"] for p in pool}) >= 3
    assert 1.1 * income <= sum(p["_usd"] for p in pool) <= 2.6 * income
    assert purchase["transaction_type"] == "WIRE" and purchase["originator_account_id"] and 0.94 <= purchase["_usd"] / sum(p["_usd"] for p in pool) <= 1.0


def test_luxury_t1_is_cash_paid_in_beyond_income_then_a_dealer_payment(cell):
    ctx, _, found = run_t1(cell, "LUXURY_ASSET")
    *cash, purchase = found
    assert all(p["transaction_type"] == "CASH_DEPOSIT" and p["_usd"] <= 9600 for p in cash)
    assert 0.35 * ctx.people[0].income <= sum(p["_usd"] for p in cash) <= 0.95 * ctx.people[0].income
    assert purchase["transaction_type"] == "WIRE" and purchase["_moment"] > cash[-1]["_moment"]


def test_hawala_t1_collects_from_many_senders_and_settles_almost_all_with_a_partner_abroad(cell):
    _, _, found = run_t1(cell, "HAWALA")
    *collect, settle = found
    assert 10 <= len(collect) <= 18 and all(p["transaction_type"] == "ACH" and 300 <= p["_usd"] <= 2400 for p in collect)
    assert len({p["originator_counterparty_id"] for p in collect}) >= 8
    assert settle["transaction_type"] == "WIRE" and 0.9 <= settle["_usd"] / sum(p["_usd"] for p in collect) <= 0.99 + 0.001


def test_sanctions_t1_is_a_listed_owner_of_a_quarter_to_half_of_the_customers_company_which_pays_out(cell):
    ctx, out, found = run_t1(cell, "SANCTIONS_EVASION")
    assert len(out.ownership) == 1 and 25 <= float(out.ownership[0]["ownership_percent"]) <= 49
    assert out.ownership[0]["business_id"] == ctx.people[0].business.business_id
    assert len(out.watchlist) == 1 and out.watchlist[0]["entry_type"] == "ORGANIZATION" and out.watchlist[0]["delisted_date"] is None
    assert [p["transaction_type"] for p in found] == ["WIRE"] * 3
    assert out.watchlist[0]["listed_date"] < ctx.cfg.day(min(p["_day"] for p in found)).isoformat()  # listed before the payments


# ---------- the new content the templates bring: identifiers and aliases ----------


def test_the_identifier_match_template_lists_the_customers_own_national_number_under_another_name(cell):
    ctx, out = play(cell, BY_KEY[("SANCTIONS_EVASION", "T3")], 1)
    entry = out.watchlist[0]
    assert (entry["identifier_type"], entry["identifier_value"]) == ("NATIONAL_ID", ctx.people[0].personal["national_id"])
    assert entry["listed_name"] != ctx.people[0].full_name  # a match by identifier, not by name


def test_the_alias_template_adds_aliases_of_the_listed_name(cell):
    _, out = play(cell, BY_KEY[("SANCTIONS_EVASION", "T4")], 1)
    assert len(out.aliases) == 2 and {a["alias_kind"] for a in out.aliases} == {"SPELLING_VARIANT", "ALIAS"}
    assert {a["watchlist_entry_id"] for a in out.aliases} == {out.watchlist[0]["watchlist_entry_id"]}
    assert set(out.aliases[0]) == {"alias_id", "watchlist_entry_id", "alias_name", "alias_kind"}


def test_the_look_alike_name_family_lists_a_name_like_the_suppliers_but_no_identifier(cell):
    _, out = play(cell, BY_KEY[("SANCTIONS_EVASION", "L1")], 1)
    assert "identifier_type" not in out.watchlist[0] and out.watchlist[0]["listed_name"]


def test_a_delisted_look_alike_family_has_a_delisting_date_after_its_listing(cell):
    _, out = play(cell, BY_KEY[("SANCTIONS_EVASION", "L2")], 1)
    assert out.watchlist[0]["delisted_date"] > out.watchlist[0]["listed_date"]


# ---------- evaluation-only isolation ----------


def test_nothing_the_interpreter_writes_names_the_template_or_its_signature(cell):
    for key in KEYS:
        template = BY_KEY[key]
        _, out = play(cell, template, 1)
        text = json.dumps([public(getattr(out, n)) for n in ("payments", "invoices", "shipments", "crypto_events", "watchlist", "aliases", "ownership")], default=str)
        assert template["name"] not in text and template["story"] not in text and signature.text(signature.signature(template)) not in text
        assert template["set"] not in text and f"\"{template['id']}\"" not in text


def test_the_interpreter_makes_no_answer_key_row_of_its_own(cell):
    _, out = play(cell, BY_KEY[("LAYERING", "T1")], 1)
    assert not any(hasattr(out, name) for name in ("scenario_template", "scenario_link", "signature", "template"))


def test_no_bronze_silver_gold_detection_or_cloud_code_imports_the_templates():
    users = []
    for folder in ("bronze", "silver", "gold", "detection", "quality", "cloud", "generator", "migrations"):
        for path in (ROOT / "aml_platform" / folder).rglob("*.py"):
            if "generator/c6" in path.as_posix():
                continue
            if "generator.c6" in path.read_text(encoding="utf-8"):
                users.append(path.relative_to(ROOT).as_posix())
    # Only the generator's batch writer and the checker of generated data (which reads the answer key anyway) use them (D-150).
    # The acceptance of a development dataset counts its stories per template, from the answer key (D-158).
    assert sorted(users) == ["aml_platform/generator/batches.py", "aml_platform/quality/acceptance.py", "aml_platform/quality/c6.py",
                             "aml_platform/quality/checks.py"]


def test_the_default_profile_does_not_use_the_interpreter():
    assert "interpreter" not in (ROOT / "aml_platform" / "generator" / "batches.py").read_text(encoding="utf-8")
