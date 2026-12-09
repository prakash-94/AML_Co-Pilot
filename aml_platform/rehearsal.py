"""The full-size rehearsal of stage 6C-3 (D-158): one locked c6 development dataset through Bronze, Silver and Gold.

    python -m aml_platform.rehearsal --data local_data/c6_a --out local_data/<new folder>

Local only: the SQLite stand-ins, never Databricks. It reads a locked dataset and never changes it, refuses any seed that
is not a development seed, and runs no detection and no scoring. It stops itself when the free disk falls below the floor
or the run passes its time limit, and says so in `measurements.json` in the new folder (the owner's two stop rules).
"""

import argparse
import json
import os
import shutil
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from aml_platform import vault
from aml_platform.bronze import Places as BronzePlaces
from aml_platform.bronze import checks as bronze_checks
from aml_platform.bronze import loader, release
from aml_platform.bronze import tables as bronze_tables
from aml_platform.bronze.local import copy_as_volumes
from aml_platform.cloud import DATASETS
from aml_platform.cloud import job as cloud_job
from aml_platform.dryrun import NOW, TOKEN_KEY, Clock, table_hashes
from aml_platform.generator import manifest, writer
from aml_platform.generator.c6.plan import CYCLE
from aml_platform.gold import Places as GoldPlaces
from aml_platform.gold import job as gold_job
from aml_platform.gold import load as gold_load
from aml_platform.gold import local, reference
from aml_platform.gold import tables as gold_tables
from aml_platform.gold.local import GoldSpark, save
from aml_platform.quality.report import read_settings
from aml_platform.silver import Places as SilverPlaces
from aml_platform.silver import checks as silver_checks
from aml_platform.silver import load as silver_load
from aml_platform.silver import tables as silver_tables
from aml_platform.silver import transform, values

CATALOG = DATASETS["normal"]["catalog"]
BRONZE = BronzePlaces(CATALOG, data_model="DM2")
SILVER = SilverPlaces(CATALOG, data_model="DM2")
GOLD = GoldPlaces(CATALOG)
DISK_FLOOR_BYTES = 10 * 10**9
TIME_LIMIT_SECONDS = 4 * 3600
WATCH_EVERY_SECONDS = 20
STOPPED_EXIT = 3


class RefusedError(RuntimeError):
    """The dataset may not be rehearsed."""


def admit(data: Path):
    """Input: a dataset folder. Output: its recipe. Raises RefusedError unless it is a whole, locked, untouched c6
    development dataset."""
    try:
        cfg = read_settings(data)
        if cfg.profile != "c6" or cfg.seed not in vault.DEVELOPMENT_SEEDS.values():
            raise RefusedError("only a c6 dataset made with a development seed may be rehearsed")
        parts = writer.started_parts(data, cfg)
        if parts < CYCLE or parts % CYCLE:
            raise RefusedError(f"a development dataset holds {CYCLE} parts; this one holds {parts}")
        differences = manifest.verify_lock(data, cfg)
    except writer.OutputError as error:  # not a dataset, or not locked
        raise RefusedError(str(error)) from error
    if differences:
        raise RefusedError(f"the dataset's lock does not verify: {differences[0]}")
    return cfg


def reason_to_stop(free_bytes: int, seconds: float) -> str | None:
    """Output: why the run must stop now, or None."""
    if free_bytes < DISK_FLOOR_BYTES:
        return f"free disk fell to {free_bytes / 10**9:.1f} GB, below the floor of {DISK_FLOOR_BYTES / 10**9:.0f} GB"
    if seconds > TIME_LIMIT_SECONDS:
        return f"the run passed its limit of {TIME_LIMIT_SECONDS // 3600} hours"
    return None


class Watch:
    """Looks at the free disk and the clock while the work runs, and notes the lowest free disk seen."""

    def __init__(self, folder: Path, on_stop):
        """Input: where to measure the disk and what to do with a reason to stop."""
        self.folder, self.on_stop = folder, on_stop
        self.began = time.perf_counter()
        self.lowest_free = shutil.disk_usage(folder).free
        self._done = threading.Event()

    def look(self) -> str | None:
        """Takes one reading. Output: the reason to stop, or None."""
        free = shutil.disk_usage(self.folder).free
        self.lowest_free = min(self.lowest_free, free)
        return reason_to_stop(free, time.perf_counter() - self.began)

    def start(self) -> None:
        """Watches in the background until `stop`."""
        def loop() -> None:
            """Calls `on_stop` the first time there is a reason."""
            while not self._done.wait(WATCH_EVERY_SECONDS):
                reason = self.look()
                if reason:
                    self.on_stop(reason)
                    return

        threading.Thread(target=loop, daemon=True).start()

    def stop(self) -> None:
        """Ends the watching."""
        self._done.set()


