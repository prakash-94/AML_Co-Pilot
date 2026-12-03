"""The Silver program that runs inside Databricks, as a one-time serverless run.

    --step silver   check the token key exists; create the Silver objects; practice on made-up broken
                    rows; build Silver from Bronze; build again (must add nothing); check; record
    --step verify   load nothing: show the value comparison counts exactly planted differences, then
                    compare every Silver value with its Bronze text and run all checks (D-104)

It prints one summary between AML_SUMMARY_BEGIN and AML_SUMMARY_END, which the launcher reads. It
raises on a real error and never calls sys.exit(0), which Databricks reports as a failure. It reads
the token key from a Databricks secret, never prints it, and stops before writing anything if the
secret is missing.
"""

import argparse
import json
import sys
import time
import uuid


def _use_uploaded_code(argv: list[str]) -> None:
    """Puts the uploaded folder (given as --root) on Python's import path before the platform is imported."""
    if "--root" in argv:
        sys.path.insert(0, argv[argv.index("--root") + 1])


_use_uploaded_code(sys.argv[1:])

from aml_platform.bronze import audit
from aml_platform.bronze import contract as bronze_contract
from aml_platform.cloud import DATASETS, objects
from aml_platform.cloud import job as cloud_job
from aml_platform.silver import (
    ACTOR,
    RUN_PREFIX,
    SECRET_KEY,
    SECRET_SCOPE,
    STEPS,
    STREAM,
    Places,
    checks,
    contract,
    load,
    practice,
    tables,
    transform,
    values,
)

DATASET = "normal"
TIME_ZONE = "UTC"


def parser() -> argparse.ArgumentParser:
    """Output: the options of the job."""
    options = argparse.ArgumentParser(description="AML platform Silver build inside Databricks")
    options.add_argument("--root", help="folder holding the uploaded code")
    options.add_argument("--step", choices=tuple(STEPS), required=True)
    options.add_argument("--code-version", default="unknown")
    options.add_argument("--volumes-root", default="/Volumes")
    options.add_argument("--secret-scope", default=SECRET_SCOPE)
    options.add_argument("--secret-key", default=SECRET_KEY)
    return options


def read_secret(spark, scope: str, key: str) -> str | None:
    """Input: a Spark session and the secret's scope and name. Output: its value; None if unreadable.

    The value is never printed or stored by this program.
    """
    try:
        try:
            from databricks.sdk.runtime import dbutils
        except ImportError:
            from pyspark.dbutils import DBUtils

            dbutils = DBUtils(spark)
        return dbutils.secrets.get(scope, key) or None
    except Exception:  # noqa: BLE001 - scope or key missing, or no permission: all mean "not usable"
        return None


def check_workers(run_sql) -> None:
    """Runs two of the functions once, before anything is created, so that workers that cannot run
    them stop the run within seconds. Raises RuntimeError on a wrong answer; the workers' own error
    passes through.
    """
    row = run_sql("SELECT silver_text(' a ') AS t, length(silver_token('x', 'email')) AS n")[0]
    if (row["t"], int(row["n"])) != ("a", 64):
        raise RuntimeError("the typing and token functions give a wrong answer on the workers.")


def bronze_fingerprint(run_sql, places: Places) -> dict[str, tuple]:
    """Output: feed -> (rows, lowest and highest fingerprint) of its Bronze table, in one question."""
    parts = [
        f"SELECT '{feed}' AS feed, count(*) AS n, min(record_hash) AS low, max(record_hash) AS high "
        f"FROM {places.bronze_table(feed)}"
        for feed in bronze_contract.feeds()
    ]
    return {
        row["feed"]: (int(row["n"]), row["low"], row["high"]) for row in run_sql(" UNION ALL ".join(parts))
    }


def table_rows(run_sql, places: Places) -> dict[str, int]:
    """Output: Silver table -> how many rows it holds, in one question."""
    parts = [
        f"SELECT '{part.full}' AS name, count(*) AS n FROM {places.table(part.full)}"
        for part in contract.tables()
    ]
    return {row["name"]: int(row["n"]) for row in run_sql(" UNION ALL ".join(parts))}


