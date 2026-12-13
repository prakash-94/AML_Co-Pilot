"""Behavioural baselines: what is normal for a customer, worked out only from what the bank had recorded by the day.

For a day D and a measure, the customer's 30-day value is compared with the same measure in 30-day windows that end
31 to 150 days before D, one every 7 days, using only windows that lie wholly inside the customer's own history. The
middle and the typical spread (median absolute deviation) of those windows give a robust z-score. A customer with
too little history is marked YOUNG or NONE and gets no score from windows that do not exist; nothing is guessed (D-006).
Peer groups are worked out at month ends only: members are every customer with a row on that month end (D-161).
A category holds everyone it describes, those with a narrower group of their own included, and a customer is compared
with the others in it, never with themselves (D-167).
"""

from bisect import bisect_left
from collections import defaultdict
from statistics import median

from aml_platform.gold.f2 import (
    BASELINE_FIRST_END,
    BASELINE_LAST_END,
    BASELINE_SPAN,
    BASELINE_STEP,
    BASELINE_WINDOW,
    MAD_SCALE,
    MATURE_DAYS,
    PEER_MIN_MEMBERS,
    ROBUST_CAP,
    YOUNG_DAYS,
)
from aml_platform.gold.f2.schema import METRICS
from aml_platform.gold.f2.signals import is_near_cash
from aml_platform.gold.f2.source import Activity, Event, Ownership, Silver, usable, window


def measure(metric: str, sides: list[Event], end: int) -> float:
    """Input: a metric, the customer's usable payment sides and the last day of a 30-day window. Output: its value
    there, in dollars for money and plain counts otherwise.
    """
    inside = [e for e in sides if end - BASELINE_WINDOW < e.day <= end]
    if metric == "IN_USD":
        return sum(e.cents for e in inside if not e.out) / 100
    if metric == "OUT_USD":
        return sum(e.cents for e in inside if e.out) / 100
    if metric == "TX_COUNT":
        return float(len(inside))
    if metric == "CASH_USD":
        return sum(e.cents for e in inside if e.cash) / 100
    if metric == "NEAR_LIMIT_CASH":
        return float(sum(is_near_cash(e) for e in inside))
    parties = {e.other_account or e.other_party for e in inside if e.party_first is not None and e.party_first > end - BASELINE_WINDOW}
    return float(len(parties - {None}))


def spread(values: list[float]) -> tuple[float, float]:
    """Output: (the middle, the median absolute deviation) of some values; there must be at least one."""
    middle = median(values)
    return middle, median([abs(v - middle) for v in values])


def robust_z(value: float, middle: float | None, mad: float | None) -> float | None:
    """Output: how far a value is from the middle in units of 1.4826 times the spread, cut at plus and minus 10. When the
    spread is 0 the value is either exactly the middle (nothing to say: empty) or beyond it (the cap, with its sign).
    """
    if middle is None or mad is None:
        return None
    if mad == 0:
        return None if value == middle else (ROBUST_CAP if value > middle else -ROBUST_CAP)
    return max(-ROBUST_CAP, min(ROBUST_CAP, (value - middle) / (MAD_SCALE * mad)))


def maturity_of(history_days: int) -> str:
    """Output: MATURE, YOUNG or NONE for the days of history before the 30-day window."""
    return "MATURE" if history_days >= MATURE_DAYS else "YOUNG" if history_days >= YOUNG_DAYS else "NONE"


