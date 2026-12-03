"""Run from this computer to start the Silver build in Databricks.

    python -m aml_platform.silver.launch show
        prints what would be uploaded and started. Uses no network and reads no secret.
    python -m aml_platform.silver.launch run --step silver --yes-use-databricks
    python -m aml_platform.silver.launch run --step verify --yes-use-databricks

The safety rules are those of the data test's launcher (aml_platform/cloud/launch.py), whose code it
uses: nothing happens without --yes-use-databricks; the run is a one-time serverless run with
retries off; after 2 failed runs, or any run with a doubtful end, no further run starts. Before
starting it also asks Databricks whether the token key's secret exists (it lists secret NAMES, never
values), so a missing secret costs no run.
"""

import argparse
import json
import sys
import time
from pathlib import Path

from aml_platform.bronze import launch as bronze_launch
from aml_platform.cloud import launch as shared
from aml_platform.generator import writer
from aml_platform.silver import SECRET_KEY, SECRET_SCOPE, STEPS

RECORD = shared.ROOT / "local_data" / "databricks_silver_runs.json"
FOLDER = "aml_platform_silver"  # in the user's workspace, used only by these runs
# Silver asks Databricks far more questions than Bronze and a whole run's time is not measured: one
# hour for the run, watched for 75 minutes so the watching never ends first (D-103).
TIMEOUT_SECONDS = 3600
POLLS = 150  # looks, 30 seconds apart


def check_allowed(runs: list[dict], step: str, bronze_runs: list[dict]) -> None:
    """Raises LaunchError when the limits or the order forbid starting this step now."""
    for outcome, reason in shared.BLOCKING.items():
        if any(r["outcome"] == outcome for r in runs):
            raise shared.LaunchError(reason)
    failures = sum(r["outcome"] != "succeeded" for r in runs)
    if failures >= shared.MAX_FAILED_RUNS:
        raise shared.LaunchError(f"{failures} runs have failed, which is the limit. Ask the owner.")
    if any(r["step"] == step and r["outcome"] == "succeeded" for r in runs):
        raise shared.LaunchError(f"the '{step}' step already succeeded. Nothing to do.")
    if not any(r["step"] == "verify" and r["outcome"] == "succeeded" for r in bronze_runs):
        raise shared.LaunchError("the Bronze layer has not passed its check run, so there is nothing to build from.")
    needed = STEPS[step].get("after")
    if needed and not any(r["step"] == needed and r["outcome"] == "succeeded" for r in runs):
        raise shared.LaunchError(f"run the '{needed}' step successfully before '{step}'.")


def secret_exists(client, scope: str, key: str) -> None:
    """Raises LaunchError, with the steps to follow, when the token key's secret is not there.

    It lists the names in the scope. The value is never requested.
    """
    answer = shared.call(client, "GET", "/api/2.0/secrets/list", params={"scope": scope})
    if key not in {item.get("key") for item in answer.get("secrets", [])}:
        raise shared.LaunchError(
            f"the secret '{key}' is not in the scope '{scope}'. Create it yourself first "
            "(the owner makes the key; it is never typed into a chat or a file)."
        )


def run_request(folder: str, step: str, version: str, attempt: int, mode: str) -> dict:
    """Input: the uploaded folder and the run's facts. Output: the body of a one-time run request."""
    request = shared.run_request(folder, step, version, "", attempt, mode)
    request["run_name"] = f"aml-platform-{step}"
    request["timeout_seconds"] = TIMEOUT_SECONDS
    request["idempotency_token"] = f"aml-{step}-{shared.upload_fingerprint()}-{attempt}"
    task = request["tasks"][0]
    task["task_key"] = "silver"
    task["spark_python_task"] = {
        "python_file": f"{folder}/aml_platform/silver/job.py",
        "parameters": [
            "--root", folder, "--step", step, "--code-version", version,
            "--secret-scope", SECRET_SCOPE, "--secret-key", SECRET_KEY,
        ],
    }
    return request


