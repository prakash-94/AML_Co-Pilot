"""The second, independent calculation of the F2 group 4a values, straight from Silver (D-161).

It shares nothing with the builder except the definitions in words: it does not read F1's account_activity or any F2
table. It builds its own view of the payments from Silver (`reference.World`, itself independent of F1's SQL), matches
money out to money in with a day-by-day simulation, and works every value out from first principles for a sample of
subjects. `compare` then sets its numbers against the stored rows.
"""

from collections import defaultdict
from datetime import date, timedelta
from itertools import pairwise
from statistics import median

from aml_platform.gold import NEAR_THRESHOLD_LOW, REPORTING_THRESHOLD, Places
from aml_platform.gold.f2 import (
    BASELINE_FIRST_END,
    BASELINE_LAST_END,
    BASELINE_STEP,
    BASELINE_WINDOW,
    DWELL_HOURS,
    LARGE_PAYEE_FLOOR_USD,
    LARGE_PAYEE_MULTIPLE,
    MAD_SCALE,
    MATURE_DAYS,
    MAX_PATH_HOPS,
    MIN_CASH_DEPOSITS_FOR_GAPS,
    PATHS_PER_START,
    PEER_MIN_MEMBERS,
    ROBUST_CAP,
    YOUNG_DAYS,
    schema,
)
from aml_platform.gold.f2.flows import path_id
from aml_platform.gold.reference import Side, World, as_day, cents, read_payments

TOLERANCE = 1e-6


def near(s: Side) -> bool:
    """Output: a cash deposit of at least 7,000 and under 10,000 dollars."""
    return s.kind == "CASH_DEPOSIT" and NEAR_THRESHOLD_LOW * 100 <= s.cents < REPORTING_THRESHOLD * 100


def ratio(a, b):
    """Output: a / b, or None when b is nothing."""
    return None if not b else a / b