def customer_rows(day: int, customer: str, activity: Activity, ownership: Ownership) -> list[dict]:
    """Input: a day, a customer and the shared inputs. Output: one row for each metric (value, baseline, score,
    history and maturity); peer columns are filled later.
    """
    sides: list[Event] = []
    first = None
    for account in ownership.accounts_of(customer, day):
        events = activity.events(account)[0]
        used = [e for e in events if usable(e, day)]
        if used:
            first = used[0].day if first is None else min(first, used[0].day)  # events are in time order
        sides += window(used, [e.day for e in used], day, BASELINE_SPAN)
    history = 0 if first is None else max(0, day - BASELINE_WINDOW - first)
    ends = [day - BASELINE_FIRST_END - BASELINE_STEP * k for k in range((BASELINE_LAST_END - BASELINE_FIRST_END) // BASELINE_STEP + 1)]
    inside = [end for end in ends if first is not None and end - (BASELINE_WINDOW - 1) >= first]
    rows = []
    for metric in METRICS:
        value = measure(metric, sides, day)
        past = [measure(metric, sides, end) for end in inside]
        middle, mad = spread(past) if past else (None, None)
        rows.append({
            "metric_code": metric, "value_30d": value, "base_median": middle, "base_mad": mad, "baseline_windows": len(past),
            "robust_z": robust_z(value, middle, mad), "history_days": history, "maturity": maturity_of(history),
        })
    return rows


def peer_chain(customer: str, day: int, silver: Silver) -> list[str]:
    """Output: the customer's peer group ids from the narrowest to the widest: for a person kind and time as a customer,
    then kind; for a company kind, line of business and time as a customer, then kind and line of business, then kind.
    """
    kind = silver.customer_type.get(customer) or "UNKNOWN"
    onboarded = silver.onboarded.get(customer)
    age = None if onboarded is None else day - onboarded
    band = "TENURE_UNKNOWN" if age is None else "TENURE_UNDER_90" if age < 90 else "TENURE_90_TO_365" if age <= 365 else "TENURE_OVER_365"
    industry = silver.industry.get(customer)
    if industry is None:
        return [f"{kind}|{band}", kind]
    return [f"{kind}|{industry}|{band}", f"{kind}|{industry}", kind]


def assign_peers(members: dict[str, list[str]]) -> dict[str, str]:
    """Input: customer -> peer group ids, narrowest first. Output: customer -> the narrowest group whose category holds
    at least PEER_MIN_MEMBERS customers besides this one; the widest group when none does.
    """
    size: dict[str, int] = defaultdict(int)
    for chain in members.values():
        for g in chain:
            size[g] += 1
    return {c: next((g for g in chain if size[g] > PEER_MIN_MEMBERS), chain[-1]) for c, chain in members.items()}


def median_without(ordered: list[float], value: float) -> float:
    """Input: values in order, at least two, and one of them. Output: the median of the others: exactly one occurrence of
    the value is left out, so others that equal it stay.
    """
    gone, left = bisect_left(ordered, value), len(ordered) - 1
    at = lambda i: ordered[i + (i >= gone)]
    return (at((left - 1) // 2) + at(left // 2)) / 2


def compare_peers(chains: dict[str, list[str]], values: dict[str, float]) -> tuple[dict, dict]:
    """Input: customer -> peer group ids (narrowest first) and customer -> value, for one measure on one month end.

    Output: (group -> (members, middle, spread) of its whole category, for each group a customer was given;
    customer -> the peer columns of its baseline row). With fewer than PEER_MIN_MEMBERS others the middle, spread and
    score are empty: not judged, which is never the same as normal (D-006).

    Each category is put in order once, so that leaving one customer out costs a lookup and not a new sort: removing
    one value can only give three different medians, and the distances are put in order once for each.
    """
    group = assign_peers(chains)
    category: dict[str, list[float]] = {g: [] for g in group.values()}
    for customer, chain in chains.items():
        for g in chain:
            if g in category:
                category[g].append(values[customer])
    ordered = {g: sorted(found) for g, found in category.items()}
    described = {g: (len(found), *spread(found)) for g, found in ordered.items()}
    distances: dict[tuple[str, float], list[float]] = {}
    compared = {}
    for customer, g in group.items():
        value, others = values[customer], len(ordered[g]) - 1
        middle = mad = None
        if others >= PEER_MIN_MEMBERS:
            middle = median_without(ordered[g], value)
            if (g, middle) not in distances:
                distances[g, middle] = sorted(abs(v - middle) for v in ordered[g])
            mad = median_without(distances[g, middle], abs(value - middle))
        compared[customer] = {
            "peer_group_id": g, "peer_count": others, "peer_median": middle, "peer_mad": mad,
            "peer_z": robust_z(value, middle, mad),
        }
    return described, compared
