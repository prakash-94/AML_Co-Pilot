"""A practice area: a tiny made-up Silver whose Gold values were worked out by hand beforehand.

It has three traps for using the future: a payment recorded the day after it happened, a payment
reversed three days later, and a KYC fact that changes later. It also has a two-transfer circle, a
shared device, a foreign session and a shared address. Gold must give exactly the hand-worked
values, or the real build does not start (D-109).
"""

from aml_platform.bronze import audit
from aml_platform.bronze import tables as bronze_tables
from aml_platform.gold import Places, checks, load, tables

# The made-up Silver tables the practice needs; the crypto ones stay empty.
SILVER = (
    "account",
    "account_holder",
    "business",
    "business_ownership",
    "country",
    "counterparty",
    "crypto_event",
    "crypto_wallet",
    "customer",
    "digital_session",
    "ip_address",
    "kyc_profile",
    "location",
    "payment_transaction",
)
LINEAGE = {"_batch_id": "PRACTICE", "_source_file": "practice", "_silver_run_id": "PRACTICE", "_loaded_at": "2026-06-01 00:00:00"}


def _account(account_id: str) -> dict:
    """Output: a made-up account."""
    return {"account_id": account_id, "account_type": "CHECKING", "currency_code": "USD", "opened_date": "2020-01-01", "account_status": "ACTIVE"}


def _holder(account_id: str, customer_id: str) -> dict:
    """Output: the primary holder of an account."""
    return {"account_id": account_id, "customer_id": customer_id, "holder_role": "PRIMARY", "valid_from": "2020-01-01"}


def _customer(customer_id: str, kind: str = "INDIVIDUAL", business: str | None = None, address: str | None = None) -> dict:
    """Output: a made-up customer."""
    return {"customer_id": customer_id, "customer_type": kind, "business_id": business, "onboarding_date": "2020-01-01", "residence_country_code": "US", "address_token": address, "customer_status": "ACTIVE"}


def _kyc(number: int, customer_id: str, start: str, end: str | None, expected: str | None) -> dict:
    """Output: one version of a customer's expected activity."""
    return {"kyc_profile_id": f"KYC-{number}", "customer_id": customer_id, "valid_from": start, "valid_to": end, "is_current": "1" if end is None else "0", "expected_monthly_volume_usd": expected, "risk_rating": "LOW", "risk_rating_rule_version": "1", "is_pep": "0", "last_reviewed_date": start}


def _pay(number: str, day: str, time: str, kind: str, amount: str, **parts) -> dict:
    """Output: a made-up payment, recorded the same day unless 'posted' says otherwise."""
    posted = parts.pop("posted", f"{day} 23:00:00")
    cash = kind.startswith("CASH")
    row = {"transaction_id": number, "event_ts": f"{day} {time}", "event_date": day, "posted_ts": posted, "transaction_type": kind, "channel": "BRANCH" if cash else "ONLINE", "amount": amount, "currency_code": "USD", "amount_usd": amount, "fx_rate_date": day, "originator_country_code": "US", "beneficiary_country_code": "US", "transaction_status": "COMPLETED"}
    return {**row, **parts}


def _session(number: str, customer_id: str, device: str, ip: str, day: str) -> dict:
    """Output: a made-up online session."""
    return {"session_id": number, "customer_id": customer_id, "device_id": device, "ip_id": ip, "session_ts": f"{day} 12:00:00", "session_date": day, "channel": "ONLINE", "event_type": "LOGIN"}


