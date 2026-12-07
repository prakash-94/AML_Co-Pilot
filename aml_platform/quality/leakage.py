"""Does anything give the answer away? (D-045)

Two kinds of test:
1. Separation: the files detection may read contain no answer column, no scenario id and no answer words.
2. Shortcuts: can one personal fact, or one simple yes/no rule, pick out the laundering customers?
With only a few dozen laundering customers (the pilot) the shortcut numbers swing by chance, so they are
reported but only enforced from the S1 size (10,000 customers) upward.
"""

import math
import re
from dataclasses import dataclass
from datetime import date

from aml_platform.generator.config import GeneratorConfig
from aml_platform.quality.checks import Result
from aml_platform.quality.loader import Dataset

ENFORCE_FROM_CUSTOMERS = 10_000
# Look-alike stories wanted for each laundering one: 5 for the first generator, and the 2 approved for stage 6C (D-140, D-151).
LOOK_ALIKES_NEEDED = {"v1": 5.0, "c6": 2.0}
AUC_LOW, AUC_HIGH = 0.40, 0.60
PEOPLE_ONLY = ("date_of_birth", "declared_income")
# Measured separately among individuals and among companies. Companies move far more money than people
# and several patterns need a company, so one measure over everyone mostly measured "is a company",
# which the yes/no rule "is_a_business" watches on its own. Approved by the owner, see D-085.
BY_CUSTOMER_TYPE = ("expected_monthly_volume",)
# Fact -> the pattern that works through it. That pattern's laundering customers are left out of the
# measure, so the test shows whether the fact gives away anything ELSE (design exception L4a, D-085).
PART_OF_A_PATTERN = {"onboarding_date": "MONEY_MULE"}
# The reference list of typology names is allowed to name typologies; it lists them for every customer alike.
WORD_SCAN_EXEMPT = ("ref_typology",)
ANSWER_WORDS = re.compile(
    r"launder|scenario|illicit|suspicio|suspect|look.?alike|ground.?truth|\bmules?\b|structuring|smurf|layering|funnel|"
    r"\bshell\b|hawala|sanction|evasion|trade.based|planted|\blabel\b",
    re.IGNORECASE,
)
ANSWER_COLUMNS = re.compile(
    r"scenario|illicit|suspicious|ground_truth|label|typology_result", re.IGNORECASE
)


def separation(data: Dataset) -> list[Result]:
    """Output: checks that nothing in the landing files names or points to the answers."""
    ids = {r["scenario_id"] for r in data.rows("SELECT scenario_id FROM eval_scenario")}
    cells = rows = named_columns = linked = worded = 0
    for feed, items in data.landing.items():
        rows += len(items)
        named_columns += sum(bool(ANSWER_COLUMNS.search(c)) for c in (items[0] if items else {}))
        for item in items:
            for value in item.values():
                if value is None:
                    continue
                cells += 1
                linked += value in ids
                worded += feed not in WORD_SCAN_EXEMPT and bool(ANSWER_WORDS.search(value))
    words_in_names = sum(
        bool(ANSWER_WORDS.search(f)) for f in data.landing if f not in WORD_SCAN_EXEMPT
    )
    return [
        Result("landing", "no_answer_like_column_names", len(data.landing), named_columns),
        Result("landing", "no_scenario_id_in_any_value", cells, linked),
        Result("landing", "no_answer_words_in_values", cells, worded),
        Result("landing", "no_answer_words_in_feed_names", len(data.landing), words_in_names),
    ]


@dataclass(frozen=True)
class LeakCheck:
    """One shortcut test."""

    check_name: str
    feature_name: str
    metric_name: str
    metric_value: float
    max_allowed: float
    passed: bool
    note: str = ""


