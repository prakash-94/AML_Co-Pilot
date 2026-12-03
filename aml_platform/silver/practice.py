"""A practice area: made-up Bronze rows with planted faults and a known right answer.

The real input is clean, so on it Silver rejects nothing and finds no repeat. To show that the rules
work where they run, the same code is first run on a few made-up rows in its own schema
(silver_test): bad numbers, a time with no zone, a missing exchange rate, repeats, a row whose
parent is missing, and so on. Silver must catch exactly the planted faults and let the good rows
through, or the real build does not start (D-100, as D-093 did for Bronze). Nothing here is
personal data or a real value, and nothing here touches the real tables.
"""

import hashlib
import json

from aml_platform.bronze import audit
from aml_platform.bronze import contract as bronze_contract
from aml_platform.bronze import tables as bronze_tables
from aml_platform.silver import FIXED, OPEN, WAITING, Places, checks, contract, load, rules

# The feeds the practice rows are made for: enough to show every kind of fault.
FEEDS = (
    "ref_country",
    "fx_rate",
    "customer",
    "account",
    "account_holder",
    "counterparty",
    "payment_transaction",
)
BATCH = "PRACTICE_BATCH"
SOURCE = "synthetic_practice"


def check_id(feed: str, text: str) -> str:
    """Input: a feed and some text of one of its design rules. Output: the quarantine id of that rule."""
    for part in contract.unit(feed).parts:
        for number, check in enumerate(part.checks, 1):
            if text in check:
                return f"CHECK:{part.full.split('.')[1]}:{number}"
    raise KeyError(text)


def bronze_row(feed: str, values: dict, source: str = "practice/file_1.parquet", status="OK") -> dict:
    """Input: a feed, its values and optionally the file and Bronze status. Output: one Bronze row.

    The fingerprint depends on the values only, so the same values in another file repeat the row.
    """
    columns = bronze_contract.feeds()[feed]
    row = {c: values.get(c) for c in columns}
    fingerprint = hashlib.sha256(json.dumps([feed, [row[c] for c in columns]]).encode()).hexdigest()
    return {
        **row,
        "batch_id": BATCH,
        "source_system": SOURCE,
        "source_file": source,
        "ingestion_timestamp": audit.now(),
        "ingestion_status": status,
        "record_hash": fingerprint,
        "rescued_data": None,
    }


def payment(transaction_id: str, **changes) -> dict:
    """Input: an id and the values that differ from a good wire payment. Output: its raw values."""
    good = {
        "transaction_id": transaction_id,
        "event_ts": "2026-06-12T10:00:00Z",
        "transaction_type": "WIRE",
        "channel": "ONLINE",
        "amount": "100.00",
        "currency_code": "USD",
        "originator_account_id": "ACC-1",
        "beneficiary_counterparty_id": "CPY-1",
        "originator_country_code": "US",
        "beneficiary_country_code": "US",
        "transaction_status": "COMPLETED",
    }
    return {**good, **changes}


def customer(customer_id: str, **changes) -> dict:
    """Input: an id and the values that differ from a good individual customer. Output: raw values."""
    good = {
        "customer_id": customer_id,
        "customer_type": "INDIVIDUAL",
        "onboarding_date": "2020-01-01",
        "residence_country_code": "US",
        "customer_status": "ACTIVE",
        "full_name": "Pat Example",
        "date_of_birth": "1990-05-05",
        "national_id": "SYN-ID-0001",
        "email": "Pat.Example@example.com",
        "phone_number": "SYN-PH-0001",
        "street_address": "1 Made Up Street",
        "postal_code": "SYN-001",
    }
    return {**good, **changes}


def account(account_id: str, **changes) -> dict:
    """Input: an id and the values that differ from a good account. Output: raw values."""
    good = {
        "account_id": account_id,
        "account_type": "CHECKING",
        "currency_code": "USD",
        "opened_date": "2020-01-01",
        "account_status": "ACTIVE",
    }
    return {**good, **changes}


def holder(account_id: str, customer_id: str) -> dict:
    """Input: an account and a customer. Output: raw values of the primary holder row."""
    return {
        "account_id": account_id,
        "customer_id": customer_id,
        "holder_role": "PRIMARY",
        "valid_from": "2020-01-01",
    }