def problems(step: str, summary: dict, final: bool = True) -> list[str]:
    """Input: a step, the job's summary, and whether this is the full build. Output: why it is not good enough.

    A missing result counts as a failed one, never as "all clear" (D-006). The wanted totals are this
    code's own, not the job's. The real input is known to be clean: nothing may be rejected or repeat.
    """
    wanted = STEPS[step]
    if step == "verify":
        return _verification_problems(wanted, summary)
    found = summary.get("checks") or {}
    first = summary.get("build_totals") or {}
    again = summary.get("build_again_totals") or {}
    held = summary.get("rows_by_table") or {}
    extras = [held.get(f"silver_restricted.{name}") for name in ("customer_pii", "counterparty_pii")]
    whole = type(summary.get("silver_rows")) is int and all(type(n) is int for n in extras)
    passed = {
        "the step did not succeed": summary.get("status") == "SUCCEEDED",
        "the practice on broken rows did not catch exactly the planted faults": summary.get("practice_ok") is True,
        "building again added rows, quarantined rows or fixed rows": bool(again)
        and again.get("loaded") == 0
        and again.get("newly_quarantined") == 0
        and again.get("fixed") == 0,
        "not every Silver table was counted": summary.get("tables") == wanted["tables"],
        "rows were rejected, held back or repeated on input known to be clean": bool(first)
        and sum(first.get("rejected_by_rule", {"missing": 1}).values()) == 0
        and summary.get("quarantine_held") == 0
        and first.get("repeats_collapsed") == 0,
        "Silver does not hold the Bronze rows plus the two restricted tables' rows": whole
        and summary["silver_rows"] == summary.get("bronze_rows", -1) + sum(extras),
        "the checks did not all pass": bool(found.get("run")) and found.get("failed") == [],
        "Bronze rows changed during the build or were not looked at": summary.get("bronze_rows_unchanged") is True,
        "no audit trail was written": bool(summary.get("audit_events")),
        "no before-and-after examples were produced": bool(summary.get("examples")),
    }
    if final:
        passed["the totals are not the expected ones"] = (
            summary.get("bronze_rows") == wanted["bronze_rows"]
            and summary.get("payments") == wanted["payments"]
            and summary.get("silver_rows") == wanted["silver_rows"]
        )
    return [reason for reason, ok in passed.items() if not ok]


def _verification_problems(wanted: dict, summary: dict) -> list[str]:
    """The pass marks of the check-only step. A missing result counts as a failed one (D-006)."""
    found = summary.get("checks") or {}
    passed = {
        "the check did not succeed": summary.get("status") == "SUCCEEDED",
        "the comparison did not count exactly the planted differences": summary.get("proof_ok") is True,
        "the comparison raised a false alarm on the practice rows, or looked at none": bool(
            summary.get("practice_rows_compared")
        )
        and summary.get("practice_differences") == [],
        "not every Silver row was compared": summary.get("rows_compared") == wanted["silver_rows"]
        and summary.get("silver_rows") == wanted["silver_rows"],
        "not every Silver table was compared": summary.get("tables") == wanted["tables"],
        "some values differ from Bronze": bool(summary.get("value_rules")) and summary.get("differences") == [],
        "the other checks did not all pass": bool(found.get("run")) and found.get("failed") == [],
        "Bronze or Silver rows changed during the check or were not looked at": summary.get(
            "bronze_rows_unchanged"
        )
        is True
        and summary.get("silver_rows_unchanged") is True,
        "no audit trail was written": bool(summary.get("audit_events")),
    }
    return [reason for reason, ok in passed.items() if not ok]


def start(client, step: str, version: str, mode: str, record: Path, bronze_record: Path, sleep=time.sleep) -> int:
    """Checks, uploads, starts one run, waits and reports. Output: 0 only when the run and its checks succeeded."""
    runs = shared.read_record(record)
    check_allowed(runs, step, shared.read_record(bronze_record))
    if step == "silver":  # the check-only step needs no secret
        secret_exists(client, SECRET_SCOPE, SECRET_KEY)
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
    request = run_request("<your own workspace folder>", "silver", "<commit>", 1, "standard")
    shared.say("one-time run request:\n" + json.dumps(request, indent=1))


def main(
    argv: list[str] | None = None,
    client_factory=shared.real_client,
    record: Path = RECORD,
    bronze_record: Path = bronze_launch.RECORD,
    sleep=time.sleep,
) -> int:
    """Runs a command. Output: 0 success, 1 the run did not succeed, 2 nothing was started."""
    options = argparse.ArgumentParser(
        prog="python -m aml_platform.silver.launch", description=__doc__.split("\n")[0]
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
            return start(client, args.step, version, args.performance, record, bronze_record, sleep)
    except shared.LaunchError as error:
        shared.say(f"not started or not finished: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
