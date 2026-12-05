"""Run from this computer to start the Gold build in Databricks.

    python -m aml_platform.gold.launch show
        prints what would be uploaded and started. Uses no network and reads no secret.
    python -m aml_platform.gold.launch run --step gold2 --yes-use-databricks

The safety rules are those of the data test's launcher (aml_platform/cloud/launch.py), whose code it
uses: nothing happens without --yes-use-databricks; the run is a one-time serverless run with
retries off; after 2 failed runs, or any run with a doubtful end, no further run starts. It also
refuses to start until the Silver layer has passed its value check.
"""

import argparse
import json
import sys
import time
from pathlib import Path

from aml_platform.cloud import launch as shared
from aml_platform.generator import writer
from aml_platform.gold import STEPS
from aml_platform.silver import launch as silver_launch

RECORD = shared.ROOT / "local_data" / "databricks_gold_runs.json"
FOLDER = "aml_platform_gold"  # in the user's workspace, used only by these runs
# How long a build of all of Gold takes in Databricks is not measured, and its practice is several
# times larger than stage 5A's: two hours for the run, watched for two and a quarter so the
# watching never ends first (D-116).
TIMEOUT_SECONDS = 7200
POLLS = 270  # looks, 30 seconds apart
# Two failed runs of stage 5B (C-062, C-063) that the owner looked at before allowing ONE more run.
# Their records stay as they are; any further run that does not succeed locks the launcher again.
OWNER_REVIEWED = (391583498844524, 655013500997512)


def check_allowed(runs: list[dict], step: str, silver_runs: list[dict]) -> None:
    """Raises LaunchError when the limits or the order forbid starting this step now.

    Runs the owner reviewed no longer block, but after them a single run that does not succeed is
    the limit (D-119).
    """
    fresh = [r for r in runs if r.get("run_id") not in OWNER_REVIEWED]
    limit = shared.MAX_FAILED_RUNS if len(fresh) == len(runs) else 1
    for outcome, reason in shared.BLOCKING.items():
        if any(r["outcome"] == outcome for r in fresh):
            raise shared.LaunchError(reason)
    failures = sum(r["outcome"] != "succeeded" for r in fresh)
    if failures >= limit:
        raise shared.LaunchError(f"{failures} runs have failed, which is the limit. Ask the owner.")
    if any(r["step"] == step and r["outcome"] == "succeeded" for r in runs):
        raise shared.LaunchError(f"the '{step}' step already succeeded. Nothing to do.")
    if not any(r["step"] == "verify" and r["outcome"] == "succeeded" for r in silver_runs):
        raise shared.LaunchError("the Silver layer has not passed its value check, so there is nothing to build from.")


def run_request(folder: str, step: str, version: str, attempt: int, mode: str) -> dict:
    """Input: the uploaded folder and the run's facts. Output: the body of a one-time run request."""
    request = shared.run_request(folder, step, version, "", attempt, mode)
    request["run_name"] = f"aml-platform-{step}"
    request["timeout_seconds"] = TIMEOUT_SECONDS
    request["idempotency_token"] = f"aml-{step}-{shared.upload_fingerprint()}-{attempt}"
    task = request["tasks"][0]
    task["task_key"] = "gold"
    task["spark_python_task"] = {
        "python_file": f"{folder}/aml_platform/gold/job.py",
        "parameters": ["--root", folder, "--step", step, "--code-version", version],
    }
    return request


def problems(step: str, summary: dict) -> list[str]:
    """Input: a step and the job's summary. Output: why it is not good enough.

    A missing result counts as a failed one, never as "all clear" (D-006). The wanted totals are this
    code's own, not the job's.
    """
    wanted = STEPS[step]
    built = summary.get("build") or {}
    rows = built.get("rows") or {}
    again = summary.get("build_again") or {}
    found = summary.get("checks") or {}
    second = summary.get("second_calculator") or {}
    cut = summary.get("cut_off") or {}
    passed = {
        "the step did not succeed": summary.get("status") == "SUCCEEDED",
        "the practice world did not give the hand-worked values": (summary.get("practice") or {}).get("ok") is True,
        "Silver was holding rows back, or that is unknown": summary.get("silver_rows_held_back") == 0,
        "building again added rows": again.get("kind") == "done"
        and again.get("filled") == []
        and again.get("same_rows") is True,
        "a Gold table is empty or was not counted": len(rows) == wanted["tables"] and all(rows.values()),
        "the totals are not the expected ones": {name: rows.get(name) for name in wanted["rows"]} == wanted["rows"],
        "the checks did not all pass": bool(found.get("run")) and found.get("failed") == [],
        "the second calculator did not agree, or looked at nothing": bool(second.get("rows"))
        and second.get("failed") == [],
        "rebuilding a day without its future gave other values, or looked at nothing": bool(cut.get("rows"))
        and cut.get("failed") == [],
        "Silver changed during the build or was not looked at": summary.get("silver_unchanged") is True,
        "no audit trail was written": bool(summary.get("audit_events")),
    }
    return [reason for reason, ok in passed.items() if not ok]


def start(client, step: str, version: str, mode: str, record: Path, silver_record: Path, sleep=time.sleep) -> int:
    """Checks, uploads, starts one run, waits and reports. Output: 0 only when the run and its checks succeeded."""
    runs = shared.read_record(record)
    check_allowed(runs, step, shared.read_record(silver_record))
    user = shared.call(client, "GET", "/api/2.0/preview/scim/v2/Me")["userName"]
    place = f"/Users/{user}/{FOLDER}/{shared.upload_fingerprint()}"
    shared.say(f"uploaded {shared.upload(client, place)} files to a folder used only by these runs")
    attempt = sum(r["step"] == step for r in runs) + 1
    body = run_request(f"/Workspace{place}", step, version, attempt, mode)
    judge = lambda summary: problems(step, summary)
    return shared.submit_and_judge(client, runs, step, body, mode, record, judge, sleep, POLLS)


def show() -> None:
    """Prints what a run would send, without any network use and without reading .env."""
    shared.say(f"{len(shared.files_to_upload())} files would be uploaded.")
    request = run_request("<your own workspace folder>", "gold2", "<commit>", 1, "standard")
    shared.say("one-time run request:\n" + json.dumps(request, indent=1))


def main(
    argv: list[str] | None = None,
    client_factory=shared.real_client,
    record: Path = RECORD,
    silver_record: Path = silver_launch.RECORD,
    sleep=time.sleep,
) -> int:
    """Runs a command. Output: 0 success, 1 the run did not succeed, 2 nothing was started."""
    options = argparse.ArgumentParser(
        prog="python -m aml_platform.gold.launch", description=__doc__.split("\n")[0]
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
            return start(client, args.step, version, args.performance, record, silver_record, sleep)
    except shared.LaunchError as error:
        shared.say(f"not started or not finished: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
