"""Name screening: the one step of detection that reads names (D-122).

It compares the names of customers (a person's name, or the name of a customer's company) with the
names on the made-up restricted-party list and saves only record ids, a closeness score and the kind
of match into `screening_match`. No name is ever saved or returned, and no other module of detection
may read one: a test enforces both. It works only against the list in the data; it says nothing
about any real sanctions list.

Closeness is Jaro-Winkler similarity on names cleaned up (case, accents, punctuation and company
endings removed), also tried with the words put in order, so "Smith John" meets "John Smith".
"""

import unicodedata
from collections import defaultdict
from datetime import date

from aml_platform.bronze import audit
from aml_platform.bronze import tables as bronze_tables
from aml_platform.detection import (
    ACTOR,
    CONFIRMED_MATCH,
    POSSIBLE_MATCH,
    RUN_PREFIX,
    STREAM,
    record,
)
from aml_platform.gold import Places

ENDINGS = {"LTD", "LLC", "INC", "CO", "CORP", "GMBH", "SA", "PLC", "LIMITED", "COMPANY", "CORPORATION", "AG", "BV"}
SOURCE = "screening"  # the name of its pipeline_run record
MATCH_KINDS = ("EXACT", "REORDERED", "SIMILAR")


def clean(name: str) -> str:
    """Input: a name. Output: it in capitals without accents, punctuation or company endings."""
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    words = "".join(c if c.isalnum() else " " for c in plain.upper()).split()
    kept = [w for w in words if w not in ENDINGS]
    return " ".join(kept or words)


def jaro(a: str, b: str) -> float:
    """Input: two strings. Output: their Jaro similarity from 0 to 1."""
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    reach = max(len(a), len(b)) // 2 - 1
    flagged_a, flagged_b = [False] * len(a), [False] * len(b)
    matches = 0
    for i, ch in enumerate(a):
        for j in range(max(0, i - reach), min(len(b), i + reach + 1)):
            if not flagged_b[j] and b[j] == ch:
                flagged_a[i] = flagged_b[j] = True
                matches += 1
                break
    if not matches:
        return 0.0
    swaps, j = 0, 0
    for i, ch in enumerate(a):
        if flagged_a[i]:
            while not flagged_b[j]:
                j += 1
            swaps += ch != b[j]
            j += 1
    return (matches / len(a) + matches / len(b) + (matches - swaps / 2) / matches) / 3


def jaro_winkler(a: str, b: str) -> float:
    """Input: two strings. Output: Jaro similarity raised for a shared start (up to 4 letters)."""
    base = jaro(a, b)
    shared = 0
    for x, y in zip(a[:4], b[:4]):
        if x != y:
            break
        shared += 1
    return base + shared * 0.1 * (1 - base)


def closeness(name: str, listed: str) -> tuple[float, str]:
    """Input: two names, already cleaned. Output: (closeness from 0 to 1, the kind of match)."""
    if name == listed:
        return 1.0, "EXACT"
    ordered_name, ordered_listed = " ".join(sorted(name.split())), " ".join(sorted(listed.split()))
    if ordered_name == ordered_listed:
        return 0.99, "REORDERED"
    return max(jaro_winkler(name, listed), jaro_winkler(ordered_name, ordered_listed)), "SIMILAR"


def match(names: dict[str, str], entries: dict[str, str]) -> list[tuple[str, str, float, str]]:
    """Input: subject id -> name and list entry id -> listed name (both already cleaned).

    Output: (subject, entry, closeness, kind) for every pair at least as close as POSSIBLE_MATCH,
    in a fixed order. A pair is looked at only when the names share a first letter of some word, which
    keeps the work small without losing the ordered-words case.
    """
    by_letter: dict[str, list[str]] = defaultdict(list)
    for entry, listed in sorted(entries.items()):
        for letter in {w[0] for w in listed.split()}:
            by_letter[letter].append(entry)
    found = []
    for subject, name in sorted(names.items()):
        tried: set[str] = set()
        for letter in {w[0] for w in name.split()}:
            for entry in by_letter.get(letter, ()):
                if entry in tried:
                    continue
                tried.add(entry)
                score, kind = closeness(name, entries[entry])
                if score >= POSSIBLE_MATCH:
                    found.append((subject, entry, round(score, 4), kind))
    return found


def tables_of(places: Places) -> dict[str, str]:
    """Output: the full names of the Silver tables the screening step reads. The restricted one is
    in its own schema, except in the practice area, where everything shares one.
    """
    restricted = "silver_restricted" if places.silver == "silver" else places.silver
    return {
        "pii": f"{places.catalog}.{restricted}.customer_pii",
        "customer": f"{places.catalog}.{places.silver}.customer",
        "business": f"{places.catalog}.{places.silver}.business",
        "list": f"{places.catalog}.{places.silver}.watchlist_entry",
    }


