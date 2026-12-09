"""Rolling 3- and 14-day totals, burst measures, forwarding and dwell measures, newness shares and the customer-level
signals (D-161). Each value for a day uses only payment sides the bank had recorded by that day (D-106).
"""

from collections import defaultdict
from itertools import pairwise
from statistics import median

from aml_platform.gold import NEAR_THRESHOLD_LOW, REPORTING_THRESHOLD
from aml_platform.gold.f2 import (
    BURST_LONG,
    BURST_SHORT,
    LARGE_PAYEE_FLOOR_USD,
    LARGE_PAYEE_MULTIPLE,
    LATE_AFTER_DAYS,
    MIN_CASH_DEPOSITS_FOR_GAPS,
)
from aml_platform.gold.f2.flows import Link
from aml_platform.gold.f2.source import Activity, Event, Ownership, Silver, usable, window

NEAR_LOW_CENTS, NEAR_HIGH_CENTS = NEAR_THRESHOLD_LOW * 100, REPORTING_THRESHOLD * 100


def is_near_cash(e: Event) -> bool:
    """Output: whether a payment side is a cash deposit just under the reporting limit."""
    return e.kind == "CASH_DEPOSIT" and NEAR_LOW_CENTS <= e.cents < NEAR_HIGH_CENTS


def share(part: float, whole: float) -> float | None:
    """Output: part over whole, or None when there is no whole."""
    return None if not whole else part / whole


def weighted_quantile(pairs: list[tuple[float, int]], q: float) -> float | None:
    """Input: (value, weight) pairs and a quantile between 0 and 1. Output: the smallest value at which the weight so
    far reaches q of the total (a lower weighted quantile); None without weight.
    """
    total = sum(w for _, w in pairs)
    if not total:
        return None
    running = 0
    for value, w in sorted(pairs):
        running += w
        if running >= q * total:
            return value
    return None  # unreachable: the running total reaches the total


class Links:
    """The links of one build, found by account and by the payment in."""

    def __init__(self, links: list[Link]):
        """Input: every link."""
        self.by_account_in: dict[str, dict[str, list[Link]]] = defaultdict(lambda: defaultdict(list))
        for link in links:
            self.by_account_in[link.account][link.into].append(link)

    def of_inflows(self, account: str, txns: set[str]) -> list[Link]:
        """Output: the links of an account whose payment in is among the given payments."""
        index = self.by_account_in.get(account, {})
        return [link for t in sorted(txns) for link in index.get(t, ())]


def forwarded_links(links: Links, events: list[Event], days: list[int], account: str, day: int) -> tuple[list[Event], list[Link]]:
    """Input: the link index, one account's events and days, the account and a day. Output: (the account's usable
    payments in over the last 30 days, the links that put them onward by money out recorded by the day and still usable).
    """
    inflows = [e for e in window(events, days, day, 30) if not e.out and usable(e, day)]
    outs = {e.txn: e for e in events if e.out}
    kept = []
    for link in links.of_inflows(account, {e.txn for e in inflows}):
        out = outs.get(link.out)
        if link.day <= day and out is not None and usable(out, day):
            kept.append(link)
    return inflows, kept


