"""The program that runs inside Databricks, as a one-time serverless run.

    --step normal1  new place: bad-row proof, make a half-size normal part, check it, accept it
    --step normal2  add a second one: earlier files must not change; check the new rows
    --step normal3  add a third one, with the same rules as the second

Each step times its stages (D-078). One save covers a whole part (D-076).

It prints one summary between AML_SUMMARY_BEGIN and AML_SUMMARY_END, which the launcher reads. It raises
on a real error and never calls sys.exit(0), which Databricks reports as a failure.
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path


def _use_uploaded_code(argv: list[str]) -> None:
    """Puts the uploaded folder (given as --root) on Python's import path before the platform is imported."""
    if "--root" in argv:
        sys.path.insert(0, argv[argv.index("--root") + 1])


_use_uploaded_code(sys.argv[1:])

from aml_platform.cloud import DATASETS, STEPS, VOLUMES, canary, objects, spark_checks
from aml_platform.cloud.spark_sink import SparkSink
from aml_platform.generator import writer
from aml_platform.generator.config import RECIPES, GeneratorConfig
from aml_platform.generator.storage import Layout
from aml_platform.quality.report import render, run_checks, save_results

BEGIN, END = "AML_SUMMARY_BEGIN", "AML_SUMMARY_END"


def say(message: str) -> None:
    """Writes one line to the run's log."""
    sys.stdout.write(message + "\n")


def parser() -> argparse.ArgumentParser:
    """Output: the options of the job."""
    options = argparse.ArgumentParser(description="AML platform data test inside Databricks")
    options.add_argument("--root", help="folder holding the uploaded code")
    options.add_argument("--step", choices=tuple(STEPS), required=True)
    options.add_argument("--code-version", default="unknown")
    options.add_argument("--expect-fingerprint", help="data fingerprint produced on the laptop")
    options.add_argument("--volumes-root", default="/Volumes")
    return options


def layout_for(volumes_root: str, catalog: str) -> Layout:
    """Output: a dataset's two volumes. Files are not swapped into place by renaming on volumes."""
    base = Path(volumes_root) / catalog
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


def peak_memory_mb() -> int | None:
    """Output: the most memory this Python program has used so far, in MB; None where unreadable.

    This is the program that makes the data and runs the full checker. Spark's own memory is
    elsewhere and is not measured.
    """
    try:
        import resource  # exists on Linux, where Databricks runs; not on Windows
    except ImportError:
        return None
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)  # Linux gives KB


class Stopwatch:
    """Times named stages and records the program's peak memory after each."""

    def __init__(self):
        """Starts with nothing timed."""
        self.seconds: dict[str, float] = {}
        self.memory: dict[str, int | None] = {}

    def time(self, stage: str, work):
        """Input: a stage name and a function. Output: its result. The time is added to the stage."""
        started = time.perf_counter()
        result = work()
        self.seconds[stage] = round(
            self.seconds.get(stage, 0.0) + time.perf_counter() - started, 1
        )
        self.memory[stage] = peak_memory_mb()
        # Written as it happens: if the run stops, the log shows how far it got and with what memory.
        say(f"stage {stage}: {self.seconds[stage]} s, peak memory {self.memory[stage]} MB")
        return result


def frozen_files(layout: Layout) -> dict[str, str]:
    """Output: name -> fingerprint of every data file, receipt and acceptance record that exists."""
    records = [
        path
        for folder in (writer.CHECKPOINTS, writer.ACCEPTED)
        for path in (layout.private / folder).glob("*.json")
    ]
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in [*layout.data_files(), *records]}


