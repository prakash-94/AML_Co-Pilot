"""The slow path: every rule on every account day, customer day and customer month end of one Gold build.

Gold's daily rows hold only what was known by the end of their day, so a finding first seen on a
day used nothing later. The rules run here in plain Python, the same functions the fast path runs;
that suits data of this size, not a bank's (D-127).
"""

import hashlib
import json
from collections import defaultdict
from datetime import date
from pathlib import Path

from aml_platform.bronze import audit
from aml_platform.bronze import tables as bronze_tables
from aml_platform.detection import (
    ACTOR,
    DETECTOR_VERSION,
    GOLD_READ,
    RUN_PREFIX,
    SCORING_VERSION,
    SILVER_READ,
    STREAM,
    record,
    screening,
)
from aml_platform.detection.findings import Day, Finding, combined, findings
from aml_platform.detection.rules import (
    ALL_RULES,
    EVIDENCE,
    INDICATOR_RULES,
    MissingFact,
    derive,
    derive_indicator,
    evaluate,
)
from aml_platform.gold import OWNING_ROLES, Places

ACCOUNT_FACTS = (
    "near_cash_count_90d",
    "cash_places_30d",
    "cash_conductors_30d",
    "in_usd_30d",
    "out_usd_30d",
    "rapid_out_usd_30d",
    "cross_border_out_usd_30d",
    "circles_2step_30d",
    "circles_3step_30d",
    "senders_30d",
    "new_parties_30d",
    "dormant_returns_30d",
    "recipients_30d",
    "top_party_out_usd_30d",
)
CUSTOMER_FACTS = ("near_cash_count_90d", "cash_places_30d", "cash_conductors_30d", "active_account_count")
# Facts of the pattern rules that are worked out from others or by screening, and what they come from.
INDICATOR_WORKED_OUT = {
    "crypto_pass_usd_90d": ("crypto_bought_usd_90d", "crypto_sent_out_usd_90d"),
    "money_service_flow_usd_30d": ("money_service_in_usd_30d", "money_service_out_usd_30d"),
    "watchlist_match_score": (),
    "owner_watchlist_score": (),
    "listed_counterparty_score": (),
    "listed_counterparty_usd_90d": (),
}
# The columns read from typology_indicator: every fact the pattern rules read, and what the worked-out
# ones come from.
INDICATOR_FACTS = tuple(sorted(
    {f for rule in INDICATOR_RULES for f in rule.facts if f not in INDICATOR_WORKED_OUT}
    | {s for sources in INDICATOR_WORKED_OUT.values() for s in sources}
))
# The files whose contents decide what is found and what the fast path does with a payment.
DEFINING = ("__init__.py", "batch.py", "blocking.py", "contract.py", "findings.py", "processing.py", "screening.py", "rules/__init__.py", "rules/base.py",
            "rules/assets.py", "rules/cash_business.py", "rules/crypto.py", "rules/funnel.py", "rules/hawala.py",
            "rules/layering.py", "rules/money_mule.py", "rules/sanctions.py", "rules/shell.py",
            "rules/structuring.py", "rules/trade.py", "stream/__init__.py",
            "stream/engine.py", "stream/replay.py", "stream/state.py")


def version(folder: Path | None = None) -> str:
    """Output: the detector version with a short code naming the code that decides, whatever the
    line endings.
    """
    folder = folder or Path(__file__).parent
    digest = hashlib.sha256()
    for name in DEFINING:
        digest.update(name.encode() + (folder / name).read_bytes().replace(b"\r\n", b"\n"))
    return f"{DETECTOR_VERSION}-{digest.hexdigest()[:12]}"


# Taken as the code is loaded: a file edited while a long run goes on must not rename that run.
LOADED = version()


def day_of(value) -> date:
    """Input: a date or its text. Output: the date."""
    return date.fromisoformat(str(value)[:10])


def gold(run_sql, places: Places, table: str, build: int, columns: str) -> list[dict]:
    """Output: the named columns of one Gold build's table. Raises KeyError for a table detection
    may not read.
    """
    if table not in GOLD_READ:
        raise KeyError(f"detection may not read gold.{table}")
    return run_sql(f"SELECT {columns} FROM {places.table(table)} WHERE `_gold_build` = {int(build)}")


