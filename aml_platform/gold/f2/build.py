"""Builds the F2 group 4a tables from one F1 build and writes them beside F1's tables (D-161).

`compute` turns the inputs into plain row dictionaries; `store` writes them; `build` does both under a numbered,
fingerprinted, resumable build, like F1 (D-107): the same inputs and code build nothing twice, changed code or inputs
make a new number, and nothing earlier is overwritten. F1 tables are only read.
"""

import hashlib
from calendar import monthrange
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

from aml_platform.bronze import tables as bronze_tables
from aml_platform.gold import LINEAGE, Places
from aml_platform.gold import schema as f1_schema
from aml_platform.gold.f2 import (
    FEATURE_SET_VERSION,
    MATCHING_RULE,
    baselines,
    flows,
    schema,
    signals,
    source,
)
from aml_platform.gold.f2.baselines import robust_z

BATCH = 100_000
FILES = ("__init__.py", "baselines.py", "build.py", "flows.py", "schema.py", "signals.py", "source.py")


def iso(day: int | None) -> str | None:
    """Output: a day number as an ISO date, or None."""
    return None if day is None else date.fromordinal(day).isoformat()


def stamp(second: int | None) -> str | None:
    """Output: seconds since 1970 as a timestamp text, or None."""
    return None if second is None else datetime.fromtimestamp(second, UTC).strftime("%Y-%m-%d %H:%M:%S")


def dollars(cents: int | None) -> str | None:
    """Output: whole cents as dollars with two decimals, or None."""
    return None if cents is None else f"{cents / 100:.2f}"


def month_ends(activity: source.Activity) -> list[int]:
    """Output: the month ends F1 uses: the last day of each month in which something was recorded, the last one cut at
    the last recorded day (the same rule as F1's gold_month_ends).
    """
    recorded = {e.rec for events in activity.by_account.values() for e in events if e.rec is not None}
    if not recorded:
        return []
    last = max(recorded)
    ends = set()
    for r in recorded:
        d = date.fromordinal(r)
        ends.add(min(date(d.year, d.month, monthrange(d.year, d.month)[1]).toordinal(), last))
    return sorted(ends)


class Inputs:
    """Everything the builder reads, loaded once."""

    def __init__(self, run_sql, places: Places, f1_build: int):
        """Input: a SQL runner, the places (cut places for a past-day proof) and the F1 build to follow."""
        self.activity = source.read_activity(run_sql, places, f1_build)
        self.silver = source.read_silver(run_sql, places)
        self.ownership = source.read_holders(run_sql, places)
        self.account_days = source.read_days(run_sql, places, "account_window", "account_id", f1_build)
        self.customer_days = source.read_days(run_sql, places, "customer_window", "customer_id", f1_build)
        self.links = flows.build_links(self.activity)
        self.payments = flows.read_payments(run_sql, places, {t for link in self.links for t in (link.into, link.out)})


def _row(table: str, **values) -> dict:
    """Output: a row with the F2 version marker, in the table's own column order."""
    names = [c.name for c in schema.table(table).columns]
    return {n: (FEATURE_SET_VERSION if n == "feature_set_version" else values.get(n)) for n in names}


def account_rows(i: Inputs, only_day: int | None) -> list[dict]:
    """Output: the signal_account_daily rows."""
    links, found = signals.Links(i.links), []
    for account, day in i.account_days:
        if only_day is not None and day != only_day:
            continue
        v = signals.account_row(day, account, i.activity, links, i.silver)
        for n in ("in", "out"):
            for w in ("3d", "14d"):
                v[f"{n}_usd_{w}"] = dollars(v.pop(f"{n}_cents_{w}"))
        found.append(_row("signal_account_daily", account_id=account, as_of_date=iso(day), **v))
    return found


def customer_rows(i: Inputs, only_day: int | None) -> list[dict]:
    """Output: the signal_customer_daily rows."""
    links, found = signals.Links(i.links), []
    tokens: dict[str, list[source.Event]] = defaultdict(list)
    for events in i.activity.by_account.values():
        for e in events:
            if e.kind == "CASH_DEPOSIT" and not e.out and e.txn in i.silver.token:
                tokens[i.silver.token[e.txn]].append(e)
    for customer, day in i.customer_days:
        if only_day is not None and day != only_day:
            continue
        v = signals.customer_row(day, customer, i.activity, i.ownership, links, i.silver, tokens)
        found.append(_row("signal_customer_daily", customer_id=customer, as_of_date=iso(day), **v))
    return found


