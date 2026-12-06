"""The stage 6C practice world (D-142): it is consistent, and its hand-worked answers are right.

These tests are the specification that the 6C features and rules are later checked against.
"""

from collections import defaultdict
from datetime import date, datetime

import pytest

from aml_platform.cloud import DATASETS
from aml_platform.cloud import job as cloud_job
from aml_platform.detection import local, practice6c, processing
from aml_platform.detection.practice6c import EXPECTED
from aml_platform.gold import Places, load, practice, tables
from aml_platform.gold import local as gold_local

PLACES = Places.practice(DATASETS["normal"]["catalog"])
NOW = "2026-12-06T10:00:00Z"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A saved stand-in holding the older practice rows and the 6C rows, with Gold built on both."""
    folder = tmp_path_factory.mktemp("practice6c")
    real = practice.rows
    practice.rows = lambda: practice6c.world(real())
    try:
        spark = local.DetectionSpark(folder / "volumes")
        run_sql = cloud_job.sql_runner(spark)
        tables.provision(run_sql, PLACES, practice.SILVER)
        practice.insert_rows(spark, run_sql, PLACES)
        number = load.build(spark, run_sql, PLACES, "GLD_6C", NOW)["build"]
        gold_local.save(spark, folder)
    finally:
        practice.rows = real
    return folder, number, practice6c.world(real())


@pytest.fixture
def session(world, tmp_path):
    """Output: (SQL runner, build, the rows of the world)."""
    spark = local.DetectionSpark(tmp_path)
    gold_local.restore(spark, world[0])
    return cloud_job.sql_runner(spark), world[1], world[2]


def ids(rows, key):
    """Output: the set of one column of some rows, without empties."""
    return {r[key] for r in rows if r.get(key)}


def test_every_row_points_at_rows_that_exist(session):
    _, _, w = session
    accounts, counterparties = ids(w["account"], "account_id"), ids(w["counterparty"], "counterparty_id")
    customers, businesses = ids(w["customer"], "customer_id"), ids(w["business"], "business_id")
    wallets, invoices = ids(w["crypto_wallet"], "wallet_id"), ids(w["trade_invoice"], "invoice_id")
    payments = {r["transaction_id"] for r in w["payment_transaction"]}
    assert len(payments) == len(w["payment_transaction"])  # ids are unique
    for p in w["payment_transaction"]:
        assert {p.get("originator_account_id"), p.get("beneficiary_account_id")} - {None} <= accounts, p["transaction_id"]
        assert {p.get("originator_counterparty_id"), p.get("beneficiary_counterparty_id")} - {None} <= counterparties, p["transaction_id"]
        assert not p.get("invoice_id") or p["invoice_id"] in invoices
        assert not p.get("reversal_of_transaction_id") or p["reversal_of_transaction_id"] in payments
    assert ids(w["account_holder"], "account_id") == accounts and ids(w["account_holder"], "customer_id") <= customers
    assert {c["business_id"] for c in w["customer"] if c["business_id"]} <= businesses
    for o in w["business_ownership"]:
        assert o["business_id"] in businesses
        assert (o.get("owner_customer_id") in customers) or (o.get("owner_business_id") in businesses)
    for e in w["crypto_event"]:
        assert {e["from_wallet_id"], e["to_wallet_id"]} <= wallets
        assert not e.get("linked_transaction_id") or e["linked_transaction_id"] in payments
    assert {s["invoice_id"] for s in w["shipment"]} <= invoices
    assert ids(w["digital_session"], "customer_id") <= customers
    assert {w_["owner_counterparty_id"] for w_ in w["crypto_wallet"] if w_.get("owner_counterparty_id")} <= counterparties


def test_ownership_shares_of_one_company_never_exceed_a_hundred_percent(session):
    _, _, w = session
    total = defaultdict(float)
    for o in w["business_ownership"]:
        total[o["business_id"]] += float(o.get("ownership_percent") or 0)
    assert all(v <= 100.0 for v in total.values())


def test_the_ring_is_what_the_hand_worked_answers_say(session):
    run_sql, number, _ = session
    for account in EXPECTED["ring_accounts"]:
        row = run_sql(
            f"SELECT * FROM {PLACES.table('account_window')} WHERE `account_id` = '{account}' AND `as_of_date` = '2026-05-21' AND `_gold_build` = {number}"
        )[0]
        assert float(row["in_usd_30d"]) == EXPECTED["ring_in_usd"] and float(row["out_usd_30d"]) == EXPECTED["ring_out_usd"]
        assert int(row["senders_30d"]) == EXPECTED["ring_senders_30d"] and int(row["recipients_30d"]) == 1
        assert float(row["rapid_out_usd_30d"]) / float(row["in_usd_30d"]) == EXPECTED["ring_forwarded_share"]
    shared = run_sql(
        f"SELECT `customer_id`, `shared_device_customer_count_30d` AS n FROM {PLACES.table('customer_features_daily')} "
        f"WHERE `as_of_date` = '2026-05-21' AND `_gold_build` = {number} AND `customer_id` IN ('VC2', 'VC3', 'VC4')"
    )
    assert {r["customer_id"]: int(r["n"]) for r in shared} == {c: EXPECTED["ring_shared_device_customers"] for c in ("VC2", "VC3", "VC4")}


def test_late_payments_and_the_reversal_are_recorded_as_worked_out(session):
    run_sql, number, _ = session
    found = {r["transaction_id"]: r for r in processing.find_late(run_sql, PLACES, number, date(2026, 5, 1))}
    for transaction, (happened, recorded, lag) in EXPECTED["late"].items():
        assert (str(found[transaction]["event_date"]), str(found[transaction]["recorded_date"]), found[transaction]["lag_days"]) == (happened, recorded, lag)
    assert found["VL1"]["kind"] == "LATE" and found["VL2"]["kind"] == "BACKFILL"
    assert "VL3" not in found  # recorded the same day
    for transaction, day in EXPECTED["reversal"].items():
        row = run_sql(f"SELECT `reversed_recorded_date` FROM {PLACES.table('account_activity')} WHERE `transaction_id` = '{transaction}' AND `_gold_build` = {number}")[0]
        assert str(row["reversed_recorded_date"])[:10] == day


def test_ownership_chains_circles_and_unrecorded_shares_by_hand(session):
    _, _, w = session
    links = w["business_ownership"]
    for (owner, company), share in EXPECTED["effective_ownership"].items():
        assert practice6c.effective_ownership(links, owner, company) == share, (owner, company)
    for company, missing in EXPECTED["unresolved_ownership"].items():
        direct = sum(float(o["ownership_percent"]) for o in links if o["business_id"] == company) / 100
        assert round(1 - direct, 6) == missing
    assert [c for c in ("VB1", "VB2", "VB3", "VB4", "VB5", "VB6") if practice6c.circular(links, c)] == list(EXPECTED["circular_companies"])


def test_the_crypto_chain_and_its_delays_by_hand(session):
    _, _, w = session
    assert tuple(practice6c.chain(w["crypto_event"], "VW1")) == EXPECTED["crypto_chain"]
    events = {e["crypto_event_id"]: e for e in w["crypto_event"]}
    arrived = datetime.fromisoformat(events["VE1"]["event_ts"])
    left = datetime.fromisoformat(events["VE2"]["event_ts"])
    assert (left - arrived).total_seconds() / 3600 == EXPECTED["crypto_first_dwell_hours"]
    assert float(events["VE3"]["value_usd"]) == EXPECTED["crypto_mixer_hop_value"]
    wallet = {x["wallet_id"]: x["service_category"] for x in w["crypto_wallet"]}
    assert wallet[events["VE3"]["to_wallet_id"]] == "MIXING_SERVICE"


def test_the_invoices_are_priced_shipped_and_paid_as_worked_out(session):
    _, _, w = session
    band = {c["hs_code"]: c for c in w["commodity"]}
    owner_of = {h["account_id"]: h["customer_id"] for h in w["account_holder"]}
    firm_of = {c["customer_id"]: c["business_id"] for c in w["customer"]}
    for number, worked in EXPECTED["invoice"].items():
        invoice = next(i for i in w["trade_invoice"] if i["invoice_id"] == number)
        reference = band[invoice["hs_code"]]
        ratio = float(invoice["unit_price"]) / float(reference["reference_unit_price_usd"])
        position = "ABOVE" if float(invoice["unit_price"]) > float(reference["reference_price_high_usd"]) else "BELOW" if float(invoice["unit_price"]) < float(reference["reference_price_low_usd"]) else "IN"
        paid = [p for p in w["payment_transaction"] if p.get("invoice_id") == number]
        total = sum(float(p["amount_usd"]) for p in paid)
        shipped = sum(float(s["shipped_quantity"]) for s in w["shipment"] if s["invoice_id"] == number)
        payers = {firm_of[owner_of[p["originator_account_id"]]] for p in paid}
        assert (ratio, position) == (worked["price_ratio"], worked["band"])
        assert shipped / float(invoice["quantity"]) == worked["shipped_share"]
        assert total == worked["paid_usd"] and total / float(invoice["total_amount"]) == worked["paid_share"]
        assert (payers == {invoice["buyer_business_id"]}) is worked["payer_is_buyer"]
        assert len(payers - {invoice["buyer_business_id"], invoice["seller_business_id"]}) == worked["unrelated_payers"]
        assert max(0.0, total - float(invoice["total_amount"])) == worked["overpaid_usd"]
    first_pay = min(date.fromisoformat(p["event_date"]) for p in w["payment_transaction"] if p.get("invoice_id") == "VINV1")
    first_ship = min(date.fromisoformat(s["ship_date"]) for s in w["shipment"] if s["invoice_id"] == "VINV1")
    assert (first_ship - first_pay).days == EXPECTED["invoice"]["VINV1"]["paid_before_shipment_days"]
    same = lambda a, b: all(a[k] == b[k] for k in ("seller_business_id", "buyer_business_id", "hs_code", "quantity"))
    invoices = {i["invoice_id"]: i for i in w["trade_invoice"]}
    assert same(invoices["VINV2"], invoices["VINV3"]) and not same(invoices["VINV1"], invoices["VINV2"])
    ours = sorted(k for k in invoices if k.startswith("V"))
    duplicated = tuple(k for k in ours if any(j != k and same(invoices[k], invoices[j]) for j in ours))
    assert duplicated == EXPECTED["duplicate_invoices"]  # VINV4 differs in quantity and price: not a duplicate


def test_gold_already_counts_overpaid_and_below_range_invoices_so_zeros_in_the_data_are_not_a_defect(session):
    """C-070: invoices_overpaid_90d and the below-range count were 0 for every customer of dataset A. Gold
    counts them correctly (here, on made-up rows); the generated dataset simply has none (every invoice is
    paid exactly in full and none is priced below its range)."""
    run_sql, number, _ = session
    rows = run_sql(
        f"SELECT `customer_id`, `invoices_overpaid_90d` AS over, `invoices_priced_below_range_90d` AS below, "
        f"`invoices_priced_above_range_90d` AS above FROM {PLACES.table('typology_indicator')} "
        f"WHERE `_gold_build` = {number} AND `customer_id` IN ('VCB7', 'VCB8')"
    )
    best = {c: (max(int(r["over"] or 0) for r in rows if r["customer_id"] == c), max(int(r["below"] or 0) for r in rows if r["customer_id"] == c),
                max(int(r["above"] or 0) for r in rows if r["customer_id"] == c)) for c in ("VCB7", "VCB8")}
    assert best["VCB7"] == best["VCB8"] == (1, 1, 1)  # one invoice overpaid, one below its range, one above