def summary_of(results: list) -> dict:
    """Input: check results. Output: how many ran, how many rows they judged and which failed."""
    return {
        "run": len(results), "rows": sum(r.rows_checked for r in results),
        "failed": [f"{r.table} {r.rule_id}: {r.rows_failed} of {r.rows_checked}" for r in results if not r.passed],
    }


def chain(data: Path, out: Path, cfg, parts: int, done: dict, clock: Clock, write) -> None:
    """Runs Bronze, Silver and Gold over a copy of the input files, filling `done` and saving it after each layer."""
    volumes = out / "volumes"
    clock.time("copy_input", lambda: copy_as_volumes(data, volumes))
    layout = cloud_job.layout_for(str(volumes), CATALOG)
    session = GoldSpark(volumes)
    run_sql = cloud_job.sql_runner(session)
    releases = out / "releases"

    # ---- Bronze: every part and what arrived late, loaded, loaded again, and compared value by value
    bronze_tables.provision(run_sql, BRONZE, ["landing.releases"])
    published = clock.time("release", lambda: release.publish(layout, cfg, releases, parts, late=True))
    load = lambda: loader.load(session, run_sql, BRONZE, layout.landing, releases, code_version="rehearsal")
    first = clock.time("bronze_load", load)
    second = clock.time("bronze_load_again", load)
    proof = bronze_checks.value_check_proof(run_sql)
    listed = release.read_releases(releases, BRONZE.data_model)
    results = clock.time("bronze_checks", lambda: bronze_checks.run(run_sql, BRONZE, listed, layout.landing))
    by_table = {r.table.split(".")[-1]: r.rows_checked for r in results if r.rule_id == "every_row_status_ok"}
    done["bronze"] = {
        "status": first["status"], "late_releases": len(published["late"]), "released_files": len(listed),
        "released_rows": sum(e["rows"] for e in listed), "rows_loaded": first["rows_loaded"],
        "second_load_added": second["rows_loaded"], "value_check_proof_ok": proof["ok"],
        "tables": len(by_table), "rows_by_table": by_table,
        "rows_compared_with_source": sum(r.rows_checked for r in results if r.rule_id == "values_match_source"),
        "checks": summary_of(results),
    }
    write()

    # ---- Silver: built, built again, checked, and every value compared with its Bronze text
    transform.register(session, TOKEN_KEY)
    silver_tables.provision(run_sql, SILVER)
    built = clock.time("silver_build", lambda: silver_load.build(run_sql, SILVER, "SLV_R1", NOW))
    checked = clock.time("silver_checks", lambda: silver_checks.run(run_sql, SILVER))
    compared = clock.time("silver_value_checks", lambda: values.run(run_sql, SILVER))
    tables = lambda: {
        full.split(".", 1)[1]: int(run_sql(f"SELECT count(*) AS n FROM {full}")[0]["n"])
        for full in sorted(session.columns) if full.split(".")[-2].startswith("silver") and not full.split(".")[-2].endswith("_test")
    }
    rows = tables()
    clock.time("silver_build_again", lambda: silver_load.build(run_sql, SILVER, "SLV_R2", NOW))
    done["silver"] = {
        "units_built": len(built), "tables": len(rows), "rows_by_table": rows, "rows": sum(rows.values()),
        "building_again_adds_nothing": tables() == rows,
        "checks": summary_of(checked), "value_checks": summary_of(compared),
        "rows_held_in_quarantine": int(run_sql(f"SELECT count(*) AS n FROM {SILVER.quarantine}")[0]["n"]),
    }
    write()

    gold_stage(session, run_sql, clock, done)
    write()

    done["hashes"] = clock.time("table_hashes", lambda: table_hashes(session, run_sql))
    saved = out / "gold"
    saved.mkdir()
    clock.time("save_gold", lambda: save(session, saved))
    done["gold"]["standin_file_bytes"] = sum(p.stat().st_size for p in saved.iterdir())


