"""Builds the F2 group 4a tables from one F1 build and writes them beside F1's tables (D-161).

`compute` turns the inputs into plain row dictionaries; `store` writes them; `build` does both under a numbered,
fingerprinted, resumable build, like F1 (D-107): the same inputs and code build nothing twice, changed code or inputs
make a new number, and nothing earlier is overwritten. F1 tables are only read.

A build is marked SUCCEEDED only when every table, read back, holds exactly the rows computed for
it. An unfinished build whose stored rows differ is left as it is and a new number is built instead.
"""

import hashlib
import json
import re
from calendar import monthrange
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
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
# Which build, run and time wrote a row: not part of its content.
LINEAGE_COLUMNS = frozenset(name for name, _, _ in LINEAGE)
MONTH = re.compile(r"\d{4}-\d{2}")
# Day, space or T, time, any number of fraction digits, then nothing, Z or an offset.
TIMESTAMP = re.compile(
    r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:?\d{2})?", re.ASCII
)


class StoredContentError(RuntimeError):
    """A table's stored rows are not the rows computed for it, so its build must not succeed."""


class EarlierRowsDiffer(StoredContentError):
    """The rows an earlier, unfinished attempt left in a table are not the rows computed now."""


class UnreadableValue(StoredContentError):
    """A value that cannot be read safely as its column type, so it is never taken as equal."""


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


def _utc(text: str) -> str:
    """Input: a timestamp as text. Output: it as `YYYY-MM-DD HH:MM:SS` in UTC, followed by its
    fraction of a second without closing zeros (nothing when the fraction is zero). A time with no
    offset is UTC already: that is how F2 writes its times.
    Raises UnreadableValue for anything else.

    The fraction is kept as digits, because Python's own reader drops those past the sixth.
    """
    found = TIMESTAMP.fullmatch(text)
    if not found:
        raise UnreadableValue(f"not a timestamp: {text!r}")
    day, clock, fraction, zone = found.groups()
    try:
        moment = datetime.fromisoformat(f"{day} {clock}")
        if zone and zone != "Z":
            hours, minutes = int(zone[1:3]), int(zone[-2:])
            if hours > 23 or minutes > 59:
                raise ValueError("no such offset")
            offset = timedelta(hours=hours, minutes=minutes)
            moment = moment - offset if zone[0] == "+" else moment + offset
    except (ValueError, OverflowError) as error:
        raise UnreadableValue(f"not a timestamp: {text!r}") from error
    fraction = (fraction or "").rstrip("0")
    return moment.isoformat(sep=" ") + (f".{fraction}" if fraction else "")


def _canonical(value, kind: str):
    """Input: a value and its column type. Output: the one form it has in a digest, whether it was
    computed here or read back from a table. A number or flag that cannot be read as its type is
    kept as text, so that it shows as a difference. A timestamp that cannot be read raises
    UnreadableValue.

    Missing stays missing (never the same as empty text). INT is a whole number. DECIMAL is rounded
    half up to the column's places, as the stored column is. DOUBLE is the shortest text that gives
    the same number back, with -0.0 as 0.0. BOOLEAN is true or false however it was written.
    TIMESTAMP is the instant in UTC (see `_utc`). DATE and STRING are the text itself.
    """
    if value is None:
        return None
    text = str(value)
    if kind == "BOOLEAN":
        return {"true": True, "1": True, "false": False, "0": False}.get(text.lower(), text)
    if kind == "TIMESTAMP":
        return _utc(text)
    try:
        if kind in ("INT", "BIGINT"):
            number = Decimal(text)
            return int(number) if number == number.to_integral_value() else text
        if kind.startswith("DECIMAL"):
            unit = Decimal(1).scaleb(-int(kind.rstrip(")").split(",")[1]))
            return f"{Decimal(text).quantize(unit, rounding=ROUND_HALF_UP):f}"
        if kind == "DOUBLE":
            return repr(float(text) + 0.0)
    except (InvalidOperation, ValueError, OverflowError):
        return text
    return text


def _row_hash(row: dict, columns: list[tuple[str, str]]) -> bytes:
    """Output: the SHA-256 of one row: its canonical values as a JSON list, in the table's column
    order.
    """
    values = [_canonical(row[name], kind) for name, kind in columns]
    return hashlib.sha256(
        json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).digest()


def _digest_of(hashes: list[bytes]) -> tuple[str, int]:
    """Input: row hashes. Output: (SHA-256 over the sorted hashes, how many). Sorting makes the
    order of the rows irrelevant; every copy of a repeated row keeps its place, so duplicates
    change the result.
    """
    return hashlib.sha256(b"".join(sorted(hashes))).hexdigest(), len(hashes)


def content_digest(rows: list[dict], columns: list[tuple[str, str]]) -> tuple[str, int]:
    """Input: rows and (column, type) pairs. Output: (digest of their content, number of rows)."""
    return _digest_of([_row_hash(row, columns) for row in rows])


def stored_digest(
    run_sql, places: Places, table: str, columns: list[tuple[str, str]], number: int
) -> tuple[str, int]:
    """Output: the digest of what one table holds for one build, read back. A table with a day
    column is read a month at a time, so that a large one is never held as rows all at once.
    """
    listed = ", ".join(f"`{name}`" for name, _ in columns)
    mine = f"FROM {places.table(table)} WHERE `_gold_build` = {int(number)}"
    parts = [""]
    if any(name == "as_of_date" for name, _ in columns):
        months = [
            r["m"] for r in run_sql(f"SELECT DISTINCT substr(`as_of_date`, 1, 7) AS m {mine}")
        ]
        # A stored day that is not a date goes into no command: the table is then read whole.
        if all(m is None or MONTH.fullmatch(str(m)) for m in months):
            parts = [
                " AND `as_of_date` IS NULL"
                if m is None
                else f" AND substr(`as_of_date`, 1, 7) = '{m}'"
                for m in months
            ]
    hashes: list[bytes] = []
    for part in parts:
        hashes += [_row_hash(row, columns) for row in run_sql(f"SELECT {listed} {mine}{part}")]
    return _digest_of(hashes)


