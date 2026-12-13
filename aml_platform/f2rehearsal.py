"""Stage 6C-4 group 4a (D-161): builds Gold F2 on a locked c6 development dataset from an earlier rehearsal's saved Gold, and
proves it. Local stand-in only; nothing here touches Databricks, the vault or an answer key.

Steps: restore the saved stand-in (Bronze, Silver and Gold F1 as the earlier rehearsal left them), hash every Silver and
F1 table, apply the migrations (M001 to M004 make the F2 tables and columns; F2 tables made the old way are refused before
anything is applied, never adopted), build F2, build it again (adds nothing), run every F2 check and the second calculator, run the past-day proof on
the chosen month ends, hash again (every Silver and F1 table must be exactly as it was), save the result in a new folder.
The same stop rules as the rehearsal apply: below 10 GB free disk, or after four hours, the program stops itself.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

from aml_platform import migrations, rehearsal
from aml_platform.cloud import job as cloud_job
from aml_platform.detection import record
from aml_platform.dryrun import NOW, Clock, table_hashes
from aml_platform.generator import manifest, writer
from aml_platform.gold import local
from aml_platform.gold.f2 import build, checks
from aml_platform.gold.local import GoldSpark, save
from aml_platform.migrations.versions import MIGRATIONS
from aml_platform.rehearsal import GOLD, RefusedError, Watch, summary_of


def problems(done: dict) -> list[str]:
    """Input: a finished run's measurements. Output: every mandatory result that is not as it must be."""
    wrong = []
    if not done.get("earlier_tables_unchanged"):
        wrong.append("a Silver or F1 table is not exactly as it was")
    if not done["migrations"]["applying_again_adds_nothing"]:
        wrong.append("applying the migrations again changed something")
    if not done["f2"]["building_again_adds_nothing"]:
        wrong.append("building F2 again added rows")
    for name in ("checks", "second_calculator"):
        found = done["f2"][name]
        if found["failed"] or not found["run"]:
            wrong.append(f"f2 {name}: {found['failed'] or 'judged nothing'}")
    for day, found in done["f2"]["cut_off"].items():
        if found["failed"] or not found["rows"]:
            wrong.append(f"f2 cut_off {day}: {found['failed'] or 'judged nothing'}")
    return wrong


