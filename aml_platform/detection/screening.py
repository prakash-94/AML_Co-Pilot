"""Name screening: the one step of detection that reads names (D-122).

It compares the names of people, of companies and of the companies that outside parties stand for with
the names on the made-up restricted-party list and saves only record ids, a closeness score and the
kind of match into `screening_match`. A match then reaches a customer three ways: the customer's own
name, a listed owner of the customer's company, and payments to or from a listed outside company. No name is ever saved or returned, and no other module of detection
may read one: a test enforces both. It works only against the list in the data; it says nothing
about any real sanctions list.

Closeness is Jaro-Winkler similarity on names cleaned up (case, accents, punctuation and company
endings removed), also tried with the words put in order, so "Smith John" meets "John Smith".
"""

import unicodedata
from collections import defaultdict
from datetime import date, timedelta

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
from aml_platform.detection.blocking import AuthoritativeMatch, BlockList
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
        "counterparty": f"{places.catalog}.{places.silver}.counterparty",
        "ownership": f"{places.catalog}.{places.silver}.business_ownership",
        "payment": f"{places.catalog}.{places.silver}.payment_transaction",
        "list": f"{places.catalog}.{places.silver}.watchlist_entry",
    }


def read_names(run_sql, places: Places) -> tuple[dict[str, str], dict[str, str]]:
    """Output: ("TYPE|id" -> cleaned name, list entry id -> cleaned listed name). TYPE is CUSTOMER (a
    person, by their own name), BUSINESS (a company) or COUNTERPARTY (an outside party that is a company,
    by its company's name).
    """
    at = tables_of(places)
    names = {}
    for r in run_sql(f"SELECT `customer_id`, `full_name` FROM {at['pii']}"):
        names[f"CUSTOMER|{r['customer_id']}"] = clean(r["full_name"])
    for r in run_sql(f"SELECT `business_id`, `legal_name` FROM {at['business']}"):
        names[f"BUSINESS|{r['business_id']}"] = clean(r["legal_name"])
    for r in run_sql(
        f"SELECT x.`counterparty_id`, b.`legal_name` FROM {at['counterparty']} x JOIN {at['business']} b "
        "ON b.`business_id` = x.`business_id`"
    ):
        names[f"COUNTERPARTY|{r['counterparty_id']}"] = clean(r["legal_name"])
    entries = {
        r["watchlist_entry_id"]: clean(r["listed_name"])
        for r in run_sql(f"SELECT `watchlist_entry_id`, `listed_name` FROM {at['list']} WHERE `listed_name` IS NOT NULL")
    }
    return {k: n for k, n in names.items() if n}, entries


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
            "subject_type": subject.split("|")[0],
            "subject_id": subject.split("|")[1],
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


def scores(run_sql, places: Places) -> dict[tuple[str, str], list[tuple[float, date | None, date | None, str]]]:
    """Output: (subject type, subject id) -> [(closeness 0 to 1, day the entry was listed, day it was taken
    off or None, the entry's id)]. Reads only ids, scores and the entry's dates; never a name.
    """
    at = tables_of(places)
    found: dict = defaultdict(list)
    for r in run_sql(
        f"SELECT m.`subject_type`, m.`subject_id`, m.`match_score`, e.`listed_date`, e.`delisted_date`, m.`watchlist_entry_id` "
        f"FROM {places.table('screening_match')} m JOIN {at['list']} e ON e.`watchlist_entry_id` = m.`watchlist_entry_id`"
    ):
        listed = date.fromisoformat(str(r["listed_date"])[:10]) if r["listed_date"] else None
        removed = date.fromisoformat(str(r["delisted_date"])[:10]) if r["delisted_date"] else None
        found[(r["subject_type"], r["subject_id"])].append((float(r["match_score"]) / 100, listed, removed, r["watchlist_entry_id"]))
    return found


def in_force(match: tuple, day: date) -> bool:
    """Output: whether a match's list entry was on the list on a day."""
    _, start, end, _ = match
    return (start is None or start <= day) and (end is None or end > day)