def _stored_as_computed(
    run_sql,
    places: Places,
    table: str,
    columns: list[tuple[str, str]],
    rows: list[dict],
    number: int,
    write,
) -> bool:
    """Makes sure a table holds exactly these rows for a build: writes them when it holds none, then
    reads back and compares. `rows` is emptied once they are written and hashed, to free memory.
    Output: True when written now.

    Raises EarlierRowsDiffer when rows were there before and differ, StoredContentError when the
    rows just written do not read back as computed. A stored value that cannot be read counts as
    differing; a computed one raises UnreadableValue before anything is written.
    """
    expected = content_digest(rows, columns)
    held = count(run_sql, places, table, number)
    if not held:
        write()
    rows.clear()
    found, reason = None, ""
    try:
        found = stored_digest(run_sql, places, table, columns, number)
    except UnreadableValue as unread:
        reason = f" ({unread})"
    if found != expected:
        kind = EarlierRowsDiffer if held else StoredContentError
        raise kind(
            f"{table}: build {number} does not hold the {expected[1]} rows computed for it{reason}"
        )
    return not held


def _fill(
    spark, run_sql, places: Places, inputs: Inputs, number: int, run_id: str, now: str, say
) -> tuple[list[str], list[str]]:
    """Completes and verifies every F2 table and the catalog for one build number. Output: (tables
    written now, tables found already whole). Raises StoredContentError.
    """
    filled, kept = [], []
    for table, rows in compute_each(inputs):
        total = len(rows)
        columns = [
            (n, kind) for n, kind, _ in schema.description(table)[0] if n not in LINEAGE_COLUMNS
        ]

        def write(table=table, rows=rows):
            """Writes the computed rows of this table."""
            store(spark, run_sql, places, table, rows, number, run_id, now)

        if _stored_as_computed(run_sql, places, table, columns, rows, number, write):
            filled.append(table)
            say(f"gold f2 {table}: {total} rows for build {number}")
        else:
            kept.append(table)
    catalog = [
        {**r, "_gold_build": number, "_run_id": run_id, "_built_at": now}
        for r in schema.catalog_rows()
    ]
    columns = [(c.name, c.kind) for c in schema.catalog_columns()]

    def write_catalog(rows=tuple(catalog)):
        """Writes the catalog rows of this build."""
        bronze_tables.append(
            spark, run_sql, places.table(schema.CATALOG_NAME), _catalog_description(), list(rows)
        )

    _stored_as_computed(
        run_sql, places, schema.CATALOG_NAME, columns, catalog, number, write_catalog
    )
    return filled, kept


def _next_number(run_sql, places: Places) -> int:
    """Output: the build number after every one the log holds."""
    rows = run_sql(f"SELECT max(`build`) AS b FROM {places.table(schema.LOG_NAME)}")
    return int(rows[0]["b"] or 0) + 1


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


def build(
    spark, run_sql, places: Places, f1_build: int, run_id: str, now: str, say=lambda message: None
) -> dict:
    """Input: a session, a SQL runner, the places, the F1 build to follow, a run id and a time.
    Output: what it did.

    A new or unfinished build is marked SUCCEEDED only after every table reads back as computed. An
    unfinished build whose stored rows differ is left untouched and, once, a new number is built.
    Raises ValueError when the F1 build has not succeeded, StoredContentError when rows written now
    do not read back as computed. A build already marked SUCCEEDED is returned as it is and not
    compared again.
    """
    provision(run_sql, places)
    f1 = run_sql(
        f"SELECT `fingerprint` FROM {places.table('build_log')} "
        f"WHERE `build` = {int(f1_build)} AND `status` = 'SUCCEEDED'"
    )
    if not f1:
        raise ValueError(f"F1 build {f1_build} has not succeeded; F2 follows only a finished build")
    fingerprint = f"{f1[0]['fingerprint']}-{code_fingerprint()}"
    number, kind = choose_build(run_sql, places, fingerprint)
    filled, kept, abandoned = [], [], None
    if kind == "new":
        _log(spark, run_sql, places, number, f1_build, fingerprint, "STARTED", now)
    if kind != "done":
        inputs = Inputs(run_sql, places, f1_build)
        try:
            filled, kept = _fill(spark, run_sql, places, inputs, number, run_id, now, say)
        except EarlierRowsDiffer as differs:
            # Its rows stay where they are (D-107). It is never marked as succeeded, so no
            # reader takes it.
            abandoned, number, kind = number, _next_number(run_sql, places), "new"
            say(f"gold f2: build {abandoned} is left unfinished ({differs}); building {number}")
            _log(spark, run_sql, places, number, f1_build, fingerprint, "STARTED", now)
            filled, kept = _fill(spark, run_sql, places, inputs, number, run_id, now, say)
        _log(spark, run_sql, places, number, f1_build, fingerprint, "SUCCEEDED", now)
    rows = {t.name: count(run_sql, places, t.name, number) for t in schema.tables()}
    return {
        "build": number,
        "f1_build": f1_build,
        "kind": kind,
        "fingerprint": fingerprint,
        "filled": filled,
        "kept_from_earlier_attempt": kept,
        "abandoned_build": abandoned,
        "rows": rows,
    }


def _catalog_description() -> list[tuple[str, str, bool]]:
    """Output: the F2 catalog table's columns, with the lineage columns."""
    return [*((c.name, c.kind, c.nullable) for c in schema.catalog_columns()), *LINEAGE]
