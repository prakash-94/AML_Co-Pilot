"""Data-quality rules. The table rules come straight from the approved model (types, required values,
keys, links and CHECK rules). The pipeline rules and extra data rules below are written as queries that
return the FAILING rows, so each can later run as Spark SQL with small changes.
"""

from collections import Counter
from dataclasses import dataclass

from aml_platform import model
from aml_platform.generator.c6.plan import part_items
from aml_platform.generator.config import GeneratorConfig
from aml_platform.quality.loader import Dataset, sql_name
from aml_platform.quality.sql_rules import table_rule_queries


@dataclass(frozen=True)
class Result:
    """One rule's outcome. BLOCK means the data must not be used while rows fail."""

    table: str
    rule_id: str
    rows_checked: int
    rows_failed: int
    severity: str = "BLOCK"

    @property
    def passed(self) -> bool:
        """True when no row fails."""
        return self.rows_failed == 0


def _loaded_tables(data: Dataset) -> dict[str, dict]:
    """Output: the model tables that were loaded."""
    present = {r[0] for r in data.rows("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return {full: t for full, t in model.tables(data.data_model).items() if sql_name(full) in present}


def table_rules(data: Dataset) -> list[Result]:
    """Output: results for types, required values, unique keys, links and CHECK rules of every loaded table."""
    results, tables = [], _loaded_tables(data)
    for full, table in tables.items():
        count = data.one(f"SELECT count(*) FROM {sql_name(full)}")
        bad_types = sum(n for (t, _), n in data.type_errors.items() if t == full)
        results.append(Result(full, "valid_types", count, bad_types))
        for rule_id, query in table_rule_queries(full, table, tables):
            results.append(Result(full, rule_id, count, data.one(query)))
    return results


_PAYMENT = "silver_payment_transaction"
_OWN_HOLDER = "SELECT 1 FROM silver_account_holder h WHERE h.account_id = {account} AND h.customer_id = {customer}"

# rule id -> (table, query returning the failing rows)
PIPELINE_QUERIES = {
    "one_pii_and_kyc_per_customer": (
        "silver.customer",
        """
        SELECT customer_id FROM silver_customer c WHERE (SELECT count(*) FROM silver_restricted_customer_pii p WHERE p.customer_id = c.customer_id) <> 1
        OR NOT EXISTS (SELECT 1 FROM silver_kyc_profile k WHERE k.customer_id = c.customer_id)""",
    ),
    "individual_has_birth_date": (
        "silver.customer",
        """
        SELECT c.customer_id FROM silver_customer c JOIN silver_restricted_customer_pii p USING (customer_id)
        WHERE c.customer_type = 'INDIVIDUAL' AND p.date_of_birth IS NULL""",
    ),
    "one_current_kyc_version": (
        "silver.kyc_profile",
        """
        SELECT customer_id FROM silver_kyc_profile GROUP BY customer_id HAVING sum(is_current) <> 1""",
    ),
    "kyc_periods_do_not_overlap": (
        "silver.kyc_profile",
        """
        SELECT a.customer_id FROM silver_kyc_profile a JOIN silver_kyc_profile b
        ON a.customer_id = b.customer_id AND a.kyc_profile_id < b.kyc_profile_id
        AND a.valid_from < coalesce(b.valid_to, '9999-12-31') AND b.valid_from < coalesce(a.valid_to, '9999-12-31')""",
    ),
    "account_has_a_holder": (
        "silver.account",
        """
        SELECT account_id FROM silver_account a WHERE NOT EXISTS (SELECT 1 FROM silver_account_holder h WHERE h.account_id = a.account_id)""",
    ),
    "one_primary_holder": (
        "silver.account",
        """
        SELECT a.account_id FROM silver_account a WHERE (SELECT count(*) FROM silver_account_holder h
        WHERE h.account_id = a.account_id AND h.holder_role = 'PRIMARY' AND h.valid_to IS NULL) <> 1""",
    ),
    "every_customer_has_an_account": (
        "silver.customer",
        """
        SELECT customer_id FROM silver_customer c WHERE NOT EXISTS
        (SELECT 1 FROM silver_account_holder h WHERE h.customer_id = c.customer_id AND h.holder_role = 'PRIMARY')""",
    ),
    "holder_periods_do_not_overlap": (
        "silver.account_holder",
        """
        SELECT a.account_id FROM silver_account_holder a JOIN silver_account_holder b ON a.account_id = b.account_id
        AND a.customer_id = b.customer_id AND a.holder_role = b.holder_role AND a.valid_from < b.valid_from
        AND b.valid_from < coalesce(a.valid_to, '9999-12-31')""",
    ),
    "current_ownership_at_most_100": (
        "silver.business_ownership",
        """
        SELECT business_id FROM silver_business_ownership WHERE role = 'OWNER' AND valid_to IS NULL
        GROUP BY business_id HAVING sum(ownership_percent) > 100.001""",
    ),
    "exchange_rate_exists_and_converts": (
        "silver.payment_transaction",
        f"""
        SELECT transaction_id FROM {_PAYMENT} p WHERE p.amount_usd IS NULL OR NOT EXISTS
        (SELECT 1 FROM silver_fx_rate r WHERE r.rate_date = p.fx_rate_date AND r.from_currency = p.currency_code
         AND r.to_currency = 'USD' AND abs(p.amount * r.rate - p.amount_usd) <= 0.011)""",
    ),
    "usd_rate_is_one": (
        "silver.fx_rate",
        "SELECT rate_date FROM silver_fx_rate WHERE from_currency = 'USD' AND rate <> 1",
    ),
    "payment_inside_account_life": (
        "silver.payment_transaction",
        f"""
        SELECT p.transaction_id FROM {_PAYMENT} p JOIN silver_account a
        ON a.account_id IN (p.originator_account_id, p.beneficiary_account_id)
        WHERE p.event_date < a.opened_date OR (a.closed_date IS NOT NULL AND p.event_date > a.closed_date)""",
    ),
    "reversal_matches_an_earlier_payment": (
        "silver.payment_transaction",
        f"""
        SELECT r.transaction_id FROM {_PAYMENT} r LEFT JOIN {_PAYMENT} o ON o.transaction_id = r.reversal_of_transaction_id
        WHERE r.reversal_of_transaction_id IS NOT NULL AND (o.transaction_id IS NULL OR o.event_ts >= r.event_ts
        OR o.amount <> r.amount OR o.currency_code <> r.currency_code OR o.transaction_status <> 'REVERSED')""",
    ),
    "payment_currency_matches_account": (
        "silver.payment_transaction",
        f"""
        SELECT p.transaction_id FROM {_PAYMENT} p JOIN silver_account a
        ON a.account_id = coalesce(p.originator_account_id, p.beneficiary_account_id)
        WHERE p.currency_code <> a.currency_code AND p.reversal_of_transaction_id IS NULL""",
    ),
    "payment_not_before_booking_or_posted_early": (
        "silver.payment_transaction",
        f"SELECT transaction_id FROM {_PAYMENT} WHERE posted_ts IS NOT NULL AND posted_ts < event_ts",
    ),
    "payment_amount_is_plausible": (
        "silver.payment_transaction",
        f"SELECT transaction_id FROM {_PAYMENT} WHERE amount_usd < 0.01 OR amount_usd > 10000000",
    ),
    "counterparty_country_matches": (
        "silver.payment_transaction",
        f"""
        SELECT p.transaction_id FROM {_PAYMENT} p JOIN silver_counterparty c
        ON c.counterparty_id IN (p.originator_counterparty_id, p.beneficiary_counterparty_id)
        WHERE c.country_code <> CASE WHEN c.counterparty_id = p.originator_counterparty_id
        THEN p.originator_country_code ELSE p.beneficiary_country_code END""",
    ),
    "counterparty_known_before_payment": (
        "silver.payment_transaction",
        f"""
        SELECT p.transaction_id FROM {_PAYMENT} p JOIN silver_counterparty c
        ON c.counterparty_id IN (p.originator_counterparty_id, p.beneficiary_counterparty_id) WHERE p.event_date < c.first_seen_date""",
    ),
    "payment_session_belongs_to_payer": (
        "silver.payment_transaction",
        f"""
        SELECT p.transaction_id FROM {_PAYMENT} p JOIN silver_digital_session s ON s.session_id = p.session_id
        WHERE s.session_ts > p.event_ts OR NOT EXISTS ({_OWN_HOLDER.format(account="p.originator_account_id", customer="s.customer_id")})""",
    ),
    "session_device_already_known": (
        "silver.digital_session",
        """
        SELECT s.session_id FROM silver_digital_session s JOIN silver_device d USING (device_id) WHERE s.session_ts < d.first_seen_at""",
    ),
    "invoice_payment_is_between_its_parties": (
        "silver.payment_transaction",
        f"""
        SELECT p.transaction_id FROM {_PAYMENT} p JOIN silver_trade_invoice i USING (invoice_id)
        LEFT JOIN silver_counterparty c ON c.counterparty_id = coalesce(p.beneficiary_counterparty_id, p.originator_counterparty_id)
        WHERE c.business_id IS NULL OR c.business_id NOT IN (i.seller_business_id, i.buyer_business_id)
        OR NOT EXISTS (SELECT 1 FROM silver_account_holder h JOIN silver_customer u USING (customer_id)
        WHERE h.account_id = coalesce(p.originator_account_id, p.beneficiary_account_id) AND h.holder_role = 'PRIMARY'
        AND u.business_id IN (i.seller_business_id, i.buyer_business_id))""",
    ),
    "shipment_not_before_invoice": (
        "silver.shipment",
        """
        SELECT s.shipment_id FROM silver_shipment s JOIN silver_trade_invoice i USING (invoice_id) WHERE s.ship_date < i.issue_date""",
    ),
    "crypto_link_matches_payment_type": (
        "silver.crypto_event",
        f"""
        SELECT e.crypto_event_id FROM silver_crypto_event e JOIN {_PAYMENT} p ON p.transaction_id = e.linked_transaction_id
        WHERE (e.event_type = 'BUY' AND p.transaction_type <> 'CRYPTO_ONRAMP')
        OR (e.event_type = 'SELL' AND p.transaction_type <> 'CRYPTO_OFFRAMP') OR e.event_type NOT IN ('BUY','SELL')
        OR abs(e.value_usd - p.amount_usd) > max(1.0, p.amount_usd * 0.01)""",
    ),
    "past_alert_payments_are_earlier_and_own": (
        "silver.alert_history_transaction",
        f"""
        SELECT t.alert_history_id FROM silver_alert_history_transaction t JOIN silver_alert_history a USING (alert_history_id)
        JOIN {_PAYMENT} p USING (transaction_id) WHERE p.event_date >= a.raised_date OR NOT EXISTS
        (SELECT 1 FROM silver_account_holder h WHERE h.customer_id = a.primary_customer_id
         AND h.account_id IN (p.originator_account_id, p.beneficiary_account_id))""",
    ),
    "past_case_accounts_belong_to_subject": (
        "silver.investigation_case_account",
        """
        SELECT x.case_id FROM silver_investigation_case_account x JOIN silver_investigation_case_history c USING (case_id)
        WHERE NOT EXISTS (SELECT 1 FROM silver_account_holder h WHERE h.account_id = x.account_id AND h.customer_id = c.primary_customer_id)""",
    ),
    "no_duplicate_payments": (
        "silver.payment_transaction",
        f"""
        SELECT count(*) FROM {_PAYMENT} GROUP BY event_ts, transaction_type, amount, currency_code, originator_account_id,
        originator_counterparty_id, beneficiary_account_id, beneficiary_counterparty_id HAVING count(*) > 1""",
    ),
    "scenario_entity_exists": (
        "eval.scenario_entity",
        """
        SELECT entity_id FROM eval_scenario_entity e WHERE NOT EXISTS (SELECT 1 FROM (
          SELECT 'CUSTOMER' AS k, customer_id AS id FROM silver_customer UNION ALL SELECT 'ACCOUNT', account_id FROM silver_account
          UNION ALL SELECT 'BUSINESS', business_id FROM silver_business UNION ALL SELECT 'COUNTERPARTY', counterparty_id FROM silver_counterparty
          UNION ALL SELECT 'DEVICE', device_id FROM silver_device UNION ALL SELECT 'WALLET', wallet_id FROM silver_crypto_wallet) x
          WHERE x.k = e.entity_type AND x.id = e.entity_id)""",
    ),
    "scenario_record_exists": (
        "eval.scenario_record",
        f"""
        SELECT record_id FROM eval_scenario_record e WHERE NOT EXISTS (SELECT 1 FROM (
          SELECT 'TRANSACTION' AS k, transaction_id AS id FROM {_PAYMENT} UNION ALL SELECT 'SESSION', session_id FROM silver_digital_session
          UNION ALL SELECT 'INVOICE', invoice_id FROM silver_trade_invoice UNION ALL SELECT 'SHIPMENT', shipment_id FROM silver_shipment
          UNION ALL SELECT 'CRYPTO_EVENT', crypto_event_id FROM silver_crypto_event) x WHERE x.k = e.record_type AND x.id = e.record_id)""",
    ),
}


# Promises about THIS synthetic bank only. They must NOT move into the Silver pipeline: in real data each
# of these can happen, and some are warning signs, so rejecting such rows would throw evidence away.
GENERATOR_QUERIES = {
    "customer_was_an_adult_when_joining": (
        "silver.customer",
        """
        SELECT c.customer_id FROM silver_customer c JOIN silver_restricted_customer_pii p USING (customer_id)
        WHERE p.date_of_birth > date(c.onboarding_date, '-18 years')""",
    ),
    "company_owner_was_an_adult": (
        "silver.business_ownership",
        """
        SELECT o.ownership_id FROM silver_business_ownership o JOIN silver_restricted_customer_pii p
        ON p.customer_id = o.owner_customer_id WHERE p.date_of_birth > date(o.valid_from, '-18 years')""",
    ),
    "no_payment_on_a_dormant_account": (
        "silver.payment_transaction",
        """
        SELECT p.transaction_id FROM silver_payment_transaction p JOIN silver_account a
        ON a.account_id IN (p.originator_account_id, p.beneficiary_account_id)
        WHERE a.account_status = 'DORMANT' AND p.transaction_status = 'COMPLETED'""",
    ),
    "no_two_customers_share_an_email": (
        "silver.customer",
        """
        SELECT email_token FROM silver_restricted_customer_pii WHERE email_token IS NOT NULL
        GROUP BY email_token HAVING count(*) > 1""",
    ),
    "no_two_customers_share_a_phone_number": (
        "silver.customer",
        """
        SELECT phone_token FROM silver_restricted_customer_pii WHERE phone_token IS NOT NULL
        GROUP BY phone_token HAVING count(*) > 1""",
    ),
    "no_two_customers_share_a_national_id": (
        "silver.customer",
        """
        SELECT national_id_token FROM silver_restricted_customer_pii WHERE national_id_token IS NOT NULL
        GROUP BY national_id_token HAVING count(*) > 1""",
    ),
    "no_wages_from_a_company_without_employees": (
        "silver.payment_transaction",
        """
        SELECT p.transaction_id FROM silver_payment_transaction p JOIN silver_account_holder h
        ON h.account_id = p.originator_account_id AND h.holder_role = 'PRIMARY'
        JOIN silver_customer c USING (customer_id) JOIN silver_business b USING (business_id)
        JOIN silver_counterparty y ON y.counterparty_id = p.beneficiary_counterparty_id
        WHERE y.category_code = 'PAYROLL' AND b.employee_count = 0""",
    ),
}


# c6 stories also settle invoices between two customers of the bank (a circle of companies, D-150). The rule above assumes
# one side is outside the bank and is left exactly as it was for the first generator's data; this one replaces it for DM2 only.
C6_QUERIES = {
    "invoice_payment_is_between_its_parties": (
        "silver.payment_transaction",
        f"""
        SELECT p.transaction_id FROM {_PAYMENT} p JOIN silver_trade_invoice i USING (invoice_id)
        LEFT JOIN silver_counterparty c ON c.counterparty_id = coalesce(p.beneficiary_counterparty_id, p.originator_counterparty_id)
        WHERE ((p.originator_account_id IS NULL OR p.beneficiary_account_id IS NULL)
        AND (c.business_id IS NULL OR c.business_id NOT IN (i.seller_business_id, i.buyer_business_id)))
        OR NOT EXISTS (SELECT 1 FROM silver_account_holder h JOIN silver_customer u USING (customer_id)
        WHERE h.account_id = coalesce(p.originator_account_id, p.beneficiary_account_id) AND h.holder_role = 'PRIMARY'
        AND u.business_id IN (i.seller_business_id, i.buyer_business_id))
        OR (p.originator_account_id IS NOT NULL AND p.beneficiary_account_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM silver_account_holder h JOIN silver_customer u USING (customer_id)
        WHERE h.account_id = p.beneficiary_account_id AND h.holder_role = 'PRIMARY'
        AND u.business_id IN (i.seller_business_id, i.buyer_business_id)))""",
    ),
}


def pipeline_rules(data: Dataset) -> list[Result]:
    """Output: results of the rules that span rows or tables, including the synthetic-data promises."""
    results = []
    scoped = C6_QUERIES if data.data_model == "DM2" else {}
    for rule_id, (table, query) in {**PIPELINE_QUERIES, **GENERATOR_QUERIES, **scoped}.items():
        total = data.one(f"SELECT count(*) FROM {sql_name(table)}")
        results.append(Result(table, rule_id, total, len(data.rows(query))))
    return results


def period_rules(data: Dataset, cfg: GeneratorConfig, parts: int = 1) -> list[Result]:
    """Input: the data, the settings of the whole dataset and its number of parts.

    Output: results of rules about dates, sizes, repeated rows and pattern coverage.
    """
    start, end, watch = (
        cfg.period_start.isoformat(),
        cfg.period_end.isoformat(),
        cfg.day(cfg.history_days).isoformat(),
    )
    results = []

    def add(table: str, rule_id: str, checked: int, failed: int) -> None:
        """Records one result."""
        results.append(Result(table, rule_id, checked, failed))

    for table, column in (
        ("silver.payment_transaction", "event_date"),
        ("silver.digital_session", "session_date"),
        ("silver.crypto_event", "event_date"),
    ):
        name = sql_name(table)
        add(
            table,
            "date_inside_period",
            data.one(f"SELECT count(*) FROM {name}"),
            data.one(f"SELECT count(*) FROM {name} WHERE {column} < ? OR {column} > ?", start, end),
        )
    for table in ("silver.investigation_case_history", "silver.alert_history"):
        name = sql_name(table)
        add(
            table,
            "history_ends_before_monitoring",
            data.one(f"SELECT count(*) FROM {name}"),
            data.one(f"SELECT count(*) FROM {name} WHERE closed_date >= ?", watch),
        )
    scenarios = data.one("SELECT count(*) FROM eval_scenario")
    add(
        "eval.scenario",
        "patterns_inside_monitoring_period",
        scenarios,
        data.one(
            "SELECT count(*) FROM eval_scenario WHERE start_date < ? OR end_date > ?", watch, end
        ),
    )
    for table, expected in (
        ("silver.customer", cfg.customers),
        ("silver.account", cfg.accounts),
        ("silver.payment_transaction", cfg.payments),
    ):
        found = data.one(f"SELECT count(*) FROM {sql_name(table)}")
        add(table, f"row_count_is_{expected}", expected, abs(found - expected))
    add(
        "landing",
        "no_identical_rows",
        sum(len(r) for r in data.landing.values()),
        sum(
            len(rows) - len({tuple(sorted(r.items())) for r in rows})
            for rows in data.landing.values()
        ),
    )
    wrong = 0
    planned = c6_planned_counts(cfg, parts) if cfg.profile == "c6" else {}
    for code, _ in model.typologies():
        illicit = data.one(
            "SELECT count(*) FROM eval_scenario WHERE typology_code = ? AND is_illicit = 1", code
        )
        innocent = data.one(
            "SELECT count(*) FROM eval_scenario WHERE typology_code = ? AND is_illicit = 0", code
        )
        expected = (
            planned.get((code, True), 0), planned.get((code, False), 0)
        ) if planned else (cfg.illicit_per_typology, cfg.illicit_per_typology * cfg.lookalikes_per_illicit)
        wrong += (illicit, innocent) != expected
    add("eval.scenario", "all_12_typologies_with_look_alikes", len(model.typologies()), wrong)
    add(
        "eval.scenario_entity",
        "customer_in_at_most_one_scenario",
        data.one(
            "SELECT count(DISTINCT entity_id) FROM eval_scenario_entity WHERE entity_type = 'CUSTOMER'"
        ),
        data.one(
            "SELECT count(*) FROM (SELECT entity_id FROM eval_scenario_entity WHERE entity_type = 'CUSTOMER' "
            "GROUP BY entity_id HAVING count(DISTINCT scenario_id) > 1)"
        ),
    )
    return results


def c6_planned_counts(cfg: GeneratorConfig, parts: int) -> Counter:
    """Input: c6 settings and the number of parts. Output: (typology, laundering?) -> how many scenarios the plan holds."""
    return Counter((i.typology, i.illicit) for part in range(1, parts + 1) for i in part_items(cfg, part))


def run_all(data: Dataset, cfg: GeneratorConfig, parts: int = 1) -> list[Result]:
    """Output: every data-quality result."""
    return table_rules(data) + pipeline_rules(data) + period_rules(data, cfg, parts)
