"""A practice area: a tiny made-up Silver whose Gold values were worked out by hand beforehand.

It has traps for using the future: a payment recorded the day after it happened, a payment recorded
four days late, a payment reversed three days later, a KYC fact that changes later, and an alert, a
case, a shipment and a crypto sale that are only known after the month end. It also has a
two-transfer circle, a shared device, a foreign session, a shared address, a company that buys and
sells, crypto wallets, past alerts, an account shut before the month end, an ownership that begins
after it and a reversed payment to a property firm. Gold must give exactly the hand-worked values,
or the real build does not start (D-109).
"""

import hashlib
import json

from aml_platform.bronze import audit
from aml_platform.bronze import tables as bronze_tables
from aml_platform.gold import Places, checks, load, schema, tables

# The made-up Silver tables the practice needs.
SILVER = (
    "alert_history",
    "alert_history_transaction",
    "commodity",
    "fx_rate",
    "investigation_case_account",
    "investigation_case_history",
    "shipment",
    "trade_invoice",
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


def _kyc(number: int, customer_id: str, start: str, end: str | None, expected: str | None, **secret) -> dict:
    """Output: one version of a customer's expected activity and, if given, sensitive facts."""
    row = {"kyc_profile_id": f"KYC-{number}", "customer_id": customer_id, "valid_from": start, "valid_to": end, "is_current": "1" if end is None else "0", "expected_monthly_volume_usd": expected, "risk_rating": "LOW", "risk_rating_rule_version": "1", "is_pep": "0", "last_reviewed_date": start}
    return {**row, **secret}


def _pay(number: str, day: str, time: str, kind: str, amount: str, **parts) -> dict:
    """Output: a made-up payment, recorded the same day unless 'posted' says otherwise."""
    posted = parts.pop("posted", f"{day} 23:00:00")
    cash = kind.startswith("CASH")
    row = {"transaction_id": number, "event_ts": f"{day} {time}", "event_date": day, "posted_ts": posted, "transaction_type": kind, "channel": "BRANCH" if cash else "ONLINE", "amount": amount, "currency_code": "USD", "amount_usd": amount, "fx_rate_date": day, "originator_country_code": "US", "beneficiary_country_code": "US", "transaction_status": "COMPLETED"}
    return {**row, **parts}


def _session(number: str, customer_id: str, device: str, ip: str, day: str) -> dict:
    """Output: a made-up online session."""
    return {"session_id": number, "customer_id": customer_id, "device_id": device, "ip_id": ip, "session_ts": f"{day} 12:00:00", "session_date": day, "channel": "ONLINE", "event_type": "LOGIN"}


def _firm(business_id: str, formed: str, country: str, **facts) -> dict:
    """Output: a made-up company."""
    return {"business_id": business_id, "legal_name": f"Practice {business_id}", "industry_code": "47", "incorporation_date": formed, "registration_country_code": country, **facts}


def _owner(number: int, business_id: str, since: str, **owner) -> dict:
    """Output: a made-up ownership link."""
    return {"ownership_id": f"OWN{number}", "business_id": business_id, "role": "OWNER", "valid_from": since, **owner}


def _party(party_id: str, kind: str, seen: str, country: str = "US", **facts) -> dict:
    """Output: a made-up party outside the bank."""
    return {"counterparty_id": party_id, "counterparty_type": kind, "country_code": country, "first_seen_date": seen, **facts}


def _wallet(wallet_id: str, category: str, **owner) -> dict:
    """Output: a made-up crypto wallet."""
    return {"wallet_id": wallet_id, "address_token": f"t{wallet_id}", "blockchain": "PRACTICE", "service_category": category, "first_seen_at": "2026-01-01 00:00:00", **owner}


def _move(number: str, day: str, kind: str, source: str, target: str, value: str) -> dict:
    """Output: a made-up crypto movement."""
    return {"crypto_event_id": number, "event_ts": f"{day} 10:00:00", "event_date": day, "event_type": kind, "from_wallet_id": source, "to_wallet_id": target, "asset_symbol": "XYZ", "quantity": "1", "value_usd": value}


def _alert(number: str, customer_id: str, account_id: str, raised: str, closed: str, case_id: str | None = None) -> dict:
    """Output: a made-up past alert."""
    return {"alert_history_id": number, "primary_customer_id": customer_id, "primary_account_id": account_id, "alert_reason": "CASH_ACTIVITY", "raised_date": raised, "closed_date": closed, "outcome": "ESCALATED_TO_CASE" if case_id else "CLOSED_NO_ACTION", "case_id": case_id}


def _case(number: str, customer_id: str, kind: str, opened: str, closed: str, result: str) -> dict:
    """Output: a made-up past case."""
    return {"case_id": number, "primary_customer_id": customer_id, "case_type": kind, "opened_date": opened, "closed_date": closed, "disposition": result, "case_origin": "SYNTHETIC_HISTORY"}


def _shipment(number: str, sent: str, quantity: str) -> dict:
    """Output: a made-up shipment against the one invoice."""
    return {"shipment_id": number, "invoice_id": "INV1", "ship_date": sent, "origin_country_code": "US", "destination_country_code": "US", "transport_mode": "ROAD", "shipped_quantity": quantity, "declared_value_usd": "1500.00", "shipment_status": "IN_TRANSIT"}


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
        # the business account: a deposit recorded four days late, then one at the same place
        _pay("Q01", "2026-05-10", "09:00:00", "CASH_DEPOSIT", "100.00", posted="2026-05-14 09:00:00", **deposit("A3", "L1")),
        _pay("Q02", "2026-05-12", "09:00:00", "CASH_DEPOSIT", "100.00", **deposit("A3", "L1")),
        # one invoice paid twice, then money to a property firm and a money service
        _pay("R01", "2026-05-16", "09:00:00", "WIRE", "2000.00", originator_counterparty_id="CP2", beneficiary_account_id="A3", invoice_id="INV1"),
        _pay("R02", "2026-05-18", "09:00:00", "WIRE", "1500.00", originator_counterparty_id="CP2", beneficiary_account_id="A3", invoice_id="INV1"),
        _pay("R03", "2026-05-20", "09:00:00", "WIRE", "1000.00", originator_account_id="A3", beneficiary_counterparty_id="CP3"),
        _pay("R04", "2026-05-21", "13:00:00", "WIRE", "400.00", originator_account_id="A3", beneficiary_counterparty_id="CP4", session_id="S4"),
        # a second payment to the property firm, reversed the next day: it must not count
        _pay("R05", "2026-05-24", "09:00:00", "WIRE", "700.00", originator_account_id="A3", beneficiary_counterparty_id="CP3", transaction_status="REVERSED"),
        _pay("R06", "2026-05-25", "09:00:00", "WIRE", "700.00", originator_counterparty_id="CP3", beneficiary_account_id="A3", reversal_of_transaction_id="R05"),
    ]
    location = lambda number, region: {"location_id": number, "location_type": "BRANCH", "location_name": number, "region": region, "country_code": "US"}
    ip = lambda number, country: {"ip_id": number, "ip_token": f"t{number}", "ip_country_code": country, "network_type": "RESIDENTIAL", "is_anonymizer": "0"}
    return {
        "country": [{"country_code": "US", "country_name": "Made-up Land", "region": "A", "jurisdiction_risk": "LOW"}, {"country_code": "XX", "country_name": "Made-up Risk", "region": "B", "jurisdiction_risk": "HIGH"}],
        "location": [location("L1", "North"), location("L2", "South")],
        "business": [
            _firm("BZ1", "2019-01-01", "US", expected_monthly_cash_usd="1000.00", declared_annual_revenue_usd="36500.00", registered_address_token="office1"),
            _firm("BZ2", "2026-01-01", "US", registered_address_token="office1"),
            _firm("BZ3", "2020-01-01", "XX"),
        ],
        "business_ownership": [
            _owner(1, "BZ1", "2021-01-01", owner_customer_id="C1", ownership_percent="100.00"),
            _owner(2, "BZ2", "2026-01-01", owner_customer_id="C1"),
            _owner(3, "BZ1", "2022-01-01", owner_business_id="BZ3"),
            _owner(4, "BZ2", "2026-06-15", owner_customer_id="C2"),  # begins after the month end
        ],
        "customer": [_customer("C1", address="addr1"), _customer("C2", address="addr1"), _customer("CB1", "BUSINESS", "BZ1")],
        "kyc_profile": [
            _kyc(1, "C1", "2020-01-01", "2026-05-10", "1000.00", declared_annual_income_usd="36500.00"),
            _kyc(2, "C1", "2026-05-10", None, "2000.00", declared_annual_income_usd="73000.00", is_pep="1", occupation="Trader", source_of_funds="SALARY"),
            _kyc(3, "C2", "2020-01-01", None, "500.00"),
            _kyc(4, "CB1", "2020-01-01", None, None),
        ],
        "account": [
            *(_account(a) for a in ("A1", "A2", "A3", "A4")),
            {**_account("A5"), "closed_date": "2026-05-15", "account_status": "CLOSED"},  # shut before the month end
        ],
        "account_holder": [_holder("A1", "C1"), _holder("A2", "C2"), _holder("A3", "CB1"), _holder("A4", "C1"), _holder("A5", "C1")],
        "counterparty": [
            _party("CP1", "MERCHANT", "2020-01-01", "XX"),
            _party("CP2", "BUSINESS", "2026-05-01", business_id="BZ2"),
            _party("CP3", "BUSINESS", "2020-01-01", category_code="REAL_ESTATE"),
            _party("CP4", "MONEY_SERVICE", "2020-01-01", category_code="MONEY_SERVICES"),
            _party("CP5", "CRYPTO_EXCHANGE", "2020-01-01", category_code="CRYPTO_SERVICES"),
        ],
        "ip_address": [ip("IP1", "US"), ip("IP2", "XX"), {**ip("IP3", "XX"), "is_anonymizer": "1"}],
        "digital_session": [_session("S1", "C1", "D1", "IP1", "2026-05-02"), _session("S2", "C2", "D1", "IP1", "2026-05-04"), _session("S3", "C1", "D2", "IP2", "2026-05-03"), _session("S4", "CB1", "D3", "IP3", "2026-05-21")],
        "payment_transaction": payments,
        "crypto_wallet": [_wallet("W1", "SELF_HOSTED", owner_customer_id="CB1"), _wallet("W2", "EXCHANGE", owner_counterparty_id="CP5"), _wallet("W3", "MIXING_SERVICE")],
        "crypto_event": [
            _move("E1", "2026-05-22", "BUY", "W2", "W1", "500.00"),
            _move("E2", "2026-05-23", "TRANSFER", "W1", "W3", "300.00"),
            _move("E3", "2026-05-24", "SWAP", "W1", "W2", "100.00"),
            _move("E4", "2026-06-02", "SELL", "W1", "W2", "200.00"),
        ],
        "commodity": [{"hs_code": "990001", "description": "Practice goods", "unit": "ITEM", "reference_unit_price_usd": "100.0000", "reference_price_low_usd": "80.0000", "reference_price_high_usd": "120.0000"}],
        "fx_rate": [{"rate_date": "2026-05-15", "from_currency": "USD", "to_currency": "USD", "rate": "1.00000000", "rate_source": "practice"}],
        "trade_invoice": [{"invoice_id": "INV1", "invoice_number": "1", "issue_date": "2026-05-15", "seller_business_id": "BZ1", "buyer_business_id": "BZ2", "hs_code": "990001", "quantity": "10.000", "unit_price": "300.0000", "total_amount": "3000.00", "currency_code": "USD"}],
        "shipment": [_shipment("SH1", "2026-05-20", "5.000"), _shipment("SH2", "2026-06-05", "5.000")],
        "alert_history": [
            _alert("AL1", "CB1", "A3", "2026-05-20", "2026-06-10", "K1"),
            _alert("AL2", "C1", "A1", "2026-05-10", "2026-05-12"),
            _alert("AL3", "C1", "A1", "2026-05-25", "2026-05-28"),
        ],
        "alert_history_transaction": [{"alert_history_id": a, "transaction_id": t} for a, t in (("AL1", "R01"), ("AL2", "P01"), ("AL3", "P02"))],
        "investigation_case_history": [
            _case("K1", "CB1", "CASH_ACTIVITY", "2026-06-10", "2026-06-20", "ESCALATED"),
            _case("K2", "C1", "FUNDS_MOVEMENT", "2026-05-13", "2026-06-15", "REPORT_FILED"),
            _case("K3", "C1", "FUNDS_MOVEMENT", "2026-05-02", "2026-05-09", "FALSE_POSITIVE"),
        ],
        "investigation_case_account": [{"case_id": k, "account_id": a} for k, a in (("K1", "A3"), ("K2", "A1"), ("K3", "A1"))],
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
        # TRAP 4: the deposit of the 10th was recorded on the 14th, so on the 12th both places were new
        ("account_behaviour_daily", "A3", "2026-05-12", "new_cash_places_30d", 2),
        *_expected_signs(),
        *_expected_profiles(),
        *_expected_patterns(),
        *_expected_history(),
    ]


