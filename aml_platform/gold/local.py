"""A stand-in for Databricks that RUNS the Gold statements in SQLite, to build and test on this
computer. It is NOT Databricks (aml_platform/gold/spark_local.py runs the same code on real Spark).

It extends the Silver stand-in with the functions Gold uses (date arithmetic, greatest, a median)
and, so large rehearsals finish, keeps some working views as indexed temporary tables: the same
rows, computed once.

Rehearsal on a dataset made on this computer (Bronze, Silver, then Gold). Silver takes long, so it
is saved in the output folder and a later try can start from it:
    python -m aml_platform.gold.local --data local_data/normal_6000 --out local_data/gold_rehearsal
    python -m aml_platform.gold.local --silver local_data/gold_rehearsal --out local_data/gold_again
"""

import argparse
import json
import re
import secrets
import sqlite3
import statistics
import sys
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from aml_platform.bronze.local import StandInError, copy_as_volumes
from aml_platform.silver.local import SilverSpark

SAVED = "silver_standin"  # the file names of a saved stand-in session

# Working views the stand-in computes once and indexes (view name -> index columns; none given means
# the first two columns). SQLite may otherwise compute a view again for every row joined to it.
KEPT = {
    "gold_start": ("first_day",),
    "gold_month_ends": ("month_end",),
    "gold_money_in": ("t",),
    "gold_active_days": ("a", "d"),
    "gold_quiet": ("a", "d", "r"),
    "gold_first_party": ("t",),
    "gold_place_days": ("a", "place", "d"),
    "gold_place_uses": ("a", "place", "d", "r"),
    "gold_circle2": ("t",),
    "gold_circle3": ("t",),
    "gold_account_top": ("account_id", "as_of_date"),
    "gold_customer_top": ("customer_id", "as_of_date"),
    "gold_expected": ("account_id", "as_of_date"),
    "gold_peer_months": ("customer_type", "month_end"),
    "gold_peer": (),
    "gold_shared": ("customer_id", "as_of_date"),
    "gold_foreign": ("customer_id", "as_of_date"),
    "gold_address": ("customer_id", "as_of_date"),
    "gold_base": ("account_id", "event_date"),
    "gold_transfers": ("src", "event_ts"),
    "gold_act": ("account_id", "event_date"),
    "gold_account_days": ("account_id", "as_of_date"),
    "gold_primary": ("account_id", "as_of_date"),
    "gold_owner_days": ("customer_id", "as_of_date"),
    "gold_owned": ("customer_id", "as_of_date"),
    "gold_account_totals": ("account_id", "as_of_date"),
    "gold_customer_totals": ("customer_id", "as_of_date"),
    "gold_totals": ("as_of_date",),
    "gold_device_pairs": ("mine", "d1"),
    "gold_reversals": ("original",),
    "gold_check_months": ("day",),
    # stage 5B
    "gold_cpty_act": ("other_counterparty_id", "event_date"),
    "gold_alerted_party": ("counterparty_id", "raised_date"),
    "gold_invoice_usd": ("invoice_id",),
    "gold_invoice_party": ("business_id", "issue_date"),
    "gold_invoice_act": ("account_id", "event_date"),
    "gold_wallet_events": ("customer_id", "event_date"),
    "gold_cm": (),
    "gold_kyc_at": (),
    "gold_kyc_first": (),
    "gold_ap_subjects": (),
    "gold_ap_holders": (),
    "gold_ap_history": (),
    "gold_ap_window": (),
    "gold_ap_alerts": (),
    "gold_ap_cases": (),
    "gold_pc_kyc": (),
    "gold_pc_accounts": (),
    "gold_pc_businesses": (),
    "gold_pc_window": (),
    "gold_pc_features": (),
    "gold_pc_behaviour": (),
    "gold_pc_alerts": (),
    "gold_pc_cases": (),
    "gold_xp_subjects": (),
    "gold_xp_flows": (),
    "gold_xp_account": (),
    "gold_xp_shares": (),
    "gold_xp_customers": (),
    "gold_xp_alerts": (),
    "gold_bz_subjects": (),
    "gold_bz_customer": (),
    "gold_bz_party": (),
    "gold_bz_flows": (),
    "gold_bz_owners": (),
    "gold_bz_owned": (),
    "gold_bz_siblings": (),
    "gold_bz_address": (),
    "gold_bz_window": (),
    "gold_bz_invoices": (),
    "gold_ti_base": (),
    "gold_ti_earlier": (),
    "gold_ti_own": (),
    "gold_ti_session": (),
    "gold_ty_window": (),
    "gold_ty_behaviour": (),
    "gold_ty_features": (),
    "gold_ty_profile": (),
    "gold_ty_business": (),
    "gold_ty_subjects": (),
    "gold_ty_owned": (),
    "gold_ty_flows": (),
    "gold_shipped": (),
    "gold_ty_trade": (),
    "gold_invoice_paid": (),
    "gold_ty_over": (),
    "gold_ty_crypto": (),
    "gold_al": (),
    "gold_al_totals": (),
    "gold_al_repeats": (),
    "gold_al_behind": (),
    "gold_in": (),
    "gold_in_totals": (),
    "gold_in_accounts": (),
    "gold_in_alerted": (),
    "gold_se_subjects": (),
    "gold_se_facts": (),
    "gold_se_assets": (),
}
INDEXES = {
    "account_activity": (("account_id", "event_date"), ("_gold_build",)),
    "proof_activity": (("_run_id",),),
    "account_window": (("account_id", "as_of_date"),),
    "customer_window": (("customer_id", "as_of_date"),),
    "payment_transaction": (
        ("transaction_id",),
        ("originator_account_id", "event_date"),
        ("beneficiary_account_id", "event_date"),
        ("reversal_of_transaction_id",),
        ("beneficiary_counterparty_id", "event_date"),
    ),
    "ip_address": (("ip_id",),),
    "country": (("country_code",),),
    "business": (("business_id",),),
    "account_holder": (("account_id",), ("customer_id",)),
    "customer": (("customer_id",), ("address_token",)),
    # session_id: without it SQLite starts the past-day proof's session match from the customers and
    # reads every payment out once for each session (C-092, D-163). Added last, so the others keep their names.
    "digital_session": (("customer_id", "session_date"), ("device_id",), ("session_id",)),
    "kyc_profile": (("customer_id",),),
}