def read_names(run_sql, places: Places) -> tuple[dict[str, str], dict[str, str]]:
    """Output: (customer id -> cleaned name, list entry id -> cleaned listed name). A person is
    matched by their own name; a company customer by the company's name.
    """
    at = tables_of(places)
    people = {r["customer_id"]: clean(r["full_name"]) for r in run_sql(f"SELECT `customer_id`, `full_name` FROM {at['pii']}")}
    companies = {
        r["customer_id"]: clean(r["legal_name"])
        for r in run_sql(
            f"SELECT c.`customer_id`, b.`legal_name` FROM {at['customer']} c JOIN {at['business']} b "
            "ON b.`business_id` = c.`business_id` WHERE c.`customer_type` = 'BUSINESS'"
        )
    }
    entries = {
        r["watchlist_entry_id"]: clean(r["listed_name"])
        for r in run_sql(f"SELECT `watchlist_entry_id`, `listed_name` FROM {at['list']} WHERE `listed_name` IS NOT NULL")
    }
    kinds = {r["customer_id"]: r["customer_type"] for r in run_sql(f"SELECT `customer_id`, `customer_type` FROM {at['customer']}")}
    names = {c: (companies.get(c) if kinds.get(c) == "BUSINESS" else people.get(c)) for c in kinds}
    return {c: n for c, n in names.items() if n}, entries


def run(spark, run_sql, places: Places, now: str, say=lambda message: None) -> dict:
    """Input: a session, a SQL runner, the places and the time. Output: what was found.

    Saves one `screening_match` row for each close pair (ids and a score only) and one `pipeline_run`
    record. Running again saves nothing twice.
    """
    record.provision(run_sql, places)
    names, entries = read_names(run_sql, places)
    pairs = match(names, entries)
    run_id = record.identifier(RUN_PREFIX + "SCR", now, len(pairs))
    rows = [
        {
            "match_id": record.identifier("MAT", subject, entry),
            "watchlist_entry_id": entry,
            "subject_type": "CUSTOMER",
            "subject_id": subject,
            "match_score": round(score * 100, 2),
            "match_basis": kind,
            "run_id": run_id,
        }
        for subject, entry, score, kind in pairs
    ]
    full = places.table("screening_match")
    held = {r["match_id"] for r in run_sql(f"SELECT `match_id` FROM {full}")}
    new = [r for r in rows if r["match_id"] not in held]
    record.append(spark, run_sql, full, record.description("screening_match")[0], new)
    bronze_tables.record(
        spark, run_sql, places, "pipeline_run",
        [{"run_id": run_id, "pipeline_name": SOURCE, "layer": "DETECTION", "code_version": "screening-1",
          "config_hash": f"{POSSIBLE_MATCH}-{CONFIRMED_MATCH}", "started_at": now, "finished_at": audit.now(),
          "run_status": "SUCCEEDED", "rows_in": len(names) * len(entries), "rows_out": len(new)}],
    )
    audit.append(spark, run_sql, places, [("SCREENING_RUN", {"run_id": run_id, "matches": len(new)})], STREAM, ACTOR)
    say(f"screening: {len(names)} names against {len(entries)} listed, {len(rows)} close pairs")
    return {"names": len(names), "listed": len(entries), "matches": len(rows), "saved": len(new)}


def has_run(run_sql, places: Places) -> bool:
    """Output: whether a screening run was recorded. Without one, 'no match' is not known (D-006)."""
    found = run_sql(f"SELECT count(*) AS n FROM {places.record('pipeline_run')} WHERE `pipeline_name` = '{SOURCE}'")
    return bool(found and int(found[0]["n"]))


def scores(run_sql, places: Places) -> dict[str, list[tuple[float, date | None, date | None, str]]]:
    """Output: customer -> [(closeness 0 to 1, day the entry was listed, day it was taken off or None,
    the entry's id)]. Reads only ids, scores and the entry's dates; never a name.
    """
    at = tables_of(places)
    found: dict = defaultdict(list)
    for r in run_sql(
        f"SELECT m.`subject_id`, m.`match_score`, e.`listed_date`, e.`delisted_date`, m.`watchlist_entry_id` FROM {places.table('screening_match')} m "
        f"JOIN {at['list']} e ON e.`watchlist_entry_id` = m.`watchlist_entry_id`"
    ):
        listed = date.fromisoformat(str(r["listed_date"])[:10]) if r["listed_date"] else None
        removed = date.fromisoformat(str(r["delisted_date"])[:10]) if r["delisted_date"] else None
        found[r["subject_id"]].append((float(r["match_score"]) / 100, listed, removed, r["watchlist_entry_id"]))
    return found


def score_on(listed: list, day: date) -> float:
    """Input: one customer's matches and a day. Output: the closest match to an entry in force then."""
    return max((s for s, start, end, _ in listed if (start is None or start <= day) and (end is None or end > day)), default=0.0)


def entries_on(listed: list, day: date) -> list[str]:
    """Input: one customer's matches and a day. Output: the ids of the list entries in force then that
    the customer's name is close to.
    """
    return sorted({entry for s, start, end, entry in listed if s >= POSSIBLE_MATCH and (start is None or start <= day) and (end is None or end > day)})


def confirmed_customers(run_sql, places: Places) -> frozenset[str]:
    """Output: the customers whose name is treated as the same as one still on the list: the only
    customers whose payments the fast path blocks (D-124).
    """
    return frozenset(c for c, listed in scores(run_sql, places).items() if any(s >= CONFIRMED_MATCH and e is None for s, _, e, _ in listed))