def missing_values(run_sql, places: Places) -> dict[str, dict]:
    """Output: for each table, its rows and, for each column with empty values, how many are empty.

    Whether empty is allowed is the design's: 'allowed' lists the columns where it is.
    """
    found = {}
    for part in contract.tables():
        names = [c.name for c in part.columns]
        counted = ", ".join(
            f"coalesce(sum(CASE WHEN `{n}` IS NULL THEN 1 ELSE 0 END), 0) AS c{number}"
            for number, n in enumerate(names)
        )
        row = run_sql(f"SELECT count(*) AS rows_in_table, {counted} FROM {places.table(part.full)}")[0]
        found[part.full] = {
            "rows": int(row["rows_in_table"]),
            "empty": {n: int(row[f"c{k}"]) for k, n in enumerate(names) if int(row[f"c{k}"])},
            "allowed": [c.name for c in part.columns if c.nullable],
        }
    return found


def real_examples(run_sql, places: Places) -> list[dict]:
    """Output: before-and-after pairs of real rows that hold no personal data."""
    pairs = []
    spec = (
        ("payment_transaction", "transaction_id", "silver.payment_transaction", "`event_ts`, `currency_code`, `amount`",
         "`event_ts`, `event_date`, `currency_code`, `amount`, `fx_rate_date`, `amount_usd`"),
        ("account", "account_id", "silver.account", "`opened_date`, `currency_code`, `account_type`",
         "`opened_date`, `currency_code`, `account_type`"),
    )
    for feed, key, full, raw, typed in spec:
        chosen = run_sql(f"SELECT min(`{key}`) AS k FROM {places.bronze_table(feed)}")[0]["k"]
        before = run_sql(
            f"SELECT {raw} FROM {places.bronze_table(feed)} WHERE `{key}` = '{chosen}'"
        )[0]
        after = run_sql(f"SELECT {typed} FROM {places.table(full)} WHERE `{key}` = '{chosen}'")[0]
        pairs.append({"feed": feed, "before": before, "after": {k: str(v) for k, v in after.items()}})
    return pairs


def record_run(
    spark, run_sql, places: Places, run_id: str, args, began: str, status: str, rows_in: int, rows_out: int,
    pipeline: str = "silver_build", event: str = "SILVER_BUILT",
) -> None:
    """Adds this run's pipeline_run line and its audit event. Used on success and on failure."""
    tables.record(
        spark,
        run_sql,
        places,
        "pipeline_run",
        [
            {
                "run_id": run_id,
                "pipeline_name": pipeline,
                "layer": "SILVER",
                "code_version": args.code_version,
                "config_hash": "silver",
                "started_at": began,
                "finished_at": audit.now(),
                "run_status": "SUCCEEDED" if status == "SUCCEEDED" else "FAILED",
                "rows_in": rows_in,
                "rows_out": rows_out,
            }
        ],
    )
    audit.append(
        spark,
        run_sql,
        places,
        [(event, {"run_id": run_id, "status": status, "rows_in": rows_in, "rows_out": rows_out})],
        STREAM,
        ACTOR,
    )


def totals(built: dict) -> dict:
    """Input: feed -> what one build did. Output: the same, added up across feeds."""
    rules: dict[str, int] = {}
    for facts in built.values():
        for rule, count in facts["by_rule"].items():
            rules[rule] = rules.get(rule, 0) + count
    sums = {
        name: sum(facts[name] for facts in built.values())
        for name in ("bronze_rows_seen", "loaded", "repeats_collapsed", "newly_quarantined", "fixed")
    }
    return {**sums, "rejected_by_rule": rules}


def silver_fingerprint(run_sql, places: Places) -> dict[str, tuple]:
    """Output: Silver table -> (rows, lowest and highest fingerprint, last load time), in one question."""
    parts = [
        f"SELECT '{part.full}' AS name, count(*) AS n, min(`_record_hash`) AS low, "
        f"max(`_record_hash`) AS high, max(`_loaded_at`) AS loaded FROM {places.table(part.full)}"
        for part in contract.tables()
    ]
    return {
        r["name"]: (int(r["n"]), r["low"], r["high"], str(r["loaded"]))
        for r in run_sql(" UNION ALL ".join(parts))
    }


