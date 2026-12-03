"""Run from this computer to start one step of a data test in Databricks.

    python -m aml_platform.cloud.launch show
        prints what would be uploaded and started. Uses no network and reads no secret.
    python -m aml_platform.cloud.launch run --step normal1 --yes-use-databricks
    python -m aml_platform.cloud.launch run --step normal2 --yes-use-databricks
    python -m aml_platform.cloud.launch run --step normal3 --yes-use-databricks

Safety: nothing touches Databricks without --yes-use-databricks. Each run is a ONE-TIME serverless run
(no saved job, no schedule) with automatic retries off. After 2 failed runs it refuses to start more.
It also refuses after any run that hit the usage quota, may still be running, or did not show that its
checks passed. The sign-in token is read from .env and never printed.
"""

import argparse
import base64
import hashlib
import json
import re
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from aml_platform.cloud import DATASETS, STEPS, VOLUMES
from aml_platform.generator import writer
from aml_platform.generator.config import RECIPES

ROOT = Path(__file__).resolve().parents[2]
# A new record: those of earlier tests (databricks_runs.json, databricks_speed_runs.json) are kept.
RECORD = ROOT / "local_data" / "databricks_normal_runs.json"
MAX_FAILED_RUNS = 2
POLL_SECONDS, MAX_POLLS, MAX_POLL_ERRORS = 30, 90, 5  # about 45 minutes in all
RUN_TIMEOUT_SECONDS = 1800
FINISHED = ("TERMINATED", "SKIPPED", "INTERNAL_ERROR")
# Answers that mean Databricks turned the request down, so no run was started. After any other
# problem a run may exist. See D-071.
REFUSED_STATUSES = (400, 401, 403, 404, 429)
# One run with any of these outcomes stops all further runs until the owner has looked. See D-071.
BLOCKING = {
    "quota": "a run hit the usage quota. Stop and ask the owner before anything else runs.",
    "submitted": "an earlier run has no recorded result. Look at it in Databricks and ask the owner.",
    "unknown": "an earlier run could not be followed and may still be running. "
    "Look at it in Databricks and ask the owner.",
    "unverified": "an earlier run ended without returning its results. Ask the owner.",
    "checks_failed": "an earlier run finished but its checks did not pass. Ask the owner.",
}
PERSONAL = (
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "<a user>"),
    (re.compile(r"[\w.-]+\.(cloud\.databricks\.com|gcp\.databricks\.com|azuredatabricks\.net)"), "<the workspace>"),
)


class LaunchError(RuntimeError):
    """The launcher will not, or could not, start a run."""

    def __init__(self, message: str, status: int | None = None):
        """Input: what went wrong and, when Databricks answered, its status number."""
        super().__init__(message)
        self.status = status


def say(message: str) -> None:
    """Prints one line, hiding e-mail addresses and workspace addresses that Databricks sends back."""
    for pattern, replacement in PERSONAL:
        message = pattern.sub(replacement, message)
    sys.stdout.write(message + "\n")


def files_to_upload(root: Path = ROOT) -> list[str]:
    """Output: the only files that are sent to Databricks: the platform's code and the data model."""
    code = sorted(p.relative_to(root).as_posix() for p in (root / "aml_platform").rglob("*.py"))
    return [*code, "docs/design/model_spec.py"]