def silver(run_sql, places: Places, table: str, columns: str) -> list[dict]:
    """Output: the named columns of one allowed Silver table. Raises KeyError."""
    if table not in SILVER_READ:
        raise KeyError(f"detection may not read silver.{table}")
    return run_sql(f"SELECT {columns} FROM {places.catalog}.{places.silver}.{table}")


class Reference:
    """Who holds which account and when it was opened."""

    def __init__(self, run_sql, places: Places):
        """Input: a SQL runner and the places."""
        opened = silver(run_sql, places, "account", "`account_id`, `opened_date`")
        self.opened = {r["account_id"]: day_of(r["opened_date"]) for r in opened}
        kinds = silver(run_sql, places, "customer", "`customer_id`, `customer_type`")
        self.kind = {r["customer_id"]: r["customer_type"] for r in kinds}
        columns = "`account_id`, `customer_id`, `holder_role`, `valid_from`, `valid_to`"
        self.of_account, self.of_customer = defaultdict(list), defaultdict(list)
        for r in silver(run_sql, places, "account_holder", columns):
            held = (r["account_id"], r["customer_id"], r["holder_role"], day_of(r["valid_from"]),
                    None if r["valid_to"] is None else day_of(r["valid_to"]))
            self.of_account[held[0]].append(held)
            self.of_customer[held[1]].append(held)

    @staticmethod
    def _in_force(held: tuple, day: date) -> bool:
        """Output: whether a holding applied on a day."""
        return held[3] <= day and (held[4] is None or held[4] > day)

    def primary(self, account: str, day: date) -> str | None:
        """Output: the primary holder of an account on a day, if any."""
        found = [h[1] for h in self.of_account.get(account, ()) if h[2] == "PRIMARY" and self._in_force(h, day)]
        return max(found) if found else None

    def owners(self, account: str, day: date) -> list[str]:
        """Output: the customers whose own account it is on a day."""
        return sorted({h[1] for h in self.of_account.get(account, ()) if h[2] in OWNING_ROLES and self._in_force(h, day)})

    def owned(self, customer: str, day: date) -> list[str]:
        """Output: the accounts that count as a customer's own on a day."""
        return sorted({h[0] for h in self.of_customer.get(customer, ()) if h[2] in OWNING_ROLES and self._in_force(h, day)})


def account_days(run_sql, places: Places, build: int, reference: Reference):
    """Yields (account, day, primary customer, facts, complete by window) for every account day."""
    completeness = {
        (r["account_id"], str(r["as_of_date"])[:10]): (bool(r["complete_30d"]), bool(r["complete_90d"]))
        for r in gold(run_sql, places, "account_behaviour_daily", build, "`account_id`, `as_of_date`, `complete_30d`, `complete_90d`")
    }
    devices = {
        (r["customer_id"], str(r["as_of_date"])[:10]): int(r["shared_device_customer_count_30d"])
        for r in gold(run_sql, places, "customer_features_daily", build, "`customer_id`, `as_of_date`, `shared_device_customer_count_30d`")
    }
    columns = ", ".join(f"`{c}`" for c in ("account_id", "as_of_date", *ACCOUNT_FACTS))
    for row in gold(run_sql, places, "account_window", build, columns):
        account, text = row["account_id"], str(row["as_of_date"])[:10]
        day = day_of(text)
        customer = reference.primary(account, day)
        facts = {name: row[name] for name in ACCOUNT_FACTS}
        if account in reference.opened:
            facts["account_age_days"] = (day - reference.opened[account]).days
        if customer in reference.kind:
            facts["customer_type"] = reference.kind[customer]
        if (customer, text) in devices:
            facts["shared_device_customers_30d"] = devices[(customer, text)]
        yield account, day, customer, derive(facts), completeness.get((account, text), (False, False))


