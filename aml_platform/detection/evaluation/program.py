"""The scoring program, run after findings are saved:

    python -m aml_platform.detection.evaluation.program --run <results folder> --data <dataset folder>

It refuses to run unless the code that decides (rules, findings, paths) is committed and pushed to
the work branch, and the findings were made by exactly that code, so limits cannot quietly be tuned
to the answers (D-123). It prints totals only, never ids.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import pyarrow.parquet as pq

from aml_platform.detection import HIGH, batch
from aml_platform.detection.evaluation import metrics
from aml_platform.detection.rules import EVERY_RULE

ROOT = Path(__file__).resolve().parents[3]
DECIDING = ("aml_platform/detection", "aml_platform/gold")
REMOTE = "origin/production-hardening"


class NotAllowed(RuntimeError):
    """Scoring is refused: the deciding code is not saved on GitHub, or the findings are not its."""


def git(*args: str) -> tuple[int, str]:
    """Output: (exit code, output) of one git command in the project."""
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)
    return done.returncode, done.stdout.strip()


def frozen(run_git=git) -> str:
    """Output: the commit whose rules are being scored. Raises NotAllowed."""
    code, changed = run_git("status", "--porcelain", "--", *DECIDING)
    if code or changed:
        raise NotAllowed("the detection or Gold code has changes that are not committed")
    code, commit = run_git("rev-parse", "HEAD")
    if code:
        raise NotAllowed("the commit cannot be read")
    if run_git("merge-base", "--is-ancestor", "HEAD", REMOTE)[0]:
        raise NotAllowed(f"the commit is not on {REMOTE}: push it first")
    return commit


def read(data: Path, table: str) -> list[dict]:
    """Output: one answer-key table's rows. Raises NotAllowed when it is not there."""
    files = sorted((data / "eval" / table).rglob("*.parquet"))
    if not files:
        raise NotAllowed(f"the answer-key table {table} is not in {data}")
    return [row for f in files for row in pq.ParquetFile(f).read().to_pylist()]


def evaluate(run: Path, data: Path, run_git=git) -> dict:
    """Input: a results folder and the dataset it was made from. Output: the scores."""
    commit = frozen(run_git)
    saved = json.loads((run / "findings.json").read_text(encoding="utf-8"))
    if saved["detector_version"] != batch.version():
        raise NotAllowed("the findings were made by other code than is committed")
    scoring = json.loads((run / "for_scoring.json").read_text(encoding="utf-8"))
    truth = metrics.Truth(read(data, "scenario"), read(data, "scenario_entity"), read(data, "scenario_record"), scoring["owners"])
    typologies = tuple(dict.fromkeys(rule.typology for rule in EVERY_RULE))
    fast = run / "fast_decisions.json"
    held = None
    if fast.exists():
        decided = json.loads(fast.read_text(encoding="utf-8"))
        if decided["detector_version"] != saved["detector_version"]:
            raise NotAllowed("the fast path's decisions were made by other code than the findings")
        held = {
            split: metrics.held_payments(truth, decided["stopped"], decided["judged"], typologies, split)
            for split in metrics.SPLITS
        }
    return {
        "fast_path_payments": held,
        "commit": commit,
        "detector_version": saved["detector_version"],
        "findings": len(saved["findings"]),
        "customers": len(scoring["customers"]),
        "scores": metrics.report(truth, saved["findings"], set(scoring["customers"]), scoring["owners"], typologies),
        "scores_high_only": metrics.report(
            truth, metrics.only_high(saved["findings"], HIGH), set(scoring["customers"]), scoring["owners"], typologies
        ),
        "combined_high_customers": {
            split: metrics.combined_customers(
                truth, set(scoring.get("high_customers", ())), set(scoring["customers"]), typologies, split
            )
            for split in metrics.SPLITS
        },
        "warning": "Made-up data written by the same author as the rules. This says nothing about a real bank.",
    }


def table(found: dict) -> str:
    """Output: the scores as a Markdown table, totals only."""
    lines = []
    shown = lambda value: "-" if value is None else f"{value:.3f}"
    for title, key in (("Any finding", "scores"), ("Findings at HIGH only", "scores_high_only")):
        if key not in found:
            continue
        lines += [
            f"**{title}**",
            "",
            "| Pattern | Half | Stories found | Customers: right / false alarms / missed | Precision | Recall | F1 | False-positive rate | Look-alikes flagged |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for pattern, halves in found[key].items():
            for half, s in halves.items():
                c, a, t = s["customers"], s["look_alike_customers"], s["stories"]
                lines.append(
                    f"| {pattern} | {half} | {t['found']} of {t['laundering']} | {c['true_positives']} / {c['false_positives']} / "
                    f"{c['false_negatives']} | {shown(c['precision'])} | {shown(c['recall'])} | {shown(c['f1'])} | "
                    f"{shown(c['false_positive_rate'])} | {a['flagged']} of {a['judged']} |"
                )
        lines.append("")
    if found.get("combined_high_customers"):
        lines += ["**Customers whose combined risk score is HIGH**", "", "| Half | Right / false alarms / missed | Precision | Recall | F1 | False-positive rate |", "|---|---|---|---|---|---|"]
        for half, c in found["combined_high_customers"].items():
            lines.append(
                f"| {half} | {c['true_positives']} / {c['false_positives']} / {c['false_negatives']} | {shown(c['precision'])} | "
                f"{shown(c['recall'])} | {shown(c['f1'])} | {shown(c['false_positive_rate'])} |"
            )
        lines.append("")
    if found.get("fast_path_payments"):
        lines += ["", "| Half | Laundering payments stopped before going | Other payments stopped wrongly |", "|---|---|---|"]
        for half, s in found["fast_path_payments"].items():
            lines.append(
                f"| {half} | {s['of_them_stopped']} of {s['laundering_payments_judged']} ({shown(s['share_stopped'])}) | "
                f"{s['of_them_stopped_wrongly']} of {s['other_payments_judged']} ({shown(s['share_stopped_wrongly'])}) |"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None, run_git=git) -> int:
    """Scores a run. Output: 0 when scored, 2 when refused."""
    options = argparse.ArgumentParser(prog="python -m aml_platform.detection.evaluation.program")
    options.add_argument("--run", type=Path, required=True, help="a results folder of detection.local")
    options.add_argument("--data", type=Path, required=True, help="the dataset folder holding the answer key")
    args = options.parse_args(argv)
    try:
        found = evaluate(args.run, args.data, run_git)
    except NotAllowed as refused:
        sys.stdout.write(f"not scored: {refused}\n")
        return 2
    (args.run / "evaluation.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
    sys.stdout.write(table(found) + f"\n\n{found['warning']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