def account_row(day: int, account: str, activity: Activity, links: Links, silver: Silver) -> dict:
    """Input: a day, an account and the shared inputs. Output: the values of signal_account_daily for them, with money
    in whole cents and the day numbers of the row still as numbers.
    """
    events, days = activity.events(account)
    ok = [e for e in window(events, days, day, BURST_LONG) if usable(e, day)]
    last = lambda n: [e for e in ok if e.day > day - n]
    w3, w7, w14, w30 = last(3), last(BURST_SHORT), last(14), last(30)
    money = lambda rows, out: sum(e.cents for e in rows if e.out == out)
    in7, in90, out7, out90 = money(w7, False), money(ok, False), money(w7, True), money(ok, True)
    even = lambda total: total * BURST_SHORT / BURST_LONG
    near = [e for e in ok if is_near_cash(e)]
    deposits = [e for e in ok if e.kind == "CASH_DEPOSIT" and not e.out]
    gaps = [(b.ts - a.ts) / 3600 for a, b in pairwise(deposits)]
    cv = None
    if len(deposits) >= MIN_CASH_DEPOSITS_FOR_GAPS and gaps and sum(gaps) > 0:
        mean = sum(gaps) / len(gaps)
        cv = (sum((g - mean) ** 2 for g in gaps) / len(gaps)) ** 0.5 / mean
    per_day: dict[int, int] = defaultdict(int)
    for e in w30:
        per_day[e.day] += 1
    inflows, onward = forwarded_links(links, events, days, account, day)
    in_total = sum(e.cents for e in inflows)
    forwarded = lambda hours: share(sum(l.cents for l in onward if l.delay_hours <= hours), in_total)
    by_party: dict[str, int] = defaultdict(int)
    for link in onward:
        if link.party_id is not None:
            by_party[link.party_id] += link.cents
    matched = sum(link.cents for link in onward)
    pairs = [(link.delay_hours, link.cents) for link in onward]
    f7 = forwarded(168)
    in30, out30 = money(w30, False), money(w30, True)
    parties = lambda e: e.other_account or e.other_party
    new30 = lambda e, n: e.party_first is not None and e.party_first > day - n and parties(e)
    parties_30 = {e.other_party for e in w30 if e.other_party}
    first_seen = lambda p: silver.party_first_seen.get(p)
    late = [e for e in w30 if e.rec - e.day > LATE_AFTER_DAYS]
    opened = silver.opened.get(account)
    todays = [e.quiet for e in ok if e.rec == day and e.quiet is not None]
    near_days = sorted(e.day for e in near)
    return {
        "tx_count_3d": len(w3), "tx_count_14d": len(w14),
        "in_cents_3d": money(w3, False), "in_cents_14d": money(w14, False),
        "out_cents_3d": money(w3, True), "out_cents_14d": money(w14, True),
        "near_cash_count_3d": sum(is_near_cash(e) for e in w3), "near_cash_count_14d": sum(is_near_cash(e) for e in w14),
        "max_near_cash_in_any_7d_90d": max((sum(1 for d in near_days if end - BURST_SHORT < d <= end) for end in near_days), default=0),
        "tx_burst_ratio_7d_90d": share(len(w7), even(len(ok))),
        "in_burst_ratio_7d_90d": share(in7, even(in90)),
        "out_burst_ratio_7d_90d": share(out7, even(out90)),
        "peak_day_tx_count_30d": max(per_day.values(), default=0),
        "active_days_30d": len(per_day),
        "cash_gap_cv_90d": cv,
        "round_amount_share_30d": share(sum(e.cents % 10000 == 0 for e in w30), len(w30)),
        "forwarded_share_24h": forwarded(24), "forwarded_share_72h": forwarded(72), "forwarded_share_7d": f7,
        "retained_share_30d": None if f7 is None else max(0.0, 1 - f7),
        "dwell_p25_hours_30d": weighted_quantile(pairs, 0.25), "dwell_p50_hours_30d": weighted_quantile(pairs, 0.5),
        "dwell_p75_hours_30d": weighted_quantile(pairs, 0.75),
        "forwarded_to_top_party_share_30d": share(max(by_party.values(), default=0), matched),
        "net_flow_ratio_30d": share(in30 - out30, in30 + out30),
        "new_payee_value_share_30d": share(sum(e.cents for e in w30 if e.out and new30(e, 30)), out30),
        "new_payer_value_share_30d": share(sum(e.cents for e in w30 if not e.out and new30(e, 30)), in30),
        "distinct_new_payees_7d": len({parties(e) for e in w7 if e.out and new30(e, 7)}),
        "distinct_new_payers_7d": len({parties(e) for e in w7 if not e.out and new30(e, 7)}),
        "first_time_payee_large_count_30d": large_first_payments(w30, ok, day),
        "bank_new_counterparty_share_30d": share(
            sum(1 for p in parties_30 if first_seen(p) is not None and first_seen(p) > day - 30), len(parties_30)
        ),
        "account_age_days": None if opened is None else day - opened,
        "dormant_days_before_activity": max(todays, default=None),
        "late_recorded_share_30d": share(len(late), len(w30)),
        "max_record_lag_days_30d": max((e.rec - e.day for e in w30), default=None),
        "complete_30d": day - 29 >= activity.first_day, "complete_90d": day - 89 >= activity.first_day,
    }