def _lines(table: str, subject: str, day: str, **values) -> list[tuple[str, str, str, str, object]]:
    """Output: one expected line for each column given."""
    return [(table, subject, day, column, value) for column, value in values.items()]


def _expected_signs() -> list:
    """Output: hand-worked payment signs. The subject is the payment and the account."""
    signs = "transaction_indicator"
    return [
        *_lines(signs, "P01|A1", "2026-05-01", is_near_threshold_cash=True, is_new_party=None, earlier_payments_90d=0, amount_vs_earlier_average=None),
        *_lines(signs, "P02|A1", "2026-05-01", hours_since_inflow=10.0, is_rapid_out=True, is_cross_border=True, is_high_risk_country=True, is_new_party=True, other_party_type="MERCHANT", earlier_payments_90d=1, amount_vs_earlier_average=0.375, is_own_account_transfer=False),
        *_lines(signs, "P09|A1", "2026-05-07", is_own_account_transfer=True),
        *_lines(signs, "P06|A2", "2026-05-06", reversed_same_day=False),
        *_lines(signs, "Q01|A3", "2026-05-14", is_new_cash_place=True),
        *_lines(signs, "Q02|A3", "2026-05-12", is_new_cash_place=True),
        *_lines(signs, "R03|A3", "2026-05-20", is_rapid_out=True, other_party_category="REAL_ESTATE"),
        *_lines(signs, "R04|A3", "2026-05-21", is_foreign_session=True, is_anonymizer_session=True),
    ]


