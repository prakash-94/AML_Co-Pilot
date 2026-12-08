"""The practice run of stage 6C-2 step 9 (D-156): the small c6 recipe through the whole local chain, measured.

    python -m aml_platform.dryrun --out local_data/<new folder> [--payments 10000] [--lock]
    python -m aml_platform.dryrun compare <folder one> <folder two>

Local only: the SQLite stand-ins, never Databricks. It uses the dry-run seed, never a sealed one, and changes no code of
Gold or detection. Nothing is scored. It reports what ran, what failed and how long each part took, in
`measurements.json` in the new folder. The practice data's own answer key is read only to count scenarios.
"""

import argparse
import ctypes
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from pathlib import Path

import pyarrow.parquet as pq

from aml_platform.bronze import Places as BronzePlaces
from aml_platform.bronze import job as bronze_job
from aml_platform.bronze import loader, release
from aml_platform.bronze import tables as bronze_tables
from aml_platform.bronze.local import copy_as_volumes
from aml_platform.cloud import DATASETS
from aml_platform.cloud import job as cloud_job
from aml_platform.detection import local as detection_local
from aml_platform.detection import processing
from aml_platform.generator import manifest, writer
from aml_platform.generator.config import C6_DRY, GeneratorConfig
from aml_platform.gold import Places as GoldPlaces
from aml_platform.gold import checks, schema
from aml_platform.gold import job as gold_job
from aml_platform.gold import load as gold_load
from aml_platform.gold import tables as gold_tables
from aml_platform.gold.local import GoldSpark, save
from aml_platform.quality import report, validation
from aml_platform.silver import Places as SilverPlaces
from aml_platform.silver import checks as silver_checks
from aml_platform.silver import load as silver_load
from aml_platform.silver import tables as silver_tables
from aml_platform.silver import transform, values

CATALOG = DATASETS["normal"]["catalog"]
BRONZE = BronzePlaces(CATALOG, data_model="DM2")
SILVER = SilverPlaces(CATALOG, data_model="DM2")
GOLD = GoldPlaces(CATALOG)
# fixed, so that two runs give the same tokens and can be compared; it protects made-up practice data only
TOKEN_KEY = "practice-run-key-not-a-secret"
NOW = "2026-12-08T00:00:00Z"
DAILY = ("account_window", "customer_window", "account_features_daily", "typology_indicator")


def peak_memory_mb() -> int | None:
    """Output: the most memory this program has used so far, in MB; None where it cannot be read."""
    found = cloud_job.peak_memory_mb()
    if found is not None or sys.platform != "win32":
        return found

    class Counters(ctypes.Structure):
        """The record Windows fills with a program's memory figures."""

        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong), *((name, ctypes.c_size_t) for name in (
            "peak", "working", "quota_peak_paged", "quota_paged", "quota_peak_nonpaged", "quota_nonpaged", "pagefile", "peak_pagefile"))]

    counters = Counters(cb=ctypes.sizeof(Counters))
    kernel, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    done = psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
    return round(counters.peak / 1024 / 1024) if done else None


class Clock:
    """Times named stages and notes the peak memory after each."""

    def __init__(self, say=print):
        """Starts with nothing timed."""
        self.stages: dict[str, dict] = {}
        self.say = say

    def time(self, stage: str, work):
        """Input: a stage name and a function. Output: its result."""
        began = time.perf_counter()
        result = work()
        self.stages[stage] = {"seconds": round(time.perf_counter() - began, 1), "peak_memory_mb": peak_memory_mb()}
        self.say(f"{stage}: {self.stages[stage]['seconds']} s, peak memory {self.stages[stage]['peak_memory_mb']} MB")
        return result


def content_hash(rows: list[dict]) -> str:
    """Input: the rows of one table. Output: a hash of their content that ignores when and by which run they were made."""
    kept = sorted(
        json.dumps({k: v for k, v in row.items() if not (k.startswith("_") or k.endswith("_at"))}, sort_keys=True, default=str)
        for row in rows
    )
    return hashlib.sha256("\n".join(kept).encode("utf-8")).hexdigest()[:16]


def table_hashes(session, run_sql) -> dict[str, str]:
    """Output: schema.table -> content hash, for every Silver and Gold table of the stand-in."""
    found = {}
    for full in sorted(session.columns):
        schema_name, table = full.split(".")[-2:]
        # the run log, quality results and audit trail record when things ran, so they are never alike
        if schema_name.startswith(("silver", "gold")) and not schema_name.endswith("_test") and not schema_name.startswith("gold_test"):
            found[f"{schema_name}.{table}"] = content_hash(run_sql(f"SELECT * FROM {full}"))
    return found


