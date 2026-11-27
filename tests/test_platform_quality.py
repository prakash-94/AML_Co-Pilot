"""The checks on generated data. Most tests damage a copy of the data on purpose and expect the damage to be found."""

import json
import sqlite3

import pytest

from aml_platform import model
from aml_platform.generator import writer
from aml_platform.generator.__main__ import main
from aml_platform.generator.activity import hour_of
from aml_platform.generator.config import GeneratorConfig
from aml_platform.quality import checks, evidence, leakage, loader
from aml_platform.quality.report import render, run_checks

PILOT = GeneratorConfig()


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    out = tmp_path_factory.mktemp("quality")
    writer.generate(PILOT, out)
    return out


@pytest.fixture(scope="module")
def clean(folder):
    return loader.load(folder)


@pytest.fixture
def data(clean):
    """A private copy that a test may damage."""
    copy = sqlite3.connect(":memory:")
    clean.db.backup(copy)
    copy.row_factory = sqlite3.Row
    copy.create_function("to_date", 1, lambda value: None if value is None else str(value)[:10])
    copy.create_function(
        "size",
        1,
        lambda value: -1 if value is None else len([x for x in str(value).split(",") if x]),
    )
    yield loader.Dataset(
        db=copy,
        landing={k: [dict(r) for r in v] for k, v in clean.landing.items()},
        batch_of=clean.batch_of,
        position_of=clean.position_of,
    )
    copy.close()


# ── the untouched pilot ──
def test_the_pilot_passes_every_quality_rule(clean):
    failed = [
        (r.table, r.rule_id, r.rows_failed) for r in checks.run_all(clean, PILOT) if not r.passed
    ]
    assert failed == []


def test_the_pilot_keeps_the_answers_separate(clean):
    assert [r.rule_id for r in leakage.separation(clean) if not r.passed] == []


def test_every_planted_scenario_shows_the_behaviour_it_claims(clean):
    findings = evidence.examine(clean)
    assert len(findings) == 144
    assert [(f.typology, f.illicit, f.indicators) for f in findings if not f.correct] == []


def test_past_cases_and_alerts_never_use_planted_payments(clean):
    assert (
        clean.one(
            "SELECT count(*) FROM silver_alert_history_transaction t JOIN eval_scenario_record e "
            "ON e.record_id = t.transaction_id"
        )
        == 0
    )


def test_laundering_and_look_alikes_use_the_same_number_of_customers(clean):
    """Otherwise the size of the group would help tell them apart."""
    rows = clean.rows(
        "SELECT s.typology_code, replace(s.variant, 'LOOKALIKE_', '') AS v, s.is_illicit, "
        "max(n.people) AS people FROM eval_scenario s JOIN (SELECT scenario_id, count(DISTINCT entity_id) AS people "
        "FROM eval_scenario_entity WHERE entity_type = 'CUSTOMER' GROUP BY scenario_id) n USING (scenario_id) GROUP BY 1, 2, 3"
    )
    sizes = {(r["typology_code"], r["v"], r["is_illicit"]): r["people"] for r in rows}
    for (typology, variant, illicit), people in sizes.items():
        if illicit:
            assert people <= sizes[(typology, variant, 0)], (typology, variant)


def test_single_payments_carry_no_obvious_clue(clean):
    """A review found planted payments were never foreign-currency, never at a cash machine and often at night."""
    found = leakage.payment_clues(clean, PILOT)
    planted, other = found["not in US dollars"]
    assert planted > 0.02 and other > 0.02
    planted, other = found["deposit made at a cash machine (deposits only)"]
    assert planted > 0.15 and other > 0.15 and abs(planted - other) < 0.15
    for clue, gap in (
        ("made between midnight and 6 am", 0.06),
        ("round amount, no cents", 0.06),
        ("has no free text", 0.08),
        ("has an online session", 0.12),
    ):
        planted, other = found[clue]
        assert abs(planted - other) < gap, (clue, planted, other)


def test_later_times_stay_later_under_the_daily_rhythm():
    shares = [n / 1000 for n in range(1000)]
    hours = [hour_of(s) for s in shares]
    assert hours == sorted(hours) and hours[0] == 0 and hours[-1] < 24
    assert 0.08 < sum(h < 6 for h in hours) / len(hours) < 0.15