def auc(scores: list[float], positive: list[bool]) -> tuple[float, float]:
    """Input: one value per customer and whether each is laundering.

    Output: the ranking score (0.5 is a coin toss; ties count half) and its standard error (Hanley-McNeil).
    Raises ValueError when either group is empty.
    """
    wins = sum(positive)
    losses = len(positive) - wins
    if not wins or not losses:
        raise ValueError("both groups need at least one member")
    ordered = sorted(zip(scores, positive))
    rank_sum, index = 0.0, 0
    while index < len(ordered):
        end = index
        while end < len(ordered) and ordered[end][0] == ordered[index][0]:
            end += 1
        rank = (index + end + 1) / 2
        rank_sum += rank * sum(flag for _, flag in ordered[index:end])
        index = end
    a = (rank_sum - wins * (wins + 1) / 2) / (wins * losses)
    q1, q2 = a / (2 - a), 2 * a * a / (1 + a)
    variance = (a * (1 - a) + (wins - 1) * (q1 - a * a) + (losses - 1) * (q2 - a * a)) / (
        wins * losses
    )
    return a, math.sqrt(max(variance, 0.0))


def _illicit_customers(data: Dataset) -> set[str]:
    """Output: customers who take part in a laundering scenario."""
    return {
        r[0]
        for r in data.rows(
            "SELECT e.entity_id FROM eval_scenario_entity e JOIN eval_scenario s USING (scenario_id) "
            "WHERE e.entity_type = 'CUSTOMER' AND s.is_illicit = 1"
        )
    }


def _illicit_customers_of(data: Dataset, typology: str) -> set[str]:
    """Output: customers who take part in a laundering scenario of one pattern."""
    return {
        r[0]
        for r in data.rows(
            "SELECT e.entity_id FROM eval_scenario_entity e JOIN eval_scenario s USING (scenario_id) "
            "WHERE e.entity_type = 'CUSTOMER' AND s.is_illicit = 1 AND s.typology_code = ?",
            typology,
        )
    }


def ranking_checks(data: Dataset, ids: list[str], values: dict, bad: set[str]) -> list["LeakCheck"]:
    """Input: the customers, each fact's value per customer and the laundering customers.

    Output: one test per fact of how well it ranks laundering customers; two for facts measured
    separately by customer type. A group without both kinds of customer cannot be measured and is
    reported as not passed, never as all clear.
    """
    companies = {
        r[0]
        for r in data.rows("SELECT customer_id FROM silver_customer WHERE customer_type = 'BUSINESS'")
    }
    measures = []  # (name, value per customer, who is measured, who counts as laundering, notes)
    for name, per_customer in values.items():
        # Companies have no birth date or personal income. Counting that as zero would really measure
        # "company or person", which the "is_a_business" rule below already tests.
        measured = [c for c in ids if c in per_customer] if name in PEOPLE_ONLY else ids
        notes = ["measured among people only"] if name in PEOPLE_ONLY else []
        if name in BY_CUSTOMER_TYPE:
            for label, group in (
                ("individuals", [c for c in ids if c not in companies]),
                ("companies", [c for c in ids if c in companies]),
            ):
                measures.append(
                    (f"{name}_{label}", per_customer, group, bad, [f"measured among {label} only"])
                )
            continue
        if name in PART_OF_A_PATTERN:
            pattern = PART_OF_A_PATTERN[name]
            left_out = _illicit_customers_of(data, pattern)
            measured = [c for c in measured if c not in left_out]
            notes.append(f"without the laundering customers of {pattern}, which works through it")
        measures.append((name, per_customer, measured, bad, notes))
    found = []
    for name, per_customer, measured, positives, notes in measures:
        flags = [c in positives for c in measured]
        if not any(flags) or all(flags):
            value, passed = 0.5, False
            notes = ["could NOT be measured: the group lacks one of the two kinds", *notes]
        else:
            value, error = auc([per_customer.get(c, 0) or 0 for c in measured], flags)
            passed = AUC_LOW <= value <= AUC_HIGH
            notes = [f"standard error {error:.3f}", *notes]
        found.append(
            LeakCheck(
                "single_fact_ranking",
                name,
                "auc",
                round(value, 4),
                AUC_HIGH,
                passed,
                "; ".join(notes),
            )
        )
    return found


def _column(data: Dataset, query: str) -> dict:
    """Output: customer id -> value, from a query returning those two columns."""
    return {r[0]: r[1] for r in data.rows(query)}


