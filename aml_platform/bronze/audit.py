"""The audit trail: one line per thing that happened, each carrying the fingerprint of the one before.

Changing or reordering a line, or removing one from the middle, breaks the chain, which verify()
finds. It does NOT find lines removed from the END, and it cannot stop someone who rewrites the
whole table. The append-only table setting is what refuses removals; whoever may change that setting
can get round it.
Details never hold personal data or secrets.
"""

import hashlib
import json
import uuid
from datetime import UTC, datetime

from aml_platform.bronze import Places, tables

STREAM = "bronze_ingestion"
ACTOR, ACTOR_TYPE = "bronze_loader", "SERVICE"  # never a person's name or e-mail address
# The design requires every event to name the one before it; the first names this fixed value.
START = "0" * 64


def now() -> str:
    """Output: the current UTC time as the platform writes it."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _as_text(value) -> str:
    """Input: a time read back from a table. Output: it in the same text form it was written in."""
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(value, datetime) else str(value)


def fingerprint(event: dict) -> str:
    """Input: an event without its own fingerprint. Output: the fingerprint it must carry."""
    facts = [
        event["stream_id"],
        int(event["sequence_number"]),
        event["event_type"],
        event["actor_id"],
        event["actor_type"],
        _as_text(event["occurred_at"]),
        event["details_json"],
        event["previous_hash"],
    ]
    return hashlib.sha256(json.dumps(facts).encode()).hexdigest()


def append(
    spark,
    run_sql,
    places: Places,
    events: list[tuple[str, dict]],
    stream: str = STREAM,
    actor: str = ACTOR,
) -> None:
    """Input: (event type, details) pairs, and optionally another chain and actor (Silver has its own).

    Adds the events to the end of that chain.
    """
    if not events:
        return
    last = run_sql(
        f"SELECT sequence_number, event_hash FROM {places.events} "
        f"WHERE stream_id = '{stream}' ORDER BY sequence_number DESC LIMIT 1"
    )
    number = int(last[0]["sequence_number"]) if last else 0
    previous = last[0]["event_hash"] if last else START
    rows = []
    for kind, details in events:
        number += 1
        row = {
            "event_id": "EVT_" + uuid.uuid4().hex[:16].upper(),
            "stream_id": stream,
            "sequence_number": number,
            "event_type": kind,
            "actor_id": actor,
            "actor_type": ACTOR_TYPE,
            "occurred_at": now(),
            "details_json": json.dumps(details, sort_keys=True),
            "previous_hash": previous,
        }
        row["event_hash"] = previous = fingerprint(row)
        rows.append(row)
    tables.record(spark, run_sql, places, "platform_event", rows)


def verify(run_sql, places: Places, stream: str = STREAM) -> tuple[int, int]:
    """Output: (events checked, events that break the chain) in one chain."""
    rows = run_sql(
        f"SELECT * FROM {places.events} WHERE stream_id = '{stream}' ORDER BY sequence_number"
    )
    broken, previous = 0, START
    for position, row in enumerate(rows, 1):
        good = (
            int(row["sequence_number"]) == position
            and row["previous_hash"] == previous
            and row["event_hash"] == fingerprint(row)
        )
        broken += not good
        previous = row["event_hash"]
    return len(rows), broken
