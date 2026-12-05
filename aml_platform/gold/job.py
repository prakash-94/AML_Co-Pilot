"""The Gold program that runs inside Databricks, as a one-time serverless run.

    --step gold2  create the Gold objects; practice on a made-up world with hand-worked values; refuse
                  Silver that is holding rows back; build Gold; build again (must add nothing); check;
                  recalculate a sample a second way; rebuild one day without its future; record

It prints one summary between AML_SUMMARY_BEGIN and AML_SUMMARY_END, which the launcher reads. It
raises on a real error and never calls sys.exit(0), which Databricks reports as a failure. It needs
no secret, sends no function to the workers and never changes Silver.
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
from aml_platform.bronze import checks as bronze_checks
from aml_platform.bronze import tables as bronze_tables
from aml_platform.cloud import DATASETS, objects
from aml_platform.cloud import job as cloud_job
from aml_platform.gold import (
    ACTOR,
    FEATURE_SET_VERSION,
    RUN_PREFIX,
    STEPS,
    STREAM,
    Places,
    checks,
    load,
    practice,
    reference,
    reference_b,
    schema,
    tables,
)

DATASET = "normal"
TIME_ZONE = "UTC"
# Facts that are rare: how many rows show each one is reported, so a feature that is always zero shows.
RARE_FACTS = (
    "circles_2step_30d",
    "circles_3step_30d",
    "dormant_returns_30d",
    "near_cash_count_90d",
    "rapid_out_usd_30d",
    "new_parties_30d",
    "high_risk_out_usd_30d",
)
# The same for the pattern values: how many customer month ends show each rarer one.
RARE_PATTERNS = (
    "invoices_priced_above_range_90d",
    "invoices_overpaid_90d",
    "crypto_to_mixing_usd_90d",
    "real_estate_out_usd_90d",
    "luxury_out_usd_90d",
    "money_service_out_usd_30d",
    "high_risk_owner_businesses",
)


def parser() -> argparse.ArgumentParser:
    """Output: the options of the job."""
    options = argparse.ArgumentParser(description="AML platform Gold build inside Databricks")
    options.add_argument("--root", help="folder holding the uploaded code")
    options.add_argument("--step", choices=tuple(STEPS), required=True)
    options.add_argument("--code-version", default="unknown")
    options.add_argument("--volumes-root", default="/Volumes")
    options.add_argument("--sample", type=int, default=reference.SAMPLE)
    return options


def held_back(run_sql, places: Places) -> int | None:
    """Output: the rows the latest Silver build was holding in quarantine; None if that is unknown
    or the latest build did not succeed.

    Gold reads Silver's own record of its checks, never the quarantine itself.
    """
    latest = run_sql(
        f"SELECT `run_id`, `run_status` FROM {places.record('pipeline_run')} "
        "WHERE `pipeline_name` = 'silver_build' ORDER BY `finished_at` DESC LIMIT 1"
    )
    if not latest or latest[0]["run_status"] != "SUCCEEDED":
        return None
    run_id = latest[0]["run_id"]
    if not reference.SAFE_ID.fullmatch(run_id):
        return None
    row = run_sql(
        f"SELECT count(*) AS n, coalesce(sum(`rows_failed`), 0) AS held FROM {places.record('data_quality_result')} "
        f"WHERE `run_id` = '{run_id}' AND `rule_id` = 'rows_held_in_quarantine'"
    )[0]
    return int(row["held"]) if int(row["n"]) else None


def recalculate(run_sql, places: Places, build: int, size: int = reference.SAMPLE) -> tuple[list, list]:
    """Output: (the second calculator's results for every table it covers, examples of differences)."""
    first, examples = reference.run(run_sql, places, build, size)
    second, more = reference_b.run(run_sql, places, build, size)
    return [*first, *second], [*examples, *more]


def try_practice(spark, run_sql, places: Places) -> dict:
    """Builds the made-up world and recalculates all of it. Output: the verdict for the summary."""
    tried = practice.self_test(spark, run_sql, places, RUN_PREFIX + "PRACTICE", audit.now())
    results, examples = recalculate(run_sql, places, tried["build"]["build"])
    disagreeing = checks.failed(results)
    return {
        "ok": tried["ok"] and not disagreeing and all(r.rows_checked for r in results),
        "wrong_values": tried["wrong"],
        "building_again_adds_nothing": tried["again_adds_nothing"],
        "rows_rebuilt_without_the_future": tried["cut_off_rows"],
        "checks_failed": tried["checks_failed"],
        "second_calculator_failed": disagreeing,
        "examples": examples,
    }


def facts_present(run_sql, places: Places, build: int) -> dict[str, int]:
    """Output: for each rare fact, the account days of this build that show it."""
    counted = ", ".join(
        f"coalesce(sum(CASE WHEN `{name}` > 0 THEN 1 ELSE 0 END), 0) AS `{name}`" for name in RARE_FACTS
    )
    row = run_sql(f"SELECT {counted} FROM {places.table('account_window')} WHERE `_gold_build` = {int(build)}")[0]
    return {name: int(row[name]) for name in RARE_FACTS}


def patterns_present(run_sql, places: Places, build: int) -> dict[str, int]:
    """Output: for each rarer pattern value, the customer month ends of this build that show it."""
    counted = ", ".join(
        f"coalesce(sum(CASE WHEN `{name}` > 0 THEN 1 ELSE 0 END), 0) AS `{name}`" for name in RARE_PATTERNS
    )
    row = run_sql(f"SELECT {counted} FROM {places.table('typology_indicator')} WHERE `_gold_build` = {int(build)}")[0]
    return {name: int(row[name]) for name in RARE_PATTERNS}


def prove(run_sql, places: Places, built: dict, sample: int, watch) -> tuple[list, dict]:
    """Runs the three proofs on a build. Output: (every result, what the summary says about them)."""
    number = built["build"]
    ordinary = watch.time("checks", lambda: checks.run(run_sql, places, number))
    recalculated, examples = watch.time("second_calculator", lambda: recalculate(run_sql, places, number, sample))
    day = checks.proof_day(run_sql, places, number)
    cut = watch.time("cut_off", lambda: checks.cut_off(run_sql, places, number, day))
    told = {
        "checks": {
            "run": len(ordinary),
            "blocking": sum(r.severity == "BLOCK" for r in ordinary),
            "failed": checks.failed(ordinary),
        },
        "second_calculator": {
            "tables": len(recalculated),
            "rows": sum(r.rows_checked for r in recalculated),
            "failed": checks.failed(recalculated),
            "examples": examples,
        },
        "cut_off": {"day": day, "rows": sum(r.rows_checked for r in cut), "failed": checks.failed(cut)},
    }
    return [*ordinary, *recalculated, *cut], told


def record_run(spark, run_sql, places: Places, run_id: str, args, began: str, status: str, rows_out: int) -> None:
    """Adds this run's pipeline_run line and its audit event. Used on success and on failure."""
    bronze_tables.record(
        spark,
        run_sql,
        places,
        "pipeline_run",
        [
            {
                "run_id": run_id,
                "pipeline_name": "gold_build",
                "layer": "GOLD",
                "code_version": args.code_version,
                "config_hash": FEATURE_SET_VERSION,
                "started_at": began,
                "finished_at": audit.now(),
                "run_status": "SUCCEEDED" if status == "SUCCEEDED" else "FAILED",
                "rows_in": 0,
                "rows_out": rows_out,
            }
        ],
    )
    facts = {"run_id": run_id, "status": status, "rows_out": rows_out}
    audit.append(spark, run_sql, places, [("GOLD_BUILT", facts)], STREAM, ACTOR)


def run_step(spark, args: argparse.Namespace) -> dict:
    """Runs the step. Output: the summary. Raises when it cannot be completed safely."""
    started, run_sql, watch = time.perf_counter(), cloud_job.sql_runner(spark), cloud_job.Stopwatch()
    catalog = DATASETS[DATASET]["catalog"]
    places, test_places = Places(catalog), practice.places(catalog)
    summary = {"step": args.step, "python": sys.version.split()[0], "spark": getattr(spark, "version", "?")}
    summary["practice_area"] = test_places.gold
    spark.conf.set("spark.sql.session.timeZone", TIME_ZONE)
    objects.ensure_catalog(run_sql, catalog, create=False)
    summary["objects"] = watch.time("create_objects", lambda: tables.provision(run_sql, places))
    watch.time("create_practice_objects", lambda: tables.provision(run_sql, test_places, practice.SILVER))
    tried = watch.time("practice", lambda: try_practice(spark, run_sql, test_places))
    summary["practice"] = tried
    if not tried["ok"]:
        # If Gold gets a hand-worked world wrong, its numbers on real data mean nothing.
        summary.update(status="PRACTICE_FAILED", stage_seconds=watch.seconds)
        return summary
    held = held_back(run_sql, places)
    summary["silver_rows_held_back"] = held
    if held != 0:
        # Facts worked out from incomplete Silver would look like quiet accounts (D-006).
        summary.update(status="SILVER_INCOMPLETE", stage_seconds=watch.seconds)
        return summary
    before = watch.time("snapshot", lambda: load.input_fingerprint(run_sql, places))
    began = audit.now()
    run_id = RUN_PREFIX + uuid.uuid4().hex[:16].upper()
    try:
        built = watch.time("build", lambda: load.build(spark, run_sql, places, run_id, began, say=cloud_job.say))
        again = watch.time(
            "build_again",
            lambda: load.build(spark, run_sql, places, run_id + "B", audit.now(), say=cloud_job.say),
        )
        results, told = prove(run_sql, places, built, args.sample, watch)
    except Exception:
        record_run(spark, run_sql, places, run_id, args, began, "FAILED", 0)
        raise
    unchanged = load.input_fingerprint(run_sql, places) == before
    failed = checks.failed(results)
    status = "CHECKS_FAILED" if failed or not unchanged else "SUCCEEDED"
    rows = built["rows"]

    def save() -> None:
        """Adds the run's own records: the check results, one pipeline run and one audit event."""
        bronze_tables.record(spark, run_sql, places, "data_quality_result", bronze_checks.as_records(results, run_id))
        record_run(spark, run_sql, places, run_id, args, began, status, sum(rows.values()))

    watch.time("record", save)
    summary.update(
        told,
        status=status,
        run_id=run_id,
        build=built,
        build_again={"kind": again["kind"], "filled": again["filled"], "same_rows": again["rows"] == rows},
        gold_rows=sum(rows.values()),
        tables=len(schema.tables()),
        facts_present=facts_present(run_sql, places, built["build"]),
        patterns_present=patterns_present(run_sql, places, built["build"]),
        silver_unchanged=unchanged,
        audit_events=audit.verify(run_sql, places, STREAM)[0],
        stage_seconds=watch.seconds,
        peak_memory_mb=watch.memory,
        step_seconds=round(time.perf_counter() - started, 1),
    )
    return summary


def main(argv: list[str], spark=None) -> dict:
    """Input: the job's options and, in tests, a stand-in session. Output: the summary."""
    args = parser().parse_args(argv)
    if spark is None:
        from pyspark.sql import SparkSession  # only exists inside Databricks

        spark = SparkSession.builder.getOrCreate()
    summary = run_step(spark, args)
    cloud_job.say(cloud_job.BEGIN)
    cloud_job.say(json.dumps(summary, indent=1, default=str))
    cloud_job.say(cloud_job.END)
    return summary


if __name__ == "__main__":
    main(sys.argv[1:])