def answer_rows(layout, table: str) -> list[dict]:
    """Output: the rows of one table of the practice data's own answer key."""
    return [row for path in layout.data_files() if f"/{table}/" in path.as_posix() and "/eval/" in path.as_posix()
            for row in pq.read_table(path).to_pylist()]


def capacity(layout, cfg: GeneratorConfig) -> dict:
    """Output: how many scenarios, customers and payments the practice data used for them, and against which budget."""
    scenarios = answer_rows(layout, "scenario")
    people, payments = defaultdict(set), Counter()
    for row in answer_rows(layout, "scenario_entity"):
        if row["entity_type"] == "CUSTOMER":
            people[row["scenario_id"]].add(row["entity_id"])
    for row in answer_rows(layout, "scenario_record"):
        payments[row["scenario_id"]] += row["record_type"] == "TRANSACTION"
    used = set().union(*people.values()) if people else set()
    return {
        "customers": cfg.customers, "payment_budget": cfg.payments, "scenarios": len(scenarios),
        "unfinished": sum(str(r.get("unfinished")).lower() == "true" for r in answer_rows(layout, "scenario_template")),
        "customers_in_scenarios": len(used), "customers_per_scenario": round(len(used) / max(len(scenarios), 1), 2),
        "scenario_payments": sum(payments.values()), "payments_per_scenario": round(sum(payments.values()) / max(len(scenarios), 1), 2),
        "scenario_share_of_payments": round(sum(payments.values()) / cfg.payments, 4),
    }


def price_verdict(unit_usd: float, low: float, high: float) -> str:
    """Output: whether a unit price is above, below or inside a range."""
    return "above" if unit_usd > high else "below" if unit_usd < low else "inside"


def compare_prices(invoices: list[dict], fixed: dict[str, tuple], history: list[dict], story: set[str]) -> dict:
    """Input: invoices with their unit price in dollars, Gold's fixed range per goods type, the dated ranges and the ids
    of scenario invoices. Output: how often the two ways of judging a price disagree, for ordinary and scenario invoices."""
    dated = defaultdict(list)
    for row in history:
        dated[row["hs_code"]].append((str(row["effective_from"])[:10], str(row["effective_to"])[:10],
                                      float(row["price_low"]), float(row["price_high"])))
    out = {kind: Counter() for kind in ("ordinary", "scenario")}
    for invoice in invoices:
        kind = "scenario" if invoice["invoice_id"] in story else "ordinary"
        day = str(invoice["issue_date"])[:10]
        found = [r for r in dated.get(invoice["hs_code"], ()) if r[0] <= day <= r[1]]
        if invoice["unit_usd"] is None or not found or invoice["hs_code"] not in fixed:
            out[kind]["could not be judged"] += 1
            continue
        price = float(invoice["unit_usd"])
        by_fixed, by_day = price_verdict(price, *fixed[invoice["hs_code"]]), price_verdict(price, found[0][2], found[0][3])
        out[kind]["judged"] += 1
        out[kind][f"fixed {by_fixed} / dated {by_day}"] += 1
        out[kind]["disagree"] += by_fixed != by_day
    return {kind: dict(sorted(counts.items())) for kind, counts in out.items()}


def prices(run_sql, layout) -> dict:
    """Output: Gold's fixed price ranges against the dated price history, on the invoices Gold itself converted."""
    invoices = run_sql("SELECT invoice_id, issue_date, hs_code, unit_usd FROM gold_invoice_usd")
    fixed = {r["hs_code"]: (float(r["reference_price_low_usd"]), float(r["reference_price_high_usd"]))
             for r in run_sql(f"SELECT * FROM {SILVER.table('silver.commodity')}")}
    history = run_sql(f"SELECT * FROM {SILVER.table('silver.commodity_price_history')}")
    story = {r["record_id"] for r in answer_rows(layout, "scenario_record") if r["record_type"] == "INVOICE"}
    return compare_prices(invoices, fixed, history, story)


def past_rows(run_sql, build: int, until: date) -> dict[str, dict]:
    """Output: per daily Gold table, (subject and day) -> a hash of that row, for one build's days up to a date."""
    return {
        table: {
            tuple(str(row[k]) for k in schema.table(table).key): content_hash([row])
            for row in run_sql(f"SELECT * FROM {GOLD.table(table)} WHERE `_gold_build` = {build} AND `as_of_date` <= '{until}'")
        }
        for table in DAILY
    }