def upload_fingerprint(root: Path = ROOT) -> str:
    """Output: a short code naming this exact upload."""
    digest = hashlib.sha256()
    for relative in files_to_upload(root):
        digest.update(relative.encode() + (root / relative).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def run_request(
    folder: str, step: str, version: str, fingerprint: str, attempt: int, mode: str
) -> dict:
    """Input: the uploaded folder and the run's facts. Output: the body of a one-time run request."""
    request = {
        "run_name": f"aml-platform-{step}",
        "timeout_seconds": RUN_TIMEOUT_SECONDS,
        # The same token for the same attempt: sending the request twice cannot start two runs.
        "idempotency_token": f"aml-{step}-{upload_fingerprint()}-{attempt}",
        "tasks": [
            {
                "task_key": "pilot",
                "spark_python_task": {
                    "python_file": f"{folder}/aml_platform/cloud/job.py",
                    "parameters": [
                        "--root",
                        folder,
                        "--step",
                        step,
                        "--code-version",
                        version,
                        "--expect-fingerprint",
                        fingerprint,
                    ],
                },
                "environment_key": "default",
                "max_retries": 0,
                # Serverless retries failed tasks by default, which would use quota without asking.
                "disable_auto_optimization": True,
            }
        ],
        "environments": [{"environment_key": "default", "spec": {"environment_version": "2"}}],
    }
    if mode == "standard":
        request["performance_target"] = "STANDARD"  # slower to start, fewer compute units
    return request


# ── the record of runs ──
def read_record(path: Path) -> list[dict]:
    """Output: the runs started so far."""
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def save_record(path: Path, runs: list[dict]) -> None:
    """Saves the record of runs."""
    writer.write_file(path, (json.dumps(runs, indent=1) + "\n").encode())


def check_allowed(runs: list[dict], step: str) -> None:
    """Raises LaunchError when the plan's limits or order forbid starting this step now."""
    for outcome, reason in BLOCKING.items():
        if any(r["outcome"] == outcome for r in runs):
            raise LaunchError(reason)
    failures = sum(r["outcome"] != "succeeded" for r in runs)
    if failures >= MAX_FAILED_RUNS:
        raise LaunchError(
            f"{failures} runs have failed, which is the limit. Stop and ask the owner."
        )
    done = {r["step"] for r in runs if r["outcome"] == "succeeded"}
    if step in done:
        raise LaunchError(f"the '{step}' step already succeeded. Nothing to do.")
    needed = STEPS[step]["after"]
    if needed and needed not in done:
        raise LaunchError(f"run the '{needed}' step successfully before '{step}'.")


def expected_fingerprint(step: str) -> str:
    """Output: the fingerprint the step's data must have, made now on this computer with this code.

    A throwaway copy is generated in a temporary folder and removed again. It is saved batch by batch,
    unlike in Databricks, so a match also shows that the way of saving does not change the data.
    """
    spec = STEPS[step]
    cfg = RECIPES[DATASETS[spec["dataset"]]["recipe"]]
    with tempfile.TemporaryDirectory() as folder:
        return writer.generate(cfg, Path(folder) / "expected", parts=spec["parts"])["fingerprint"]


# ── talking to Databricks ──
def real_client():
    """Output: an HTTP client signed in with the token in .env. The token is never printed."""
    import httpx
    from dotenv import dotenv_values

    values = dotenv_values(ROOT / ".env")
    host = (values.get("DATABRICKS_SERVER_HOSTNAME") or "").strip()
    secret = (values.get("DATABRICKS_TOKEN") or "").strip()
    if not host or not secret:
        raise LaunchError(".env is missing the Databricks host name or token.")
    return httpx.Client(
        base_url=f"https://{host}", headers={"Authorization": f"Bearer {secret}"}, timeout=60
    )


def call(client, method: str, path: str, **kwargs) -> dict:
    """Makes one request. Raises LaunchError with the status and Databricks' message, without the address."""
    try:
        response = client.request(method, path, **kwargs)
    except Exception as error:
        # Network libraries raise many types. Only the type is shown: the error's own text can contain
        # the workspace address.
        raise LaunchError(f"could not reach Databricks for {path}: {type(error).__name__}") from error
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code >= 400:
        raise LaunchError(
            f"Databricks answered {response.status_code} to {path}: "
            f"{str(body.get('message', ''))[:300]}",
            status=response.status_code,
        )
    return body


def upload(client, folder: str) -> int:
    """Uploads the platform's code into its own folder in the user's workspace. Output: files sent."""
    made = set()
    for relative in files_to_upload():
        parent = f"{folder}/{relative}".rsplit("/", 1)[0]
        if parent not in made:
            call(client, "POST", "/api/2.0/workspace/mkdirs", json={"path": parent})
            made.add(parent)
        content = base64.b64encode((ROOT / relative).read_bytes()).decode()
        call(
            client,
            "POST",
            "/api/2.0/workspace/import",
            json={
                "path": f"{folder}/{relative}",
                "format": "AUTO",
                "content": content,
                "overwrite": True,
            },
        )
    return len(files_to_upload())


def wait(client, run_id: int, sleep, polls: int | None = None) -> dict | None:
    """Waits for a run to end. Output: its final description, or None when it could not be followed.

    It only reads. It never starts a run again. polls is how many times to look (default MAX_POLLS).
    """
    errors = 0
    for _ in range(polls or MAX_POLLS):
        try:
            run = call(client, "GET", "/api/2.1/jobs/runs/get", params={"run_id": run_id})
        except Exception:  # noqa: BLE001 - any read problem: try again a few times, then give up
            errors += 1
            if errors >= MAX_POLL_ERRORS:
                return None
        else:
            if run.get("state", {}).get("life_cycle_state") in FINISHED:
                return run
        sleep(POLL_SECONDS)
    return None


def summary_from(log: str) -> dict | None:
    """Input: a run's log. Output: the summary the job printed, or None when it is not readable."""
    if "AML_SUMMARY_BEGIN" not in log or "AML_SUMMARY_END" not in log:
        return None
    try:
        found = json.loads(log.split("AML_SUMMARY_BEGIN", 1)[1].split("AML_SUMMARY_END", 1)[0])
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def problems(step: str, summary: dict) -> list[str]:
    """Input: a step and the job's summary. Output: why its results are not good enough.

    A job that ends normally is not proof: it reports failed checks and carries on, so that the results
    get saved. A missing result counts as a failed one, never as "all clear". See D-006 and D-071.
    """
    spark = summary.get("spark_checks") or {}
    full = summary.get("full_checker") or {}
    passed = {
        "the data was not all written": summary.get("status") == "SUCCEEDED",
        "the data differs from this computer's": summary.get("same_data_as_laptop") is True,
        "the checks did not catch the deliberately bad rows": summary.get("checks_can_fail") is True,
        "the Spark checks did not all pass": bool(spark.get("run")) and spark.get("failed") == [],
        "Spark and the SQLite checker disagree": summary.get("spark_and_sqlite_disagree") == [],
        "the full checker did not pass": full.get("usable") is True,
        "not every part was accepted": summary.get("accepted_parts")
        == list(range(1, STEPS[step]["parts"] + 1)),
    }
    if STEPS[step]["after"]:
        passed["adding the part changed an earlier file"] = (
            bool(summary.get("earlier_files")) and summary.get("earlier_files_unchanged") is True
        )
    return [reason for reason, ok in passed.items() if not ok]


def outcome_of(run: dict | None) -> tuple[str, str]:
    """Input: a finished run. Output: (succeeded, failed, quota or unknown, Databricks' message)."""
    if run is None:
        return "unknown", "the run could not be followed to its end"
    state = run.get("state", {})
    message = str(state.get("state_message", ""))
    if state.get("result_state") == "SUCCESS":
        return "succeeded", message
    return ("quota" if "quota" in message.lower() else "failed"), message


def run_output(client, run: dict | None) -> tuple[str, str]:
    """Input: a finished run. Output: its log and error text, both empty when they cannot be read."""
    if not run or not run.get("tasks"):
        return "", ""
    try:
        output = call(
            client,
            "GET",
            "/api/2.1/jobs/runs/get-output",
            params={"run_id": run["tasks"][0]["run_id"]},
        )
    except LaunchError as error:
        say(f"the run's log could not be read: {error}")
        return "", ""
    return output.get("logs", "") or "", str(output.get("error", "") or "")


def check_can_be_added_to(client, step: str) -> None:
    """For a step that adds parts: confirms, before anything runs, that this code may add to the data.

    The job would refuse too, but only after starting, which uses the daily quota and one of the
    allowed failures. Reading one small file uses no compute. Raises LaunchError when the data was
    made with other settings or code, or cannot be read (see D-079).
    """
    spec = STEPS[step]
    if not spec["after"]:
        return
    dataset = DATASETS[spec["dataset"]]
    there = call(
        client,
        "GET",
        f"/api/2.0/fs/files/Volumes/{dataset['catalog']}/eval/{VOLUMES['eval']}/run_config.json",
    )
    here = writer.run_identity(RECIPES[dataset["recipe"]], "part")
    different = sorted(key for key in here if there.get(key) != here[key])
    if different:
        raise LaunchError(
            f"parts cannot be added: the data in {dataset['catalog']} was made with a different "
            f"{', '.join(different)}. Nothing was started."
        )


def start(client, step: str, version: str, mode: str, record: Path, sleep=time.sleep) -> int:
    """Uploads, starts one run, waits and reports. Output: 0 only when the run and its checks succeeded."""
    runs = read_record(record)
    check_allowed(runs, step)
    fingerprint = expected_fingerprint(step)
    check_can_be_added_to(client, step)
    user = call(client, "GET", "/api/2.0/preview/scim/v2/Me")["userName"]
    place = f"/Users/{user}/aml_platform_normal/{upload_fingerprint()}"
    say(f"uploaded {upload(client, place)} files to a folder used only by this test")
    attempt = sum(r["step"] == step for r in runs) + 1
    body = run_request(f"/Workspace{place}", step, version, fingerprint, attempt, mode)
    judge = lambda summary: problems(step, summary)
    return submit_and_judge(client, runs, step, body, mode, record, judge, sleep)


def submit_and_judge(
    client,
    runs: list[dict],
    step: str,
    body: dict,
    mode: str,
    record: Path,
    judge,
    sleep=time.sleep,
    polls: int | None = None,
) -> int:
    """Starts one prepared run, waits, judges and records it. Shared by every launcher of the platform.

    Input: the client, the earlier runs, the step's name, the request, the speed mode, the record file
    and a function giving the problems in a run's summary. Output: 0 only when the run and its checks
    succeeded. Raises LaunchError when the run could not be started.
    """
    entry = {
        "step": step,
        "run_id": None,
        "outcome": "submitted",
        "mode": mode,
        "when": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    # Recorded BEFORE asking: if the answer is lost, a run may exist, and the record must block.
    save_record(record, [*runs, entry])
    try:
        run_id = call(client, "POST", "/api/2.1/jobs/runs/submit", json=body)["run_id"]
    except LaunchError as error:
        if error.status in REFUSED_STATUSES:
            save_record(record, runs)
        raise
    entry["run_id"] = run_id
    save_record(record, [*runs, entry])
    say(f"run {run_id} started; waiting (nothing will be retried)")
    run = wait(client, run_id, sleep, polls)
    outcome, message = outcome_of(run)
    entry["milliseconds"] = (
        {k: run.get(k) for k in ("setup_duration", "execution_duration", "cleanup_duration")}
        if run
        else {}
    )
    # Saved before reading the log. "Succeeded" stays unverified until the results have been seen.
    entry["outcome"] = "unverified" if outcome == "succeeded" else outcome
    save_record(record, [*runs, entry])
    log, error_text = run_output(client, run)
    if outcome != "succeeded":
        say(f"error: {error_text[:600]}")
    if outcome == "failed" and "quota" in error_text.lower():
        outcome = "quota"
    summary = summary_from(log)
    wrong = []
    if outcome == "succeeded":
        wrong = judge(summary) if summary else []
        outcome = "unverified" if not summary else "checks_failed" if wrong else "succeeded"
    entry["outcome"], entry["summary"] = outcome, summary
    save_record(record, [*runs, entry])
    say(f"result: {outcome} {message[:300]}")
    for reason in wrong:
        say(f"  problem: {reason}")
    say(f"durations (ms): {entry['milliseconds']}")
    say(
        json.dumps(summary, indent=1)
        if summary
        else f"no summary in the log. Last lines:\n{log[-1500:]}"
    )
    return 0 if entry["outcome"] == "succeeded" else 1


def show() -> None:
    """Prints what a run would send, without any network use and without reading .env."""
    say(f"{len(files_to_upload())} files would be uploaded:")
    for relative in files_to_upload():
        say(f"  {relative}")
    request = run_request(
        "<your own workspace folder>", "normal1", "<commit>", "<local fingerprint>", 1, "standard"
    )
    say("one-time run request:\n" + json.dumps(request, indent=1))


def main(
    argv: list[str] | None = None,
    client_factory=real_client,
    record: Path = RECORD,
    sleep=time.sleep,
) -> int:
    """Runs a command. Output: 0 success, 1 the run did not succeed, 2 nothing was started."""
    options = argparse.ArgumentParser(
        prog="python -m aml_platform.cloud.launch", description=__doc__.split("\n")[0]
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
        say(
            "Nothing was done. This would use Databricks and its shared daily limit. "
            "Add --yes-use-databricks only after the owner has approved the run."
        )
        return 2
    try:
        with client_factory() as client:
            return start(client, args.step, writer.code_version(), args.performance, record, sleep)
    except LaunchError as error:
        say(f"not started or not finished: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