def _link_payments(data: Dataset) -> None:
    """Builds a customer-to-payment table. Joining on "either side" directly cannot use an index and is slow."""
    data.db.execute("DROP TABLE IF EXISTS customer_payment")
    data.db.execute(
        "CREATE TEMP TABLE customer_payment AS "
        + " UNION ".join(
            "SELECT h.customer_id, p.transaction_id FROM silver_account_holder h JOIN silver_payment_transaction p "
            f"ON p.{side}_account_id = h.account_id WHERE h.holder_role = 'PRIMARY'"
            for side in ("originator", "beneficiary")
        )
    )
    data.db.execute("CREATE INDEX ix_customer_payment ON customer_payment (transaction_id)")


def facts(data: Dataset) -> tuple[list[str], dict[str, dict]]:
    """Output: customer ids and, for each non-behaviour fact, its numeric value per customer."""
    ids = [r[0] for r in data.rows("SELECT customer_id FROM silver_customer ORDER BY customer_id")]
    ordinal = lambda value: 0 if value is None else date.fromisoformat(value).toordinal()
    kyc = "SELECT customer_id, {} FROM silver_kyc_profile WHERE is_current = 1"
    count = (
        "SELECT c.customer_id, count(x.primary_customer_id) FROM silver_customer c LEFT JOIN {} x "
        "ON x.primary_customer_id = c.customer_id GROUP BY 1"
    )
    values = {
        "id_sort_order": {c: n for n, c in enumerate(ids)},
        "file_batch": {c: int(data.batch_of[c].split("=")[1]) for c in ids},
        "row_position_in_file": {c: data.position_of[c] for c in ids},
        "onboarding_date": {
            c: ordinal(v)
            for c, v in _column(
                data, "SELECT customer_id, onboarding_date FROM silver_customer"
            ).items()
        },
        "date_of_birth": {
            c: ordinal(v)
            for c, v in _column(
                data,
                "SELECT customer_id, date_of_birth FROM silver_restricted_customer_pii "
                "WHERE date_of_birth IS NOT NULL",
            ).items()
        },
        "kyc_risk_rating": _column(
            data, kyc.format("CASE risk_rating WHEN 'LOW' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END")
        ),
        "politically_exposed": _column(data, kyc.format("is_pep")),
        "declared_income": {
            c: v
            for c, v in _column(data, kyc.format("declared_annual_income_usd")).items()
            if v is not None
        },
        "expected_monthly_volume": _column(data, kyc.format("expected_monthly_volume_usd")),
        "residence_country_risk": _column(
            data,
            "SELECT c.customer_id, CASE k.jurisdiction_risk WHEN 'LOW' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END "
            "FROM silver_customer c JOIN silver_country k ON k.country_code = c.residence_country_code",
        ),
        "past_case_count": _column(data, count.format("silver_investigation_case_history")),
        "past_alert_count": _column(data, count.format("silver_alert_history")),
    }
    return ids, values


