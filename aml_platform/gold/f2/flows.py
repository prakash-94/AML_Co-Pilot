"""Flow links (money out matched to the money in that funded it) and the paths they form (D-161).

Matching rule FIFO_168H. Payments out are taken in the order the bank RECORDED them (day recorded, then time of the
payment, then id). Each takes the oldest money in that (a) the bank had recorded by the day it recorded this payment
out, (b) happened no later than the payment out and at most 168 hours before it, and (c) is not yet used up. Money in
recorded later is never matched to a payment out recorded earlier, so a link, once written, never changes when later
data arrives (no look-ahead, D-106). One piece of money is never matched twice: an inflow's matched total never
exceeds its amount, nor an outflow's.

Reversed payments (D-168). A payment counts as reversed from the day its reversal was recorded; clock times are not
compared. A link is judged on its own two payments on the day the payment out was recorded (the link day): if either has a
reversal recorded by then, no link is made. A reversal further up the chain does not disqualify a link, and one recorded
after the link day leaves it. A path is judged on the day its last payment was recorded (the path day): it is not
written, nor made longer, when any payment on it has a reversal recorded by then. SPLIT and MERGE count only links known
on the path day whose own two payments have none by then.
"""

import hashlib
import heapq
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
        if o.rev is not None and o.rev <= o.rec:
            continue  # reversed by the day it was recorded: it carries nothing on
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
            if i.rev is not None and i.rev <= o.rec:
                continue  # reversed by the day this payment out was recorded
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


def reversal_days(activity: Activity) -> dict[str, int]:
    """Output: payment -> the day its reversal was first recorded, for the payments that have one."""
    return {e.txn: e.rev for events in activity.by_account.values() for e in events if e.rev is not None}


def reversed_by(day: int, payments, reversed_on: dict[str, int]) -> bool:
    """Output: whether any of the payments had a reversal recorded on or before the day."""
    return any(reversed_on[t] <= day for t in payments if t in reversed_on)


def _payments_after(chain: list[Link]) -> list[tuple[str, str]]:
    """Output: the payments of a path after its first, in order, each with the account that paid it on. Two paths from
    one start never give the same list, and a path comes before every longer path that begins with it.
    """
    return [(link.out, link.account) for link in chain]


def _place_in_line(chain: list[Link]) -> tuple[int, list[tuple[str, str]]]:
    """Output: where a path stands for its start's places: the day it is written (that of its last link), then the ids of
    its payments, to order the paths of one day.
    """
    return chain[-1].day, _payments_after(chain)


def _paths_from(start: str, after: dict[str, list[Link]], reversed_on: dict[str, int]) -> list[tuple[list[Link], bool]]:
    """Input: a starting payment, the links that pay each payment on and the reversal days. Output: (the paths kept for
    this start, each as a list of links, with whether it is marked), in the order of their payment ids. The first two,
    three and four payments of each chain from this start are each a path; a chain of n links holds n + 1 payments. One
    holding a payment reversed by its own day is left out, and so is every longer one: it takes none of the
    PATHS_PER_START places.

    Places go to the earliest day first, so a path of a later day can never take the place of an earlier one (D-169).
    The search takes paths in that order and stops when the places are full. That rests on a longer path never being
    dated earlier than the path it extends, which the matching rule makes true. A path is marked when it is dated the day
    the last place was filled: from then on the list for this start may be incomplete.
    """
    waiting = [(_place_in_line([first]), [first]) for first in after[start]]
    heapq.heapify(waiting)
    kept: list[list[Link]] = []
    while waiting and len(kept) < PATHS_PER_START:
        _, chain = heapq.heappop(waiting)
        if reversed_by(chain[-1].day, [chain[0].into, *(link.out for link in chain)], reversed_on):
            continue
        kept.append(chain)
        if len(chain) + 1 < MAX_PATH_HOPS:
            for nxt in after.get(chain[-1].out, []):
                longer = [*chain, nxt]
                heapq.heappush(waiting, (_place_in_line(longer), longer))
    filled = kept[-1][-1].day if len(kept) == PATHS_PER_START else None
    return [(chain, chain[-1].day == filled) for chain in sorted(kept, key=_payments_after)]


def enumerate_paths(links: list[Link], reversed_on: dict[str, int] | None = None) -> list[tuple[list[Link], bool]]:
    """Input: all links and the reversal days. Output: (the links of each path, whether it is marked). A path is two to
    four payments, each paid on from the one before through a link, and it starts at a payment that is not itself the
    result of a link. Every stretch of two, three and four payments from a start is a path, written on the day its last
    payment was recorded. At most PATHS_PER_START paths are kept for one start, earliest day first and then by payment
    ids; the paths dated the day the last place was filled are marked, so reaching the limit is never silent.

    A path dated day D rests on what was recorded by the end of D, so data of a later day changes nothing about it. While
    D's data is still arriving, D's paths and marks can change: nothing here checks that a day is complete.
    """
    after = defaultdict(list)  # payment in -> links that pay it on
    made_by = defaultdict(int)  # payment out -> how many links produced it
    for link in links:
        after[link.into].append(link)
        made_by[link.out] += 1
    paths: list[tuple[list[Link], bool]] = []
    for start in sorted(after):
        if made_by.get(start):
            continue
        paths += _paths_from(start, after, reversed_on or {})
    return [(chain, cut) for chain, cut in paths if len(chain) + 1 >= MIN_PATH_HOPS]


def path_rows(
    links: list[Link], payments: dict[str, Payment], owners: Ownership, reversed_on: dict[str, int]
) -> tuple[list[dict], list[dict]]:
    """Input: all links, the payments on them, Silver's holders and the reversal days. Output: (flow_path rows,
    flow_path_hop rows).
    """
    after = defaultdict(list)  # payment in -> the links that pay it on
    made_by = defaultdict(list)  # payment out -> the links that produced it
    for link in links:
        after[link.into].append(link)
        made_by[link.out].append(link)

    def standing(found: list[Link], day: int) -> int:
        """Output: how many of the links are eligible on the day: known by then, with neither of their own two payments reversed by it."""
        return sum(link.day <= day and not reversed_by(day, (link.into, link.out), reversed_on) for link in found)

    path_list, hop_list = [], []
    for chain, cut in enumerate_paths(links, reversed_on):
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
        elif any(standing(after[t], day) > 1 for t in txns[:-1]):
            kind = "SPLIT"
        elif any(standing(made_by[t], day) > 1 for t in txns[1:]):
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

