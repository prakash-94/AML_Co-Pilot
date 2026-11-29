"""Run from this computer to start one step of the Bronze load in Databricks.

    python -m aml_platform.bronze.launch show
        prints what would be uploaded and started. Uses no network and reads no secret.
    python -m aml_platform.bronze.launch run --step bronze1 --yes-use-databricks
    python -m aml_platform.bronze.launch run --step bronze2 --yes-use-databricks
    python -m aml_platform.bronze.launch run --step verify --yes-use-databricks

The safety rules are those of the data test's launcher (aml_platform/cloud/launch.py), whose code it
uses: nothing happens without --yes-use-databricks; each run is a one-time serverless run with retries
off; after 2 failed runs, or any run with a doubtful end, no further run starts.
"""

import argparse
import json
import sys
import time
from pathlib import Path

from aml_platform.bronze import STEPS
from aml_platform.cloud import launch as shared
from aml_platform.generator import writer

RECORD = shared.ROOT / "local_data" / "databricks_bronze_runs.json"
FOLDER = "aml_platform_bronze"  # in the user's workspace, used only by these runs


def check_allowed(runs: list[dict], step: str) -> None:
    """Raises LaunchError when the plan's limits or order forbid starting this step now."""
    for outcome, reason in shared.BLOCKING.items():
        if any(r["outcome"] == outcome for r in runs):
            raise shared.LaunchError(reason)
    failures = sum(r["outcome"] != "succeeded" for r in runs)
    if failures >= shared.MAX_FAILED_RUNS:
        raise shared.LaunchError(f"{failures} runs have failed, which is the limit. Ask the owner.")
    done = {r["step"] for r in runs if r["outcome"] == "succeeded"}
    if step in done:
        raise shared.LaunchError(f"the '{step}' step already succeeded. Nothing to do.")
    needed = STEPS[step]["after"]
    if needed and needed not in done:
        raise shared.LaunchError(f"run the '{needed}' step successfully before '{step}'.")


def run_request(folder: str, step: str, version: str, attempt: int, mode: str) -> dict:
    """Input: the uploaded folder and the run's facts. Output: the body of a one-time run request."""
    request = shared.run_request(folder, step, version, "", attempt, mode)
    request["run_name"] = f"aml-platform-{step}"
    request["idempotency_token"] = f"aml-{step}-{shared.upload_fingerprint()}-{attempt}"
    task = request["tasks"][0]
    task["task_key"] = "bronze"
    task["spark_python_task"] = {
        "python_file": f"{folder}/aml_platform/bronze/job.py",
        "parameters": ["--root", folder, "--step", step, "--code-version", version],
    }
    return request


def problems(step: str, summary: dict) -> list[str]:
    """Input: a step and the job's summary. Output: why its results are not good enough.

    A missing result counts as a failed one, never as "all clear" (D-006, D-071). The wanted row
    counts are this code's own, not the job's.
    """
    wanted = STEPS[step]
    if not wanted["loads"]:
        return _verification_problems(wanted, summary)
    load = summary.get("load") or {}
    again = summary.get("second_load") or {}
    found = summary.get("checks") or {}
    passed = {
        "the load did not succeed": summary.get("status") == "SUCCEEDED"
        and load.get("status") == "SUCCEEDED"
        and load.get("refused") == [],
        # What was there plus what arrived: right on a first run and on one finishing a stopped run.
        "the rows loaded do not complete the expected number": type(summary.get("rows_before")) is int
        and type(load.get("rows_loaded")) is int
        and summary["rows_before"] + load["rows_loaded"] == wanted["rows"],
        "loading again added rows or failed": again.get("status") == "SUCCEEDED"
        and again.get("rows_loaded") == 0
        and again.get("new_files") == 0,
        "Bronze does not hold the expected rows": summary.get("total_rows") == wanted["rows"]
        and summary.get("expected_rows") == wanted["rows"],
        "the payments are not the expected number": summary.get("payments") == wanted["payments"],
        "not every table was checked": summary.get("tables") == 25,
        "not every row's values were compared with its source": summary.get("rows_compared")
        == wanted["rows"],
        "the checks did not all pass": bool(found.get("run")) and found.get("failed") == [],
        "input files changed or were not looked at": bool(summary.get("input_files"))
        and summary.get("input_files_unchanged") is True,
        "no audit trail was written": bool(summary.get("audit_events")),
    }
    if wanted["after"]:
        passed["rows loaded earlier changed"] = (
            bool(summary.get("earlier_batches")) and summary.get("earlier_rows_unchanged") is True
        )
    else:
        passed["the practice with broken files did not catch exactly the planted faults"] = (
            summary.get("practice_ok") is True
        )
    return [reason for reason, ok in passed.items() if not ok]


