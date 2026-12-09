"""Flow links (money out matched to the money in that funded it) and the paths they form (D-161).

Matching rule FIFO_168H. Payments out are taken in the order the bank RECORDED them (day recorded, then time of the
payment, then id). Each takes the oldest money in that (a) the bank had recorded by the day it recorded this payment
out, (b) happened no later than the payment out and at most 168 hours before it, and (c) is not yet used up. Money in
recorded later is never matched to a payment out recorded earlier, so a link, once written, never changes when later
data arrives (no look-ahead, D-106). One piece of money is never matched twice: an inflow's matched total never
exceeds its amount, nor an outflow's.
"""

import hashlib
from collections import defaultdict
from typing import NamedTuple

from aml_platform.gold import Places
from aml_platform.gold.f2 import (
    DWELL_HOURS,
    MATCHING_RULE,
    MAX_PATH_HOPS,
    MIN_PATH_HOPS,
    PATHS_PER_START,
)
from aml_platform.gold.f2.source import Activity, Ownership, cents_of, seconds


class Link(NamedTuple):
    """One piece of a payment out put down to a payment in."""

    account: str
    day: int  # day the payment out was recorded
    into: str
    out: str
    cents: int
    delay_hours: float
    party_type: str  # ACCOUNT, COUNTERPARTY or NONE
    party_id: str | None


def party_of(e) -> tuple[str, str | None]:
    """Input: a payment side. Output: (type, id) of the other party: one of our accounts, an outside party or none."""
    if e.other_account:
        return "ACCOUNT", e.other_account
    if e.other_party:
        return "COUNTERPARTY", e.other_party
    return "NONE", None


def links_of_account(events: list) -> list[Link]:
    """Input: all payment sides of one account. Output: its links, in the order they were made."""
    ok = [e for e in events if e.rec is not None and e.status != "REJECTED" and not e.reversal]
    money_in = sorted((e for e in ok if not e.out), key=lambda e: (e.ts, e.txn))
    left = {e.txn: e.cents for e in money_in}
    made: list[Link] = []
    for o in sorted((e for e in ok if e.out), key=lambda e: (e.rec, e.ts, e.txn)):
        need = o.cents
        kind, who = party_of(o)
        for i in money_in:
            if need == 0:
                break
            if i.ts > o.ts:
                break  # money in is sorted by time, so nothing later can have funded this payment
            age_hours = (o.ts - i.ts) / 3600
            if left[i.txn] == 0 or i.rec > o.rec or age_hours > DWELL_HOURS:
                continue
            take = min(need, left[i.txn])
            left[i.txn] -= take
            need -= take
            made.append(Link(o.account, o.rec, i.txn, o.txn, take, round(age_hours, 6), kind, who))
    return made


def build_links(activity: Activity) -> list[Link]:
    """Input: all payment sides. Output: every link, ordered by account, day, payment out and payment in."""
    every = [link for account in sorted(activity.by_account) for link in links_of_account(activity.by_account[account])]
    return sorted(every, key=lambda link: (link.account, link.day, link.out, link.into))


class Payment(NamedTuple):
    """What a path needs to know about one Silver payment."""

    txn: str
    ts: int
    posted: int | None
    cents: int
    from_account: str | None
    from_party: str | None
    to_account: str | None
    to_party: str | None
    from_country: str | None
    to_country: str | None


def read_payments(run_sql, places: Places, wanted: set[str]) -> dict[str, Payment]:
    """Input: a SQL runner, the places and payment ids. Output: those payments from Silver."""
    found = {}
    rows = run_sql(
        "SELECT transaction_id, event_ts, posted_ts, amount_usd, originator_account_id, originator_counterparty_id, "
        "beneficiary_account_id, beneficiary_counterparty_id, originator_country_code, beneficiary_country_code "
        f"FROM {places.silver_table('payment_transaction')}"
    )
    for r in rows:
        if r["transaction_id"] in wanted:
            found[r["transaction_id"]] = Payment(
                r["transaction_id"], seconds(r["event_ts"]), None if r["posted_ts"] is None else seconds(r["posted_ts"]),
                cents_of(r["amount_usd"]), r["originator_account_id"], r["originator_counterparty_id"],
                r["beneficiary_account_id"], r["beneficiary_counterparty_id"], r["originator_country_code"],
                r["beneficiary_country_code"],
            )
    return found


def node_of(account: str | None, party: str | None) -> tuple[str, str | None]:
    """Output: (type, id) of one end of a payment."""
    if account:
        return "ACCOUNT", account
    if party:
        return "COUNTERPARTY", party
    return "NONE", None


def path_id(txns: list[str]) -> str:
    """Output: an id made from the payments on a path, so the same path always gets the same id."""
    return "PTH_" + hashlib.sha1("|".join(txns).encode()).hexdigest()[:16].upper()