def score_on(listed: list, day: date) -> float:
    """Input: matches and a day. Output: the closest match to an entry in force then."""
    return max((m[0] for m in listed if in_force(m, day)), default=0.0)


def entries_on(listed: list, day: date) -> list[str]:
    """Input: matches and a day. Output: the ids of the list entries in force then that the name is close to."""
    return sorted({m[3] for m in listed if m[0] >= POSSIBLE_MATCH and in_force(m, day)})


class Links:
    """What the matches mean for each customer: their own name, the owners of their company, and the
    companies they pay or are paid by (D-136). Holds ids, scores and dates only.
    """

    def __init__(self, run_sql, places: Places, reference):
        """Input: a SQL runner, the places and batch.Reference (who holds which account)."""
        at = tables_of(places)
        self.matches = scores(run_sql, places)
        self.business_of = {
            r["customer_id"]: r["business_id"]
            for r in run_sql(f"SELECT `customer_id`, `business_id` FROM {at['customer']} WHERE `business_id` IS NOT NULL")
        }
        self.owners: dict = defaultdict(list)
        for r in run_sql(f"SELECT `business_id`, `owner_customer_id`, `owner_business_id`, `valid_from`, `valid_to` FROM {at['ownership']}"):
            kind, who = ("CUSTOMER", r["owner_customer_id"]) if r["owner_customer_id"] else ("BUSINESS", r["owner_business_id"])
            first = date.fromisoformat(str(r["valid_from"])[:10]) if r["valid_from"] else None
            last = date.fromisoformat(str(r["valid_to"])[:10]) if r["valid_to"] else None
            self.owners[r["business_id"]].append(((kind, who), first, last))
        self.exposure: dict = defaultdict(list)
        listed = {i for (kind, i) in self.matches if kind == "COUNTERPARTY"}
        if listed:
            for r in run_sql(
                "SELECT `event_date`, `amount_usd`, `originator_account_id`, `beneficiary_account_id`, "
                f"`originator_counterparty_id`, `beneficiary_counterparty_id` FROM {at['payment']} "
                "WHERE `transaction_status` <> 'REJECTED' AND (`originator_counterparty_id` IS NOT NULL "
                "OR `beneficiary_counterparty_id` IS NOT NULL)"
            ):
                outside = r["originator_counterparty_id"] or r["beneficiary_counterparty_id"]
                account = r["beneficiary_account_id"] if r["originator_counterparty_id"] else r["originator_account_id"]
                if outside in listed and account:
                    day = date.fromisoformat(str(r["event_date"])[:10])
                    for owner in reference.owners(account, day):
                        self.exposure[owner].append((day, float(r["amount_usd"]), outside))

    def own(self, customer: str) -> list:
        """Output: the matches of the customer's own name: a person's name or the company's."""
        found = list(self.matches.get(("CUSTOMER", customer), []))
        if customer in self.business_of:
            found += self.matches.get(("BUSINESS", self.business_of[customer]), [])
        return found

    def owner_matches(self, customer: str, day: date) -> list:
        """Output: the matches of the owners the customer's company had on a day."""
        found = []
        for key, first, last in self.owners.get(self.business_of.get(customer), []):
            if (first is None or first <= day) and (last is None or last > day):
                found += self.matches.get(key, [])
        return found

    def counterparty_matches(self, customer: str, day: date) -> tuple[list, float]:
        """Output: (the matches of listed outside companies the customer dealt with in the 90 days to a
        day, the dollars exchanged with them).
        """
        found, dollars = [], 0.0
        for when, usd, outside in self.exposure.get(customer, []):
            if day - timedelta(days=90) < when <= day and score_on(self.matches[("COUNTERPARTY", outside)], day) >= POSSIBLE_MATCH:
                found += self.matches[("COUNTERPARTY", outside)]
                dollars += usd
        return found, dollars

    def facts(self, customer: str, day: date) -> dict:
        """Output: the screening facts of a customer on a day, for the rules."""
        near, dollars = self.counterparty_matches(customer, day)
        return {
            "watchlist_match_score": score_on(self.own(customer), day),
            "owner_watchlist_score": score_on(self.owner_matches(customer, day), day),
            "listed_counterparty_score": score_on(near, day),
            "listed_counterparty_usd_90d": dollars,
        }

    def entries(self, customer: str, day: date) -> list[str]:
        """Output: the list entries behind a customer's screening facts on a day."""
        near, _ = self.counterparty_matches(customer, day)
        return sorted({*entries_on(self.own(customer), day), *entries_on(self.owner_matches(customer, day), day), *entries_on(near, day)})