def _verification_problems(wanted: dict, summary: dict) -> list[str]:
    """The pass marks of the check-only step. A missing result counts as a failed one."""
    found = summary.get("checks") or {}
    passed = {
        "the check did not succeed": summary.get("status") == "SUCCEEDED",
        "the value check did not count exactly the planted differences": summary.get("proof_ok")
        is True,
        "Bronze does not hold the expected rows": summary.get("total_rows") == wanted["rows"]
        and summary.get("expected_rows") == wanted["rows"],
        "the payments are not the expected number": summary.get("payments") == wanted["payments"],
        "not every table was checked": summary.get("tables") == 25,
        "not every row's values were compared with its source": summary.get("rows_compared")
        == wanted["rows"],
        "the checks did not all pass": bool(found.get("run")) and found.get("failed") == [],
        "Bronze rows changed during the check or were not looked at": bool(
            summary.get("earlier_batches")
        )
        and summary.get("bronze_rows_unchanged") is True,
        "input files changed or were not looked at": bool(summary.get("input_files"))
        and summary.get("input_files_unchanged") is True,
        "no audit trail was written": bool(summary.get("audit_events")),
    }
    return [reason for reason, ok in passed.items() if not ok]


def start(client, step: str, version: str, mode: str, record: Path, sleep=time.sleep) -> int:
    """Uploads, starts one run, waits and reports. Output: 0 only when the run and its checks succeeded."""
    runs = shared.read_record(record)
    check_allowed(runs, step)
    user = shared.call(client, "GET", "/api/2.0/preview/scim/v2/Me")["userName"]
    place = f"/Users/{user}/{FOLDER}/{shared.upload_fingerprint()}"
    shared.say(f"uploaded {shared.upload(client, place)} files to a folder used only by these runs")
    attempt = sum(r["step"] == step for r in runs) + 1
    body = run_request(f"/Workspace{place}", step, version, attempt, mode)
    judge = lambda summary: problems(step, summary)
    return shared.submit_and_judge(client, runs, step, body, mode, record, judge, sleep)


def show() -> None:
    """Prints what a run would send, without any network use and without reading .env."""
    shared.say(f"{len(shared.files_to_upload())} files would be uploaded.")
    request = run_request("<your own workspace folder>", "bronze1", "<commit>", 1, "standard")
    shared.say("one-time run request:\n" + json.dumps(request, indent=1))


def main(
    argv: list[str] | None = None,
    client_factory=shared.real_client,
    record: Path = RECORD,
    sleep=time.sleep,
) -> int:
    """Runs a command. Output: 0 success, 1 the run did not succeed, 2 nothing was started."""
    options = argparse.ArgumentParser(
        prog="python -m aml_platform.bronze.launch", description=__doc__.split("\n")[0]
    )
    commands = options.add_subparsers(dest="command", required=True)
    commands.add_parser("show", help="print what would happen; no network")
    run = commands.add_parser("run", help="upload and start one run in Databricks")
    run.add_argument("--step", choices=tuple(STEPS), required=True)
    run.add_argument("--performance", choices=("standard", "optimized"), default="standard")
    run.add_argument(
        "--yes-use-databricks",
        action="store_true",
        help="required: confirms Databricks may be used",
    )
    args = options.parse_args(argv)
    if args.command == "show":
        show()
        return 0
    if not args.yes_use_databricks:
        shared.say(
            "Nothing was done. This would use Databricks and its shared daily limit. "
            "Add --yes-use-databricks only after the owner has approved the run."
        )
        return 2
    try:
        with client_factory() as client:
            version = writer.code_version()
            return start(client, args.step, version, args.performance, record, sleep)
    except shared.LaunchError as error:
        shared.say(f"not started or not finished: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