def run_step(spark, args: argparse.Namespace) -> dict:
    """Runs one step. Output: the summary. Raises when the step cannot be completed safely."""
    started, run_sql, step = time.perf_counter(), sql_runner(spark), STEPS[args.step]
    dataset, parts = DATASETS[step["dataset"]], step["parts"]
    catalog, cfg = dataset["catalog"], RECIPES[dataset["recipe"]]
    layout, watch = layout_for(args.volumes_root, catalog), Stopwatch()
    summary = {
        "step": args.step,
        "python": sys.version.split()[0],
        "spark": getattr(spark, "version", "?"),
        "parts": parts,
    }
    summary["catalog"] = watch.time(
        "create_objects",
        lambda: objects.provision(run_sql, catalog, create_catalog=step["after"] is None),
    )
    proof = watch.time("bad_row_proof", lambda: canary.self_test(run_sql))
    summary["checks_can_fail"], summary["bad_row_counts"] = proof["ok"], proof["found"]
    accepted_before = sorted(writer.accepted_parts(layout))
    # The parts the earlier step made must all have been accepted before more are added (D-075).
    needed = STEPS[step["after"]]["parts"] if step["after"] else 0
    if accepted_before[:needed] != list(range(1, needed + 1)):
        raise RuntimeError("an earlier part has not been accepted, so nothing may be added")
    before = watch.time("fingerprint_existing_files", lambda: frozen_files(layout))
    sink = SparkSink(spark)
    made = watch.time(
        "write",
        lambda: writer.generate(
            cfg,
            layout,
            log=say,
            sink=sink,
            version=args.code_version,
            parts=parts,
            save_by="part",
        ),
    )
    if made["status"] != "SUCCEEDED":
        raise RuntimeError(f"the data was not all written: {made['status']}")
    after = watch.time("fingerprint_existing_files", lambda: frozen_files(layout))
    groups = len([b for b in made["written"] if b])  # batch 0 is reference data, not customers
    summary.update({k: made[k] for k in ("status", "written", "skipped", "rows_written", "saves")})
    summary.update(
        {
            "generate_seconds": made["seconds"],
            "writing_seconds": {
                **made["stage_seconds"],
                **{k: round(v, 3) for k, v in sink.seconds.items()},
            },
            "customer_groups_written": groups,
            "seconds_per_customer_group": round(made["seconds"] / groups, 1) if groups else None,
            "earlier_files": len(before),
            "earlier_files_unchanged": all(after.get(k) == v for k, v in before.items()),
        }
    )
    summary.update(
        check_and_report(spark, run_sql, layout, cfg, args, watch, accepted_before, proof["ok"])
    )
    summary["stage_seconds"] = watch.seconds
    summary["peak_memory_mb"] = watch.memory
    summary["step_seconds"] = round(time.perf_counter() - started, 1)
    return summary


def check_and_report(
    spark,
    run_sql,
    layout: Layout,
    cfg: GeneratorConfig,
    args,
    watch: Stopwatch,
    accepted_before: list[int],
    checks_can_fail: bool,
) -> dict:
    """Loads the small tables, runs both kinds of checks, saves the results and writes the report."""
    step = STEPS[args.step]
    catalog, parts = DATASETS[step["dataset"]]["catalog"], step["parts"]
    fingerprint = writer.dataset_fingerprint(layout, cfg, parts)
    answers = watch.time("load_answers", lambda: objects.load_answers(run_sql, catalog, layout))
    new = [p for p in range(1, parts + 1) if p not in accepted_before]
    # When everything is new, every row is judged; otherwise row rules judge the new parts only.
    folders = None
    if 0 < len(new) < parts:
        folders = [
            receipt["batch"]
            for part in new
            for receipt in writer.receipts_for(layout, writer.batches_in_part(cfg, part))
        ]
    statements = []

    def counted(statement: str) -> list[dict]:
        """Runs a statement and remembers it, to report how many questions the checks asked."""
        statements.append(statement)
        return run_sql(statement)

    spark_results = watch.time(
        "spark_checks", lambda: spark_checks.run(counted, layout, cfg, parts, folders)
    )
    outcome = watch.time("full_checker", lambda: run_checks(layout))
    failed = [f"{r.table} {r.rule_id}: {r.rows_failed}" for r in spark_results if not r.passed]
    differences = spark_checks.disagreements(spark_results, outcome.rules)
    # A part is accepted only when the checks can fail and none of them did (D-075, D-077).
    watch.time(
        "save_results",
        lambda: save_results(
            layout,
            outcome,
            version=args.code_version,
            accept=checks_can_fail and not failed and not differences,
        ),
    )
    tables = watch.time(
        "load_results", lambda: objects.load_results(spark, run_sql, catalog, layout)
    )
    found = {
        "fingerprint": fingerprint,
        "same_data_as_laptop": None
        if not args.expect_fingerprint
        else fingerprint == args.expect_fingerprint,
        "spark_checks": {
            "run": len(spark_results),
            "failed": failed,
            "data_questions": sum(not s.startswith("CREATE") for s in statements),
            "row_rules_judged_folders": folders,
        },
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
        "accepted_parts": sorted(writer.accepted_parts(layout)),
        "answer_table_rows": answers,
        "result_table_rows": tables,
        "file_bytes": bytes_by_area(layout),
        "table_bytes": watch.time("measure_tables", lambda: objects.table_sizes(run_sql, catalog)),
    }
    # The report goes in the private volume: it describes the answer key.
    text = render(outcome).replace(
        "These checks run **on this computer** using SQLite. They are not Databricks results.",
        "The checks below ran **inside Databricks** with the SQLite checker; the Spark SQL results are in the run summary.",
    )
    writer.write_file(
        layout.private / "reports" / f"databricks_report_{args.step}.md",
        text.encode(),
        layout.atomic,
    )
    return found


def main(argv: list[str], spark=None) -> dict:
    """Input: the job's options and, in tests, a stand-in session. Output: the summary it printed."""
    args = parser().parse_args(argv)
    if spark is None:
        from pyspark.sql import SparkSession  # only exists inside Databricks

        spark = SparkSession.builder.getOrCreate()
    summary = run_step(spark, args)
    say(BEGIN)
    say(json.dumps(summary, indent=1))
    say(END)
    return summary


if __name__ == "__main__":
    main(sys.argv[1:])
