"""Runs detection on this computer, in the SQLite stand-in (not Databricks).

    python -m aml_platform.detection.local --silver <saved Silver folder> --gold <Gold folder> --out <new folder>

Gold is built once from the saved Silver into the Gold folder and reused afterwards. The run writes
the findings, what is needed to score them, and the fast path's replay to the new folder. It never
reads the answer key; scoring is a separate program (evaluation/program.py).
"""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from aml_platform.bronze import audit
from aml_platform.cloud import DATASETS
from aml_platform.cloud import job as cloud_job
from aml_platform.detection import batch, screening
from aml_platform.detection.stream import replay
from aml_platform.gold import Places, load, local, tables

CATALOG = DATASETS["normal"]["catalog"]


def from_json(value, kind):
    """Stands in for Spark's from_json: the stand-in keeps lists as their JSON text."""
    return value


def size(value):
    """Stands in for Spark's size of a list kept as JSON text."""
    return -1 if value is None else len(json.loads(value))


class DetectionSpark(local.GoldSpark):
    """The part of a Spark session that detection uses."""

    def __init__(self, volumes):
        """Input: the folder that plays /Volumes."""
        super().__init__(volumes)
        self.db.create_function("from_json", 2, from_json, deterministic=True)
        self.db.create_function("size", 1, size, deterministic=True)


def build_gold(silver: Path, folder: Path, say=lambda message: None) -> None:
    """Builds Gold from a saved Silver and saves it in the folder."""
    folder.mkdir(parents=True, exist_ok=True)
    spark = DetectionSpark(folder / "volumes")
    local.restore(spark, silver)
    run_sql = cloud_job.sql_runner(spark)
    places = Places(CATALOG)
    tables.provision(run_sql, places)
    load.build(spark, run_sql, places, "GLD_DETECTION", audit.now(), say=say)
    local.save(spark, folder)


def latest_build(run_sql, places: Places) -> int:
    """Output: the newest Gold build that finished. Raises RuntimeError when there is none."""
    rows = run_sql(f"SELECT max(`build`) AS b FROM {places.table('build_log')} WHERE `status` = 'SUCCEEDED'")
    if rows[0]["b"] is None:
        raise RuntimeError("there is no finished Gold build")
    return int(rows[0]["b"])


def for_scoring(run_sql, places: Places, build: int, reference: batch.Reference) -> dict:
    """Output: who there is and who owns which account, so findings can be scored."""
    people = batch.gold(run_sql, places, "customer_window", build, "DISTINCT `customer_id`")
    owners = {
        account: sorted({h[1] for h in held if h[2] in ("PRIMARY", "JOINT")})
        for account, held in reference.of_account.items()
    }
    tiers = run_sql(
        f"SELECT DISTINCT `subject_id` FROM {places.table('risk_score')} "
        f"WHERE `subject_type` = 'CUSTOMER' AND `tier` = 'HIGH' AND `scoring_version` LIKE '%-{int(build)}'"
    )
    return {
        "customers": sorted(r["customer_id"] for r in people),
        "owners": owners,
        "high_customers": sorted(r["subject_id"] for r in tiers),
    }


def run(
    gold_folder: Path, out: Path, fast: bool = True, say=lambda message: None, places: Places | None = None
) -> dict:
    """Input: the saved Gold, a new folder, whether to replay the fast path, and where Gold is (the
    real schemas unless told otherwise). Output: the summary.
    """
    if out.exists():
        raise local.StandInError(f"{out} already exists. Choose a new folder.")
    spark = DetectionSpark(Path(tempfile.mkdtemp()))
    local.restore(spark, gold_folder)
    run_sql = cloud_job.sql_runner(spark)
    places = places or Places(CATALOG)
    build = latest_build(run_sql, places)
    began = time.time()
    summary = {"screening": screening.run(spark, run_sql, places, audit.now(), say=say)}  # reads names, saves ids
    summary["slow_path"] = batch.run(spark, run_sql, places, build, audit.now(), say=say)
    summary["slow_path"]["seconds"] = round(time.time() - began, 1)
    say("slow path done")
    out.mkdir(parents=True)
    detector = summary["slow_path"]["detector_version"]
    write = lambda name, found: (out / name).write_text(json.dumps(found, indent=1, default=str), encoding="utf-8")
    write("findings.json", {"detector_version": detector, "gold_build": build, "findings": batch.export(run_sql, places, detector)})
    write("for_scoring.json", for_scoring(run_sql, places, build, batch.Reference(run_sql, places)))
    if fast:
        began = time.time()
        summary["fast_path"] = replay.replay(run_sql, places, build, screening.Links(run_sql, places, batch.Reference(run_sql, places)).confirmed_customers())
        summary["fast_path"]["seconds"] = round(time.time() - began, 1)
        decided = {k: summary["fast_path"].pop(k) for k in ("stopped", "judged")}
        write("fast_decisions.json", {"detector_version": batch.LOADED, **decided})
        say("fast path done")
    write("summary.json", summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    """Runs the rehearsal. Output: 0 when the run succeeded and the two paths agree, else 1."""
    options = argparse.ArgumentParser(prog="python -m aml_platform.detection.local")
    options.add_argument("--silver", type=Path, help="a folder with a saved Silver, to build Gold from")
    options.add_argument("--gold", type=Path, required=True, help="the folder of the saved Gold")
    options.add_argument("--out", type=Path, required=True, help="a new folder for the results")
    options.add_argument("--no-fast", action="store_true", help="skip the fast path replay")
    args = options.parse_args(argv)
    say = lambda message: sys.stdout.write(f"{message}\n")
    if not (args.gold / f"{local.SAVED}.db").exists():
        if args.silver is None:
            options.error("there is no saved Gold: give --silver to build it")
        build_gold(args.silver, args.gold, say)
    summary = run(args.gold, args.out, not args.no_fast, say)
    say(json.dumps(summary, indent=1, default=str))
    parity = (summary.get("fast_path") or {}).get("parity") or {}
    return 1 if parity.get("different") else 0


if __name__ == "__main__":
    sys.exit(main())