def compare_past(before: dict[str, dict], after: dict[str, dict]) -> dict[str, dict]:
    """Input: past rows of two builds. Output: per table, how many rows both hold, how many of those changed, and the
    days whose rows only the earlier build holds. A build keeps a row for its newest day for every subject, so the
    earlier build's newest day is expected there; a changed shared row would mean late data rewrote the past."""
    out = {}
    for table, old in before.items():
        new = after[table]
        shared = set(old) & set(new)
        gone = set(old) - set(new)
        day = schema.table(table).key.index("as_of_date")
        out[table] = {
            "rows_in_both": len(shared), "changed": sum(old[k] != new[k] for k in shared),
            "only_in_the_earlier_build": len(gone), "their_days": sorted({k[day][:10] for k in gone}),
        }
    return out


def cut_off_where_there_are_payments(run_sql, build: int, until: date) -> dict:
    """Gold's proof picks a month end without asking whether anything was recorded that day. Output: what the proof's
    own day held, and the same proof run on the second month end that does hold a recorded payment."""
    recorded = (f"(SELECT count(*) AS n FROM {GOLD.table('account_activity')} WHERE `_gold_build` = {build} "
                "AND `recorded_date` = '{day}')")
    own = checks.proof_day(run_sql, GOLD, build)
    ends = run_sql(
        f"SELECT DISTINCT w.`as_of_date` AS d FROM {GOLD.table('account_window')} w WHERE w.`_gold_build` = {build} "
        f"AND w.`as_of_date` = last_day(w.`as_of_date`) AND w.`as_of_date` <= '{until}' AND EXISTS (SELECT 1 FROM "
        f"{GOLD.table('account_activity')} a WHERE a.`_gold_build` = {build} AND a.`recorded_date` = w.`as_of_date`) "
        "ORDER BY d LIMIT 2"
    )
    day = str(ends[-1]["d"])[:10]
    results = checks.cut_off(run_sql, GOLD, build, day)
    return {
        "the_proofs_own_day": own,
        "payments_recorded_on_it": run_sql(f"SELECT * FROM {recorded.format(day=own)}")[0]["n"],
        "day_with_payments": day, "rows": sum(r.rows_checked for r in results), "failed": checks.failed(results),
    }


def refusal(work) -> str:
    """Input: something expected not to run on c6 data. Output: how it ended."""
    try:
        done = work()
    except Exception as error:  # noqa: BLE001  the point is to record how it fails
        return f"{type(error).__name__}: {str(error)[:200]}"
    return f"ran: status {done.get('status')}" if isinstance(done, dict) else "ran"