class Second(World):
    """Works the F2 values out again, for chosen subjects and days."""

    def __init__(self, run_sql, places: Places):
        """Input: a SQL runner and the places. Reads allowed Silver tables only."""
        super().__init__(run_sql, places)
        t = places.silver_table
        self.industry_of = {r["business_id"]: r["industry_code"] for r in run_sql(f"SELECT business_id, industry_code FROM {t('business')}")}
        self.first_party_seen = {r["counterparty_id"]: as_day(r["first_seen_date"]) for r in run_sql(f"SELECT counterparty_id, first_seen_date FROM {t('counterparty')}")}
        self._links: dict[str, list[dict]] = {}
        self._payments = {r["transaction_id"]: r for r in read_payments(run_sql, places)}
        self._with_party: dict[tuple[str, str], list[Side]] = defaultdict(list)  # (account, party) -> real payment sides
        self._deposits_by_person: dict[str, list[Side]] = defaultdict(list)
        for account, sides in self.sides.items():
            for s in sides:
                if s.real and s.party is not None:
                    self._with_party[(account, s.party)].append(s)
                if s.kind == "CASH_DEPOSIT" and s.direction == "IN" and s.conductor:
                    self._deposits_by_person[s.conductor].append(s)

    def first_dealt(self, account: str, party: str, recorded: date) -> date | None:
        """Output: the earliest day of a payment of the account with the party that the bank had recorded by the day."""
        days = [s.day for s in self._with_party.get((account, party), ()) if s.recorded <= recorded]
        return min(days) if days else None

    # Matching money out to money in, simulated one recording day at a time.
    def links(self, account: str) -> list[dict]:
        """Output: the account's flow links as dictionaries with the payment ids, the day recorded, the dollars in cents and
        the delay in hours, found by playing the account's history forward day by day.
        """
        if account in self._links:
            return self._links[account]
        real = [s for s in self.sides.get(account, ()) if s.real]
        lots = sorted((s for s in real if s.direction == "IN"), key=lambda s: (s.second, s.transaction))
        left = {s.transaction: s.cents for s in lots}
        made = []
        for recorded in sorted({s.recorded for s in real if s.direction == "OUT"}):
            for out in sorted((s for s in real if s.direction == "OUT" and s.recorded == recorded), key=lambda s: (s.second, s.transaction)):
                need = out.cents
                for lot in lots:
                    if need == 0:
                        break
                    hours = (out.second - lot.second) / 3600
                    if lot.recorded > recorded or hours < 0 or hours > DWELL_HOURS or left[lot.transaction] == 0:
                        continue
                    take = min(need, left[lot.transaction])
                    left[lot.transaction] -= take
                    need -= take
                    made.append({"account": account, "into": lot.transaction, "out": out.transaction, "day": recorded, "cents": take,
                                 "hours": round(hours, 6), "party": out.party, "other_account": out.other_account})
        self._links[account] = made
        return made

    def onward(self, account: str, day: date, inflows: list[Side]) -> list[dict]:
        """Output: the links putting these inflows onward by payments out recorded by the day and still counted then."""
        ids = {s.transaction for s in inflows}
        out_side = {s.transaction: s for s in self.sides.get(account, ()) if s.direction == "OUT"}
        return [k for k in self.links(account) if k["into"] in ids and k["day"] <= day and out_side[k["out"]].usable(day)]

    def paths(self) -> dict[str, dict]:
        """Output: path id -> the values of its flow_path row, found again from the simulated links of every account. A
        path is two to four payments, each paid on through a link; it starts at a payment no link produced; at most 50
        paths are kept for one start, and all paths of a start that has more are marked cut short.
        """
        after, made_by = defaultdict(list), defaultdict(int)
        for account in sorted(self.sides):
            for k in self.links(account):
                after[k["into"]].append(k)
                made_by[k["out"]] += 1
        for found in after.values():
            found.sort(key=lambda k: (k["out"], k["account"]))
        found_paths: dict[str, dict] = {}

        def grow(chain: list[dict], bucket: list) -> None:
            """Adds the chain to the bucket, then every way of extending it by one more payment."""
            bucket.append(chain)
            if len(chain) + 1 < MAX_PATH_HOPS:
                for nxt in after.get(chain[-1]["out"], []):
                    grow([*chain, nxt], bucket)

        for start in sorted(after):
            if made_by.get(start):
                continue
            bucket: list = []
            for first in after[start]:
                grow([first], bucket)
            over = len(bucket) > PATHS_PER_START
            for chain in bucket[:PATHS_PER_START]:
                txns = [chain[0]["into"], *(k["out"] for k in chain)]
                found_paths[path_id(txns)] = self.path_values(chain, txns, made_by, after, over)
        return found_paths

    def path_values(self, chain: list[dict], txns: list[str], made_by: dict, after: dict, cut: bool) -> dict:
        """Output: the values of one path's row."""
        pays = [self._payments[t] for t in txns]
        first, last = pays[0], pays[-1]
        ends = [first["originator_account_id"], *(p["beneficiary_account_id"] for p in pays)]
        seen = [a for a in ends if a]
        kind = "CHAIN"
        if len(set(seen)) < len(seen):
            kind = "CYCLE"
        elif any(sum(1 for k in after[t] if k["day"] <= chain[-1]["day"]) > 1 for t in txns[:-1]):
            kind = "SPLIT"
        elif any(made_by[t] > 1 for t in txns[1:]):
            kind = "MERGE"
        return {
            "hops": len(txns), "as_of_date": chain[-1]["day"].isoformat(), "truncated": cut, "path_type": kind,
            "start_amount_usd": cents(first["amount_usd"]) / 100, "end_amount_usd": cents(last["amount_usd"]) / 100,
            "origin_node_id": first["originator_account_id"] or first["originator_counterparty_id"],
            "end_node_id": last["beneficiary_account_id"] or last["beneficiary_counterparty_id"],
            "total_hours": round((int(last["second"]) - int(first["second"])) / 3600, 6),
            "crosses_border": any(p["originator_country_code"] and p["beneficiary_country_code"] and p["originator_country_code"] != p["beneficiary_country_code"] for p in pays),
        }

    # The account signals.
    def account_values(self, account: str, day: date) -> dict:
        """Output: every signal_account_daily value (money in cents, as `*_cents`) for an account and a day."""
        used = self.usable_sides([account], day, 90)
        within = lambda n: [s for s in used if s.day > day - timedelta(days=n)]
        d3, d7, d14, d30 = within(3), within(7), within(14), within(30)
        cents = lambda rows, way: sum(s.cents for s in rows if s.direction == way)
        deposits = sorted((s for s in used if s.kind == "CASH_DEPOSIT" and s.direction == "IN"), key=lambda s: (s.second, s.transaction))
        gaps = [(b.second - a.second) / 3600 for a, b in pairwise(deposits)]
        cv = None
        if len(deposits) >= MIN_CASH_DEPOSITS_FOR_GAPS and sum(gaps) > 0:
            mean = sum(gaps) / len(gaps)
            cv = (sum((g - mean) ** 2 for g in gaps) / len(gaps)) ** 0.5 / mean
        nears = [s.day for s in used if near(s)]
        inflows = [s for s in d30 if s.direction == "IN"]
        links = self.onward(account, day, inflows)
        total_in = cents(d30, "IN")
        fwd = lambda hours: ratio(sum(k["cents"] for k in links if k["hours"] <= hours), total_in)
        weights = sorted((k["hours"], k["cents"]) for k in links)
        quantile = lambda q: lower_quantile(weights, q)
        by_party: dict = defaultdict(int)
        for k in links:
            if k["party"] is not None:
                by_party[k["party"]] += k["cents"]
        first = lambda s: self.first_dealt(account, s.party, s.recorded)
        new = lambda s, n: s.party is not None and first(s) is not None and first(s) > day - timedelta(days=n)
        outside = {s.party for s in d30 if s.party and not s.other_account}
        late = [s for s in d30 if (s.recorded - s.day).days > 1]
        opened = as_day(self.accounts[account]["opened_date"]) if account in self.accounts else None
        in30, out30 = cents(d30, "IN"), cents(d30, "OUT")
        return {
            "tx_count_3d": len(d3), "tx_count_14d": len(d14),
            "in_cents_3d": cents(d3, "IN"), "in_cents_14d": cents(d14, "IN"), "out_cents_3d": cents(d3, "OUT"), "out_cents_14d": cents(d14, "OUT"),
            "near_cash_count_3d": sum(near(s) for s in d3), "near_cash_count_14d": sum(near(s) for s in d14),
            "max_near_cash_in_any_7d_90d": max((sum(1 for x in nears if end - timedelta(days=7) < x <= end) for end in nears), default=0),
            "tx_burst_ratio_7d_90d": ratio(len(d7), len(used) * 7 / 90),
            "in_burst_ratio_7d_90d": ratio(cents(d7, "IN"), cents(used, "IN") * 7 / 90),
            "out_burst_ratio_7d_90d": ratio(cents(d7, "OUT"), cents(used, "OUT") * 7 / 90),
            "peak_day_tx_count_30d": max((sum(1 for s in d30 if s.day == x) for x in {s.day for s in d30}), default=0),
            "active_days_30d": len({s.day for s in d30}), "cash_gap_cv_90d": cv,
            "round_amount_share_30d": ratio(sum(1 for s in d30 if s.cents % 10000 == 0), len(d30)),
            "forwarded_share_24h": fwd(24), "forwarded_share_72h": fwd(72), "forwarded_share_7d": fwd(168),
            "retained_share_30d": None if fwd(168) is None else max(0.0, 1 - fwd(168)),
            "dwell_p25_hours_30d": quantile(0.25), "dwell_p50_hours_30d": quantile(0.5), "dwell_p75_hours_30d": quantile(0.75),
            "forwarded_to_top_party_share_30d": ratio(max(by_party.values(), default=0), sum(k["cents"] for k in links)),
            "net_flow_ratio_30d": ratio(in30 - out30, in30 + out30),
            "new_payee_value_share_30d": ratio(sum(s.cents for s in d30 if s.direction == "OUT" and new(s, 30)), out30),
            "new_payer_value_share_30d": ratio(sum(s.cents for s in d30 if s.direction == "IN" and new(s, 30)), in30),
            "distinct_new_payees_7d": len({s.party for s in d7 if s.direction == "OUT" and new(s, 7)}),
            "distinct_new_payers_7d": len({s.party for s in d7 if s.direction == "IN" and new(s, 7)}),
            "first_time_payee_large_count_30d": self.large_first_payments(account, d30, used),
            "bank_new_counterparty_share_30d": ratio(sum(1 for p in outside if (self.first_party_seen.get(p) or date.min) > day - timedelta(days=30)), len(outside)),
            "account_age_days": None if opened is None else (day - opened).days,
            "dormant_days_before_activity": max((q for s in used if s.recorded == day and (q := self.quiet_days_before(s)) is not None), default=None),
            "late_recorded_share_30d": ratio(len(late), len(d30)),
            "max_record_lag_days_30d": max(((s.recorded - s.day).days for s in d30), default=None),
            "complete_30d": self.complete(day, 30), "complete_90d": self.complete(day, 90),
        }

    def large_first_payments(self, account: str, d30: list[Side], used: list[Side]) -> int:
        """Output: payments out in 30 days that were the first to their payee and large against the account's own history."""
        found = 0
        for s in d30:
            if s.direction != "OUT" or s.party is None or self.first_dealt(account, s.party, s.recorded) != s.day:
                continue
            if any(o.direction == "OUT" and o.party == s.party and (o.second, o.transaction) < (s.second, s.transaction) for o in used):
                continue
            before = [o.cents for o in used if (o.second, o.transaction) < (s.second, s.transaction) and o.day > s.day - timedelta(days=90)]
            found += s.cents >= max(LARGE_PAYEE_FLOOR_USD * 100, LARGE_PAYEE_MULTIPLE * median(before) if before else 0)
        return found

    # The customer signals.
    def customer_values(self, customer: str, day: date) -> dict:
        """Output: every signal_customer_daily value for a customer and a day."""
        mine = self.owned(customer, day)
        used = self.usable_sides(mine, day, 90)
        within = lambda n: [s for s in used if s.day > day - timedelta(days=n)]
        w7, w30, w90 = within(7), within(30), within(90)
        who = lambda rows: {s.conductor for s in rows if s.kind == "CASH_DEPOSIT" and s.direction == "IN" and s.conductor}
        moved = [s for s in w7 if s.direction == "OUT" and s.other_account in mine]
        onward = 0
        for t in moved:
            into = [s for s in self.sides[t.other_account] if s.transaction == t.transaction and s.direction == "IN"]
            for k in self.onward(t.other_account, day, into):
                onward += 0 if (k["other_account"] in mine) else k["cents"]
        others = set()
        for token in who(w30):
            for s in self._deposits_by_person.get(token, ()):
                if s.usable(day) and day - timedelta(days=30) < s.day <= day:
                    others |= set(self.holders(s.account, day, ("PRIMARY", "JOINT")))
        late = [s for s in w30 if (s.recorded - s.day).days > 1]
        return {
            "own_accounts_active_7d": len({s.account for s in w7}),
            "new_accounts_30d": sum(1 for a in mine if as_day(self.accounts[a]["opened_date"]) > day - timedelta(days=30)),
            "cross_account_forward_share_7d": ratio(onward, sum(s.cents for s in moved)),
            "cash_conductors_all_accounts_7d": len(who(w7)) or None, "cash_conductors_all_accounts_30d": len(who(w30)) or None,
            "cash_conductors_all_accounts_90d": len(who(w90)) or None,
            "shared_conductor_customers_30d": len(others - {customer}),
            "shared_device_customers_7d": self.devices_shared(customer, day, 7), "shared_device_customers_30d": self.devices_shared(customer, day, 30),
            "shared_device_customers_90d": self.devices_shared(customer, day, 90),
            "late_recorded_share_30d": ratio(len(late), len(w30)),
            "complete_30d": self.complete(day, 30), "complete_90d": self.complete(day, 90),
        }

    def devices_shared(self, customer: str, day: date, length: int) -> int:
        """Output: other customers with a session on a device the customer used, both within the window."""
        start = day - timedelta(days=length)
        mine = {s["device_id"] for s in self.sessions_of.get(customer, ()) if s["device_id"] and start < as_day(s["session_date"]) <= day}
        found = {s["customer_id"] for d in mine for s in self.on_device.get(d, ()) if start < as_day(s["session_date"]) <= day}
        return len(found - {customer})

    # Baselines.
    def metric(self, name: str, sides: list[Side], end: date) -> float:
        """Output: a customer's measure over the 30 days ending on a day."""
        inside = [s for s in sides if end - timedelta(days=BASELINE_WINDOW) < s.day <= end]
        if name == "IN_USD":
            return sum(s.cents for s in inside if s.direction == "IN") / 100
        if name == "OUT_USD":
            return sum(s.cents for s in inside if s.direction == "OUT") / 100
        if name == "TX_COUNT":
            return float(len(inside))
        if name == "CASH_USD":
            return sum(s.cents for s in inside if s.kind in ("CASH_DEPOSIT", "CASH_WITHDRAWAL")) / 100
        if name == "NEAR_LIMIT_CASH":
            return float(sum(near(s) for s in inside))
        start = end - timedelta(days=BASELINE_WINDOW)
        fresh = set()
        for s in inside:
            seen = None if s.party is None else self.first_dealt(s.account, s.party, s.recorded)
            if s.party is not None and seen is not None and seen > start:
                fresh.add(s.party)
        return float(len(fresh))

    def baseline_values(self, customer: str, day: date) -> dict[str, dict]:
        """Output: metric -> value, baseline, score, history and maturity for a customer and a day."""
        mine = self.owned(customer, day)
        every = [s for a in mine for s in self.sides.get(a, ()) if s.usable(day)]
        sides = [s for s in every if s.day > day - timedelta(days=BASELINE_LAST_END + BASELINE_WINDOW)]
        first = min((s.day for s in every), default=None)
        history = 0 if first is None else max(0, (day - timedelta(days=BASELINE_WINDOW) - first).days)
        ends = [day - timedelta(days=BASELINE_FIRST_END + BASELINE_STEP * k) for k in range(18)]
        ends = [e for e in ends if first is not None and e - timedelta(days=BASELINE_WINDOW - 1) >= first and e >= day - timedelta(days=BASELINE_LAST_END)]
        found = {}
        for name in schema.METRICS:
            value = self.metric(name, sides, day)
            past = [self.metric(name, sides, e) for e in ends]
            mid = median(past) if past else None
            mad = median([abs(v - mid) for v in past]) if past else None
            found[name] = {"value_30d": value, "base_median": mid, "base_mad": mad, "baseline_windows": len(past),
                           "robust_z": self.z(value, mid, mad), "history_days": history,
                           "maturity": "MATURE" if history >= MATURE_DAYS else "YOUNG" if history >= YOUNG_DAYS else "NONE"}
        return found

    @staticmethod
    def z(value: float, mid: float | None, mad: float | None) -> float | None:
        """Output: the robust score, cut at plus and minus 10; empty when there is no baseline or nothing to say."""
        if mid is None:
            return None
        if mad == 0:
            return None if value == mid else (ROBUST_CAP if value > mid else -ROBUST_CAP)
        return max(-ROBUST_CAP, min(ROBUST_CAP, (value - mid) / (MAD_SCALE * mad)))

    def peer_groups(self, day: date, customers: list[str]) -> tuple[dict[str, str], dict[str, list[str]]]:
        """Output: (customer -> peer group on a month end; group -> everyone its category holds). A group is widened until
        it holds enough customers besides the one in question.
        """
        chains = {}
        for c in customers:
            row = self.customers[c]
            kind = row["customer_type"]
            age = (day - as_day(row["onboarding_date"])).days
            band = "TENURE_UNDER_90" if age < 90 else "TENURE_90_TO_365" if age <= 365 else "TENURE_OVER_365"
            industry = self.industry_of.get(row["business_id"]) if row["business_id"] else None
            chains[c] = [f"{kind}|{band}", kind] if industry is None else [f"{kind}|{industry}|{band}", f"{kind}|{industry}", kind]
        category = defaultdict(list)
        for c, chain in chains.items():
            for g in chain:
                category[g].append(c)
        given = {
            c: next((g for g in chain if len(category[g]) - 1 >= PEER_MIN_MEMBERS), chain[-1])  # c is in it once
            for c, chain in chains.items()
        }
        return given, {g: category[g] for g in set(given.values())}