def verify_step(spark, args: argparse.Namespace) -> dict:
    """Checks every Silver value against its Bronze text, and runs all other checks. Loads nothing.

    It adds only its own records: the check results, one pipeline run and one audit event. It needs
    no secret and sends no function to the workers: only the database's own functions are used.
    """
    started, run_sql, watch = time.perf_counter(), cloud_job.sql_runner(spark), cloud_job.Stopwatch()
    catalog = DATASETS[DATASET]["catalog"]
    places, test_places = Places(catalog), Places.practice(catalog)
    summary = {"step": args.step, "python": sys.version.split()[0], "spark": getattr(spark, "version", "?")}
    spark.conf.set("spark.sql.session.timeZone", TIME_ZONE)
    objects.ensure_catalog(run_sql, catalog, create=False)
    proof = watch.time("value_check_proof", lambda: values.proof(run_sql))
    summary.update(proof_ok=proof["ok"], proof_found=proof["found"])
    if not proof["ok"]:
        # A comparison that does not count exactly the planted differences says nothing about real data.
        summary.update(status="PROOF_FAILED", stage_seconds=watch.seconds)
        return summary
    # On the practice rows, where values really were changed by Silver, the check must find nothing.
    tried = watch.time("practice_values", lambda: values.run(run_sql, test_places, practice.FEEDS))
    summary.update(practice_rows_compared=values.rows_compared(tried), practice_differences=checks.failed(tried))
    if checks.failed(tried) or not values.rows_compared(tried):
        summary.update(status="PRACTICE_FAILED", stage_seconds=watch.seconds)
        return summary
    before = watch.time("snapshot", lambda: (bronze_fingerprint(run_sql, places), silver_fingerprint(run_sql, places)))
    began = audit.now()
    compared = watch.time("values", lambda: values.run(run_sql, places))
    others = watch.time("checks", lambda: checks.run(run_sql, places))
    results = [*compared, *others]
    failed = checks.failed(results)
    status = "CHECKS_FAILED" if failed else "SUCCEEDED"
    run_id = RUN_PREFIX + uuid.uuid4().hex[:16].upper()

    def save() -> None:
        """Adds the check's own records: the results, one pipeline run and one audit event."""
        tables.record(spark, run_sql, places, "data_quality_result", checks.as_records(results, run_id))
        record_run(spark, run_sql, places, run_id, args, began, status, values.rows_compared(compared), 0, "silver_verification", "SILVER_VERIFIED")

    watch.time("record", save)
    after = watch.time("snapshot", lambda: (bronze_fingerprint(run_sql, places), silver_fingerprint(run_sql, places)))
    summary.update(
        status=status,
        run_id=run_id,
        rows_compared=values.rows_compared(compared),
        value_rules=len(compared),
        differences=checks.failed(compared),
        tables=len({r.table for r in compared if r.rule_id == "row_has_its_bronze_row"}),
        silver_rows=sum(facts[0] for facts in after[1].values()),
        checks={"run": len(others), "blocking": sum(r.severity == "BLOCK" for r in others), "failed": checks.failed(others)},
        bronze_rows_unchanged=before[0] == after[0],
        silver_rows_unchanged=before[1] == after[1],
        audit_events=audit.verify(run_sql, places, STREAM)[0],
        stage_seconds=watch.seconds,
        peak_memory_mb=watch.memory,
        step_seconds=round(time.perf_counter() - started, 1),
    )
    return summary