def _paths_from(start: str, after: dict[str, list[Link]]) -> tuple[list[list[Link]], bool]:
    """Input: a starting payment and the links that pay each payment on. Output: (every path from it as a list of links,
    whether the work limit was hit). Each stretch of two, three or four payments is a path of its own, in depth-first
    order. A chain of n links holds n + 1 payments.
    """
    found: list[list[Link]] = []
    stack = [[first] for first in reversed(after[start])]
    while stack:
        chain = stack.pop()
        if len(found) >= PATHS_PER_START:
            return found, True
        found.append(chain)
        if len(chain) + 1 < MAX_PATH_HOPS:
            stack.extend([*chain, nxt] for nxt in reversed(after.get(chain[-1].out, [])))
    return found, False


def enumerate_paths(links: list[Link]) -> list[tuple[list[Link], bool]]:
    """Input: all links. Output: (the links of each path, whether its start hit the work limit). A path is two to four
    payments, each paid on from the one before through a link, and it starts at a payment that is not itself the result
    of a link. Every stretch of two, three and four payments from a start is a path, written on the day its last payment
    was recorded, so a path never changes when later links arrive. At most PATHS_PER_START paths are kept for one start;
    if there are more, all kept ones are marked and the rest are not written (the work limit is never silent).
    """
    after = defaultdict(list)  # payment in -> links that pay it on
    made_by = defaultdict(int)  # payment out -> how many links produced it
    for link in links:
        after[link.into].append(link)
        made_by[link.out] += 1
    for found in after.values():
        found.sort(key=lambda link: (link.out, link.account))
    paths: list[tuple[list[Link], bool]] = []
    for start in sorted(after):
        if made_by.get(start):
            continue
        found, over = _paths_from(start, after)
        paths += [(chain, over) for chain in found]
    return [(chain, cut) for chain, cut in paths if len(chain) + 1 >= MIN_PATH_HOPS]


def path_rows(links: list[Link], payments: dict[str, Payment], owners: Ownership) -> tuple[list[dict], list[dict]]:
    """Input: all links, the payments on them and Silver's holders. Output: (flow_path rows, flow_path_hop rows)."""
    after = defaultdict(list)  # payment in -> the days its links were recorded
    made_by = defaultdict(int)
    for link in links:
        after[link.into].append(link.day)
        made_by[link.out] += 1
    path_list, hop_list = [], []
    for chain, cut in enumerate_paths(links):
        txns = [chain[0].into, *(link.out for link in chain)]
        pays = [payments[t] for t in txns]
        first, last = pays[0], pays[-1]
        pid = path_id(txns)
        accounts = {a for p in pays for a in (p.from_account, p.to_account) if a}
        day = chain[-1].day
        customers = {c for a in accounts for c in owners.owners_of(a, day)}
        ends = [first.from_account, *(p.to_account for p in pays)]
        seen = [a for a in ends if a]
        kind = "CHAIN"
        if len(set(seen)) < len(seen):
            kind = "CYCLE"
        elif any(sum(d <= day for d in after[t]) > 1 for t in txns[:-1]):  # only links known on the path's day
            kind = "SPLIT"
        elif any(made_by[t] > 1 for t in txns[1:]):
            kind = "MERGE"
        o_type, o_id = node_of(first.from_account, first.from_party)
        e_type, e_id = node_of(last.to_account, last.to_party)
        borders = any(p.from_country and p.to_country and p.from_country != p.to_country for p in pays)
        path_list.append({
            "path_id": pid, "as_of_day": day, "origin_node_type": o_type, "origin_node_id": o_id, "end_node_type": e_type,
            "end_node_id": e_id, "hops": len(pays), "start_ts": first.ts, "end_ts": last.ts,
            "total_hours": round((last.ts - first.ts) / 3600, 6), "start_cents": first.cents, "end_cents": last.cents,
            "retained_share": 0.0 if first.cents <= 0 else max(0.0, 1 - last.cents / first.cents),
            "distinct_customers": len(customers), "distinct_accounts": len(accounts), "crosses_border": borders,
            "path_type": kind, "truncated": cut,
        })
        for i, p in enumerate(pays):
            f_id = node_of(p.from_account, p.from_party)[1]
            t_id = node_of(p.to_account, p.to_party)[1]
            hop_list.append({
                "path_id": pid, "hop_index": i + 1, "transaction_id": p.txn, "from_node_id": f_id, "to_node_id": t_id,
                "cents": p.cents, "delay": None if i == 0 else chain[i - 1].delay_hours, "event_ts": p.ts, "posted": p.posted,
            })
    return path_list, hop_list


def link_rows(links: list[Link]) -> list[dict]:
    """Output: the links as row dictionaries with day numbers still as numbers (the builder formats them)."""
    return [
        {"account_id": link.account, "as_of_day": link.day, "in_transaction_id": link.into, "out_transaction_id": link.out,
         "cents": link.cents, "delay_hours": link.delay_hours, "out_party_type": link.party_type, "out_party_id": link.party_id,
         "matching_rule": MATCHING_RULE}
        for link in links
    ]