def baseline_rows(i: Inputs, only_day: int | None, ends: set[int] | None = None) -> tuple[list[dict], list[dict]]:
    """Output: (the baseline_metric_daily rows, the baseline_peer_daily rows). Peers are worked out on month ends: the
    ones of the data, or the ones given (a past-day proof is told the month ends of the full build, because data cut
    after a day would make that day its own last one).
    """
    ends = set(month_ends(i.activity)) if ends is None else ends
    metric_rows: list[dict] = []
    by_end: dict[int, dict[str, list[dict]]] = defaultdict(dict)
    for customer, day in i.customer_days:
        if only_day is not None and day != only_day:
            continue
        made = baselines.customer_rows(day, customer, i.activity, i.ownership)
        rows = [_row("baseline_metric_daily", customer_id=customer, as_of_date=iso(day), **m) for m in made]
        metric_rows += rows
        if day in ends:
            by_end[day][customer] = rows
    peer_rows = []
    for day, customers in sorted(by_end.items()):
        chains = {c: baselines.peer_chain(c, day, i.silver) for c in customers}
        group = baselines.assign_peers(chains)
        for metric in schema.METRICS:
            values: dict[str, list[float]] = defaultdict(list)
            for c, rows in customers.items():
                values[group[c]].append(next(r for r in rows if r["metric_code"] == metric)["value_30d"])
            stats = {g: baselines.peer_stats(v) for g, v in values.items()}
            for g, (middle, mad) in sorted(stats.items()):
                peer_rows.append(_row("baseline_peer_daily", peer_group_id=g, as_of_date=iso(day), metric_code=metric,
                                      members=len(values[g]), peer_median=middle, peer_mad=mad))
            for c, rows in customers.items():
                row = next(r for r in rows if r["metric_code"] == metric)
                middle, mad = stats[group[c]]
                row["peer_group_id"], row["peer_z"] = group[c], robust_z(row["value_30d"], middle, mad)
    return metric_rows, peer_rows


def flow_rows(i: Inputs, only_day: int | None) -> tuple[list[dict], list[dict], list[dict]]:
    """Output: (flow_link rows, flow_path rows, flow_path_hop rows)."""
    keep = (lambda d: True) if only_day is None else (lambda d: d == only_day)
    link_list = [
        _row("flow_link", account_id=r["account_id"], as_of_date=iso(r["as_of_day"]), in_transaction_id=r["in_transaction_id"],
             out_transaction_id=r["out_transaction_id"], matched_amount_usd=dollars(r["cents"]), delay_hours=r["delay_hours"],
             out_party_type=r["out_party_type"], out_party_id=r["out_party_id"], matching_rule=MATCHING_RULE)
        for r in flows.link_rows(i.links) if keep(r["as_of_day"])
    ]
    paths, hops = flows.path_rows(i.links, i.payments, i.ownership)
    keep_paths = {p["path_id"] for p in paths if keep(p["as_of_day"])}
    path_list = [
        _row("flow_path", path_id=p["path_id"], as_of_date=iso(p["as_of_day"]), origin_node_type=p["origin_node_type"],
             origin_node_id=p["origin_node_id"], end_node_type=p["end_node_type"], end_node_id=p["end_node_id"], hops=p["hops"],
             start_ts=stamp(p["start_ts"]), end_ts=stamp(p["end_ts"]), total_hours=p["total_hours"],
             start_amount_usd=dollars(p["start_cents"]), end_amount_usd=dollars(p["end_cents"]), retained_share=p["retained_share"],
             distinct_customers=p["distinct_customers"], distinct_accounts=p["distinct_accounts"],
             crosses_border=p["crosses_border"], path_type=p["path_type"], truncated=p["truncated"])
        for p in paths if p["path_id"] in keep_paths
    ]
    hop_list = [
        _row("flow_path_hop", path_id=h["path_id"], hop_index=h["hop_index"], transaction_id=h["transaction_id"],
             from_node_id=h["from_node_id"], to_node_id=h["to_node_id"], amount_usd=dollars(h["cents"]),
             delay_hours_from_previous=h["delay"], event_ts=stamp(h["event_ts"]), recorded_ts=stamp(h["posted"]))
        for h in hops if h["path_id"] in keep_paths
    ]
    return link_list, path_list, hop_list


def compute_each(inputs: Inputs, only_day: int | None = None, ends: set[int] | None = None):
    """Input: loaded inputs, optionally one day and the month ends. Output: (table name, its rows) one table at a time,
    so that a caller that writes each table at once never holds them all (for one day: only that day's rows).
    """
    links, paths, hops = flow_rows(inputs, only_day)
    yield "flow_link", links
    yield "flow_path", paths
    yield "flow_path_hop", hops
    yield "signal_account_daily", account_rows(inputs, only_day)
    yield "signal_customer_daily", customer_rows(inputs, only_day)
    metrics, peers = baseline_rows(inputs, only_day, ends)
    yield "baseline_metric_daily", metrics
    yield "baseline_peer_daily", peers


def compute(inputs: Inputs, only_day: int | None = None, ends: set[int] | None = None) -> dict[str, list[dict]]:
    """Output: table name -> its rows, all at once (see compute_each)."""
    return dict(compute_each(inputs, only_day, ends))