def run_step(spark, args: argparse.Namespace, key: str | None = None) -> dict:
    """Runs the step. Output: the summary. Raises when it cannot be completed safely.

    The key is given only by tests and the laptop rehearsal; in Databricks it is read from the secret.
    The check-only step needs none.
    """
    if args.step == "verify":
        return verify_step(spark, args)
    started, run_sql, watch = time.perf_counter(), cloud_job.sql_runner(spark), cloud_job.Stopwatch()
    catalog = DATASETS[DATASET]["catalog"]
    summary = {"step": args.step, "python": sys.version.split()[0], "spark": getattr(spark, "version", "?")}
    key = key or read_secret(spark, args.secret_scope, args.secret_key)
    if not key:
        # Nothing has been created or written yet.
        summary.update(status="SECRET_MISSING", secret_scope=args.secret_scope, secret_key=args.secret_key)
        return summary
    spark.conf.set("spark.sql.session.timeZone", TIME_ZONE)
    transform.register(spark, key, transform.worker_pickler())
    watch.time("check_workers", lambda: check_workers(run_sql))
    objects.ensure_catalog(run_sql, catalog, create=False)
    places, test_places = Places(catalog), Places.practice(catalog)
    summary["objects"] = watch.time("create_objects", lambda: tables.provision(run_sql, places))
    watch.time("create_practice_objects", lambda: tables.provision(run_sql, test_places, practice.FEEDS))
    began = audit.now()
    tried = watch.time(
        "practice",
        lambda: practice.self_test(spark, run_sql, test_places, RUN_PREFIX + "PRACTICE", began),
    )
    summary.update(practice_ok=tried["ok"], practice_found=tried["found"], practice_examples=tried["examples"])
    if not tried["ok"]:
        # If the rules do not catch planted faults, their verdict on real data means nothing.
        summary.update(status="PRACTICE_FAILED", stage_seconds=watch.seconds)
        return summary
    before = watch.time("snapshot", lambda: bronze_fingerprint(run_sql, places))
    run_id = RUN_PREFIX + uuid.uuid4().hex[:16].upper()
    rows_before = table_rows(run_sql, places)
    try:
        built = watch.time("build", lambda: load.build(run_sql, places, run_id, began, say=cloud_job.say))
        again = watch.time(
            "build_again",
            lambda: load.build(run_sql, places, run_id + "B", audit.now(), say=cloud_job.say),
        )
    except Exception:
        record_run(spark, run_sql, places, run_id, args, began, "FAILED", 0, 0)
        raise
    results = watch.time("checks", lambda: checks.run(run_sql, places))
    held = table_rows(run_sql, places)
    after = bronze_fingerprint(run_sql, places)
    failed = checks.failed(results)
    status = "CHECKS_FAILED" if failed else "SUCCEEDED"
    watch.time(
        "record",
        lambda: (
            tables.record(spark, run_sql, places, "data_quality_result", checks.as_records(results, run_id)),
            record_run(spark, run_sql, places, run_id, args, began, status, sum(n for n, _, _ in after.values()), sum(held.values())),
        ),
    )
    first, second = totals(built), totals(again)
    summary.update(
        status=status,
        run_id=run_id,
        build=built,
        build_totals=first,
        build_again_totals=second,
        rows_before=sum(rows_before.values()),
        bronze_rows=sum(n for n, _, _ in after.values()),
        payments=after["payment_transaction"][0],
        silver_rows=sum(held.values()),
        tables=len(held),
        rows_by_table=held,
        quarantine_held=sum(r.rows_failed for r in results if r.rule_id == "rows_held_in_quarantine"),
        checks={"run": len(results), "blocking": sum(r.severity == "BLOCK" for r in results), "failed": failed},
        bronze_rows_unchanged=before == after,
        audit_events=audit.verify(run_sql, places, STREAM)[0],
        missing_values=watch.time("profile", lambda: missing_values(run_sql, places)),
        examples=real_examples(run_sql, places),
        stage_seconds=watch.seconds,
        peak_memory_mb=watch.memory,
        step_seconds=round(time.perf_counter() - started, 1),
    )
    return summary


def main(argv: list[str], spark=None, key: str | None = None) -> dict:
    """Input: the job's options and, in tests, a stand-in session and a test key. Output: the summary."""
    args = parser().parse_args(argv)
    if spark is None:
        from pyspark.sql import SparkSession  # only exists inside Databricks

        spark = SparkSession.builder.getOrCreate()
    summary = run_step(spark, args, key)
    cloud_job.say(cloud_job.BEGIN)
    cloud_job.say(json.dumps(summary, indent=1, default=str))
    cloud_job.say(cloud_job.END)
    return summary


if __name__ == "__main__":
    main(sys.argv[1:])