def rows() -> dict[str, list[dict]]:
    """Output: Silver table -> its made-up rows."""
    wire = {"originator_account_id": "A1", "beneficiary_counterparty_id": "CP1", "beneficiary_country_code": "XX"}
    deposit = lambda account, place, who=None: {"beneficiary_account_id": account, "location_id": place, "conductor_token": who, "originator_country_code": None}
    move = lambda source, target: {"originator_account_id": source, "beneficiary_account_id": target}
    payments = [
        _pay("P01", "2026-05-01", "10:00:00", "CASH_DEPOSIT", "8000.00", posted="2026-05-01 14:00:00", **deposit("A1", "L1", "cond1")),
        _pay("P02", "2026-05-01", "20:00:00", "WIRE", "3000.00", **wire),
        _pay("P12", "2026-05-02", "08:00:00", "CASH_DEPOSIT", "100.00", **deposit("A1", "L1")),
        _pay("P03", "2026-05-02", "09:00:00", "INTERNAL_TRANSFER", "1000.00", posted="2026-05-03 02:00:00", **move("A1", "A2")),
        _pay("P04", "2026-05-04", "09:00:00", "INTERNAL_TRANSFER", "900.00", **move("A2", "A1")),
        _pay("P05", "2026-05-05", "09:00:00", "CASH_DEPOSIT", "500.00", **deposit("A3", "L2")),
        _pay("P06", "2026-05-06", "09:00:00", "WIRE", "2000.00", originator_counterparty_id="CP1", originator_country_code="XX", beneficiary_account_id="A2", transaction_status="REVERSED"),
        _pay("P07", "2026-05-09", "09:00:00", "WIRE", "2000.00", originator_account_id="A2", beneficiary_counterparty_id="CP1", beneficiary_country_code="XX", reversal_of_transaction_id="P06"),
        _pay("P08", "2026-05-06", "10:00:00", "WIRE", "9999.00", posted=None, transaction_status="REJECTED", **wire),
        _pay("P09", "2026-05-07", "09:00:00", "INTERNAL_TRANSFER", "200.00", **move("A1", "A4")),
        _pay("P10", "2026-05-12", "09:00:00", "CASH_DEPOSIT", "7500.00", **deposit("A1", "L2", "cond2")),
        _pay("P11", "2026-05-31", "09:00:00", "CASH_WITHDRAWAL", "50.00", originator_account_id="A2", location_id="L1", beneficiary_country_code=None),
    ]
    location = lambda number: {"location_id": number, "location_type": "BRANCH", "location_name": number, "country_code": "US"}
    ip = lambda number, country: {"ip_id": number, "ip_token": f"t{number}", "ip_country_code": country, "network_type": "RESIDENTIAL", "is_anonymizer": "0"}
    return {
        "country": [{"country_code": "US", "country_name": "Made-up Land", "region": "A", "jurisdiction_risk": "LOW"}, {"country_code": "XX", "country_name": "Made-up Risk", "region": "B", "jurisdiction_risk": "HIGH"}],
        "location": [location("L1"), location("L2")],
        "business": [{"business_id": "BZ1", "legal_name": "Practice Trading", "industry_code": "47", "incorporation_date": "2019-01-01", "registration_country_code": "US", "expected_monthly_cash_usd": "1000.00"}],
        "business_ownership": [{"ownership_id": "OWN1", "business_id": "BZ1", "owner_customer_id": "C1", "role": "OWNER", "ownership_percent": "100.00", "valid_from": "2021-01-01"}],
        "customer": [_customer("C1", address="addr1"), _customer("C2", address="addr1"), _customer("CB1", "BUSINESS", "BZ1")],
        "kyc_profile": [_kyc(1, "C1", "2020-01-01", "2026-05-10", "1000.00"), _kyc(2, "C1", "2026-05-10", None, "2000.00"), _kyc(3, "C2", "2020-01-01", None, "500.00"), _kyc(4, "CB1", "2020-01-01", None, None)],
        "account": [_account(a) for a in ("A1", "A2", "A3", "A4")],
        "account_holder": [_holder("A1", "C1"), _holder("A2", "C2"), _holder("A3", "CB1"), _holder("A4", "C1")],
        "counterparty": [{"counterparty_id": "CP1", "counterparty_type": "MERCHANT", "country_code": "XX", "first_seen_date": "2020-01-01"}],
        "ip_address": [ip("IP1", "US"), ip("IP2", "XX")],
        "digital_session": [_session("S1", "C1", "D1", "IP1", "2026-05-02"), _session("S2", "C2", "D1", "IP1", "2026-05-04"), _session("S3", "C1", "D2", "IP2", "2026-05-03")],
        "payment_transaction": payments,
        "crypto_event": [],
        "crypto_wallet": [],
    }


