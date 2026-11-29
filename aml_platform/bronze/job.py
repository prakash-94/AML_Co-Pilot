"""The Bronze program that runs inside Databricks, as a one-time serverless run.

    --step bronze1  create the Bronze objects; practice on broken files; release parts 1 and 2, load,
                    load again, check
    --step bronze2  release part 3, load only what is new, load again, check
    --step verify   load nothing: check what Bronze holds, including every value against its file

It prints one summary between AML_SUMMARY_BEGIN and AML_SUMMARY_END, which the launcher reads. It
raises on a real error and never calls sys.exit(0), which Databricks reports as a failure.
"""

import argparse
import json
import sys
import time
import uuid
from pathlib import Path


def _use_uploaded_code(argv: list[str]) -> None:
    """Puts the uploaded folder (given as --root) on Python's import path before the platform is imported."""
    if "--root" in argv:
        sys.path.insert(0, argv[argv.index("--root") + 1])


_use_uploaded_code(sys.argv[1:])

from aml_platform.bronze import (
    DATASET,
    RELEASES_VOLUME,
    STEPS,
    Places,
    audit,
    checks,
    contract,
    loader,
    practice,
    release,
    tables,
)
from aml_platform.cloud import DATASETS, objects
from aml_platform.cloud import job as cloud_job
from aml_platform.generator.config import RECIPES
from aml_platform.generator.writer import sha256_file


def parser() -> argparse.ArgumentParser:
    """Output: the options of the job."""
    options = argparse.ArgumentParser(description="AML platform Bronze load inside Databricks")
    options.add_argument("--root", help="folder holding the uploaded code")
    options.add_argument("--step", choices=tuple(STEPS), required=True)
    options.add_argument("--code-version", default="unknown")
    options.add_argument("--volumes-root", default="/Volumes")
    return options


def input_fingerprints(files: Path) -> dict[str, str]:
    """Output: name -> fingerprint of every input data file, to show Bronze changes none."""
    return {
        p.relative_to(files).as_posix(): sha256_file(p) for p in files.glob("*/batch=*/*.parquet")
    }


def snapshot(run_sql, places: Places) -> dict[str, tuple]:
    """Output: "table file batch" -> facts about its rows, to show earlier rows did not change.

    One question for all the tables.
    """
    parts = [
        f"SELECT '{feed}' AS feed, source_file, batch_id, count(*) AS n, min(record_hash) AS low, "
        f"max(record_hash) AS high, max(ingestion_timestamp) AS loaded "
        f"FROM {places.table(feed)} GROUP BY source_file, batch_id"
        for feed in contract.feeds()
    ]
    return {
        f"{r['feed']} {r['source_file']} {r['batch_id']}": (
            int(r["n"]),
            r["low"],
            r["high"],
            str(r["loaded"]),
        )
        for r in run_sql(" UNION ALL ".join(parts))
    }


def check_previous_step(held: dict, releases: Path, step: str) -> None:
    """For a later step: every file of the earlier step must be in Bronze, complete.

    Input: a snapshot, the releases folder and the step. Raises RuntimeError. Only the EARLIER
    parts are judged, so that this step can be run again after it stopped part way.
    """
    after = STEPS[step]["after"]
    if not after:
        return
    wanted = STEPS[after]["rows"]
    earlier = [e for e in release.read_releases(releases) if e["part"] <= STEPS[after]["parts"]]
    there = {}
    for key, facts in held.items():
        _, source, _ = key.split(" ")
        there[source] = there.get(source, 0) + facts[0]
    present = sum(there.get(e["path"], 0) for e in earlier)
    complete = all(there.get(e["path"], 0) == e["rows"] for e in earlier)
    if sum(e["rows"] for e in earlier) != wanted or not complete:
        raise RuntimeError(
            f"the '{after}' step is not complete: Bronze holds {present} of its rows, not {wanted}. "
            "Nothing was loaded."
        )