def _expected_profiles() -> list:
    """Output: hand-worked month-end profiles. The alert and case closing in June stay unknown."""
    end = "2026-05-31"
    return [
        *_lines("account_profile", "A1", end, payments_since_start=7, in_usd_since_start=16500, out_usd_since_start=4200, parties_since_start=3, countries_since_start=2, alerts_to_date=2, alerts_open=0, cases_to_date=2, cases_open=1, reports_filed_to_date=0),
        *_lines("account_profile", "A3", end, alerts_to_date=1, alerts_open=1, cases_to_date=0),
        *_lines("customer_profile", "C1", end, in_usd_90d=16700, out_usd_90d=4200, accounts_open=2, businesses_owned=2, kyc_expected_monthly_volume_usd=2000, kyc_versions_to_date=2, kyc_changes_90d=1, kyc_days_since_review=21, shared_address_customers=1, alerts_to_date=2, alerts_open=0, cases_to_date=2, cases_open=1, reports_filed_to_date=0, false_positive_cases_to_date=1),
        *_lines("customer_profile", "CB1", end, alerts_to_date=1, alerts_open=1, alerts_escalated_to_date=0, cases_to_date=0),
        *_lines("counterparty_profile", "CP1", end, payments_30d=0, payments_90d=1, received_from_us_usd_90d=3000, sent_to_us_usd_90d=0, our_accounts_90d=1, top_account_share_90d=1.0, alerted_payments_to_date=1, country_risk="HIGH"),
        *_lines("counterparty_profile", "CP2", end, payments_90d=2, sent_to_us_usd_90d=3500, alerted_payments_to_date=1),
        *_lines("business_profile", "BZ1", end, customer_id="CB1", is_counterparty=False, owner_people=1, owner_businesses=1, high_risk_owner_businesses=1, declared_ownership_percent=100, same_address_businesses=1, businesses_sharing_owner=1, own_in_usd_90d=4200, own_out_usd_90d=1400, own_cash_in_usd_30d=700, revenue_ratio_90d=4200 / 9000, invoices_sold_90d=1, invoices_bought_90d=0, invoiced_usd_90d=3000, paid_by_us_usd_90d=None),
        *_lines("business_profile", "BZ2", end, customer_id=None, is_counterparty=True, paid_to_us_usd_90d=3500, paid_by_us_usd_90d=0, invoices_bought_90d=1, businesses_sharing_owner=1, owner_people=1),
        *_lines("customer_profile", "C2", end, businesses_owned=0),
        *_lines("customer_sensitive_profile", "C1", end, is_pep=True, occupation="Trader", declared_annual_income_usd=73000, source_of_funds="SALARY", inflow_90d_vs_income_ratio=16700 / 18000, asset_out_90d_vs_income_ratio=0.0),
        *_lines("customer_sensitive_profile", "CB1", end, declared_annual_income_usd=None, inflow_90d_vs_income_ratio=None),
    ]