def customer_days(run_sql, places: Places, build: int, reference: Reference):
    """Yields (customer, day, facts, complete by window) for every customer day."""
    completeness = {
        (r["customer_id"], str(r["as_of_date"])[:10]): (bool(r["complete_30d"]), bool(r["complete_90d"]))
        for r in gold(run_sql, places, "customer_behaviour_daily", build, "`customer_id`, `as_of_date`, `complete_30d`, `complete_90d`")
    }
    columns = ", ".join(f"`{c}`" for c in ("customer_id", "as_of_date", *CUSTOMER_FACTS))
    for row in gold(run_sql, places, "customer_window", build, columns):
        customer, text = row["customer_id"], str(row["as_of_date"])[:10]
        facts = {name: row[name] for name in CUSTOMER_FACTS}
        if customer in reference.kind:
            facts["customer_type"] = reference.kind[customer]
        yield customer, day_of(text), facts, completeness.get((customer, text), (False, False))


def judge(subject: str, facts: dict, day: date, customer, account, completeness: tuple, held: dict, unjudged: dict,
          rules=ALL_RULES) -> None:
    """Runs every rule (of the window rules unless others are given) for one kind of subject on one
    day; notes those that held, and counts those that could not be judged because a fact was missing
    (never as clear, D-006).
    """
    for rule in rules:
        if rule.subject != subject:
            continue
        try:
            outcome = evaluate(rule, facts)
        except MissingFact:
            unjudged[rule.rule_id] += 1
            continue
        if outcome:
            complete = completeness[1] if rule.window_days > 30 else completeness[0]
            held[(rule.rule_id, account or customer)].append(Day(day, outcome, customer, account, complete))


def indicator_days(run_sql, places: Places, build: int, links: "screening.Links | None"):
    """Yields (customer, month end, pattern values, complete by window) for every customer month end.

    links: what the screening matches mean for each customer, or None when screening has not run, in
    which case the name facts are absent and the rules that read them cannot be judged (D-006).
    """
    columns = ", ".join(f"`{c}`" for c in ("customer_id", "as_of_date", "complete_90d", *INDICATOR_FACTS))
    for row in gold(run_sql, places, "typology_indicator", build, columns):
        day = day_of(row["as_of_date"])
        facts = {name: row[name] for name in INDICATOR_FACTS}
        if links is not None:
            facts.update(links.facts(row["customer_id"], day))
        complete = bool(row["complete_90d"])
        yield row["customer_id"], day, derive_indicator(facts), (complete, complete)


def detect(run_sql, places: Places, build: int, reference: Reference) -> tuple[list[Finding], dict]:
    """Output: (every finding of this Gold build, rule -> days that could not be judged)."""
    held: dict = defaultdict(list)
    unjudged: dict = defaultdict(int)
    for account, day, customer, facts, completeness in account_days(run_sql, places, build, reference):
        judge("ACCOUNT", facts, day, customer, account, completeness, held, unjudged)
    for customer, day, facts, completeness in customer_days(run_sql, places, build, reference):
        judge("CUSTOMER", facts, day, customer, None, completeness, held, unjudged)
    links = screening.Links(run_sql, places, reference) if screening.has_run(run_sql, places) else None
    for customer, day, facts, completeness in indicator_days(run_sql, places, build, links):
        judge("CUSTOMER", facts, day, customer, None, completeness, held, unjudged, INDICATOR_RULES)
    return findings(held), dict(unjudged)


def payment_signs(run_sql, places: Places, build: int) -> dict[str, list[dict]]:
    """Output: account -> its payment signs, each with the day a reversal of it was recorded."""
    reversed_on = {
        (r["transaction_id"], r["account_id"], r["direction"]): str(r["reversed_recorded_date"])[:10]
        for r in gold(run_sql, places, "account_activity", build, "`transaction_id`, `account_id`, `direction`, `reversed_recorded_date`")
        if r["reversed_recorded_date"] is not None
    }
    columns = ("`transaction_id`, `account_id`, `direction`, `as_of_date`, `event_date`, `is_cash`, "
               "`is_near_threshold_cash`, `is_rapid_out`, `is_cross_border`, `is_high_risk_country`, "
               "`other_party_type`, `other_party_category`")
    found = defaultdict(list)
    for r in gold(run_sql, places, "transaction_indicator", build, columns):
        key = (r["transaction_id"], r["account_id"], r["direction"])
        found[r["account_id"]].append({**r, "reversed_on": reversed_on.get(key)})
    return found