class Median:
    """Stands in for Spark's median: the middle of the values, ignoring empty ones."""

    def __init__(self):
        """Starts with no values."""
        self.values: list[float] = []

    def step(self, value):
        """Takes one value."""
        if value is not None:
            self.values.append(float(value))

    def finalize(self):
        """Output: the median, or nothing when there was no value."""
        return float(statistics.median(self.values)) if self.values else None


def _day(value) -> date:
    """Input: a date or time written as text. Output: the date."""
    return date.fromisoformat(str(value)[:10])


def datediff(end, start):
    """Stands in for Spark's datediff."""
    return None if end is None or start is None else (_day(end) - _day(start)).days


def last_day(value):
    """Stands in for Spark's last_day."""
    if value is None:
        return None
    day = _day(value)
    following = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
    return (following - timedelta(days=1)).isoformat()


def greatest(*values):
    """Stands in for Spark's greatest: empty values are ignored."""
    present = [v for v in values if v is not None]
    return max(present) if present else None


def least(*values):
    """Stands in for Spark's least: empty values are ignored."""
    present = [v for v in values if v is not None]
    return min(present) if present else None


def unix_timestamp(value):
    """Stands in for Spark's unix_timestamp of a UTC time."""
    if value is None:
        return None
    moment = datetime.fromisoformat(str(value))
    return int((moment if moment.tzinfo else moment.replace(tzinfo=UTC)).timestamp())


class GoldSpark(SilverSpark):
    """The part of a Spark session that Bronze, Silver and Gold use."""

    def __init__(self, volumes):
        """Input: the folder that plays /Volumes."""
        super().__init__(volumes)
        for name, arguments, function in (
            ("datediff", 2, datediff),
            ("last_day", 1, last_day),
            ("greatest", -1, greatest),
            ("least", -1, least),
            ("unix_timestamp", 1, unix_timestamp),
        ):
            self.db.create_function(name, arguments, function, deterministic=True)
        self.db.create_aggregate("median", 1, Median)

    def _drop_temporary(self, name: str) -> None:
        """Removes a working view or kept table of that name, whichever exists."""
        kind = self.db.execute("SELECT type FROM sqlite_temp_master WHERE name = ?", (name,)).fetchone()
        if kind:
            self.db.execute(f'DROP {kind[0].upper()} temp."{name}"')

    def _answer(self, statement: str) -> list[dict]:
        """Input: one statement. Output: its rows. Keeps the heavy working views as indexed tables."""
        found = re.fullmatch(r"CREATE OR REPLACE TEMP VIEW (\w+) AS (SELECT .*)", statement, re.DOTALL)
        if not found:
            return super()._answer(statement)
        name, query = found[1], self._translate(found[2])
        self._drop_temporary(name)
        if name not in KEPT:
            self.db.execute(f'CREATE TEMP VIEW "{name}" AS {query}')
            return []
        self.db.execute(f'CREATE TEMP TABLE "{name}" AS {query}')
        columns = KEPT[name] or [r[1] for r in self.db.execute(f'PRAGMA temp.table_info("{name}")')][:2]
        listed = ", ".join(f'"{column}"' for column in columns)
        self.db.execute(f'CREATE INDEX temp."{name} index" ON "{name}" ({listed})')
        return []

    def _insert(self, full: str, statement: str) -> list[dict]:
        """Runs an INSERT, then makes sure the table's look-up indexes exist."""
        answer = super()._insert(full, statement)
        self.index(full)
        return answer

    def index(self, full: str) -> None:
        """Makes sure a table's look-up indexes exist."""
        for number, columns in enumerate(INDEXES.get(full.rsplit(".", 1)[1], ())):
            listed = ", ".join(f'"{column}"' for column in columns)
            self.db.execute(f'CREATE INDEX IF NOT EXISTS "{full} index {number}" ON "{full}" ({listed})')