# ── damaged data must be caught ──
PAY = "silver_payment_transaction"
ONE = "(SELECT transaction_id FROM silver_payment_transaction WHERE {} ORDER BY transaction_id LIMIT 1)"
WIRE_OUT = ONE.format(
    "originator_account_id IS NOT NULL AND beneficiary_counterparty_id IS NOT NULL AND reversal_of_transaction_id IS NULL"
)


@pytest.mark.parametrize(
    "damage, rule",
    [
        (f"INSERT INTO {PAY} SELECT * FROM {PAY} LIMIT 1", "primary_key:transaction_id"),
        (
            f"UPDATE {PAY} SET originator_account_id = 'ACC_NOBODY' WHERE transaction_id = {WIRE_OUT}",
            "foreign_key:originator_account_id",
        ),
        (
            f"UPDATE {PAY} SET transaction_type = NULL WHERE transaction_id = {WIRE_OUT}",
            "required:transaction_type",
        ),
        (f"UPDATE {PAY} SET amount = -5 WHERE transaction_id = {WIRE_OUT}", "check:"),
        (
            f"UPDATE {PAY} SET event_date = '2020-01-01' WHERE transaction_id = {WIRE_OUT}",
            "date_inside_period",
        ),
        (
            f"UPDATE {PAY} SET currency_code = 'GBP' WHERE transaction_id = {WIRE_OUT} AND currency_code <> 'GBP'",
            "payment_currency_matches_account",
        ),
        (
            f"UPDATE {PAY} SET amount_usd = amount_usd + 100 WHERE transaction_id = {WIRE_OUT}",
            "exchange_rate_exists_and_converts",
        ),
        (
            f"UPDATE silver_account SET opened_date = '2027-01-01' WHERE account_id = (SELECT originator_account_id FROM {PAY} WHERE transaction_id = {WIRE_OUT})",
            "payment_inside_account_life",
        ),
        (
            f"UPDATE {PAY} SET amount = amount + 1 WHERE transaction_id = {ONE.format('reversal_of_transaction_id IS NOT NULL')}",
            "reversal_matches_an_earlier_payment",
        ),
        (
            "UPDATE silver_account_holder SET holder_role = 'PRIMARY' WHERE rowid = (SELECT rowid FROM silver_account_holder WHERE holder_role <> 'PRIMARY' LIMIT 1)",
            "one_primary_holder",
        ),
        (
            "UPDATE silver_kyc_profile SET is_current = 0 WHERE rowid = (SELECT rowid FROM silver_kyc_profile WHERE is_current = 1 LIMIT 1)",
            "one_current_kyc_version",
        ),
        (
            f"UPDATE silver_digital_session SET customer_id = (SELECT max(customer_id) FROM silver_customer) WHERE session_id = (SELECT session_id FROM {PAY} WHERE session_id IS NOT NULL LIMIT 1)",
            "payment_session_belongs_to_payer",
        ),
        (
            f"INSERT INTO {PAY} SELECT * FROM {PAY} WHERE transaction_id = {WIRE_OUT}",
            "no_duplicate_payments",
        ),
        (
            "UPDATE silver_investigation_case_history SET closed_date = '2026-09-01' WHERE rowid = 1",
            "history_ends_before_monitoring",
        ),
        (
            "UPDATE silver_alert_history SET raised_date = '2026-01-01' WHERE alert_history_id IN (SELECT alert_history_id FROM silver_alert_history_transaction)",
            "past_alert_payments_are_earlier_and_own",
        ),
        ("UPDATE silver_alert_history SET alert_reason = 'STRUCTURING' WHERE rowid = 1", "check:"),
        ("UPDATE eval_scenario_entity SET entity_role = 'MASTERMIND' WHERE rowid = 1", "check:"),
        (
            "UPDATE eval_scenario_record SET record_id = 'TXN_NONE' WHERE rowid = 1",
            "scenario_record_exists",
        ),
        ("DELETE FROM eval_scenario WHERE rowid = 1", "all_12_typologies_with_look_alikes"),
        (f"DELETE FROM {PAY} WHERE transaction_id = {WIRE_OUT}", "row_count_is_10000"),
        (
            "UPDATE silver_counterparty SET country_code = 'XH' WHERE country_code = 'US'",
            "counterparty_country_matches",
        ),
        (
            "UPDATE silver_trade_invoice SET issue_date = '2026-09-27'",
            "shipment_not_before_invoice",
        ),
        # Four mistakes the review found in the real data, which no rule had asked about.
        (
            "UPDATE silver_restricted_customer_pii SET date_of_birth = '2020-01-01' WHERE date_of_birth IS NOT NULL",
            "customer_was_an_adult_when_joining",
        ),
        (
            "UPDATE silver_restricted_customer_pii SET date_of_birth = '2026-01-01' WHERE customer_id IN (SELECT owner_customer_id FROM silver_business_ownership)",
            "company_owner_was_an_adult",
        ),
        (
            f"UPDATE silver_account SET account_status = 'DORMANT' WHERE account_id IN (SELECT originator_account_id FROM {PAY})",
            "no_payment_on_a_dormant_account",
        ),
        (
            "UPDATE silver_business SET employee_count = 0",
            "no_wages_from_a_company_without_employees",
        ),
    ],
)
def test_damaged_data_is_caught(data, damage, rule):
    assert data.db.execute(damage).rowcount > 0, "the damage changed nothing"
    failed = {r.rule_id for r in checks.run_all(data, PILOT) if not r.passed}
    assert any(name == rule or (rule.endswith(":") and name.startswith(rule)) for name in failed), (
        failed
    )