def _expected_patterns() -> list:
    """Output: hand-worked pattern values of the business customer. The shipment and the crypto sale
    of June stay unknown.
    """
    return _lines(
        "typology_indicator", "CB1", "2026-05-31",
        invoices_90d=1, invoices_priced_above_range_90d=1, invoices_priced_below_range_90d=0,
        max_price_to_reference_ratio_90d=3.0, shipped_to_invoiced_ratio_90d=0.5, invoices_overpaid_90d=1,
        invoiced_payments_usd_90d=3500, crypto_bought_usd_90d=500, crypto_sold_usd_90d=0, crypto_swaps_90d=1,
        crypto_sent_out_usd_90d=300, crypto_to_mixing_usd_90d=300, real_estate_out_usd_90d=1000,
        luxury_out_usd_90d=0, money_service_out_usd_30d=400, asset_out_vs_expected_ratio=None,
        cash_regions_30d=2, cash_in_usd_30d=700, business_age_days=2707, same_address_businesses=1,
        owner_businesses=1, high_risk_owner_businesses=1,
    )


def _expected_history() -> list:
    """Output: hand-worked numbers about past alerts and cases at the month end."""
    end = "2026-05-31"
    return [
        *_lines("alert_analytics", "CASH_ACTIVITY", end, raised_to_date=3, open_at_date=1, closed_to_date=2, closed_no_action_to_date=2, escalated_to_date=0, escalation_share=0.0, median_days_to_close=2.5, customers_to_date=2, repeat_customers_to_date=1, payments_behind_to_date=3, amount_behind_usd_to_date=13000),
        *_lines("investigation_analytics", "FUNDS_MOVEMENT", end, opened_to_date=2, open_at_date=1, closed_to_date=1, false_positive_to_date=1, reports_filed_to_date=0, report_share=0.0, median_days_to_close=7.0, customers_to_date=1, accounts_to_date=1, from_alerts_to_date=0),
    ]