def checked_facts(results: list, places: Places) -> dict:
    """Input: the checks' results. Output: what they counted, for the run's summary."""
    # rows per table, counted by the row_status check (it judges every row in the table)
    rows = {r.table: r.rows_checked for r in results if r.rule_id == "every_row_status_ok"}
    return {
        "total_rows": sum(rows.values()),
        "payments": rows.get(f"{places.tables}.payment_transaction_raw"),
        "tables": len(rows),
        "rows_by_table": rows,
        "rows_compared": sum(r.rows_checked for r in results if r.rule_id == "values_match_source"),
        "checks": {
            "run": len(results),
            "blocking": sum(r.severity == "BLOCK" for r in results),
            "failed": checks.failed(results),
        },
    }


def load_and_check(spark, run_sql, layout, releases: Path, args, watch) -> dict:
    """Releases the step's parts, loads, loads again, checks and records. Output: part of the summary."""
    places = Places(DATASETS[DATASET]["catalog"])
    cfg = RECIPES[DATASETS[DATASET]["recipe"]]
    before = watch.time("snapshot", lambda: snapshot(run_sql, places))
    check_previous_step(before, releases, args.step)
    published = watch.time(
        "release",
        lambda: release.publish(layout, cfg, releases, STEPS[args.step]["parts"]),
    )

    def load_once() -> dict:
        """Output: one load of everything released so far."""
        return loader.load(
            spark, run_sql, places, layout.landing, releases, args.code_version, cloud_job.say
        )

    first = watch.time("load", load_once)
    again = watch.time("load_again", load_once)
    listed = release.read_releases(releases)
    results = watch.time(
        "checks", lambda: checks.run(run_sql, places, listed, layout.landing)
    )
    watch.time(
        "record_checks",
        lambda: tables.record(
            spark,
            run_sql,
            places,
            "data_quality_result",
            checks.as_records(results, first["run_id"]),
        ),
    )
    after = watch.time("snapshot", lambda: snapshot(run_sql, places))
    return {
        "published": published["published"],
        "rows_before": sum(facts[0] for facts in before.values()),
        "load": first,
        "second_load": again,
        "expected_rows": sum(entry["rows"] for entry in listed),
        **checked_facts(results, places),
        "earlier_batches": len(before),
        "earlier_rows_unchanged": all(after.get(k) == v for k, v in before.items()),
        "audit_events": audit.verify(run_sql, places)[0],
    }


def verify_step(spark, args: argparse.Namespace) -> dict:
    """Checks what Bronze holds and loads nothing. Output: the summary.

    It adds only its own records: the check results, one pipeline run and one audit event.
    """
    started, run_sql = time.perf_counter(), cloud_job.sql_runner(spark)
    catalog, watch = DATASETS[DATASET]["catalog"], cloud_job.Stopwatch()
    layout, places = cloud_job.layout_for(args.volumes_root, catalog), Places(catalog)
    releases = Path(args.volumes_root) / catalog / "landing" / RELEASES_VOLUME
    summary = {
        "step": args.step,
        "python": sys.version.split()[0],
        "spark": getattr(spark, "version", "?"),
    }
    objects.ensure_catalog(run_sql, catalog, create=False)
    proof = watch.time("value_check_proof", lambda: checks.value_check_proof(run_sql))
    summary["proof_ok"], summary["proof_found"] = proof["ok"], proof["found"]
    if not proof["ok"]:
        # A comparison that misses planted differences says nothing about the real data.
        summary["status"], summary["stage_seconds"] = "PROOF_FAILED", watch.seconds
        return summary
    listed = release.read_releases(releases)
    if not listed:
        raise RuntimeError("nothing has been released, so there is nothing to check against.")
    files_before = watch.time("fingerprint_input", lambda: input_fingerprints(layout.landing))
    before = watch.time("snapshot", lambda: snapshot(run_sql, places))
    began = audit.now()
    results = watch.time(
        "checks", lambda: checks.run(run_sql, places, listed, layout.landing)
    )
    facts = checked_facts(results, places)
    status = "CHECKS_FAILED" if facts["checks"]["failed"] else "SUCCEEDED"
    run_id = "BRZ_" + uuid.uuid4().hex[:16].upper()
    record = lambda name, rows: tables.record(spark, run_sql, places, name, rows)

    def save() -> None:
        """Adds the check's own records: the results, one pipeline run and one audit event."""
        record("data_quality_result", checks.as_records(results, run_id))
        record(
            "pipeline_run",
            [
                {
                    "run_id": run_id,
                    "pipeline_name": "bronze_verification",
                    "layer": "BRONZE",
                    "code_version": args.code_version,
                    "config_hash": "verify",
                    "started_at": began,
                    "finished_at": audit.now(),
                    "run_status": "SUCCEEDED" if status == "SUCCEEDED" else "FAILED",
                    "rows_in": facts["rows_compared"],
                    "rows_out": 0,
                }
            ],
        )
        details = {"run_id": run_id, "checks": len(results), "failed": facts["checks"]["failed"]}
        audit.append(spark, run_sql, places, [("BRONZE_VERIFIED", details)])

    watch.time("record_checks", save)
    after = watch.time("snapshot", lambda: snapshot(run_sql, places))
    files_after = watch.time("fingerprint_input", lambda: input_fingerprints(layout.landing))
    summary.update(facts)
    summary.update(
        {
            "status": status,
            "run_id": run_id,
            "expected_rows": sum(entry["rows"] for entry in listed),
            "earlier_batches": len(before),
            "bronze_rows_unchanged": before == after,
            "input_files": len(files_before),
            "input_files_unchanged": files_before == files_after,
            "audit_events": audit.verify(run_sql, places)[0],
            "stage_seconds": watch.seconds,
            "peak_memory_mb": watch.memory,
            "step_seconds": round(time.perf_counter() - started, 1),
        }
    )
    return summary


