"""Stage 6C-4 pre-work (D-160): the past-day proof on every month end of a saved Gold, each in a fresh session.

One proof rebuilds a day's Gold rows from Silver as it looked at the end of that day and compares them with the stored
rows (`gold/checks.cut_off`). The rehearsal runs it on one month end only. This program runs it on all of them. Every
month end gets a new in-memory session loaded from the saved stand-in, because the proof rows left by earlier days may make
later proofs slower. The saved run is only read. Local stand-in only; nothing here touches Databricks or an answer key.

An F2 proof is a historical proof (stage 6C-4 step S3): one build is chosen at the start, used for
every day and written down with its fingerprints. It may be of older code, and is never labelled as
current for serving.
"""

import argparse
import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path

from aml_platform import rehearsal
from aml_platform.cloud import job as cloud_job
from aml_platform.dryrun import peak_memory_mb
from aml_platform.generator import writer
from aml_platform.gold import checks, local
from aml_platform.gold.f2 import checks as f2_checks
from aml_platform.gold.f2 import lifecycle
from aml_platform.gold.local import GoldSpark

LISTED_BUILD = 1  # the F1 build whose month ends are proved, and whose F2 build is chosen


def month_ends(run_sql, build: int = LISTED_BUILD) -> list[str]:
    """Input: a SQL runner on a saved Gold and its build. Output: every month end that build holds, oldest first."""
    rows = run_sql(
        f"SELECT DISTINCT `as_of_date` AS d FROM {rehearsal.GOLD.table('account_window')} "
        f"WHERE `_gold_build` = {int(build)} AND `as_of_date` = last_day(`as_of_date`) ORDER BY d"
    )
    return [str(r["d"])[:10] for r in rows]


def prove_day(
    source: Path,
    volumes: Path,
    day: str,
    build: int = LISTED_BUILD,
    chosen: lifecycle.BuildIdentity | None = None,
) -> dict:
    """Input: the saved run, a scratch folder, a day and, to prove the F2 tables instead of F1's,
    the F2 build chosen for the run. Output: what the proof found, in a fresh session.
    """
    session = GoldSpark(volumes)
    local.restore(session, source / "gold")
    run_sql = cloud_job.sql_runner(session)
    began = time.perf_counter()
    if chosen:
        results = f2_checks.cut_off(run_sql, rehearsal.GOLD, chosen.f2_build, chosen.f1_build, day)
    else:
        results = checks.cut_off(run_sql, rehearsal.GOLD, build, day)
    return {
        "day": day, "rows_checked": sum(r.rows_checked for r in results), "tables": len(results),
        "failed": checks.failed(results), "seconds": round(time.perf_counter() - began, 1),
        "peak_memory_mb": peak_memory_mb(),
    }


def status_of(days: dict[str, dict]) -> str:
    """Input: day -> its proof's result. Output: PASSED with nothing failed; NOT_COMPARABLE when the only failures say
    that a build made before M004 could not be compared (D-167); FAILED when anything differs.
    """
    failed = [line for found in days.values() for line in found["failed"]]
    if not failed:
        return "PASSED"
    return "NOT_COMPARABLE" if all(f2_checks.NOT_COMPARABLE in line for line in failed) else "FAILED"


def shard_of(days: list[str], shard: tuple[int, int]) -> list[str]:
    """Input: all days and (this shard's number from 1, how many shards). Output: this shard's days, interleaved so that
    every shard gets early and late months.
    """
    number, count = shard
    if not 1 <= number <= count:
        raise ValueError(f"shard {number} of {count} does not exist")
    return days[number - 1 :: count]