def gold_stage(session, run_sql, clock: Clock, done: dict) -> None:
    """Builds Gold from the Silver already in the session, builds it again, then runs its own checks, the second
    calculator and the past-day proof. Output: fills done["gold"]. Used by the whole chain and by `regold`.
    """
    gold_tables.provision(run_sql, GOLD)
    gold = clock.time("gold_build", lambda: gold_load.build(session, run_sql, GOLD, "GLD_R1", NOW, say=lambda m: None))
    again = clock.time("gold_build_again", lambda: gold_load.build(session, run_sql, GOLD, "GLD_R2", NOW, say=lambda m: None))
    _, told = clock.time("gold_proofs", lambda: gold_job.prove(run_sql, GOLD, gold, reference.SAMPLE, cloud_job.Stopwatch()))
    done["gold"] = {
        "build": gold["build"], "tables": len(gold["rows"]), "rows": sum(gold["rows"].values()), "rows_by_table": gold["rows"],
        "building_again_adds_nothing": again["rows"] == gold["rows"] and not again["filled"], **told,
    }


def problems(done: dict) -> list[str]:
    """Input: a finished run's measurements. Output: every mandatory result that is not as it must be."""
    bronze, silver, gold = done["bronze"], done["silver"], done["gold"]
    wrong = []
    if bronze["status"] != "SUCCEEDED" or bronze["rows_loaded"] != bronze["released_rows"] or bronze["second_load_added"]:
        wrong.append("Bronze did not load exactly the released rows once")
    if not bronze["value_check_proof_ok"] or bronze["rows_compared_with_source"] != bronze["released_rows"]:
        wrong.append("Bronze's value comparison was not proven or did not cover every row")
    if silver["rows_held_in_quarantine"]:
        wrong.append(f"Silver holds {silver['rows_held_in_quarantine']} rows in quarantine")
    for layer, name in (("bronze", "checks"), ("silver", "checks"), ("silver", "value_checks"),
                        ("gold", "checks"), ("gold", "second_calculator"), ("gold", "cut_off")):
        found = done[layer][name]
        if found["failed"] or not found.get("rows", found.get("run")):
            wrong.append(f"{layer} {name}: {found['failed'] or 'judged nothing'}")
    if not silver["building_again_adds_nothing"] or not gold["building_again_adds_nothing"]:
        wrong.append("building again added or changed rows")
    return wrong


def run(data: Path, out: Path, say=print) -> dict:
    """Rehearses one locked dataset into a new folder. Output: the measurements (also saved there).

    Raises RefusedError for a dataset that may not be used and ValueError when the folder exists.
    """
    cfg = admit(data)
    parts = writer.started_parts(data, cfg)
    if out.exists():
        raise ValueError(f"{out} already exists. Choose a new folder.")
    out.mkdir(parents=True)
    clock = Clock(say)
    done: dict = {"data": data.name, "seed": cfg.seed, "parts": parts, "code": writer.code_version(), "status": "RUNNING",
                  "fingerprint": writer.dataset_fingerprint(data, cfg, parts), "stages": clock.stages}

    def write() -> None:
        """Saves what is known so far, so that a stopped run still leaves its figures."""
        done["lowest_free_disk_gb"] = round(watch.lowest_free / 10**9, 1)
        done["seconds_so_far"] = round(time.perf_counter() - watch.began, 1)
        done["folder_bytes"] = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
        (out / "measurements.json").write_text(json.dumps(done, indent=1, default=str), encoding="utf-8")

    def halt(reason: str) -> None:
        """Records the reason and ends the program at once: a long query cannot be interrupted politely."""
        done.update(status="STOPPED", stopped_because=reason)
        write()
        say(f"STOPPED: {reason}")
        os._exit(STOPPED_EXIT)

    watch = Watch(out, halt)
    early = watch.look()
    if early:
        done.update(status="STOPPED", stopped_because=early)
        write()
        return done
    watch.start()
    try:
        chain(data, out, cfg, parts, done, clock, write)
        done["problems"] = problems(done)
        done["status"] = "PASSED" if not done["problems"] else "FAILED"
        done["lock_still_verifies"] = not manifest.verify_lock(data, cfg)
    except BaseException as error:
        done.update(status="ERROR", error=f"{type(error).__name__}: {str(error)[:500]}")
        write()
        raise
    finally:
        watch.stop()
    done["total_seconds"] = round(time.perf_counter() - watch.began, 1)
    done["peak_memory_mb"] = max((s["peak_memory_mb"] or 0 for s in clock.stages.values()), default=0)
    done["rows_by_layer"] = dict(Counter({"bronze": sum(done["bronze"]["rows_by_table"].values()),
                                          "silver": done["silver"]["rows"], "gold": done["gold"]["rows"]}))
    write()
    return done