# yes/no rule -> query returning the customers it picks.
# "customer_payment" lists each payment once per primary account holder on either side (see _link_payments).
_JOIN = "SELECT x.customer_id FROM customer_payment x JOIN silver_payment_transaction p USING (transaction_id) WHERE "
_PARTY = _JOIN + (
    "EXISTS (SELECT 1 FROM silver_counterparty c WHERE "
    "c.counterparty_id IN (p.originator_counterparty_id, p.beneficiary_counterparty_id) AND {})"
)
_BUSINESS = (
    "SELECT c.customer_id FROM silver_customer c JOIN silver_business b USING (business_id) WHERE "
)
RULES = {
    "has_a_cash_deposit": _JOIN + "p.transaction_type = 'CASH_DEPOSIT'",
    "has_cash_between_7000_and_10000": _JOIN
    + "p.transaction_type = 'CASH_DEPOSIT' AND p.amount_usd >= 7000 AND p.amount_usd < 10000",
    "has_any_outside_party": _JOIN
    + "coalesce(p.originator_counterparty_id, p.beneficiary_counterparty_id) IS NOT NULL",
    "has_a_foreign_payment": _JOIN
    + "(p.originator_country_code <> 'US' OR p.beneficiary_country_code <> 'US')",
    "has_a_wire": _JOIN + "p.transaction_type = 'WIRE'",
    "has_a_crypto_payment": _JOIN + "p.transaction_type IN ('CRYPTO_ONRAMP','CRYPTO_OFFRAMP')",
    "has_an_invoice_payment": _JOIN + "p.invoice_id IS NOT NULL",
    "pays_a_property_or_luxury_seller": _PARTY.format(
        "c.category_code IN ('REAL_ESTATE','LUXURY_GOODS','JEWELLERY','VEHICLES','ART')"
    ),
    "uses_a_money_service": _PARTY.format("c.category_code = 'MONEY_SERVICES'"),
    "shares_a_device": "SELECT DISTINCT a.customer_id FROM silver_digital_session a JOIN silver_digital_session b "
    "ON a.device_id = b.device_id AND a.customer_id <> b.customer_id",
    "uses_a_proxy_address": "SELECT s.customer_id FROM silver_digital_session s JOIN silver_ip_address i USING (ip_id) WHERE i.is_anonymizer = 1",
    "has_a_past_case": "SELECT primary_customer_id FROM silver_investigation_case_history",
    "has_a_past_alert": "SELECT primary_customer_id FROM silver_alert_history",
    "rated_high_risk": "SELECT customer_id FROM silver_kyc_profile WHERE is_current = 1 AND risk_rating = 'HIGH'",
    "is_politically_exposed": "SELECT customer_id FROM silver_kyc_profile WHERE is_current = 1 AND is_pep = 1",
    "is_a_business": "SELECT customer_id FROM silver_customer WHERE customer_type = 'BUSINESS'",
    "has_a_newly_opened_account": "SELECT h.customer_id FROM silver_account_holder h JOIN silver_account a USING (account_id) "
    "WHERE h.holder_role = 'PRIMARY' AND a.opened_date >= date('{start}', '-150 days')",
    "runs_a_cash_business": _BUSINESS + "b.expected_monthly_cash_usd IS NOT NULL",
    "company_with_few_staff": _BUSINESS + "b.employee_count <= 3",
    "company_at_a_shared_address": _BUSINESS + "EXISTS (SELECT 1 FROM silver_business o WHERE "
    "o.registered_address_token = b.registered_address_token AND o.business_id <> b.business_id)",
    "company_with_a_company_director": _BUSINESS
    + "EXISTS (SELECT 1 FROM silver_business_ownership o WHERE o.business_id = b.business_id "
    "AND o.role = 'DIRECTOR' AND o.owner_business_id IS NOT NULL)",
    "lives_in_a_high_risk_country": "SELECT c.customer_id FROM silver_customer c JOIN silver_country k "
    "ON k.country_code = c.residence_country_code WHERE k.jurisdiction_risk = 'HIGH'",
}


def shortcuts(data: Dataset, cfg: GeneratorConfig) -> list[LeakCheck]:
    """Output: every shortcut test, plus look-alike coverage and one informational measure of activity volume."""
    _link_payments(data)
    ids, values = facts(data)
    bad = _illicit_customers(data)
    checks = ranking_checks(data, ids, values, bad)
    for name, query in RULES.items():
        picked = {r[0] for r in data.rows(query.replace("{start}", cfg.period_start.isoformat()))}
        hit = len(picked & bad)
        recall, precision = hit / len(bad), hit / len(picked) if picked else 0.0
        checks.append(
            LeakCheck(
                "yes_no_rule",
                name,
                "precision_when_recall_over_half",
                round(precision, 4),
                0.5,
                not (recall > 0.5 and precision > 0.5),
                f"picks {len(picked)} customers; finds {recall:.0%} of laundering ones; right {precision:.0%} of the time",
            )
        )
    fewest = data.one(
        "SELECT min(innocent * 1.0 / illicit) FROM (SELECT typology_code, sum(is_illicit) AS illicit, "
        "sum(1 - is_illicit) AS innocent FROM eval_scenario GROUP BY typology_code)"
    )
    needed = LOOK_ALIKES_NEEDED["c6" if cfg.profile == "c6" else "v1"]
    checks.append(
        LeakCheck(
            "look_alike_coverage",
            "per_typology",
            "fewest_look_alikes_per_laundering_scenario",
            round(fewest, 2),
            needed,
            fewest >= needed,
        )
    )
    return checks