def large_first_payments(w30: list[Event], ok: list[Event], day: int) -> int:
    """Input: the usable payment sides of the last 30 days and of the last 90 days. Output: how many payments out in the
    last 30 days were the account's first to that payee and at least the larger of 1,000 dollars and three times the
    median payment of the account's own earlier 90 days (1,000 dollars when there is no earlier payment).
    """
    count = 0
    for e in w30:
        party = e.other_account or e.other_party
        if not e.out or party is None or e.party_first != e.day:
            continue
        if any(o.out and (o.other_account or o.other_party) == party and (o.ts, o.txn) < (e.ts, e.txn) for o in ok):
            continue
        earlier = [o.cents for o in ok if (o.ts, o.txn) < (e.ts, e.txn) and o.day > e.day - 90]
        floor = max(LARGE_PAYEE_FLOOR_USD * 100, LARGE_PAYEE_MULTIPLE * median(earlier) if earlier else 0)
        count += e.cents >= floor
    return count


def customer_row(day: int, customer: str, activity: Activity, ownership: Ownership, links: Links, silver: Silver, tokens: dict[str, list[Event]]) -> dict:
    """Input: a day, a customer and the shared inputs (tokens: person token -> the deposits made with it). Output: the
    values of signal_customer_daily.
    """
    own = ownership.accounts_of(customer, day)
    mine = set(own)
    sides = []
    for account in own:
        events, days = activity.events(account)
        sides += [e for e in window(events, days, day, BURST_LONG) if usable(e, day)]
    last = lambda n: [e for e in sides if e.day > day - n]
    w7, w30, w90 = last(7), last(30), last(90)
    conductors = lambda rows: {silver.token[e.txn] for e in rows if e.kind == "CASH_DEPOSIT" and not e.out and e.txn in silver.token}
    count_or_none = lambda rows: len(conductors(rows)) or None
    transfers = [e for e in w7 if e.out and e.other_account in mine]
    onward = 0
    for t in transfers:
        events, days = activity.events(t.other_account)
        outs = {e.txn: e for e in events if e.out}
        for link in links.by_account_in.get(t.other_account, {}).get(t.txn, ()):
            out = outs.get(link.out)
            if link.day <= day and out is not None and usable(out, day) and not (link.party_type == "ACCOUNT" and link.party_id in mine):
                onward += link.cents
    return {
        "own_accounts_active_7d": len({e.account for e in w7}),
        "new_accounts_30d": sum(1 for a in own if silver.opened.get(a) is not None and day - 30 < silver.opened[a] <= day),
        "cross_account_forward_share_7d": share(onward, sum(t.cents for t in transfers)),
        "cash_conductors_all_accounts_7d": count_or_none(w7),
        "cash_conductors_all_accounts_30d": count_or_none(w30),
        "cash_conductors_all_accounts_90d": count_or_none(w90),
        "shared_conductor_customers_30d": shared_conductors(day, customer, conductors(w30), tokens, ownership),
        "shared_device_customers_7d": shared_devices(day, customer, 7, silver), "shared_device_customers_30d": shared_devices(day, customer, 30, silver),
        "shared_device_customers_90d": shared_devices(day, customer, 90, silver),
        "late_recorded_share_30d": share(sum(1 for e in w30 if e.rec - e.day > LATE_AFTER_DAYS), len(w30)),
        "complete_30d": day - 29 >= activity.first_day, "complete_90d": day - 89 >= activity.first_day,
    }


def shared_conductors(day: int, customer: str, mine: set[str], tokens: dict[str, list[Event]], ownership: Ownership) -> int:
    """Output: other customers whose accounts took a cash deposit from the same person within 30 days. `tokens` holds,
    for each person's token, the cash deposits made with it.
    """
    others: set[str] = set()
    for token in mine:
        for deposit in tokens.get(token, ()):
            if deposit.day > day - 30 and usable(deposit, day):
                others |= ownership.owners_of(deposit.account, day)
    return len(others - {customer})


def shared_devices(day: int, customer: str, length: int, silver: Silver) -> int:
    """Output: other customers who had a session on a device this customer used, both within the window."""
    others: set[str] = set()
    for device in silver.devices_of.get(customer, ()):
        recent = [(d, c) for d, c in silver.sessions[device] if day - length < d <= day]
        if any(c == customer for _, c in recent):
            others |= {c for _, c in recent}
    return len(others - {customer})