def regold(data: Path, source: Path, out: Path, say=print) -> dict:
    """Builds Gold again from the saved Silver of an earlier rehearsal (D-159). Output: the measurements, saved in `out`.

    Bronze and Silver are not run again: their results are carried over and every Silver table must hash exactly as it
    did in the earlier run, before and after. Raises RefusedError when the dataset may not be used or `source` is not
    a rehearsal of it, and ValueError when `out` exists.
    """
    cfg = admit(data)
    parts = writer.started_parts(data, cfg)
    earlier = json.loads((source / "measurements.json").read_text(encoding="utf-8"))
    fingerprint = writer.dataset_fingerprint(data, cfg, parts)
    if earlier.get("fingerprint") != fingerprint or not (source / "gold" / f"{local.SAVED}.db").exists():
        raise RefusedError("the saved rehearsal is not of this dataset, or holds no saved stand-in")
    if out.exists():
        raise ValueError(f"{out} already exists. Choose a new folder.")
    (out / "volumes").mkdir(parents=True)
    clock = Clock(say)
    done = {"data": data.name, "seed": cfg.seed, "parts": parts, "code": writer.code_version(), "status": "RUNNING",
            "fingerprint": fingerprint, "regold_of": str(source), "stages": clock.stages,
            "bronze": earlier["bronze"], "silver": earlier["silver"]}  # carried over, not run again

    def halt(reason: str) -> None:
        """Records the reason and ends the program at once, as `run` does."""
        done.update(status="STOPPED", stopped_because=reason)
        (out / "measurements.json").write_text(json.dumps(done, indent=1, default=str), encoding="utf-8")
        os._exit(STOPPED_EXIT)

    watch = Watch(out, halt)
    watch.start()
    try:
        session = GoldSpark(out / "volumes")
        run_sql = cloud_job.sql_runner(session)
        clock.time("restore_saved", lambda: local.restore(session, source / "gold"))
        before = clock.time("table_hashes_before", lambda: table_hashes(session, run_sql))
        for full in sorted(session.columns):
            if full.split(".")[-2] in (GOLD.gold, GOLD.sensitive):
                run_sql(f"DROP TABLE IF EXISTS {full}")
        gold_stage(session, run_sql, clock, done)
        after = clock.time("table_hashes", lambda: table_hashes(session, run_sql))
        saved = out / "gold"
        saved.mkdir()
        clock.time("save_gold", lambda: save(session, saved))
        silver = {n: h for n, h in earlier["hashes"].items() if n.startswith("silver")}
        done["silver_unchanged"] = all(h[n] == silver[n] for h in (before, after) for n in silver)
        done["gold_tables_changed"] = sorted(n for n in after if n.startswith("gold") and after[n] != earlier["hashes"].get(n))
        done["hashes"] = after
        done["problems"] = problems(done) + ([] if done["silver_unchanged"] else ["a Silver table is not as it was"])
        done["status"] = "PASSED" if not done["problems"] else "FAILED"
        done["lock_still_verifies"] = not manifest.verify_lock(data, cfg)
    except BaseException as error:
        done.update(status="ERROR", error=f"{type(error).__name__}: {str(error)[:500]}")
        raise
    finally:
        watch.stop()
        done["total_seconds"] = round(time.perf_counter() - watch.began, 1)
        done["lowest_free_disk_gb"] = round(watch.lowest_free / 10**9, 1)
        (out / "measurements.json").write_text(json.dumps(done, indent=1, default=str), encoding="utf-8")
    return done


def main(argv: list[str] | None = None) -> int:
    """Runs one rehearsal. Output: 0 when every mandatory result is right, 1 when not, 2 when refused."""
    parser = argparse.ArgumentParser(prog="python -m aml_platform.rehearsal")
    parser.add_argument("--data", type=Path, required=True, help="a locked c6 development dataset")
    parser.add_argument("--out", type=Path, required=True, help="a new folder")
    parser.add_argument("--gold-from", type=Path, help="an earlier rehearsal of it: build only Gold again from its saved Silver")
    args = parser.parse_args(argv)
    say = lambda line: sys.stdout.write(line + "\n") and sys.stdout.flush()
    try:
        done = regold(args.data, args.gold_from, args.out, say) if args.gold_from else run(args.data, args.out, say=say)
    except (RefusedError, ValueError) as error:
        sys.stdout.write(f"refused: {error}\n")
        return 2
    sys.stdout.write(f"{done['status']}: {args.out / 'measurements.json'}\n")
    return 0 if done["status"] == "PASSED" else 1


if __name__ == "__main__":
    sys.exit(main())