def first_rows() -> list[tuple[str, dict, dict]]:
    """Output: (feed, values, options) for the first load: the good rows and the planted faults."""
    rows = [
        ("ref_country", {"country_code": "us", "country_name": "Made-up Land", "region": "A", "jurisdiction_risk": "LOW"}, {}),
        ("ref_country", {"country_code": "GB", "country_name": "Made-up Isles", "region": "A", "jurisdiction_risk": "LOW"}, {}),
    ]
    for day in range(10, 21):
        rate = {"rate_date": f"2026-06-{day}", "from_currency": "USD", "to_currency": "USD", "rate": "1.00000000", "rate_source": "SYNTHETIC"}
        rows.append(("fx_rate", rate, {}))
    rows.append(("fx_rate", {"rate_date": "2026-06-10", "from_currency": "GBP", "to_currency": "USD", "rate": "1.25000000", "rate_source": "SYNTHETIC"}, {}))
    rows += [
        ("customer", customer("CUS-1"), {}),
        ("customer", customer("CUS-2", residence_country_code=None), {}),
        ("customer", customer("CUS-3", customer_type="BUSINESS"), {}),
        ("account", account("ACC-1"), {}),
        ("account", account("ACC-2"), {}),
        ("account", account("ACC-3", currency_code="US"), {}),
        ("account_holder", holder("ACC-1", "CUS-1"), {}),
        ("account_holder", holder("ACC-2", "CUS-1"), {}),
        ("account_holder", holder("ACC-3", "CUS-1"), {}),
        ("account_holder", holder("ACC-1", "CUS-NONE"), {}),
        ("counterparty", {"counterparty_id": "CPY-1", "counterparty_type": "MERCHANT", "category_code": "GENERAL_RETAIL", "country_code": "US", "bank_identifier": "SYNBANK-1", "first_seen_date": "2020-02-01", "display_name": "Shop One"}, {}),
        ("counterparty", {"counterparty_id": "CPY-2", "counterparty_type": "MERCHANT", "first_seen_date": "2020-13-45", "display_name": "Shop Two"}, {}),
        ("payment_transaction", payment("TXN-1"), {}),
        ("payment_transaction", payment("TXN-1"), {"source": "practice/file_2.parquet"}),
        ("payment_transaction", payment("TXN-2", event_ts="2026-06-12T12:00:00+02:00", currency_code=" usd ", amount="250.50"), {}),
        ("payment_transaction", payment("TXN-3", event_ts="2026-06-15T09:00:00Z", currency_code="GBP", amount="80.00"), {}),
        ("payment_transaction", payment("TXN-4", event_ts="2026-06-20T09:00:00Z", currency_code="GBP", amount="80.00"), {}),
        ("payment_transaction", payment("TXN-5", amount="12,50"), {}),
        ("payment_transaction", payment("TXN-6", event_ts="2026-06-12 10:00:00"), {}),
        ("payment_transaction", payment("TXN-7", amount="0.00"), {}),
        ("payment_transaction", payment("TXN-8", beneficiary_counterparty_id="CPY-NONE"), {}),
        ("payment_transaction", payment("TXN-9", amount="10.00"), {}),
        ("payment_transaction", payment("TXN-9", amount="11.00"), {}),
        ("payment_transaction", payment("TXN-10", originator_account_id="ACC-3"), {}),
        ("payment_transaction", payment("TXN-11"), {"status": "SCHEMA_MISMATCH"}),
        ("payment_transaction", payment("TXN-REVERSAL", transaction_status="REVERSED", reversal_of_transaction_id="TXN-ORIGINAL"), {}),
        ("payment_transaction", payment("TXN-ORIGINAL"), {}),
        ("payment_transaction", payment("TXN-LATE", originator_account_id="ACC-LATE"), {}),
        ("payment_transaction", payment("TXN-12", event_ts="2026-06-30T09:00:00Z", currency_code="GBP"), {}),
        ("payment_transaction", payment("TXN-13", event_ts="2026-06-12T23:30:00-05:00"), {}),
    ]
    return rows