def run(data: Path, source: Path, out: Path, days: list[str] | None = None, say=print) -> dict:
    """Builds and proves F2 from an earlier rehearsal's saved Gold. Output: the measurements, also saved in `out`.

    Raises RefusedError when the dataset may not be used or `source` is not a rehearsal of it, ValueError when `out`
    exists or a requested day is not a month end.
    """
    cfg = rehearsal.admit(data)
    parts = writer.started_parts(data, cfg)
    earlier = json.loads((source / "measurements.json").read_text(encoding="utf-8"))
    fingerprint = writer.dataset_fingerprint(data, cfg, parts)
    if earlier.get("fingerprint") != fingerprint or not (source / "gold" / f"{local.SAVED}.db").exists():
        raise RefusedError("the saved rehearsal is not of this dataset, or holds no saved stand-in")
    if out.exists():
        raise ValueError(f"{out} already exists. Choose a new folder.")
    (out / "volumes").mkdir(parents=True)
    clock = Clock(say)
    done: dict = {"data": data.name, "seed": cfg.seed, "parts": parts, "code": writer.code_version(), "status": "RUNNING",
                  "fingerprint": fingerprint, "built_from": str(source), "stages": clock.stages}

    def write() -> None:
        """Saves what is known so far."""
        done["lowest_free_disk_gb"] = round(watch.lowest_free / 10**9, 1)
        done["seconds_so_far"] = round(time.perf_counter() - watch.began, 1)
        (out / "measurements.json").write_text(json.dumps(done, indent=1, default=str), encoding="utf-8")

    def halt(reason: str) -> None:
        """Records the reason and ends the program at once, as the rehearsal does."""
        done.update(status="STOPPED", stopped_because=reason)
        write()
        os._exit(rehearsal.STOPPED_EXIT)

    watch = Watch(out, halt)
    watch.start()
    try:
        session = GoldSpark(out / "volumes")
        run_sql = cloud_job.sql_runner(session)
        clock.time("restore_saved", lambda: local.restore(session, source / "gold"))
        before = clock.time("table_hashes_before", lambda: table_hashes(session, run_sql))
        try:
            applied = clock.time("migrations", lambda: migrations.apply_all(session, run_sql, GOLD, MIGRATIONS, NOW))
        except migrations.MigrationError as refusal:
            raise RefusedError(f"the saved Gold cannot be migrated and was not changed: {refusal}") from refusal
        done["migrations"] = {
            "applied": applied,
            "applying_again_adds_nothing": migrations.apply_all(session, run_sql, GOLD, MIGRATIONS, NOW) == [],
        }
        f1 = int(run_sql(f"SELECT max(`build`) AS b FROM {GOLD.table('build_log')} WHERE `status` = 'SUCCEEDED'")[0]["b"])
        first = clock.time("f2_build", lambda: build.build(session, run_sql, GOLD, f1, "F2_R1", NOW))
        again = clock.time("f2_build_again", lambda: build.build(session, run_sql, GOLD, f1, "F2_R2", NOW))
        number = first["build"]
        results, examples = clock.time("f2_checks", lambda: checks.run(run_sql, GOLD, number, f1, say=say))
        ordinary = [r for r in results if r.rule_id != "second_calculator" and not r.rule_id.startswith("second_calculator")]
        second = [r for r in results if r.rule_id.startswith("second_calculator")]
        proofs = {}
        for day in days if days is not None else _default_days(run_sql, number):
            proofs[day] = summary_of_day(clock.time(f"f2_cut_off_{day}", lambda d=day: checks.cut_off(run_sql, GOLD, number, f1, d)))
        done["f2"] = {
            "f1_build": f1, "build": number, "rows": first["rows"], "rows_total": sum(first["rows"].values()),
            "f1_fingerprint": first["f1_fingerprint"], "fingerprint": first["fingerprint"],
            "building_again_adds_nothing": again["kind"] == "done" and not again["filled"],
            "checks": summary_of(ordinary), "second_calculator": {**summary_of(second), "examples": examples}, "cut_off": proofs,
            # paths cut at four payments with money linked onward: information, not a check (D-170)
            "cut_at_four_payments": checks.depth_cut_counts(run_sql, GOLD, number),
        }
        after = clock.time("table_hashes", lambda: table_hashes(session, run_sql))
        # What the migrations and the F2 build may add: the tables of M001 to M004, the finding tables M001 extends, the registry.
        made = [name for m in MIGRATIONS for name in m.tables] + [*record.TABLES, *record.RECORDS, migrations.REGISTRY]
        mine = {f"gold.{name}" for name in made}
        done["earlier_tables_unchanged"] = all(after.get(n) == h for n, h in before.items()) and not (set(after) - set(before) - mine)
        done["hashes"] = after
        write()
        saved = out / "gold"
        saved.mkdir()
        clock.time("save_gold", lambda: save(session, saved))
        done["problems"] = problems(done)
        done["status"] = "PASSED" if not done["problems"] else "FAILED"
        done["lock_still_verifies"] = not manifest.verify_lock(data, cfg)
    except BaseException as error:
        done.update(status="ERROR", error=f"{type(error).__name__}: {str(error)[:500]}")
        raise
    finally:
        watch.stop()
        done["total_seconds"] = round(time.perf_counter() - watch.began, 1)
        done["peak_memory_mb"] = max((s["peak_memory_mb"] or 0 for s in clock.stages.values()), default=0)
        write()
    return done


def summary_of_day(results: list) -> dict:
    """Input: one past-day proof's results. Output: rows judged and failures."""
    return {"rows": sum(r.rows_checked for r in results), "failed": [f"{r.table} {r.rule_id}: {r.rows_failed} of {r.rows_checked}" for r in results if not r.passed]}


def _default_days(run_sql, number: int) -> list[str]:
    """Output: the month ends the proof runs on when none are named: the middle one and the last one of the build."""
    ends = sorted(str(r["d"])[:10] for r in run_sql(f"SELECT DISTINCT `as_of_date` AS d FROM {GOLD.table('baseline_peer_daily')} WHERE `_gold_build` = {number}"))
    return [ends[len(ends) // 2], ends[-1]] if ends else []


def main(argv: list[str] | None = None) -> int:
    """Runs one build and proof. Output: 0 when every mandatory result is right, 1 when not, 2 when refused."""
    parser = argparse.ArgumentParser(prog="python -m aml_platform.f2rehearsal")
    parser.add_argument("--data", type=Path, required=True, help="a locked c6 development dataset")
    parser.add_argument("--from", dest="source", type=Path, required=True, help="a rehearsal folder holding its saved Gold")
    parser.add_argument("--out", type=Path, required=True, help="a new folder")
    parser.add_argument("--days", help="comma-separated month ends for the past-day proof (default: the middle and the last)")
    args = parser.parse_args(argv)
    say = lambda line: sys.stdout.write(line + "\n") and sys.stdout.flush()
    try:
        done = run(args.data, args.source, args.out, args.days.split(",") if args.days else None, say)
    except (RefusedError, ValueError) as error:
        sys.stdout.write(f"refused: {error}\n")
        return 2
    sys.stdout.write(f"{done['status']}: {args.out / 'measurements.json'}\n")
    return 0 if done["status"] == "PASSED" else 1


if __name__ == "__main__":
    sys.exit(main())
