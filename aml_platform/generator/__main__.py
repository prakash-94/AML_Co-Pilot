"""Command line: make a dataset, add parts to it, or check it.

python -m aml_platform.generator run   --out local_data/pilot_p0
python -m aml_platform.generator check --out local_data/pilot_p0 --report report.md

Adding a part (two "half" parts together are the size of the pilot):
python -m aml_platform.generator run --out local_data/two_parts --recipe half --parts 1
python -m aml_platform.generator run --out local_data/two_parts --recipe half --parts 2

Stage 6C (D-144): the c6 profile has its own recipes, for example
python -m aml_platform.generator run --out local_data/c6_a --recipe c6-dev --parts 3        (6C-A, seed 61000001)
python -m aml_platform.generator run --out local_data/c6_b --recipe c6-dev --seed 62000001 --parts 3   (6C-B)
Lock a finished dataset (needs a clean, committed tree) and check a lock; a locked dataset is read-only:
python -m aml_platform.generator lock   --out local_data/c6_a
python -m aml_platform.generator verify --out local_data/c6_a

Making more than 1,000 customers in all needs the owner's approval.
"""

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from aml_platform.generator.activity import GenerationError
from aml_platform.generator.config import RECIPES, ConfigError, GeneratorConfig
from aml_platform.generator.manifest import lock_dataset, verify_lock
from aml_platform.generator.writer import OutputError, accepted_parts, generate, read_identity


def say(message: str) -> None:
    """Prints one line for the person running the command."""
    sys.stdout.write(message + "\n")


def parser() -> argparse.ArgumentParser:
    """Output: the command-line options."""
    top = argparse.ArgumentParser(
        prog="python -m aml_platform.generator", description="Synthetic AML data."
    )
    commands = top.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="write the dataset (safe to run again after a stop)")
    run.add_argument("--out", type=Path, required=True, help="output folder")
    run.add_argument(
        "--recipe", choices=tuple(RECIPES), default="pilot", help="the sizes of one part"
    )
    run.add_argument(
        "--parts", type=int, default=1, help="how many parts the dataset must have in all"
    )
    for name in ("seed", "customers", "accounts", "payments"):
        run.add_argument(f"--{name}", type=int, help=f"override the recipe's {name} per part")
    run.add_argument(
        "--stop-after", type=int, help="stop after writing this many batches, to try restarting"
    )
    lock = commands.add_parser("lock", help="lock a finished dataset: write its manifest and make it read-only")
    lock.add_argument("--out", type=Path, required=True)
    lock.add_argument("--sealed-commitment", help="a sealed dataset's commitment id (its manifest then holds no seed)")
    verify = commands.add_parser("verify", help="check a locked dataset against its lock (reads only)")
    verify.add_argument("--out", type=Path, required=True)
    check = commands.add_parser("check", help="validate a complete dataset")
    check.add_argument("--out", type=Path, required=True)
    check.add_argument(
        "--report", type=Path, help="where to write the Markdown report (default: inside --out)"
    )
    return top


def main(argv: list[str] | None = None) -> int:
    """Runs a command. Output: 0 on success, 1 for failed checks, 2 when the command could not run."""
    args = parser().parse_args(argv)
    try:
        if args.command == "run":
            overrides = {
                n: getattr(args, n)
                for n in ("seed", "customers", "accounts", "payments")
                if getattr(args, n) is not None
            }
            summary = generate(
                replace(RECIPES[args.recipe], **overrides),
                args.out,
                args.stop_after,
                log=say,
                parts=args.parts,
            )
            say(
                f"{summary['status']}: wrote batches {summary['written']}, skipped finished batches {summary['skipped']}, "
                f"{summary['rows_written']:,} rows in {summary['seconds']} s"
            )
            if summary["fingerprint"]:
                say(f"dataset fingerprint {summary['fingerprint'][:16]}")
            return 0
        if args.command == "lock":
            cfg = GeneratorConfig.from_dict(read_identity(args.out)["settings"])
            record = lock_dataset(args.out, cfg, sealed_commitment=args.sealed_commitment)
            say(f"locked: {record['profile']} / {record['data_model']} / generator {record['generator_version']}, commit {record['git_commit']}, {record['parts']} part(s)")
            say(f"manifest sha256 {record['manifest_sha256']}")
            return 0
        if args.command == "verify":
            cfg = GeneratorConfig.from_dict(read_identity(args.out)["settings"])
            problems = verify_lock(args.out, cfg)
            for problem in problems:
                say(f"PROBLEM: {problem}")
            say("the dataset matches its lock" if not problems else f"{len(problems)} problem(s): the dataset does not match its lock")
            return 1 if problems else 0
        from aml_platform.quality.report import render, run_checks, save_results

        outcome = run_checks(args.out)
        save_results(args.out, outcome)
        target = args.report or args.out / "reports" / "validation_report.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render(outcome), encoding="utf-8", newline="\n")
        say(f"quality rules: {sum(r.passed for r in outcome.rules)}/{len(outcome.rules)} passed")
        say(
            f"answer-key separation: {sum(r.passed for r in outcome.separation)}/{len(outcome.separation)} passed"
        )
        say(
            f"scenarios matching the answer key: {sum(f.correct for f in outcome.findings)}/{len(outcome.findings)}"
        )
        say(f"shortcut tests outside limits: {len(outcome.leaks)}/{len(outcome.shortcuts)}")
        say(f"report: {target}")
        accepted = sorted(accepted_parts(args.out))
        say(f"parts: {outcome.parts} | accepted: {accepted or 'none'}")
        return 0 if outcome.usable else 1
    except (ConfigError, OutputError, GenerationError) as error:
        say(f"could not run: {error}")
        return 2
    except (
        OSError
    ) as error:  # for example a file held open by a second copy writing the same folder
        say(
            f"could not run: {error}. Run only one copy per output folder, then run the same command again."
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