@pytest.mark.parametrize(
    "text, kind",
    [
        ("12.345", "DECIMAL(18,2)"),
        ("abc", "DECIMAL(18,2)"),
        ("NaN", "DECIMAL(18,2)"),
        ("12345678901234567.00", "DECIMAL(18,2)"),
        ("2026-13-01", "DATE"),
        ("2026-01-01 10:00", "TIMESTAMP"),
        ("yes", "BOOLEAN"),
        ("1.5", "INT"),
    ],
)
def test_badly_typed_values_are_refused(text, kind):
    with pytest.raises(ValueError):
        loader.convert(text, kind)


@pytest.mark.parametrize(
    "column, value, rule",
    [
        ("reference_text", "this is a structuring test", "no_answer_words_in_values"),
        ("reference_text", "SCENARIO_ID", "no_scenario_id_in_any_value"),
        ("is_suspicious", "true", "no_answer_like_column_names"),
    ],
)
def test_an_answer_that_reaches_the_input_files_is_caught(data, column, value, rule):
    if value == "SCENARIO_ID":
        value = data.one("SELECT scenario_id FROM eval_scenario LIMIT 1")
    data.landing["payment_transaction"][0][column] = value
    assert rule in {r.rule_id for r in leakage.separation(data) if not r.passed}


# ── the evidence checks must be able to say no ──
def _records(table: str, key: str, record_type: str) -> str:
    return (
        f"{key} IN (SELECT record_id FROM eval_scenario_record e JOIN eval_scenario s USING (scenario_id) "
        f"WHERE s.is_illicit = 1 AND s.typology_code = ? AND e.record_type = '{record_type}')"
    )


MINE = _records(PAY, "transaction_id", "TRANSACTION")
COMPANIES = (
    "business_id IN (SELECT e.entity_id FROM eval_scenario_entity e JOIN eval_scenario s USING (scenario_id) "
    "WHERE e.entity_type = 'BUSINESS' AND s.is_illicit = 1 AND s.typology_code = ?)"
)


