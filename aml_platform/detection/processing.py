"""Processing state for incremental daily runs and late data (D-142).

The state is small and append-only: one row when a run starts and one when it ends. The watermark is
the last recorded day that a SUCCEEDED run processed; a failed or unfinished run never moves it.
Everything else (features, baselines, edges, clusters) can be rebuilt from the data and is not state.

A payment is late when the bank recorded it more than a day after it happened. Late data inside the
horizon is re-evaluated; older data is a backfill and is flagged, never dropped (D-006).
"""

from datetime import date

from aml_platform.detection import batch, record
from aml_platform.gold import Places
from aml_platform.migrations.versions import M002

PIPELINE = "detection_daily"
LATE_AFTER_DAYS = 1  # recorded more than this many days after it happened
HORIZON_DAYS = 30  # proposed; to be set from measurement before the freeze
STATE = M002.tables["processing_state"][0]
RANK = {"STARTED": 0, "SUCCEEDED": 1, "FAILED": 1, "ROLLED_BACK": 2}


def _rows(run_sql, places: Places, pipeline: str) -> list[dict]:
    """Output: every state row of one pipeline."""
    return run_sql(f"SELECT * FROM {places.table('processing_state')} WHERE `pipeline_name` = '{pipeline}'")


def current(run_sql, places: Places, pipeline: str = PIPELINE) -> dict[str, dict]:
    """Output: run id -> its latest state row (a run that never ended is still STARTED)."""
    latest: dict[str, dict] = {}
    for row in sorted(_rows(run_sql, places, pipeline), key=lambda r: (RANK[r["status"]], str(r["finished_at"] or r["started_at"]))):
        latest[row["run_id"]] = row
    return latest


def watermark(run_sql, places: Places, pipeline: str = PIPELINE) -> date | None:
    """Output: the last recorded day fully processed, or None when no run has succeeded."""
    done = [str(r["watermark_recorded_date"])[:10] for r in current(run_sql, places, pipeline).values() if r["status"] == "SUCCEEDED"]
    return date.fromisoformat(max(done)) if done else None


def already_done(run_sql, places: Places, input_fingerprint: str, code_version: str, pipeline: str = PIPELINE) -> bool:
    """Output: whether a run with this exact input and code has already succeeded (so repeating it adds nothing)."""
    return any(
        r["status"] == "SUCCEEDED" and r["input_fingerprint"] == input_fingerprint and r["code_version"] == code_version
        for r in current(run_sql, places, pipeline).values()
    )


def _append(spark, run_sql, places: Places, **row) -> None:
    """Appends one state row."""
    record.append(spark, run_sql, places.table("processing_state"), STATE, [row])


def start(spark, run_sql, places: Places, run_id: str, target: date, code_version: str, feature_set_version: str,
          input_fingerprint: str, now: str, pipeline: str = PIPELINE) -> None:
    """Records that a run began and what it aims at (the recorded day it will have processed)."""
    _append(spark, run_sql, places, pipeline_name=pipeline, run_id=run_id, watermark_recorded_date=target, status="STARTED",
            code_version=code_version, feature_set_version=feature_set_version, input_fingerprint=input_fingerprint,
            rows_in=0, rows_out=0, seconds=0.0, started_at=now, finished_at=None)


def finish(spark, run_sql, places: Places, run_id: str, ok: bool, rows_in: int, rows_out: int, seconds: float, now: str,
           pipeline: str = PIPELINE) -> None:
    """Records how a started run ended. Only a run that ended with ok=True moves the watermark."""
    began = current(run_sql, places, pipeline).get(run_id)
    if began is None:
        raise KeyError(f"run {run_id} was never started")
    _append(spark, run_sql, places, pipeline_name=pipeline, run_id=run_id, watermark_recorded_date=began["watermark_recorded_date"],
            status="SUCCEEDED" if ok else "FAILED", code_version=began["code_version"],
            feature_set_version=began["feature_set_version"], input_fingerprint=began["input_fingerprint"],
            rows_in=rows_in, rows_out=rows_out, seconds=seconds, started_at=began["started_at"], finished_at=now)


def classify(lag_days: int, horizon: int = HORIZON_DAYS) -> str:
    """Input: days between the event and its recording. Output: ON_TIME, LATE (re-evaluate) or BACKFILL."""
    if lag_days <= LATE_AFTER_DAYS:
        return "ON_TIME"
    return "LATE" if lag_days <= horizon else "BACKFILL"


def find_late(run_sql, places: Places, build: int, after: date, horizon: int = HORIZON_DAYS) -> list[dict]:
    """Input: a Gold build and the watermark. Output: the payments recorded after it that were late, each
    with its lag and whether it is LATE or a BACKFILL, oldest recording first.
    """
    found = {}
    for r in batch.gold(run_sql, places, "account_activity", build, "`transaction_id`, `event_date`, `recorded_date`, `account_id`"):
        if r["recorded_date"] is None:
            continue
        recorded, happened = batch.day_of(r["recorded_date"]), batch.day_of(r["event_date"])
        lag = (recorded - happened).days
        if recorded > after and lag > LATE_AFTER_DAYS:
            one = found.setdefault(r["transaction_id"], {"transaction_id": r["transaction_id"], "event_date": happened,
                                                         "recorded_date": recorded, "lag_days": lag, "accounts": set()})
            one["accounts"].add(r["account_id"])
    rows = sorted(found.values(), key=lambda r: (r["recorded_date"], r["transaction_id"]))
    return [{**r, "accounts": sorted(r["accounts"]), "kind": classify(r["lag_days"], horizon)} for r in rows]