def second_rows() -> list[tuple[str, dict, dict]]:
    """Output: the rows that arrive later: the account a waiting payment pointed at, and a rate."""
    late_rate = {
        "rate_date": "2026-06-20",
        "from_currency": "GBP",
        "to_currency": "USD",
        "rate": "1.30000000",
        "rate_source": "SYNTHETIC",
    }
    return [("account", account("ACC-LATE"), {}), ("fx_rate", late_rate, {})]


def expected() -> dict:
    """Output: the right answer for the whole practice, written down before anything runs."""
    return {
        "silver_rows": {
            "country": 2,
            "fx_rate": 13,
            "customer": 1,
            "customer_pii": 1,
            "account": 3,
            "account_holder": 2,
            "counterparty": 1,
            "counterparty_pii": 1,
            "payment_transaction": 8,
        },
        "quarantine": {
            f"{check_id('customer', 'customer_type = ')}": 1,
            "REQUIRED:residence_country_code": 1,
            check_id("account", "length(currency_code) = 3"): 1,
            f"{WAITING}:account_id": 1,
            f"{WAITING}:customer_id": 1,
            "TYPE_CAST:first_seen_date": 1,
            rules.NO_RATE: 1,
            "TYPE_CAST:amount": 1,
            "TIMESTAMP_NO_ZONE:event_ts": 1,
            check_id("payment_transaction", "amount > 0"): 1,
            f"{WAITING}:beneficiary_counterparty_id": 1,
            "DUPLICATE_KEY_CONFLICT": 2,
            f"{WAITING}:originator_account_id": 1,
            "BRONZE_STATUS": 1,
        },
        "repeats_collapsed": 1,
        "fixed": 2,
    }


def insert_rows(spark, run_sql, places: Places, rows: list[tuple[str, dict, dict]]) -> None:
    """Adds made-up rows to the practice Bronze tables."""
    for feed in dict.fromkeys(f for f, _, _ in rows):
        built = [
            bronze_row(feed, values, options.get("source", "practice/file_1.parquet"), options.get("status", "OK"))
            for f, values, options in rows
            if f == feed
        ]
        bronze_tables.append(
            spark, run_sql, places.bronze_table(feed), bronze_tables.bronze_table(feed)[0], built
        )


def facts(run_sql, places: Places) -> dict:
    """Output: what the practice tables hold now, in the shape of expected().

    Everything is read from the tables, so it is the same on a second run of the practice.
    """
    mains = {part.full.split(".")[1]: part for u in contract.units() if u.feed in FEEDS for part in u.parts}
    silver = {
        name: int(run_sql(f"SELECT count(*) AS n FROM {places.table(part.full)}")[0]["n"])
        for name, part in mains.items()
    }
    # Held now: waiting or rejected rows that have no later "fixed" line.
    held = run_sql(
        f"SELECT q.`rule_id` AS rule, count(*) AS n FROM {places.quarantine} q "
        f"LEFT JOIN {places.quarantine} f ON f.`record_hash` = q.`record_hash` "
        f"AND f.`resolution_status` = '{FIXED}' "
        f"WHERE q.`resolution_status` = '{OPEN}' AND f.`record_hash` IS NULL GROUP BY q.`rule_id`"
    )
    fixed = run_sql(
        f"SELECT count(*) AS n FROM {places.quarantine} WHERE `resolution_status` = '{FIXED}'"
    )
    payments = places.bronze_table("payment_transaction")
    repeats = run_sql(
        f"SELECT count(*) - count(DISTINCT `record_hash`) AS n FROM {payments}"
    )
    return {
        "silver_rows": silver,
        "quarantine": {r["rule"]: int(r["n"]) for r in held},
        "repeats_collapsed": int(repeats[0]["n"]),
        "fixed": int(fixed[0]["n"]),
    }


