"""The program that runs inside Databricks, as a one-time serverless run.

    --step first    create the pilot's objects, write 2 batches, stop on purpose
    --step resume   finish the pilot (proving restart), load the small tables, check, measure, report

It prints one summary between AML_SUMMARY_BEGIN and AML_SUMMARY_END, which the launcher reads. It raises
on a real error and never calls sys.exit(0), which Databricks reports as a failure.
"""

import argparse
import json
import sys
import time
from pathlib import Path


def _use_uploaded_code(argv: list[str]) -> None:
    """Puts the uploaded folder (given as --root) on Python's import path before the platform is imported."""
    if "--root" in argv:
        sys.path.insert(0, argv[argv.index("--root") + 1])


_use_uploaded_code(sys.argv[1:])

from aml_platform.cloud import CATALOG, VOLUMES, objects, spark_checks
from aml_platform.cloud.spark_sink import SparkSink
from aml_platform.generator import writer
from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.storage import Layout
from aml_platform.quality.report import render, run_checks, save_results

BEGIN, END = "AML_SUMMARY_BEGIN", "AML_SUMMARY_END"
FIRST_STEP_BATCHES = 2


def say(message: str) -> None:
    """Writes one line to the run's log."""
    sys.stdout.write(message + "\n")


def parser() -> argparse.ArgumentParser:
    """Output: the options of the job."""
    options = argparse.ArgumentParser(description="AML platform pilot inside Databricks")
    options.add_argument("--root", help="folder holding the uploaded code")
    options.add_argument("--step", choices=("first", "resume"), required=True)
    options.add_argument("--code-version", default="unknown")
    options.add_argument("--expect-fingerprint", help="data fingerprint produced on the laptop")
    options.add_argument("--volumes-root", default="/Volumes")
    return options


def layout_for(volumes_root: str) -> Layout:
    """Output: the two volumes. Files are not swapped into place by renaming on volumes."""
    base = Path(volumes_root) / CATALOG
    return Layout(
        base / "landing" / VOLUMES["landing"], base / "eval" / VOLUMES["eval"], atomic=False
    )


def sql_runner(spark):
    """Output: a function that runs one statement and returns its rows as dictionaries."""
    return lambda statement: [row.asDict() for row in spark.sql(statement).collect()]


def bytes_by_area(layout: Layout) -> dict[str, int]:
    """Output: bytes of all files in each area."""
    size = lambda folder: sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
    return {
        "landing": size(layout.landing),
        "answers": size(layout.private / "eval"),
        "receipts": size(layout.private / writer.CHECKPOINTS),
    }


def run_step(spark, args: argparse.Namespace, cfg: GeneratorConfig) -> dict:
    """Runs one step. Output: the summary. Raises when the step cannot be completed safely."""
    started, run_sql, layout = time.perf_counter(), sql_runner(spark), layout_for(args.volumes_root)
    first = args.step == "first"
    summary = {
        "step": args.step,
        "python": sys.version.split()[0],
        "spark": getattr(spark, "version", "?"),
    }
    summary["catalog"] = objects.provision(run_sql, create_catalog=first)
    made = writer.generate(
        cfg,
        layout,
        stop_after=FIRST_STEP_BATCHES if first else None,
        log=say,
        sink=SparkSink(spark),
        version=args.code_version,
    )
    summary.update({k: made[k] for k in ("status", "written", "skipped", "rows_written")})
    summary["generate_seconds"] = made["seconds"]
    if not first:
        if made["status"] != "SUCCEEDED":
            raise RuntimeError(f"the pilot did not finish: {made['status']}")
        summary.update(check_and_report(spark, run_sql, layout, cfg, args))
        # Restart is proven when this run skipped the batches the first run had finished.
        summary["restart_skipped_finished_batches"] = set(made["skipped"]) >= set(
            range(FIRST_STEP_BATCHES)
        )
    summary["step_seconds"] = round(time.perf_counter() - started, 1)
    return summary


def check_and_report(spark, run_sql, layout: Layout, cfg: GeneratorConfig, args) -> dict:
    """Loads the small tables, runs both kinds of checks, saves the results and writes the report."""
    fingerprint = writer.dataset_fingerprint(layout, cfg)
    answers = objects.load_answers(run_sql, layout)
    spark_results = spark_checks.run(run_sql, layout, cfg)
    outcome = run_checks(layout)
    failed = [f"{r.table} {r.rule_id}: {r.rows_failed}" for r in spark_results if not r.passed]
    differences = spark_checks.disagreements(spark_results, outcome.rules)
    # A part is accepted only when both kinds of checks passed (D-075).
    save_results(
        layout, outcome, version=args.code_version, accept=not failed and not differences
    )
    tables = objects.load_results(spark, run_sql, layout)
    found = {
        "fingerprint": fingerprint,
        "same_data_as_laptop": None
        if not args.expect_fingerprint
        else fingerprint == args.expect_fingerprint,
        "spark_checks": {"run": len(spark_results), "failed": failed},
        "spark_and_sqlite_disagree": differences,
        "full_checker": {
            "rules_passed": sum(r.passed for r in outcome.rules),
            "rules_run": len(outcome.rules),
            "separation_passed": sum(r.passed for r in outcome.separation),
            "separation_run": len(outcome.separation),
            "stories_matching": sum(f.correct for f in outcome.findings),
            "stories": len(outcome.findings),
            "shortcut_tests_outside_limits": len(outcome.leaks),
            "usable": outcome.usable,
        },
        "answer_table_rows": answers,
        "result_table_rows": tables,
        "file_bytes": bytes_by_area(layout),
        "table_bytes": objects.table_sizes(run_sql),
    }
    # The report goes in the private volume: it describes the answer key.
    text = render(outcome).replace(
        "These checks run **on this computer** using SQLite. They are not Databricks results.",
        "The checks below ran **inside Databricks** with the SQLite checker; the Spark SQL results are in the run summary.",
    )
    writer.write_file(
        layout.private / "reports" / "databricks_report.md", text.encode(), layout.atomic
    )
    return found


def main(argv: list[str], spark=None) -> dict:
    """Input: the job's options and, in tests, a stand-in session. Output: the summary it printed."""
    args = parser().parse_args(argv)
    if spark is None:
        from pyspark.sql import SparkSession  # only exists inside Databricks

        spark = SparkSession.builder.getOrCreate()
    summary = run_step(spark, args, GeneratorConfig())
    say(BEGIN)
    say(json.dumps(summary, indent=1))
    say(END)
    return summary


if __name__ == "__main__":
    main(sys.argv[1:])