def expected() -> list[tuple[str, str, str, str, object]]:
    """Output: (table, subject, day, column, the value worked out by hand)."""
    af, ab = "account_features_daily", "account_behaviour_daily"
    cf, cb = "customer_features_daily", "customer_behaviour_daily"
    a1 = lambda day, column, value, table=af: (table, "A1", day, column, value)
    a2 = lambda day, column, value, table=af: (table, "A2", day, column, value)
    c1 = lambda day, column, value, table=cf: (table, "C1", day, column, value)
    return [
        # the first day: a large cash deposit, then most of it sent to a risky country ten hours later
        a1("2026-05-01", "inflow_usd_30d", 8000),
        a1("2026-05-01", "outflow_usd_30d", 3000),
        a1("2026-05-01", "near_threshold_cash_count_90d", 1),
        a1("2026-05-01", "median_pass_through_hours_30d", 10.0),
        a1("2026-05-01", "cross_border_out_usd_30d", 3000),
        a1("2026-05-01", "inflow_vs_expected_ratio", 8.0),  # the KYC fact in force then, not the later one
        a1("2026-05-01", "window_complete", False),
        a1("2026-05-01", "high_risk_out_usd_30d", 3000, ab),
        a1("2026-05-01", "rapid_out_usd_30d", 3000, ab),
        # TRAP 1: the transfer of 1000 happened on the 2nd but was recorded on the 3rd
        a1("2026-05-02", "outflow_usd_30d", 3000),
        a1("2026-05-02", "inflow_usd_30d", 8100),
        a1("2026-05-02", "cash_in_count_7d", 2),
        a1("2026-05-03", "outflow_usd_30d", 4000),
        # the money comes back: the circle is known only once the return is recorded
        a1("2026-05-03", "circles_2step_30d", 0, ab),
        a1("2026-05-04", "circles_2step_30d", 1, ab),
        # TRAP 2: 2000 arrived on the 6th and was reversed on the 9th
        a2("2026-05-06", "inflow_usd_30d", 3000),
        a2("2026-05-09", "inflow_usd_30d", 1000),
        a2("2026-05-09", "outflow_usd_30d", 900),
        # a second cash place and a second person handing in cash
        a1("2026-05-12", "near_threshold_cash_count_90d", 2),
        a1("2026-05-12", "distinct_cash_locations_30d", 2),
        a1("2026-05-12", "distinct_cash_conductors_30d", 2),
        a1("2026-05-12", "new_cash_places_30d", 2, ab),
        a1("2026-05-12", "inflow_vs_expected_ratio", 8.25),  # 16500 against the new expectation of 2000
        # the month end: peers are the individual accounts A1, A2 and A4
        a1("2026-05-31", "outflow_usd_30d", 1200),
        a1("2026-05-31", "peer_out_ratio_30d", 1200 / ((1200 + 950 + 0) / 3), ab),
        a1("2026-05-31", "complete_30d", True, ab),
        a1("2026-05-31", "complete_90d", False, ab),
        a2("2026-05-31", "outflow_usd_30d", 950),
        # the customer across both own accounts
        c1("2026-05-07", "inflow_usd_30d", 9200),
        c1("2026-05-07", "outflow_usd_30d", 4200),
        c1("2026-05-07", "own_account_transfer_usd_30d", 200),
        c1("2026-05-07", "active_account_count", 2),
        # TRAP 3: the shared device and the foreign session count only once they happened
        c1("2026-05-02", "shared_device_customer_count_30d", 0),
        c1("2026-05-04", "shared_device_customer_count_30d", 1),
        c1("2026-05-02", "foreign_sessions_30d", 0, cb),
        c1("2026-05-03", "foreign_sessions_30d", 1, cb),
        c1("2026-05-31", "shared_address_customers", 1, cb),
        ("customer_features_daily", "CB1", "2026-05-05", "cash_vs_business_expected_ratio", 0.5),
    ]