def save(session: SilverSpark, folder: Path) -> None:
    """Writes the stand-in's tables to a new file in the folder, with what it knows about them."""
    target = folder / f"{SAVED}.db"
    if target.exists():
        raise StandInError(f"{target} already exists")
    with closing(sqlite3.connect(target)) as disk:
        session.db.backup(disk)
    known = {"columns": session.columns, "rules": session.rules, "schemas": sorted(session.schemas)}
    (folder / f"{SAVED}.json").write_text(json.dumps(known), encoding="utf-8")


def restore(session: SilverSpark, folder: Path) -> None:
    """Loads a saved stand-in into a new session. The saved file is only read."""
    source = folder / f"{SAVED}.db"
    if not source.exists():
        raise StandInError(f"{source} is not there")
    with closing(sqlite3.connect(source)) as disk:
        disk.backup(session.db)
    known = json.loads((folder / f"{SAVED}.json").read_text(encoding="utf-8"))
    session.columns = {full: [tuple(c) for c in listed] for full, listed in known["columns"].items()}
    session.rules = known["rules"]
    session.schemas = set(known["schemas"])
    for full in session.columns:
        session.index(full)


def build_silver(data: Path, out: Path) -> tuple[GoldSpark, dict]:
    """Runs Bronze and then Silver in the stand-in on a copy of a dataset. Output: (session, summaries)."""
    from aml_platform.bronze import STEPS as BRONZE_STEPS
    from aml_platform.bronze import job as bronze_job
    from aml_platform.bronze import launch as bronze_launch
    from aml_platform.silver import job as silver_job
    from aml_platform.silver import launch as silver_launch

    volumes = out / "volumes"
    copy_as_volumes(data, volumes)
    session, done = GoldSpark(volumes), {}
    for step in (s for s, facts in BRONZE_STEPS.items() if facts["loads"]):
        summary = bronze_job.main(
            ["--step", step, "--volumes-root", str(volumes), "--code-version", "rehearsal"], spark=session
        )
        done[step] = {**summary, "problems": bronze_launch.problems(step, summary)}
    key = secrets.token_hex(16)  # made up for this rehearsal only, never saved
    arguments = ["--step", "silver", "--volumes-root", str(volumes), "--code-version", "rehearsal"]
    summary = silver_job.main(arguments, spark=session, key=key)
    done["silver"] = {**summary, "problems": silver_launch.problems("silver", summary)}
    return session, done


def rehearse(out: Path, data: Path | None = None, silver: Path | None = None) -> dict:
    """Builds Gold in the stand-in, from a dataset or from a saved Silver. Output: step -> summary."""
    from aml_platform.gold import job, launch

    if out.exists():
        raise StandInError(f"{out} already exists. Choose a new folder.")
    out.mkdir(parents=True)
    if silver:
        session, done = GoldSpark(out / "volumes"), {}
        restore(session, silver)
    else:
        session, done = build_silver(data, out)
        save(session, out)
    summary = job.main(["--step", "gold2", "--code-version", "rehearsal"], spark=session)
    done["gold"] = {**summary, "problems": launch.problems("gold2", summary)}
    (out / "rehearsal.json").write_text(json.dumps(done, indent=1, default=str), encoding="utf-8")
    return done


def main(argv: list[str] | None = None) -> int:
    """Runs the rehearsal. Output: 0 when no step has a problem, else 1."""
    options = argparse.ArgumentParser(prog="python -m aml_platform.gold.local")
    start = options.add_mutually_exclusive_group(required=True)
    start.add_argument("--data", type=Path, help="a dataset made on this computer")
    start.add_argument("--silver", type=Path, help="the folder of an earlier rehearsal with a saved Silver")
    options.add_argument("--out", type=Path, required=True, help="a new folder for the rehearsal")
    args = options.parse_args(argv)
    done = rehearse(args.out, args.data, args.silver)
    for step, summary in done.items():
        sys.stdout.write(f"{step} (stand-in): problems: {summary['problems'] or 'none'}\n")
    return 0 if not any(s["problems"] for s in done.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