def has_columns(run_sql, full: str, names: tuple[str, ...]) -> bool:
    """Input: a table's full name and column names. Output: whether the table has all of them."""
    found = {str(r["col_name"]).lower() for r in run_sql(f"DESCRIBE TABLE {full}") if r.get("col_name")}
    return all(n.lower() in found for n in names)


def authoritative_matches(run_sql, places: Places) -> list[AuthoritativeMatch]:
    """Output: every authoritative identifier match between the list and the parties of payments.

    A match needs an identifier of the list entry (kind and token) that equals the party's token of
    the same kind: a person's national identity token, or a company's registration token (for the
    customer that is the company, and for outside parties that are that company). No name, no score,
    no similarity is used (SBP-1, D-143). While the data has no identifiers the answer is empty,
    which means: no automatic block can happen from the list. Only tokens are read, never the values.
    """
    at = tables_of(places)
    if not has_columns(run_sql, at["list"], ("identifier_type", "identifier_token")):
        return []
    found: list[AuthoritativeMatch] = []

    def when(row) -> tuple[date | None, date | None]:
        """Output: the day a list entry was listed and the day it came off, from its row."""
        return (
            date.fromisoformat(str(row["listed_date"])[:10]) if row["listed_date"] else None,
            date.fromisoformat(str(row["delisted_date"])[:10]) if row["delisted_date"] else None,
        )

    if has_columns(run_sql, at["pii"], ("national_id_token",)):
        for r in run_sql(
            "SELECT e.`watchlist_entry_id`, p.`customer_id`, e.`listed_date`, e.`delisted_date` "
            f"FROM {at['list']} e JOIN {at['pii']} p ON p.`national_id_token` = e.`identifier_token` "
            "WHERE e.`identifier_type` = 'NATIONAL_ID' AND p.`national_id_token` IS NOT NULL"
        ):
            start, end = when(r)
            found.append(AuthoritativeMatch(r["watchlist_entry_id"], "CUSTOMER", r["customer_id"], "NATIONAL_ID", start, end))
    if has_columns(run_sql, at["business"], ("registration_id_token",)):
        for r in run_sql(
            "SELECT e.`watchlist_entry_id`, c.`customer_id`, x.`counterparty_id`, e.`listed_date`, e.`delisted_date` "
            f"FROM {at['list']} e JOIN {at['business']} b ON b.`registration_id_token` = e.`identifier_token` "
            f"LEFT JOIN {at['customer']} c ON c.`business_id` = b.`business_id` "
            f"LEFT JOIN {at['counterparty']} x ON x.`business_id` = b.`business_id` "
            "WHERE e.`identifier_type` = 'COMPANY_REGISTRATION' AND b.`registration_id_token` IS NOT NULL"
        ):
            start, end = when(r)
            if r["customer_id"]:
                found.append(AuthoritativeMatch(r["watchlist_entry_id"], "CUSTOMER", r["customer_id"], "COMPANY_REGISTRATION", start, end))
            if r["counterparty_id"]:
                found.append(AuthoritativeMatch(r["watchlist_entry_id"], "COUNTERPARTY", r["counterparty_id"], "COMPANY_REGISTRATION", start, end))
    return sorted(set(found), key=lambda m: (m.entry_id, m.party_type, m.party_id))


def authoritative_block_list(run_sql, places: Places) -> BlockList:
    """Output: the block list for the fast path: authoritative identifier matches and nothing else."""
    return BlockList(authoritative_matches(run_sql, places))