# Properties of a single payment that have nothing to do with laundering -> a query that is 1 when present.
CLUES = {
    "made between midnight and 6 am": "CAST(substr(event_ts, 12, 2) AS INTEGER) < 6",
    "not in US dollars": "currency_code <> 'USD'",
    "round amount, no cents": "abs(amount - round(amount)) < 0.000001",
    "not completed": "transaction_status <> 'COMPLETED'",
    "has no free text": "reference_text IS NULL",
    "has an online session": "session_id IS NOT NULL",
    "deposit made at a cash machine (deposits only)": "channel = 'ATM'",
}


def payment_clues(data: Dataset, cfg: GeneratorConfig) -> dict[str, tuple[float, float]]:
    """Output: clue -> (share among planted payments, share among all other payments), monitored period only.

    Planted means laundering OR look-alike. A large gap would let a detector cheat.
    """
    watch = cfg.day(cfg.history_days).isoformat()
    planted = "transaction_id IN (SELECT record_id FROM eval_scenario_record WHERE record_type = 'TRANSACTION')"
    found = {}
    for name, expression in CLUES.items():
        among = " AND transaction_type = 'CASH_DEPOSIT'" if "deposits only" in name else ""
        found[name] = tuple(
            round(
                data.one(
                    f"SELECT coalesce(avg({expression}), 0) FROM silver_payment_transaction "
                    f"WHERE event_date >= ? AND {'' if wanted else 'NOT '}{planted}{among}",
                    watch,
                ),
                3,
            )
            for wanted in (True, False)
        )
    return found


def company_share(data: Dataset) -> dict[str, float]:
    """Output: how often laundering customers are companies, against customers in general (a known skew)."""
    companies = {
        r[0]
        for r in data.rows(
            "SELECT customer_id FROM silver_customer WHERE customer_type = 'BUSINESS'"
        )
    }
    bad, total = _illicit_customers(data), data.one("SELECT count(*) FROM silver_customer")
    return {
        "companies_among_laundering_customers": round(len(bad & companies) / len(bad), 3),
        "companies_among_all_customers": round(len(companies) / total, 3),
    }


def activity_volume(data: Dataset) -> dict[str, float]:
    """Output: how well the NUMBER of payments alone ranks planted customers (behaviour, so informational)."""
    _link_payments(data)
    ids, _ = facts(data)
    counts = _column(data, "SELECT customer_id, count(*) FROM customer_payment GROUP BY 1")
    bad = _illicit_customers(data)
    planted = {
        r[0]
        for r in data.rows(
            "SELECT entity_id FROM eval_scenario_entity WHERE entity_type = 'CUSTOMER'"
        )
    }
    everyone = [counts.get(c, 0) for c in ids]
    among = [c for c in ids if c in planted]
    return {
        "laundering_vs_everyone": round(auc(everyone, [c in bad for c in ids])[0], 3),
        "planted_either_kind_vs_everyone": round(auc(everyone, [c in planted for c in ids])[0], 3),
        "laundering_vs_look_alikes": round(
            auc([counts.get(c, 0) for c in among], [c in bad for c in among])[0], 3
        ),
        "average_payments_planted": round(sum(counts.get(c, 0) for c in planted) / len(planted), 1),
        "average_payments_other": round(
            sum(counts.get(c, 0) for c in ids if c not in planted) / (len(ids) - len(planted)), 1
        ),
    }


def enforced(cfg: GeneratorConfig) -> bool:
    """Output: True when the dataset is big enough for the shortcut tests to block its use."""
    return cfg.customers >= ENFORCE_FROM_CUSTOMERS