def run_step(spark, args: argparse.Namespace) -> dict:
    """Runs one step. Output: the summary. Raises when the step cannot be completed safely."""
    if not STEPS[args.step]["loads"]:
        return verify_step(spark, args)
    started, run_sql = time.perf_counter(), cloud_job.sql_runner(spark)
    catalog, watch = DATASETS[DATASET]["catalog"], cloud_job.Stopwatch()
    layout = cloud_job.layout_for(args.volumes_root, catalog)
    base = Path(args.volumes_root) / catalog
    releases = base / "landing" / RELEASES_VOLUME
    summary = {
        "step": args.step,
        "python": sys.version.split()[0],
        "spark": getattr(spark, "version", "?"),
    }
    first_step = STEPS[args.step]["after"] is None
    summary["objects"] = watch.time(
        "create_objects",
        lambda: tables.provision(run_sql, Places(catalog), [f"landing.{RELEASES_VOLUME}"]),
    )
    if first_step:
        practice_places = Places.practice(catalog)
        watch.time(
            "create_practice_objects",
            lambda: tables.provision(run_sql, practice_places, practice.VOLUMES, practice.FEEDS),
        )
        tried = watch.time(
            "practice",
            lambda: practice.self_test(
                spark,
                run_sql,
                practice_places,
                base / "bronze_test" / "files",
                base / "bronze_test" / "releases",
                layout.atomic,
            ),
        )
        summary["practice_ok"], summary["practice_found"] = tried["ok"], tried["found"]
        if not tried["ok"]:
            # If the checks do not catch planted faults, their verdict on real data means nothing.
            summary["status"] = "PRACTICE_FAILED"
            summary["stage_seconds"] = watch.seconds
            return summary
    files_before = watch.time("fingerprint_input", lambda: input_fingerprints(layout.landing))
    summary.update(load_and_check(spark, run_sql, layout, releases, args, watch))
    files_after = watch.time("fingerprint_input", lambda: input_fingerprints(layout.landing))
    summary.update(
        {
            "input_files": len(files_before),
            "input_files_unchanged": files_before == files_after,
            "status": summary["load"]["status"],
            "stage_seconds": watch.seconds,
            "peak_memory_mb": watch.memory,
            "step_seconds": round(time.perf_counter() - started, 1),
        }
    )
    return summary


def main(argv: list[str], spark=None) -> dict:
    """Input: the job's options and, in tests, a stand-in session. Output: the summary it printed."""
    args = parser().parse_args(argv)
    if spark is None:
        from pyspark.sql import SparkSession  # only exists inside Databricks

        spark = SparkSession.builder.getOrCreate()
    summary = run_step(spark, args)
    cloud_job.say(cloud_job.BEGIN)
    cloud_job.say(json.dumps(summary, indent=1))
    cloud_job.say(cloud_job.END)
    return summary


if __name__ == "__main__":
    main(sys.argv[1:])