@pytest.mark.parametrize(
    "typology, damage",
    [
        (
            "STRUCTURING",
            f"UPDATE {PAY} SET amount_usd = 500 WHERE transaction_type = 'CASH_DEPOSIT' AND {MINE}",
        ),
        ("LAYERING", f"UPDATE {PAY} SET beneficiary_country_code = 'US' WHERE {MINE}"),
        (
            "MONEY_MULE",
            f"UPDATE {PAY} SET originator_counterparty_id = 'ONE_SENDER' WHERE originator_counterparty_id IS NOT NULL AND {MINE}",
        ),
        (
            "FUNNEL_ACCOUNT",
            f"UPDATE {PAY} SET event_ts = '2026-09-27 00:00:00' WHERE originator_account_id IS NOT NULL AND {MINE}",
        ),
        ("SHELL_COMPANY", f"UPDATE silver_business SET employee_count = 50 WHERE {COMPANIES}"),
        (
            "TRADE_BASED",
            f"UPDATE silver_trade_invoice SET unit_price = 1, quantity = 0 WHERE {_records('', 'invoice_id', 'INVOICE')}",
        ),
        (
            "CASH_INTENSIVE",
            f"UPDATE silver_business SET expected_monthly_cash_usd = 10000000 WHERE {COMPANIES}",
        ),
        (
            "CRYPTO_CYCLING",
            f"UPDATE {PAY} SET event_ts = '2026-09-27 00:00:00' WHERE transaction_type = 'CRYPTO_OFFRAMP' AND {MINE}",
        ),
        (
            "REAL_ESTATE",
            f"UPDATE {PAY} SET originator_counterparty_id = (SELECT min(counterparty_id) FROM silver_counterparty) WHERE originator_counterparty_id IS NOT NULL AND {MINE}",
        ),
        (
            "LUXURY_ASSET",
            f"UPDATE {PAY} SET event_ts = '2026-04-01 00:00:00' WHERE beneficiary_account_id IS NOT NULL AND {MINE}",
        ),
        ("HAWALA", f"UPDATE {PAY} SET invoice_id = 'INV_PAPER' WHERE {MINE}"),
        (
            "SANCTIONS_EVASION",
            "UPDATE silver_watchlist_entry SET listed_name = 'Nothing Alike' WHERE ? IS NOT NULL",
        ),
    ],
)
def test_removing_the_behaviour_makes_the_evidence_check_fail(data, typology, damage):
    assert data.db.execute(damage, (typology,)).rowcount > 0, "the damage changed nothing"
    laundering = [f for f in evidence.examine(data) if f.typology == typology and f.illicit]
    assert laundering and not any(f.full for f in laundering)


# ── judging stories on everything their accounts did ──
def test_checks_can_read_whole_accounts_without_crashing(clean):
    """A review found a check that assumed the first payment was money going out, and others that crashed."""
    for margin in (0, 7, 60):
        assert len(evidence.examine(clean, margin)) == 144


def test_the_report_shows_the_whole_account_view(folder):
    outcome = run_checks(folder)
    assert set(outcome.whole) == {0, 7}
    for shown, stories, matching, look_alikes in outcome.whole.values():
        assert (stories, look_alikes) == (24, 120) and 0 <= shown <= stories and matching == 0
    text = render(outcome)
    assert "judges only the payments the answer key lists" in text


# ── shortcut (leak) tests ──
def test_the_ranking_score_knows_perfect_useless_and_impossible():
    assert leakage.auc([1, 2, 3, 4], [False, False, True, True])[0] == 1.0
    assert leakage.auc([4, 3, 2, 1], [False, False, True, True])[0] == 0.0
    assert leakage.auc([7, 7, 7, 7], [True, False, True, False])[0] == 0.5
    with pytest.raises(ValueError):
        leakage.auc([1, 2], [True, True])


def test_a_planted_shortcut_is_caught(data):
    """Give the risk rating away on purpose: only laundering customers become HIGH."""
    data.db.execute("UPDATE silver_kyc_profile SET risk_rating = 'LOW'")
    data.db.execute(
        "UPDATE silver_kyc_profile SET risk_rating = 'HIGH' WHERE customer_id IN (SELECT e.entity_id FROM "
        "eval_scenario_entity e JOIN eval_scenario s USING (scenario_id) WHERE e.entity_type = 'CUSTOMER' AND s.is_illicit = 1)"
    )
    caught = {c.feature_name for c in leakage.shortcuts(data, PILOT) if not c.passed}
    assert {"kyc_risk_rating", "rated_high_risk"} <= caught


def test_shortcut_limits_only_block_from_the_s1_size():
    assert not leakage.enforced(PILOT) and leakage.enforced(GeneratorConfig(customers=10_000))