def run(data: Path, source: Path, out: Path, shard: tuple[int, int] = (1, 1), days: list[str] | None = None,
        say=print, f2: bool = False) -> dict:
    """Proves the chosen month ends of an earlier rehearsal's Gold, one fresh session each. Output: the result, also
    saved as `proofs.json` in `out` after every day.

    Raises RefusedError for a dataset that may not be used or a rehearsal that is not of it, ValueError when `out`
    exists, a requested day is not a month end of the build, or no F2 build succeeded and is in
    force.
    """
    cfg = rehearsal.admit(data)
    earlier = json.loads((source / "measurements.json").read_text(encoding="utf-8"))
    fingerprint = writer.dataset_fingerprint(data, cfg, writer.started_parts(data, cfg))
    if earlier.get("fingerprint") != fingerprint or not (source / "gold" / f"{local.SAVED}.db").exists():
        raise rehearsal.RefusedError("the saved rehearsal is not of this dataset, or holds no saved stand-in")
    if out.exists():
        raise ValueError(f"{out} already exists. Choose a new folder.")
    (out / "volumes").mkdir(parents=True)
    probe = GoldSpark(out / "volumes")
    local.restore(probe, source / "gold")
    run_sql = cloud_job.sql_runner(probe)
    every = month_ends(run_sql)
    # Chosen once, here: a later rollback does not change what a run in progress proves.
    proved = lifecycle.proof_build(run_sql, rehearsal.GOLD, LISTED_BUILD) if f2 else None
    del probe
    chosen = list(days) if days else shard_of(every, shard)
    unknown = [d for d in chosen if d not in every]
    if unknown:
        raise ValueError(f"not month ends of this build: {unknown}")
    done = {"data": data.name, "fingerprint": fingerprint, "code": writer.code_version(), "source": str(source),
            "month_ends_in_gold": every, "chosen": chosen, "status": "RUNNING", "days": {}, "tables": "F2" if f2 else "F1"}
    if proved:
        done["f2_build"] = asdict(proved)
    path = out / "proofs.json"

    def write() -> None:
        """Saves what is known so far."""
        done["lowest_free_disk_gb"] = round(watch.lowest_free / 10**9, 1)
        done["seconds_so_far"] = round(time.perf_counter() - watch.began, 1)
        path.write_text(json.dumps(done, indent=1), encoding="utf-8")

    def halt(reason: str) -> None:
        """Records the reason and ends the program at once, as the rehearsal does."""
        done.update(status="STOPPED", stopped_because=reason)
        write()
        os._exit(rehearsal.STOPPED_EXIT)

    watch = rehearsal.Watch(out, halt)
    watch.start()
    try:
        for day in chosen:
            done["days"][day] = prove_day(source, out / "volumes", day, chosen=proved)
            say(f"{day}: {done['days'][day]['rows_checked']} rows, failed {done['days'][day]['failed']}, "
                f"{done['days'][day]['seconds']} s, peak {done['days'][day]['peak_memory_mb']} MB")
            write()
        done["status"] = status_of(done["days"])
    except BaseException as error:
        done.update(status="ERROR", error=f"{type(error).__name__}: {str(error)[:500]}")
        raise
    finally:
        watch.stop()
        write()
    return done


def merge(folders: list[Path]) -> dict:
    """Input: the output folders of several shards of one dataset. Output: day -> its result, with the days that were
    never proved listed under "missing". Raises ValueError when the shards proved different F2
    builds.
    """
    days: dict[str, dict] = {}
    every: list[str] = []
    builds: set[tuple] = set()
    for folder in folders:
        found = json.loads((folder / "proofs.json").read_text(encoding="utf-8"))
        if "f2_build" in found:
            one = found["f2_build"]
            said = ("f1_build", "f1_fingerprint", "f2_build", "f2_fingerprint")
            builds.add(tuple(one[name] for name in said))
        if len(builds) > 1:
            raise ValueError("these shards proved different F2 builds and cannot be merged")
        days.update(found["days"])
        every = found["month_ends_in_gold"]
    return {"days": dict(sorted(days.items())), "missing": [d for d in every if d not in days]}


def main(argv: list[str] | None = None) -> int:
    """Runs one shard. Output: 0 when every chosen month end passes, 1 when not, 2 when refused."""
    parser = argparse.ArgumentParser(prog="python -m aml_platform.proofmatrix")
    parser.add_argument("--data", type=Path, required=True, help="a locked c6 development dataset")
    parser.add_argument("--from", dest="source", type=Path, required=True, help="a rehearsal folder holding its saved Gold")
    parser.add_argument("--out", type=Path, required=True, help="a new folder")
    parser.add_argument("--shard", default="1/1", help="i/n: prove every n-th month end, starting with the i-th")
    parser.add_argument("--days", help="comma-separated month ends instead of a shard")
    parser.add_argument("--f2", action="store_true", help="prove the F2 tables (the folder must hold a saved Gold with F2 built)")
    args = parser.parse_args(argv)
    say = lambda line: sys.stdout.write(line + "\n") and sys.stdout.flush()
    try:
        number, count = (int(x) for x in args.shard.split("/"))
        done = run(args.data, args.source, args.out, (number, count), args.days.split(",") if args.days else None, say, args.f2)
    except (rehearsal.RefusedError, ValueError) as error:
        sys.stdout.write(f"refused: {error}\n")
        return 2
    sys.stdout.write(f"{done['status']}: {args.out / 'proofs.json'}\n")
    return 0 if done["status"] == "PASSED" else 1


if __name__ == "__main__":
    sys.exit(main())