EDGES = {"PAYMENT": 10, "SHARED_DEVICE": 1, "SHARED_ADDRESS": 1, "OWNERSHIP": 4, "WALLET_TRANSFER": 1}
# The columns naming a row's subject, where they are not simply the account or the customer.
SUBJECTS = {
    "transaction_indicator": ("transaction_id", "account_id"),
    "counterparty_profile": ("counterparty_id",),
    "business_profile": ("business_id",),
    "alert_analytics": ("alert_reason",),
    "investigation_analytics": ("case_type",),
}


def area() -> str:
    """Output: the name of the practice area for today's made-up world and table shapes.

    A practice area is kept after its run, and a filled table is not written again. A name that
    changes with the made-up rows or the shape of any table means that a changed world always starts
    in an empty area, and nothing old is removed (D-117).
    """
    inputs = [tables.practice_silver(name) for name in SILVER]
    outputs = [schema.description(t.name) for t in schema.tables()]
    content = json.dumps([rows(), inputs, outputs], sort_keys=True, default=str)
    return f"gold_test_{hashlib.sha256(content.encode()).hexdigest()[:8]}"


def places(catalog: str) -> Places:
    """Output: where today's practice runs."""
    return Places.practice(catalog, area())


def insert_rows(spark, run_sql, places: Places) -> None:
    """Writes the made-up Silver rows into the practice tables that are still empty.

    Raises RuntimeError when a filled table holds another number of rows than today's world: it was
    made from a different one, and hand-worked values would mean nothing there.
    """
    for name, found in rows().items():
        held = int(run_sql(f"SELECT count(*) AS n FROM {places.silver_table(name)}")[0]["n"])
        if held and held != len(found):
            raise RuntimeError(
                f"{places.silver_table(name)} holds {held} rows, not the {len(found)} of today's practice world"
            )
        if held:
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
    if isinstance(wanted, str):
        return str(found) == wanted
    return abs(float(found) - float(wanted)) < 1e-6


def wrong_values(run_sql, places: Places, build: int) -> list[str]:
    """Output: one line for each hand-worked value Gold does not hold exactly."""
    wrong = []
    for table, subject, day, column, wanted in expected():
        keys = SUBJECTS.get(table, ("account_id",) if table.startswith("account") else ("customer_id",))
        named = " AND ".join(f"`{key}` = '{value}'" for key, value in zip(keys, subject.split("|"), strict=True))
        found = run_sql(
            f"SELECT `{column}` AS v FROM {places.table(table)} WHERE {named} "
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
CUT_DAYS = ("2026-05-02", "2026-05-06", "2026-05-12", "2026-05-31")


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