def code_fingerprint(folder: Path | None = None) -> str:
    """Output: a short code naming the code that works out F2's values, whatever the line endings."""
    folder = folder or Path(__file__).parent
    digest = hashlib.sha256()
    for name in FILES:
        digest.update(name.encode() + (folder / name).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def provision(run_sql, places: Places) -> dict:
    """Makes sure the F2 tables, its build log and its catalog exist; existing ones are never changed. Output: counts."""
    run_sql(f"CREATE SCHEMA IF NOT EXISTS {places.catalog}.{places.gold}")
    wanted = [(places.table(t.name), schema.description(t.name)) for t in schema.tables()]
    wanted.append((places.table(schema.LOG_NAME), (list(schema.LOG_COLUMNS), list(schema.LOG_CHECKS), True)))
    wanted.append((places.table(schema.SCRATCH_NAME), f1_schema.description(f1_schema.proof_table().name)))
    wanted.append((places.table(schema.CATALOG_NAME), (_catalog_description(), [], False)))
    present = {row.get("tableName") for row in run_sql(f"SHOW TABLES IN {places.catalog}.{places.gold}")}
    created = [full for full, description in wanted if bronze_tables.ensure(run_sql, full, description, present)]
    return {"tables": len(wanted), "created": len(created)}


def store(spark, run_sql, places: Places, table: str, rows: list[dict], build: int, run_id: str, now: str) -> int:
    """Writes rows to one F2 table in batches, marked with build, run and time. Output: how many rows."""
    columns = schema.description(table)[0]
    lineage = {"_gold_build": build, "_run_id": run_id, "_built_at": now}
    for start in range(0, len(rows), BATCH):
        batch = [{**{k: _text(v) for k, v in row.items()}, **lineage} for row in rows[start : start + BATCH]]
        bronze_tables.append(spark, run_sql, places.table(table), columns, batch)
    return len(rows)


def _text(value):
    """Output: a value as the text the loader converts back to its column type."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def count(run_sql, places: Places, table: str, build: int) -> int:
    """Output: the rows one F2 table holds for one build."""
    return int(run_sql(f"SELECT count(*) AS n FROM {places.table(table)} WHERE `_gold_build` = {int(build)}")[0]["n"])


def choose_build(run_sql, places: Places, fingerprint: str) -> tuple[int, str]:
    """Output: (build number, 'done', 'resume' or 'new') for these inputs and this code."""
    rows = run_sql(f"SELECT `build`, `fingerprint`, `status` FROM {places.table(schema.LOG_NAME)}")
    mine = [r for r in rows if r["fingerprint"] == fingerprint]
    done = [int(r["build"]) for r in mine if r["status"] == "SUCCEEDED"]
    if done:
        return max(done), "done"
    if mine:
        return max(int(r["build"]) for r in mine), "resume"
    return max((int(r["build"]) for r in rows), default=0) + 1, "new"


def _log(spark, run_sql, places: Places, build: int, f1_build: int, fingerprint: str, status: str, now: str) -> None:
    """Adds one line to the F2 build log."""
    row = {"build": build, "f1_build": f1_build, "fingerprint": fingerprint, "feature_set_version": FEATURE_SET_VERSION,
           "status": status, "at": now}
    bronze_tables.append(spark, run_sql, places.table(schema.LOG_NAME), list(schema.LOG_COLUMNS), [row])


def build(spark, run_sql, places: Places, f1_build: int, run_id: str, now: str, say=lambda message: None) -> dict:
    """Input: a session, a SQL runner, the places, the F1 build to follow, a run id and a time. Output: what it did."""
    provision(run_sql, places)
    f1 = run_sql(f"SELECT `fingerprint` FROM {places.table('build_log')} WHERE `build` = {int(f1_build)} AND `status` = 'SUCCEEDED'")
    if not f1:
        raise ValueError(f"F1 build {f1_build} has not succeeded; F2 follows only a finished build")
    fingerprint = f"{f1[0]['fingerprint']}-{code_fingerprint()}"
    number, kind = choose_build(run_sql, places, fingerprint)
    filled, skipped = [], []
    if kind == "new":
        _log(spark, run_sql, places, number, f1_build, fingerprint, "STARTED", now)
    if kind != "done":
        for table, rows in compute_each(Inputs(run_sql, places, f1_build)):
            if count(run_sql, places, table, number):
                skipped.append(table)
                continue
            store(spark, run_sql, places, table, rows, number, run_id, now)
            filled.append(table)
            say(f"gold f2 {table}: {len(rows)} rows for build {number}")
            del rows
        catalog = [{**r, "_gold_build": number, "_run_id": run_id, "_built_at": now} for r in schema.catalog_rows()]
        if not count(run_sql, places, schema.CATALOG_NAME, number):
            bronze_tables.append(spark, run_sql, places.table(schema.CATALOG_NAME), _catalog_description(), catalog)
        _log(spark, run_sql, places, number, f1_build, fingerprint, "SUCCEEDED", now)
    rows = {t.name: count(run_sql, places, t.name, number) for t in schema.tables()}
    return {"build": number, "f1_build": f1_build, "kind": kind, "fingerprint": fingerprint, "filled": filled,
            "kept_from_earlier_attempt": skipped, "rows": rows}


def _catalog_description() -> list[tuple[str, str, bool]]:
    """Output: the F2 catalog table's columns, with the lineage columns."""
    return [*((c.name, c.kind, c.nullable) for c in schema.catalog_columns()), *LINEAGE]