def evidence(found: Finding, signs: dict, reference: Reference) -> list[str]:
    """Output: the payments behind a finding: inside its window, known by its end, not undone by then,
    and of the kind its rule looks for.
    """
    accounts = [found.account_id] if found.account_id else reference.owned(found.subject_id, found.window_end)
    keep = EVIDENCE[found.evidence_filter]
    end, start = str(found.window_end), str(found.window_start)
    return sorted(
        {
            s["transaction_id"]
            for account in accounts
            for s in signs.get(account, ())
            if start <= str(s["event_date"])[:10] <= end
            and str(s["as_of_date"])[:10] <= end
            and (s["reversed_on"] is None or s["reversed_on"] > end)
            and keep(s)
        }
    )


def finding_rows(found: list[Finding], proof: dict, build: int, run_id: str, now: str, detector: str,
                 screened: "screening.Links | None" = None) -> tuple[list, list]:
    """Output: (rows for typology_result, rows for typology_evidence). A sanctions finding also cites the
    list entries its customer's name is close to (evidence of type WATCHLIST).
    """
    results, links = [], []
    for one in found:
        result_id = record.identifier("FND", one.rule_id, detector, one.subject_id, one.window_start, one.window_end, build)
        missing = [] if one.complete else [f"the data does not cover the whole {one.window_days} days before the day"]
        results.append(
            {
                "result_id": result_id,
                "typology_code": one.typology,
                "subject_type": one.subject_type,
                "subject_id": one.subject_id,
                "window_start": one.window_start,
                "window_end": one.window_end,
                "signal_strength": one.score,
                "detector_id": one.rule_id,
                "detector_version": detector,
                "explanation": one.explanation,
                "inputs_complete": one.complete,
                "incomplete_reasons": missing,
                "run_id": run_id,
                "created_ts": now,
                "customer_id": one.customer_id,
                "account_id": one.account_id,
                "method": "RULE",
                "detected_on": one.detected_on,
                "supporting_indicators": json.dumps(
                    {**one.indicators, "score_when_first_seen": one.first_score}, default=str, sort_keys=True
                ),
                "gold_build": build,
            }
        )
        links += [
            {"result_id": result_id, "evidence_type": "TRANSACTION", "evidence_id": t, "evidence_role": one.rule_id}
            for t in proof[(one.rule_id, one.subject_id, one.window_end)]
        ]
        if one.typology == "SANCTIONS_EVASION" and screened:
            links += [
                {"result_id": result_id, "evidence_type": "WATCHLIST", "evidence_id": entry, "evidence_role": one.rule_id}
                for entry in screened.entries(one.customer_id, one.window_end)
            ]
    return results, links


def score_rows(found: list[Finding], proof: dict, as_of: date, run_id: str, scoring: str) -> list[dict]:
    """Output: one score for each account, customer and payment that a finding concerns.

    A subject with no finding gets no row: that is not a statement that it is clean (D-006).
    """
    subjects: dict = defaultdict(list)
    for one in found:
        if one.customer_id:
            subjects[("CUSTOMER", one.customer_id)].append(one)
        if one.account_id:
            subjects[("ACCOUNT", one.account_id)].append(one)
        for payment in proof[(one.rule_id, one.subject_id, one.window_end)]:
            subjects[("TRANSACTION", payment)].append(one)
    rows = []
    for (kind, subject), parts in sorted(subjects.items()):
        score, level, reasons = combined(parts)
        complete = all(p.complete for p in parts)
        rows.append(
            {
                "score_id": record.identifier("SCR", kind, subject, scoring, as_of),
                "subject_type": kind,
                "subject_id": subject,
                "as_of_ts": f"{as_of} 00:00:00",
                "score": score,
                "tier": level,
                "reasons": reasons,
                "scoring_version": scoring,
                "inputs_complete": complete,
                "incomplete_reasons": [] if complete else ["a finding behind it rests on less data than its window"],
                "run_id": run_id,
            }
        )
    return rows


def unwritten(run_sql, full: str, key: str, rows: list[dict]) -> list[dict]:
    """Output: the rows whose key the table does not hold yet, so that finishing a run that stopped
    half way writes nothing twice.
    """
    held = {r[key] for r in run_sql(f"SELECT DISTINCT `{key}` FROM {full}")}
    return [row for row in rows if row[key] not in held]


