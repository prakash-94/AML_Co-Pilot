"""Builds one numbered version of Gold from Silver.

A build is tied to the exact Silver it read (a fingerprint of the rows and load times) and to the
exact code that works out the values. Building the same Silver with the same code again adds
nothing. A build that stopped part way is finished under the same number, table by table; each
table is filled by one statement. Changed Silver or changed code makes a new number: earlier
versions stay, and nothing is overwritten (D-107).
"""

import hashlib
import json
from pathlib import Path

from aml_platform.bronze import tables as bronze_tables
from aml_platform.gold import (
    FEATURE_SET_VERSION,
    LINEAGE_NAMES,
    SILVER_READ,
    Places,
    activity,
    analytics,
    features,
    indicators,
    network,
    profiles,
    schema,
    sensitive,
    tables,
)

# table -> the function giving (views, final view) for it. The catalog is written from definitions.
STEPS = (
    ("account_activity", lambda places, build: activity.views(places)),
    ("network_edge_daily", lambda places, build: network.views(places)),
    ("account_window", features.account_window_views),
    ("account_features_daily", features.account_features_views),
    ("account_behaviour_daily", features.account_behaviour_views),
    ("customer_window", features.customer_window_views),
    ("customer_features_daily", features.customer_features_views),
    ("customer_behaviour_daily", features.customer_behaviour_views),
    # stage 5B: each reads only tables above it in this list, and Silver
    ("transaction_indicator", indicators.transaction_indicator_views),
    ("account_profile", profiles.account_profile_views),
    ("customer_profile", profiles.customer_profile_views),
    ("counterparty_profile", profiles.counterparty_profile_views),
    ("business_profile", profiles.business_profile_views),
    ("typology_indicator", indicators.typology_indicator_views),
    ("alert_analytics", analytics.alert_analytics_views),
    ("investigation_analytics", analytics.investigation_analytics_views),
    ("customer_sensitive_profile", sensitive.customer_sensitive_views),
)
CATALOG = "feature_catalog"
# The files whose contents decide the values Gold holds.
DEFINING = (
    "__init__.py",
    "activity.py",
    "analytics.py",
    "features.py",
    "indicators.py",
    "load.py",
    "network.py",
    "profiles.py",
    "schema.py",
    "sensitive.py",
    "spec.py",
    "windows.py",
)


def code_fingerprint(folder: Path | None = None) -> str:
    """Output: a short code naming the code that works out Gold's values, whatever the line endings.

    Without it a corrected calculation would leave an earlier, wrong build standing as "done".
    """
    folder = folder or Path(__file__).parent
    digest = hashlib.sha256()
    for name in DEFINING:
        digest.update(name.encode() + (folder / name).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def input_fingerprint(run_sql, places: Places) -> str:
    """Output: a short code naming the Silver data a build reads (rows and latest load per table)."""
    asked = " UNION ALL ".join(
        f"SELECT '{name}' AS name, count(*) AS n, max(`_loaded_at`) AS latest FROM {places.silver_table(name)}"
        for name in SILVER_READ
    )
    facts = sorted((r["name"], int(r["n"]), str(r["latest"])) for r in run_sql(asked))
    return hashlib.sha256(json.dumps(facts).encode()).hexdigest()[:16]


def choose_build(run_sql, places: Places, fingerprint: str) -> tuple[int, str]:
    """Output: (build number, 'done', 'resume' or 'new') for this Silver data and these definitions."""
    rows = run_sql(f"SELECT `build`, `fingerprint`, `feature_set_version`, `status` FROM {places.table('build_log')}")
    mine = [r for r in rows if r["fingerprint"] == fingerprint and r["feature_set_version"] == FEATURE_SET_VERSION]
    done = [int(r["build"]) for r in mine if r["status"] == "SUCCEEDED"]
    if done:
        return max(done), "done"
    if mine:
        return max(int(r["build"]) for r in mine), "resume"
    return max((int(r["build"]) for r in rows), default=0) + 1, "new"


def _log(spark, run_sql, places: Places, build: int, fingerprint: str, status: str, now: str) -> None:
    """Adds one line to the build log."""
    row = {
        "build": build,
        "fingerprint": fingerprint,
        "feature_set_version": FEATURE_SET_VERSION,
        "status": status,
        "at": now,
    }
    bronze_tables.append(spark, run_sql, places.table("build_log"), list(tables.BUILD_LOG), [row])


def count(run_sql, places: Places, table: str, build: int) -> int:
    """Output: the rows one table holds for one build."""
    return int(run_sql(f"SELECT count(*) AS n FROM {places.table(table)} WHERE `_gold_build` = {int(build)}")[0]["n"])


def insert_sql(places: Places, table: str, view: str, build: int, run_id: str, now: str) -> str:
    """Output: the one statement filling a table with a view's rows, marked with build, run and time."""
    names = [c.name for c in schema.table(table).columns]
    listed = ", ".join(f"`{n}`" for n in [*names, *LINEAGE_NAMES])
    chosen = ", ".join(
        [*(f"`{n}`" for n in names), str(int(build)), f"'{run_id}'", f"try_cast('{now}' AS TIMESTAMP)"]
    )
    return f"INSERT INTO {places.table(table)} ({listed}) SELECT {chosen} FROM {view}"


def fill(run_sql, places: Places, table: str, make, build: int, run_id: str, now: str) -> None:
    """Defines a table's views and fills it with this build's rows."""
    steps, final = make(places, build)
    for name, query in steps:
        run_sql(f"CREATE OR REPLACE TEMP VIEW {name} AS {query}")
    run_sql(insert_sql(places, table, final, build, run_id, now))


def fill_catalog(spark, run_sql, places: Places, build: int, run_id: str, now: str) -> None:
    """Writes the description of every Gold column for this build."""
    lineage = {"_gold_build": build, "_run_id": run_id, "_built_at": now}
    rows = [{**row, **lineage} for row in schema.catalog_rows()]
    columns = schema.description(CATALOG)[0]
    bronze_tables.append(spark, run_sql, places.table(CATALOG), columns, rows)


def build(spark, run_sql, places: Places, run_id: str, now: str, say=lambda message: None) -> dict:
    """Input: a session, a SQL runner, the places, the run id and time. Output: what the build did."""
    fingerprint = f"{input_fingerprint(run_sql, places)}-{code_fingerprint()}"
    number, kind = choose_build(run_sql, places, fingerprint)
    filled, skipped = [], []
    if kind == "new":
        _log(spark, run_sql, places, number, fingerprint, "STARTED", now)
    if kind != "done":
        for table, make in (*STEPS, (CATALOG, None)):
            if count(run_sql, places, table, number):
                skipped.append(table)  # filled by the earlier, stopped attempt of this build
                continue
            if make is None:
                fill_catalog(spark, run_sql, places, number, run_id, now)
            else:
                fill(run_sql, places, table, make, number, run_id, now)
            filled.append(table)
            say(f"gold {table}: filled for build {number}")
        _log(spark, run_sql, places, number, fingerprint, "SUCCEEDED", now)
    rows = {table: count(run_sql, places, table, number) for table in [t.name for t in schema.tables()]}
    return {
        "build": number,
        "kind": kind,
        "fingerprint": fingerprint,
        "filled": filled,
        "kept_from_earlier_attempt": skipped,
        "rows": rows,
    }