# ── the report ──
def test_the_report_states_the_measured_results(folder):
    outcome = run_checks(folder)
    assert outcome.usable
    text = render(outcome)
    assert "**No blocking problem found.**" in text and "informational only" in text
    assert (
        f"{len(outcome.rules)} rules ran" in text
        and "These checks run **on this computer**" in text
    )
    assert "landing/payment_transaction | 10,000" in text


def test_the_check_command_saves_results_and_succeeds(folder, tmp_path):
    assert main(["check", "--out", str(folder), "--report", str(tmp_path / "r.md")]) == 0
    assert (tmp_path / "r.md").is_file()
    saved = list((folder / "monitoring" / "data_quality_result").glob("*.parquet"))
    assert saved and all(r["passed"] == "true" for r in writer.read_rows(saved[0]))
    assert list((folder / "eval" / "_results" / "leakage_check").glob("*.parquet"))


def test_every_saved_result_points_to_a_recorded_run_and_obeys_the_model(folder, tmp_path):
    """A review found check results pointing to a run that was never recorded."""
    assert main(["check", "--out", str(folder), "--report", str(tmp_path / "r.md")]) == 0

    def saved(area: str) -> list[dict]:
        return [r for path in (folder / area).glob("*.parquet") for r in writer.read_rows(path)]

    runs = saved("monitoring/pipeline_run")
    quality, leaks = saved("monitoring/data_quality_result"), saved("eval/_results/leakage_check")
    recorded = {r["run_id"] for r in runs}
    assert {r["run_id"] for r in quality} <= recorded
    assert {r["check_run_id"] for r in leaks} <= recorded
    for name, rows in (
        ("monitoring.pipeline_run", runs),
        ("monitoring.data_quality_result", quality),
        ("eval.leakage_check", leaks),
    ):
        columns = [c["name"] for c in model.tables()[name]["columns"]]
        assert rows and all(list(r) == columns for r in rows), name


# ── added by the review of the Databricks part (D-070) ──
def saved_rows(base, area: str) -> list[dict]:
    return [r for path in (base / area).glob("*.parquet") for r in writer.read_rows(path)]


def test_nothing_about_the_answer_key_is_saved_under_monitoring(tmp_path):
    """Detection can read monitoring. A review found rows there naming the answer tables and their sizes."""
    out = tmp_path / "data"
    writer.generate(GeneratorConfig(), out)
    assert main(["check", "--out", str(out), "--report", str(tmp_path / "r.md")]) == 0
    public = saved_rows(out, "monitoring/data_quality_result")
    private = saved_rows(out, "eval/_results/answer_quality_result")
    assert public and private
    assert not [r for r in public if r["table_name"].startswith("eval.")]
    words = ("scenario", "answer", "illicit", "look_alike", "typolog_cover")
    assert not [r for r in public if any(w in r["rule_id"] for w in words)]
    assert {r["table_name"] for r in private} >= {"eval.scenario", "eval.scenario_record", "landing"}
    # Nothing is lost: the two files together hold every rule exactly once.
    outcome = run_checks(out)
    assert len(public) + len(private) == len(outcome.rules) + len(outcome.separation)


def test_run_records_under_monitoring_do_not_reveal_the_answer_row_count(tmp_path):
    """Total rows written minus input rows used to equal the number of answer-key rows."""
    out = tmp_path / "data"
    writer.generate(GeneratorConfig(), out)
    receipts = [json.loads(p.read_text()) for p in (out / "_checkpoints").glob("*.json")]
    files = [(name, f["rows"]) for r in receipts for name, f in r["files"].items()]
    input_rows = sum(n for name, n in files if name.startswith("landing/"))
    assert input_rows < sum(n for _, n in files)
    runs = saved_rows(out, "monitoring/pipeline_run")
    assert sum(int(r["rows_out"]) for r in runs) == input_rows
    assert main(["check", "--out", str(out), "--report", str(tmp_path / "r.md")]) == 0
    check_run = next(
        r
        for r in saved_rows(out, "monitoring/pipeline_run")
        if r["pipeline_name"] == "synthetic_data_checks"
    )
    assert int(check_run["rows_out"]) == len(saved_rows(out, "monitoring/data_quality_result"))