def compared_with_others(subject: str, members: list[str], values: dict[str, float]) -> tuple[int, float | None, float | None]:
    """Input: a customer, everyone in their category and each one's value. Output: (how many others there are, their
    middle, their typical spread), by listing the others and sorting them every time; both figures empty under 20 others.
    Deliberately the simple way: it is what the builder's faster one is set against.
    """
    others = [values[c] for c in members if c != subject]
    if len(others) < PEER_MIN_MEMBERS:
        return len(others), None, None
    middle = median(others)
    return len(others), middle, median(abs(v - middle) for v in others)


def lower_quantile(pairs: list[tuple[float, int]], q: float) -> float | None:
    """Input: (value, weight) pairs in order of value and a quantile. Output: the first value at which the weight so far
    reaches the quantile's share of all the weight; None without weight.
    """
    whole = sum(weight for _, weight in pairs)
    so_far = 0
    for value, weight in pairs:
        so_far += weight
        if so_far >= q * whole:
            return value
    return None


def truth(value) -> bool:
    """Output: a stored or calculated true/false as a bool."""
    return str(value).lower() in ("1", "true", "t")


def same(stored, expected) -> bool:
    """Output: whether a stored value and a recalculated one agree: numbers within a tiny tolerance, flags as flags,
    anything else as text.
    """
    if stored is None or expected is None:
        return stored is None and expected is None
    if isinstance(expected, bool) or isinstance(stored, bool) or {str(stored).lower(), str(expected).lower()} & {"true", "false"}:
        return truth(stored) == truth(expected)
    try:
        return abs(float(stored) - float(expected)) <= TOLERANCE * (1 + abs(float(expected)))
    except ValueError:
        return str(stored) == str(expected)


def differences(table: str, stored: dict, expected: dict) -> list[str]:
    """Input: a table name, a stored row and the recalculated values (money as `*_cents`). Output: what differs."""
    out = []
    for key, want in expected.items():
        name = key.replace("_cents_", "_usd_") if "_cents_" in key else key
        got = stored[name]
        want = want / 100 if "_cents_" in key and want is not None else want
        if not same(got, want):
            out.append(f"{table} {stored.get('account_id') or stored.get('customer_id')} {stored.get('as_of_date')} {name}: stored {got}, recalculated {want}")
    return out