def ids_in(value: object) -> set[str]:
    """Output: every text inside a finding, however it is nested."""
    if isinstance(value, dict):
        return set().union(*(ids_in(v) for v in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(ids_in(v) for v in value)) if value else set()
    return {value} if isinstance(value, str) else set()


def load_and_build(session, run_sql, layout, cfg, releases: Path, number: str, late: bool) -> dict:
    """Publishes (with or without what arrived late), loads Bronze and builds Silver. Output: counts."""
    release.publish(layout, cfg, releases, 1, late=late)
    loaded = loader.load(session, run_sql, BRONZE, layout.landing, releases, code_version="dryrun")
    silver_load.build(run_sql, SILVER, number, NOW)
    return {"status": loaded["status"], "rows_loaded": loaded["rows_loaded"]}


def run(out: Path, payments: int = C6_DRY.payments, lock: bool = False, say=print) -> dict:
    """Runs the practice chain into a new folder. Output: the measurements (also saved there).

    Raises ValueError when the folder exists or the run would be larger than the pilot-sized dry run.
    """
    if out.exists():
        raise ValueError(f"{out} already exists. Choose a new folder.")
    if payments > C6_DRY.payments:
        raise ValueError(f"a practice run holds at most {C6_DRY.payments} payments; larger data needs the owner's approval")
    cfg = replace(C6_DRY, payments=payments)
    clock = Clock(say)
    layout = cloud_job.layout_for(str(out / "volumes"), CATALOG)
    done: dict = {"recipe": cfg.name, "seed": cfg.seed, "payments": payments, "code": writer.code_version(), "stages": clock.stages}

    # ---- the data, its checker and its statistics
    clock.time("generate", lambda: writer.generate(cfg, layout, parts=1, save_by="part"))
    outcome = clock.time("check", lambda: report.run_checks(layout))
    report.save_results(layout, outcome)
    if not outcome.usable:
        # a size too small for the data rules can still be timed; the failure is recorded, and the data is for nothing else
        writer.accept_parts(layout, cfg, 1, "CHK_PRACTICE_NOT_PASSED")
    figures = clock.time("statistics", lambda: validation.validate(layout))
    done["dataset"] = {
        "fingerprint": writer.dataset_fingerprint(layout, cfg, 1),
        "files": len(layout.data_files()), "bytes": sum(p.stat().st_size for p in layout.data_files()),
    }
    done["checker"] = {
        "usable": outcome.usable, "released_for_timing_although_it_failed": not outcome.usable,
        "rules_passed": sum(r.passed for r in outcome.rules), "rules": len(outcome.rules),
        "failed_rules": [f"{r.table}: {r.rule_id}" for r in outcome.rules if not r.passed],
        "separation_passed": sum(r.passed for r in outcome.separation), "separation": len(outcome.separation),
        "shortcut_tests_outside_limits": len(outcome.leaks), "shortcut_tests": len(outcome.shortcuts),
    }
    done["statistics"] = {
        "verdicts": dict(Counter(f.verdict for f in figures)),
        "pooled_payments": [f"{f.name}: {f.value:+.1%} ({f.verdict})" for f in figures if f.section == "payments per customer, pooled"],
    }
    done["capacity"] = capacity(layout, cfg)

    # ---- Bronze, Silver and Gold as known at the end of the period, then again with what arrived late
    session = GoldSpark(out / "volumes")
    run_sql = cloud_job.sql_runner(session)
    releases = out / "releases"
    bronze_tables.provision(run_sql, BRONZE, ["landing.releases"])
    transform.register(session, TOKEN_KEY)
    silver_tables.provision(run_sql, SILVER)
    done["bronze_first"] = clock.time("bronze_silver_without_late",
                                      lambda: load_and_build(session, run_sql, layout, cfg, releases, "SLV_DRY1", late=False))
    gold_tables.provision(run_sql, GOLD)
    first = clock.time("gold_build_without_late", lambda: gold_load.build(session, run_sql, GOLD, "GLD_DRY1", NOW, say=lambda m: None))
    before = past_rows(run_sql, first["build"], cfg.period_end)
    done["bronze_late"] = clock.time("bronze_silver_with_late",
                                     lambda: load_and_build(session, run_sql, layout, cfg, releases, "SLV_DRY2", late=True))
    silver_results = clock.time("silver_checks", lambda: silver_checks.run(run_sql, SILVER))
    value_results = clock.time("silver_value_checks", lambda: values.run(run_sql, SILVER))
    done["silver"] = {
        "checks": len(silver_results), "checks_failed": [r.rule_id for r in silver_results if not r.passed],
        "value_checks": len(value_results), "value_checks_failed": [r.rule_id for r in value_results if not r.passed],
        "rows_held_in_quarantine": int(run_sql(f"SELECT count(*) AS n FROM {SILVER.quarantine}")[0]["n"]),
    }

    # ---- Gold and its own proofs
    built = clock.time("gold_build_with_late", lambda: gold_load.build(session, run_sql, GOLD, "GLD_DRY2", NOW, say=lambda m: None))
    again = clock.time("gold_build_again", lambda: gold_load.build(session, run_sql, GOLD, "GLD_DRY3", NOW, say=lambda m: None))
    done["price_comparison"] = prices(run_sql, layout)  # while Gold's invoice view is the latest build's
    _, told = clock.time("gold_proofs", lambda: gold_job.prove(run_sql, GOLD, built, gold_job.reference.SAMPLE, cloud_job.Stopwatch()))
    done["gold"] = {
        "build": built["build"], "tables": len(built["rows"]), "rows": sum(built["rows"].values()), "rows_by_table": built["rows"],
        "building_again_adds_nothing": again["rows"] == built["rows"] and not again["filled"],
        **told,
    }
    done["late_data"] = {"past_days": compare_past(before, past_rows(run_sql, built["build"], cfg.period_end))}
    done["gold"]["cut_off_on_a_day_with_payments"] = clock.time(
        "gold_cut_off_again", lambda: cut_off_where_there_are_payments(run_sql, built["build"], cfg.period_end))
    done["hashes"] = table_hashes(session, run_sql)

    # ---- late payments that a reassessment would have to handle
    late = processing.find_late(run_sql, GOLD, built["build"], cfg.period_end)
    late_accounts = {a for row in late for a in row["accounts"]}
    done["late_data"].update(
        recorded_after_the_period=len(late), by_kind=dict(Counter(r["kind"] for r in late)), accounts_touched=len(late_accounts))

    # ---- detection on that Gold (run, never scored)
    saved = out / "gold"
    saved.mkdir()
    clock.time("save_gold", lambda: save(session, saved))
    done["gold"]["standin_file_bytes"] = sum(p.stat().st_size for p in saved.iterdir())
    found = clock.time("detection", lambda: detection_local.run(saved, out / "detection", fast=True))
    findings = json.loads((out / "detection" / "findings.json").read_text(encoding="utf-8"))["findings"]
    done["detection"] = {
        part: {k: v for k, v in found[part].items() if isinstance(v, (int, float, str, bool))} for part in found if isinstance(found[part], dict)
    }
    done["detection"]["findings_hash"] = content_hash(findings)
    done["late_data"]["findings_naming_a_touched_account"] = sum(bool(ids_in(f) & late_accounts) for f in findings)

    # ---- the same data made a second time
    copy = out / "second_copy"
    clock.time("generate_again", lambda: writer.generate(cfg, copy, parts=1))
    done["reproducibility"] = {"second_generation_same_fingerprint": writer.dataset_fingerprint(copy, cfg, 1) == done["dataset"]["fingerprint"]}

    # ---- the job steps that would run in Databricks, made for DM1 data
    writer.accept_parts(copy, cfg, 1, "CHK_DRYRUN")
    done["job_wrappers"] = {
        "gold job step gold2": clock.time(
            "gold_job_attempt", lambda: refusal(lambda: gold_job.main(["--step", "gold2", "--code-version", "dryrun"], spark=session))),
        "bronze job step bronze1": clock.time("bronze_job_attempt", lambda: refusal(lambda: bronze_job_attempt(copy, out))),
    }
    if lock:
        done["lock"] = clock.time("lock_and_verify", lambda: lock_check(copy, cfg))
    done["total_seconds"] = round(sum(s["seconds"] for s in clock.stages.values()), 1)
    (out / "measurements.json").write_text(json.dumps(done, indent=1, default=str), encoding="utf-8")
    return done


def bronze_job_attempt(data: Path, out: Path) -> dict:
    """Tries the Bronze job step, made for DM1, on the c6 data. Output: its summary (or it raises). The data is only read."""
    volumes = out / "job_attempt" / "volumes"
    copy_as_volumes(data, volumes)
    return bronze_job.main(["--step", "bronze1", "--volumes-root", str(volumes), "--code-version", "dryrun"], spark=GoldSpark(volumes))


def lock_check(folder: Path, cfg: GeneratorConfig) -> dict:
    """Locks a practice copy, verifies it, damages one file and verifies again. Output: what each step said."""
    try:
        record = manifest.lock_dataset(folder, cfg)
    except Exception as error:  # noqa: BLE001  a refusal is a result worth recording
        return {"locked": False, "why": f"{type(error).__name__}: {str(error)[:200]}"}
    clean = manifest.verify_lock(folder, cfg)
    victim = min(writer.Layout.of(folder).data_files())
    original = victim.read_bytes()
    victim.write_bytes(original + b" ")
    damaged = manifest.verify_lock(folder, cfg)
    victim.write_bytes(original)
    return {"locked": True, "commit": record["git_commit"], "problems_untouched": len(clean), "problems_after_damage": len(damaged),
            "problems_after_restore": len(manifest.verify_lock(folder, cfg))}


def compare(one: Path, other: Path) -> dict:
    """Input: two practice-run folders. Output: whether their data, tables and findings are the same."""
    a, b = (json.loads((folder / "measurements.json").read_text(encoding="utf-8")) for folder in (one, other))
    differing = sorted(t for t in set(a["hashes"]) | set(b["hashes"]) if a["hashes"].get(t) != b["hashes"].get(t))
    return {
        "same_dataset": a["dataset"]["fingerprint"] == b["dataset"]["fingerprint"],
        "tables_compared": len(a["hashes"]), "tables_differing": differing,
        "same_findings": a["detection"]["findings_hash"] == b["detection"]["findings_hash"],
    }


def main(argv: list[str] | None = None) -> int:
    """Runs the practice chain, or compares two runs. Output: 0 on success."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["compare"]:
        sys.stdout.write(json.dumps(compare(Path(argv[1]), Path(argv[2])), indent=1) + "\n")
        return 0
    parser = argparse.ArgumentParser(prog="python -m aml_platform.dryrun")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--payments", type=int, default=C6_DRY.payments)
    parser.add_argument("--lock", action="store_true", help="also lock a copy (needs a clean, committed tree)")
    args = parser.parse_args(argv)
    run(args.out, args.payments, args.lock, say=lambda line: sys.stdout.write(line + "\n"))
    sys.stdout.write(f"measurements: {args.out / 'measurements.json'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