EDGES = {"PAYMENT": 5, "SHARED_DEVICE": 1, "SHARED_ADDRESS": 1, "OWNERSHIP": 1}


def insert_rows(spark, run_sql, places: Places) -> None:
    """Writes the made-up Silver rows into the practice tables that are still empty."""
    for name, found in rows().items():
        if int(run_sql(f"SELECT count(*) AS n FROM {places.silver_table(name)}")[0]["n"]):
            continue  # written by an earlier, stopped attempt
        columns = tables.practice_silver(name)[0]
        built = [
            {c: {**LINEAGE, "_record_hash": f"{name}-{number}", **row}.get(c) for c, _, _ in columns}
            for number, row in enumerate(found)
        ]
        bronze_tables.append(spark, run_sql, places.silver_table(name), columns, built)


def _same(found, wanted) -> bool:
    """Output: whether a stored value equals the hand-worked one (numbers within a millionth)."""
    if found is None or wanted is None:
        return found is None and wanted is None
    if isinstance(wanted, bool):
        return bool(found) is wanted
    return abs(float(found) - float(wanted)) < 1e-6


def wrong_values(run_sql, places: Places, build: int) -> list[str]:
    """Output: one line for each hand-worked value Gold does not hold exactly."""
    wrong = []
    for table, subject, day, column, wanted in expected():
        key = "account_id" if table.startswith("account") else "customer_id"
        found = run_sql(
            f"SELECT `{column}` AS v FROM {places.table(table)} WHERE `{key}` = '{subject}' "
            f"AND `as_of_date` = '{day}' AND `_gold_build` = {int(build)}"
        )
        value = found[0]["v"] if len(found) == 1 else "no single row"
        if value == "no single row" or not _same(value, wanted):
            wrong.append(f"{table} {subject} {day} {column}: expected {wanted}, found {value}")
    counted = run_sql(
        f"SELECT `edge_type` AS kind, count(*) AS n FROM {places.table('network_edge_daily')} "
        f"WHERE `_gold_build` = {int(build)} GROUP BY `edge_type`"
    )
    edges = {r["kind"]: int(r["n"]) for r in counted}
    if edges != EDGES:
        wrong.append(f"network edges: expected {EDGES}, found {edges}")
    return wrong


# Days of the practice world rebuilt without their future, among them the days of the traps.
CUT_DAYS = ("2026-05-02", "2026-05-06", "2026-05-31")


def self_test(spark, run_sql, places: Places, run_id: str, now: str) -> dict:
    """Builds Gold from the made-up Silver. Output: {"ok", "wrong", "build", ...}.

    ok only if every hand-worked value is exact, building again adds nothing, rebuilding the trap
    days without their future gives the same values, and the blocking checks pass. Rows from an
    earlier run are not added again, so it can be run again after a stopped run.
    """
    insert_rows(spark, run_sql, places)
    first = load.build(spark, run_sql, places, run_id, now or audit.now())
    again = load.build(spark, run_sql, places, run_id, now or audit.now())
    wrong = wrong_values(run_sql, places, first["build"])
    nothing_new = again["kind"] == "done" and again["rows"] == first["rows"]
    cut = [r for day in CUT_DAYS for r in checks.cut_off(run_sql, places, first["build"], day)]
    looked = sum(r.rows_checked for r in cut)
    broken = checks.failed([*cut, *checks.run(run_sql, places, first["build"])])
    return {
        "ok": not wrong and nothing_new and bool(looked) and not broken,
        "wrong": wrong,
        "build": first,
        "again_adds_nothing": nothing_new,
        "cut_off_rows": looked,
        "checks_failed": broken,
    }