def run(spark, run_sql, places: Places, build: int, now: str, say=lambda message: None) -> dict:
    """Input: a session, a SQL runner, the places, a Gold build and the time. Output: what was done.

    Running again with the same code on the same Gold build adds nothing.
    """
    record.provision(run_sql, places)
    detector = LOADED
    scoring = f"{SCORING_VERSION}-{detector}-{int(build)}"
    done = run_sql(
        f"SELECT count(*) AS n FROM {places.table('typology_result')} "
        f"WHERE `gold_build` = {int(build)} AND `detector_version` = '{detector}'"
    )
    if int(done[0]["n"]):
        return {"status": "ALREADY_DONE", "detector_version": detector, "findings": int(done[0]["n"])}
    run_id = RUN_PREFIX + record.identifier("R", detector, build, now).split("_")[1]
    reference = Reference(run_sql, places)
    found, unjudged = detect(run_sql, places, build, reference)
    say(f"detection: {len(found)} findings")
    signs = payment_signs(run_sql, places, build)
    proof = {(f.rule_id, f.subject_id, f.window_end): evidence(f, signs, reference) for f in found}
    last = gold(run_sql, places, "account_window", build, "max(`as_of_date`) AS `last`")[0]["last"]
    screened = screening.Links(run_sql, places, reference) if screening.has_run(run_sql, places) else None
    results, links = finding_rows(found, proof, build, run_id, now, detector, screened)
    scores = score_rows(found, proof, day_of(last), run_id, scoring)
    # Evidence and scores first: a finding row is what says the run was recorded.
    new_links = unwritten(run_sql, places.table("typology_evidence"), "result_id", links)
    new_scores = unwritten(run_sql, places.table("risk_score"), "score_id", scores)
    for name, rows in (("typology_evidence", new_links), ("risk_score", new_scores), ("typology_result", results)):
        record.append(spark, run_sql, places.table(name), record.description(name)[0], rows)
    by_rule: dict = defaultdict(int)
    for one in found:
        by_rule[one.rule_id] += 1
    summary = {
        "status": "SUCCEEDED",
        "run_id": run_id,
        "detector_version": detector,
        "gold_build": int(build),
        "findings": len(results),
        "findings_by_rule": dict(sorted(by_rule.items())),
        "evidence_rows": len(links),
        "scores": len(scores),
        "high_scores": {k: sum(s["tier"] == "HIGH" and s["subject_type"] == k for s in scores) for k in ("CUSTOMER", "ACCOUNT", "TRANSACTION")},
        "rule_days_not_judged": unjudged,
    }
    bronze_tables.record(
        spark, run_sql, places, "pipeline_run",
        [{"run_id": run_id, "pipeline_name": "detection_rules", "layer": "DETECTION", "code_version": detector,
          "config_hash": SCORING_VERSION, "started_at": now, "finished_at": audit.now(), "run_status": "SUCCEEDED",
          "rows_in": 0, "rows_out": len(results) + len(links) + len(scores)}],
    )
    audit.append(spark, run_sql, places, [("DETECTION_RUN", {"run_id": run_id, "findings": len(results)})], STREAM, ACTOR)
    return summary


def export(run_sql, places: Places, detector: str) -> list[dict]:
    """Output: the saved findings of one detector version, each with its payments, for scoring."""
    rows = run_sql(
        f"SELECT `result_id`, `typology_code`, `detector_id`, `subject_type`, `subject_id`, `customer_id`, `account_id`, "
        f"`window_start`, `window_end`, `detected_on`, `signal_strength` FROM {places.table('typology_result')} "
        f"WHERE `detector_version` = '{detector}'"
    )
    payments = defaultdict(list)
    for r in run_sql(f"SELECT `result_id`, `evidence_id` FROM {places.table('typology_evidence')}"):
        payments[r["result_id"]].append(r["evidence_id"])
    return [
        {
            **{k: (str(v)[:10] if k.startswith("window") or k == "detected_on" else v) for k, v in r.items()},
            "signal_strength": float(r["signal_strength"]),
            "transaction_ids": sorted(payments[r["result_id"]]),
        }
        for r in sorted(rows, key=lambda r: r["result_id"])
    ]