def tampering_is_caught(run_sql, places: Places) -> dict:
    """Changes one practice Silver row's fingerprint, runs the checks, and puts it back.

    Output: {"ok": bool, "found": [...]}. ok only if the checks name exactly the two things the
    change breaks (a Bronze row with no match, and a Silver row that traces to nothing).
    """
    table = places.table("silver.account")
    original = run_sql(f"SELECT `_record_hash` AS h FROM {table} WHERE `account_id` = 'ACC-1'")[0]["h"]
    run_sql(f"UPDATE {table} SET `_record_hash` = 'tampered' WHERE `account_id` = 'ACC-1'")
    try:
        found = sorted(
            f"{r.table} {r.rule_id}"
            for r in checks.run(run_sql, places, FEEDS)
            if not r.passed and r.severity == "BLOCK"
        )
    finally:
        run_sql(f"UPDATE {table} SET `_record_hash` = '{original}' WHERE `account_id` = 'ACC-1'")
    wanted = sorted(
        [
            "silver.account every_bronze_row_accounted_for",
            "silver.account every_silver_row_traces_to_bronze",
        ]
    )
    return {"ok": found == wanted, "found": found}


def examples(run_sql, places: Places) -> list[dict]:
    """Output: before-and-after pairs of practice rows: the raw text and what Silver made of it."""
    pairs = []
    for key, note in (
        ("TXN-2", "an offset time, a lower-case currency with spaces: put in UTC and standard form"),
        ("TXN-3", "no exchange rate on its day: the latest earlier rate (within 7 days) is used"),
    ):
        before = run_sql(
            f"SELECT `event_ts`, `currency_code`, `amount` FROM {places.bronze_table('payment_transaction')} "
            f"WHERE `transaction_id` = '{key}'"
        )[0]
        after = run_sql(
            f"SELECT `event_ts`, `event_date`, `currency_code`, `amount`, `fx_rate_date`, `amount_usd` "
            f"FROM {places.table('silver.payment_transaction')} WHERE `transaction_id` = '{key}'"
        )[0]
        pairs.append({"note": note, "before": before, "after": {k: str(v) for k, v in after.items()}})
    token = run_sql(
        f"SELECT `email_token` AS t FROM {places.table('silver_restricted.customer_pii')} "
        "WHERE `customer_id` = 'CUS-1'"
    )[0]["t"]
    pairs.append(
        {
            "note": "an e-mail address: only a keyed fingerprint is kept in Silver",
            "before": {"email": "Pat.Example@example.com"},
            "after": {"email_token": f"{str(token)[:12]}... ({len(str(token))} characters)"},
        }
    )
    return pairs


def _is_empty(run_sql, table: str, where: str = "1 = 1") -> bool:
    """Input: a table and a condition. Output: whether no row meets it."""
    return int(run_sql(f"SELECT count(*) AS n FROM {table} WHERE {where}")[0]["n"]) == 0


def self_test(spark, run_sql, places: Places, run_id: str, now: str) -> dict:
    """Runs Silver on the practice rows. Output: {"ok", "found", "expected", "tampering", "examples"}.

    ok only if the tables hold exactly the right answer, one more build adds nothing, and changing a
    row is caught by the checks. Rows already there from an earlier run are not added again, so it
    can be run again after a stopped run.
    """
    if _is_empty(run_sql, places.bronze_table("ref_country")):
        insert_rows(spark, run_sql, places, first_rows())
    load.build(run_sql, places, run_id, now, FEEDS)
    if _is_empty(run_sql, places.bronze_table("account"), "`account_id` = 'ACC-LATE'"):  # arrives later
        insert_rows(spark, run_sql, places, second_rows())
    load.build(run_sql, places, run_id, now, FEEDS)
    again = load.build(run_sql, places, run_id, now, FEEDS)
    found = facts(run_sql, places)
    nothing_new = all(
        r["loaded"] == 0 and r["newly_quarantined"] == 0 and r["fixed"] == 0 for r in again.values()
    )
    # Requiring exactly the two planted failures also proves that every other blocking check passes
    # on the practice's result, such as "no personal value is stored as a token".
    tampering = tampering_is_caught(run_sql, places)
    ok = found == expected() and nothing_new and tampering["ok"]
    return {
        "ok": ok,
        "found": found,
        "expected": expected(),
        "builds_again_add_nothing": nothing_new,
        "tampering": tampering,
        "examples": examples(run_sql, places) if ok else [],
    }
