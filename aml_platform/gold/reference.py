"""A second calculator: the same Gold values worked out again in plain Python, from Silver.

It shares no calculation with the SQL that builds Gold: only the definitions (the constants) and the
list of Silver tables Gold may read. For a sample of accounts and customers it works out every
window total and feature on all their days, and the whole network table, and compares them with what
Gold stored. It holds the Silver rows it reads in memory, so it suits data of pilot and normal size,
not far beyond. See D-109.
"""

import hashlib
import math
import re
from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

from aml_platform.gold import (
    CIRCLE_DAYS,
    DORMANT_DAYS,
    DWELL_LIMIT_HOURS,
    FEATURE_SET_VERSION,
    LINEAGE_NAMES,
    LONGEST_WINDOW,
    NEAR_THRESHOLD_LOW,
    OWNING_ROLES,
    PLACE_IDLE_DAYS,
    RAPID_HOURS,
    REPORTING_THRESHOLD,
    SHARED_WINDOW_DAYS,
    WINDOWS,
    Places,
    schema,
)
from aml_platform.quality.checks import Result

SAMPLE = 100  # accounts and customers drawn by a fixed scramble of their ids
EXTRA = 3  # more subjects for each rare fact, so that the sample is not all zeros
EXAMPLES = 10  # differences kept to show what went wrong
SAFE_ID = re.compile(r"[A-Za-z0-9_\-]+")
RARE = ("circles_2step_30d", "circles_3step_30d", "dormant_returns_30d", "near_cash_count_90d")
CASH = ("CASH_DEPOSIT", "CASH_WITHDRAWAL")
HOUR = 3600.0


@dataclass(frozen=True)
class Side:
    """One side of one payment, seen from one of our accounts. Money is held in whole cents."""

    transaction: str
    account: str
    direction: str
    second: int
    day: date
    kind: str
    cents: int
    other_account: str | None
    party: str | None
    other_country: str | None
    own_country: str | None
    location: str | None
    conductor: str | None
    rejected: bool
    reversal: bool
    recorded: date | None
    reversed_on: date | None

    @property
    def real(self) -> bool:
        """Output: whether this was a payment that went through when it was recorded."""
        return self.recorded is not None and not self.rejected and not self.reversal

    def usable(self, day: date) -> bool:
        """Output: whether a fact for that day may use this payment."""
        return self.real and self.recorded <= day and (self.reversed_on is None or self.reversed_on > day)


def as_day(value) -> date | None:
    """Input: a date or its text. Output: the date, or None."""
    return None if value is None else date.fromisoformat(str(value)[:10])


def cents(value) -> int:
    """Input: dollars or None. Output: whole cents (None counts as nothing)."""
    return 0 if value is None else round(float(value) * 100)


def in_force(row: dict, day: date) -> bool:
    """Output: whether a dated version was in force on a day."""
    end = as_day(row["valid_to"])
    return as_day(row["valid_from"]) <= day and (end is None or end > day)


def grouped(rows, key: str) -> dict:
    """Output: rows gathered by one column."""
    found = defaultdict(list)
    for row in rows:
        found[row[key]].append(row)
    return found


def _read(run_sql, places: Places, table: str, columns: str) -> list[dict]:
    """Output: the named columns of one allowed Silver table."""
    return run_sql(f"SELECT {columns} FROM {places.silver_table(table)}")


def read_payments(run_sql, places: Places) -> list[dict]:
    """Output: every Silver payment with the columns this calculator needs."""
    columns = (
        "`transaction_id`, `originator_account_id`, `beneficiary_account_id`, `originator_counterparty_id`, "
        "`beneficiary_counterparty_id`, `originator_country_code`, `beneficiary_country_code`, "
        "`transaction_type`, `amount_usd`, `event_date`, unix_timestamp(`event_ts`) AS `second`, "
        "to_date(`posted_ts`) AS `recorded`, `transaction_status`, `reversal_of_transaction_id`, "
        "`location_id`, `conductor_token`"
    )
    return _read(run_sql, places, "payment_transaction", columns)


def make_sides(payments: list[dict]) -> list[Side]:
    """Output: each payment once for the paying account and once for the receiving account."""
    reversed_on: dict[str, date] = {}
    for p in payments:
        original, when = p["reversal_of_transaction_id"], as_day(p["recorded"])
        if original and when and p["transaction_status"] != "REJECTED":
            reversed_on[original] = min(when, reversed_on.get(original, when))
    found = []
    for p in payments:
        for direction, mine, other in (("OUT", "originator", "beneficiary"), ("IN", "beneficiary", "originator")):
            if p[f"{mine}_account_id"] is None:
                continue
            found.append(
                Side(
                    p["transaction_id"],
                    p[f"{mine}_account_id"],
                    direction,
                    int(p["second"]),
                    as_day(p["event_date"]),
                    p["transaction_type"],
                    cents(p["amount_usd"]),
                    p[f"{other}_account_id"],
                    p[f"{other}_account_id"] or p[f"{other}_counterparty_id"],
                    p[f"{other}_country_code"],
                    p[f"{mine}_country_code"],
                    p["location_id"],
                    p["conductor_token"],
                    p["transaction_status"] == "REJECTED",
                    p["reversal_of_transaction_id"] is not None,
                    as_day(p["recorded"]),
                    reversed_on.get(p["transaction_id"]),
                )
            )
    return found


class World:
    """Everything read from Silver, arranged for looking things up."""

    def __init__(self, run_sql, places: Places):
        """Input: a SQL runner and the places. Reads only allowed Silver tables."""
        sides = make_sides(read_payments(run_sql, places))
        self.sides = defaultdict(list)
        self.transfers = defaultdict(list)
        for s in sides:
            self.sides[s.account].append(s)
            if s.real and s.direction == "OUT" and s.other_account:
                self.transfers[s.account].append(s)
        self.first_day = min(s.day for s in sides)
        last = max(s.recorded for s in sides if s.recorded)
        self.month_ends = sorted(
            {min(s.recorded.replace(day=monthrange(s.recorded.year, s.recorded.month)[1]), last) for s in sides if s.recorded}
        )
        read = lambda table, columns: _read(run_sql, places, table, columns)
        self.accounts = {r["account_id"]: r for r in read("account", "`account_id`, `opened_date`, `closed_date`")}
        holders = read("account_holder", "`account_id`, `customer_id`, `holder_role`, `valid_from`, `valid_to`")
        self.holders_of = grouped(holders, "account_id")
        self.holdings_of = grouped(holders, "customer_id")
        columns = "`customer_id`, `customer_type`, `business_id`, `residence_country_code`, `onboarding_date`, `address_token`"
        self.customers = {r["customer_id"]: r for r in read("customer", columns)}
        self.at_address = grouped([r for r in self.customers.values() if r["address_token"]], "address_token")
        self.kyc = grouped(read("kyc_profile", "`customer_id`, `valid_from`, `valid_to`, `expected_monthly_volume_usd`"), "customer_id")
        self.business = {r["business_id"]: r["expected_monthly_cash_usd"] for r in read("business", "`business_id`, `expected_monthly_cash_usd`")}
        self.high_risk = {r["country_code"] for r in read("country", "`country_code`, `jurisdiction_risk`") if r["jurisdiction_risk"] == "HIGH"}
        sessions = read("digital_session", "`session_id`, `customer_id`, `device_id`, `session_date`, `ip_id`")
        self.sessions_of = grouped(sessions, "customer_id")
        self.on_device = grouped(sessions, "device_id")
        self.ip_country = {r["ip_id"]: r["ip_country_code"] for r in read("ip_address", "`ip_id`, `ip_country_code`")}
        self._once: dict = {}

    # Facts about one payment side.

    def hours_since_inflow(self, out: Side) -> float | None:
        """Output: hours since the latest money in that was known when this payment out was recorded."""
        if out.direction != "OUT" or not out.real:
            return None
        key = ("hours", out.transaction, out.account)
        if key not in self._once:
            earliest = out.day - timedelta(days=DWELL_LIMIT_HOURS // 24 + 1)
            seconds = [
                s.second
                for s in self.sides[out.account]
                if s.direction == "IN" and s.usable(out.recorded) and s.second <= out.second and s.day >= earliest
            ]
            hours = (out.second - max(seconds)) / HOUR if seconds else None
            self._once[key] = hours if hours is not None and hours <= DWELL_LIMIT_HOURS else None
        return self._once[key]

    def place_was_new(self, side: Side) -> bool:
        """Output: whether this cash place had not been used before, or not for a long time, going by
        the payments the bank had recorded when it recorded this one.
        """
        earlier = [
            s.day
            for s in self.sides[side.account]
            if s.real and s.recorded <= side.recorded and s.kind in CASH
            and s.location == side.location and s.day < side.day
        ]
        return not earlier or (side.day - max(earlier)).days > PLACE_IDLE_DAYS

    def quiet_days_before(self, side: Side) -> int | None:
        """Output: quiet days before this payment's day, going by the payments the bank had recorded
        when it recorded this one.
        """
        earlier = [
            s.day for s in self.sides[side.account]
            if s.real and s.recorded <= side.recorded and s.day < side.day
        ]
        return (side.day - max(earlier)).days - 1 if earlier else None

    def first_seen(self, account: str, day: date, matches) -> date | None:
        """Output: the earliest day of a matching payment of the account recorded by the given day."""
        days = [s.day for s in self.sides[account] if s.real and s.recorded <= day and matches(s)]
        return min(days) if days else None

    def circle_known(self, out: Side, steps: int) -> date | None:
        """Output: the first day this transfer was known to have come back in so many transfers."""
        if out.direction != "OUT" or not out.real or not out.other_account:
            return None
        key = ("circle", steps, out.transaction)
        if key not in self._once:
            limit = out.day + timedelta(days=CIRCLE_DAYS)
            onward = lambda before: (
                s for s in self.transfers[before.other_account] if s.second > before.second and s.day <= limit
            )
            if steps == 2:
                paths = [[out, back] for back in onward(out) if back.other_account == out.account]
            else:
                paths = [
                    [out, middle, back]
                    for middle in onward(out)
                    if middle.other_account not in (out.account, out.other_account)
                    for back in onward(middle)
                    if back.other_account == out.account
                ]
            known = []
            for path in paths:
                when = max(leg.recorded for leg in path)
                if all(leg.usable(when) for leg in path):
                    known.append(when)
            self._once[key] = min(known) if known else None
        return self._once[key]

    # Who owns what, and on which days there are rows.

    def holders(self, account: str, day: date, roles: tuple) -> list[str]:
        """Output: the customers holding an account in one of these roles on a day."""
        return [h["customer_id"] for h in self.holders_of.get(account, ()) if h["holder_role"] in roles and in_force(h, day)]

    def owned(self, customer: str, day: date) -> set[str]:
        """Output: the accounts that count as a customer's own on a day."""
        return {h["account_id"] for h in self.holdings_of.get(customer, ()) if h["holder_role"] in OWNING_ROLES and in_force(h, day)}

    def account_days(self) -> dict[str, set]:
        """Output: account -> days with a row: recorded activity, and month ends while open."""
        found = defaultdict(set)
        for account, sides in self.sides.items():
            found[account] |= {s.recorded for s in sides if s.recorded and not s.rejected}
        for account, row in self.accounts.items():
            opened, closed = as_day(row["opened_date"]), as_day(row["closed_date"])
            found[account] |= {m for m in self.month_ends if opened <= m and (closed is None or closed >= m)}
        return {a: days for a, days in found.items() if days}

    def customer_days(self, account_days: dict) -> dict[str, set]:
        """Output: customer -> days on which an account they own has a row."""
        found = defaultdict(set)
        for account, days in account_days.items():
            for day in days:
                for customer in self.holders(account, day, OWNING_ROLES):
                    found[customer].add(day)
        return dict(found)

    def account_type(self, account: str, day: date) -> str | None:
        """Output: the type of the account's primary holder on a day."""
        kinds = [self.customers[c]["customer_type"] for c in self.holders(account, day, ("PRIMARY",)) if c in self.customers]
        return max(kinds) if kinds else None

    # The totals.

    def usable_sides(self, accounts, day: date, window: int) -> list[Side]:
        """Output: the accounts' payment sides a fact for this day and window may use."""
        start = day - timedelta(days=window)
        return [s for a in accounts for s in self.sides.get(a, ()) if start < s.day <= day and s.usable(day)]

    def money_out(self, accounts, day: date) -> float:
        """Output: dollars paid out in 30 days."""
        return sum(s.cents for s in self.usable_sides(accounts, day, 30) if s.direction == "OUT") / 100

    def totals(self, accounts, day: date, own: set | None) -> dict:
        """Input: the accounts, the day and the customer's own accounts (None for one account).

        Output: every window total by its column name.
        """
        every = self.usable_sides(accounts, day, LONGEST_WINDOW)
        last = lambda days: [s for s in every if s.day > day - timedelta(days=days)]
        week, month = last(7), last(30)
        other = lambda s: own is None or s.other_account not in own
        found = {}
        for w in WINDOWS:
            rows = last(w)
            found[f"tx_count_{w}d"] = len(rows)
            found[f"in_usd_{w}d"] = sum(s.cents for s in rows if s.direction == "IN") / 100
            found[f"out_usd_{w}d"] = sum(s.cents for s in rows if s.direction == "OUT") / 100
        deposits = lambda rows: [s for s in rows if s.kind == "CASH_DEPOSIT"]
        outs = [s for s in month if s.direction == "OUT"]
        parties = lambda rows, way: len(
            {s.party for s in rows if s.direction == way and s.kind not in CASH and s.party and other(s)}
        )
        hours = [(s, self.hours_since_inflow(s)) for s in outs]
        held = [h for _, h in hours if h is not None]
        conductors = {s.conductor for s in deposits(month) if s.conductor}
        cash = [s for s in month if s.kind in CASH]
        new_parties = {
            s.party
            for s in month
            if s.party and other(s)
            and self.first_seen(s.account, s.recorded, lambda o, s=s: o.party == s.party)
            > day - timedelta(days=30)
        }
        new_places = {s.location for s in month if s.location and s.kind in CASH and self.place_was_new(s)}
        quiet = [(s, self.quiet_days_before(s)) for s in month]
        round_trips = lambda steps: sum(
            1 for s in outs if (known := self.circle_known(s, steps)) is not None and known <= day
        )
        by_party: dict[str, int] = defaultdict(int)
        for s in outs:
            if s.party and other(s):
                by_party[s.party] += s.cents
        found.update(
            {
                "cash_in_count_7d": len(deposits(week)),
                "cash_in_usd_7d": sum(s.cents for s in deposits(week)) / 100,
                "cash_in_usd_30d": sum(s.cents for s in deposits(month)) / 100,
                "cash_usd_30d": sum(s.cents for s in cash) / 100,
                "near_cash_count_90d": sum(
                    1 for s in deposits(every) if NEAR_THRESHOLD_LOW * 100 <= s.cents < REPORTING_THRESHOLD * 100
                ),
                "near_cash_count_30d": sum(
                    1 for s in deposits(month) if NEAR_THRESHOLD_LOW * 100 <= s.cents < REPORTING_THRESHOLD * 100
                ),
                "near_cash_count_7d": sum(
                    1 for s in deposits(week) if NEAR_THRESHOLD_LOW * 100 <= s.cents < REPORTING_THRESHOLD * 100
                ),
                "cash_places_30d": len({s.location for s in cash if s.location}),
                "cash_conductors_30d": len(conductors) or None,
                "senders_30d": parties(month, "IN"),
                "recipients_30d": parties(month, "OUT"),
                "senders_7d": parties(week, "IN"),
                "recipients_7d": parties(week, "OUT"),
                "median_dwell_hours_30d": median(held) if held else None,
                "cross_border_out_usd_30d": sum(
                    s.cents for s in outs if s.other_country and s.own_country and s.other_country != s.own_country
                ) / 100,
                "rapid_out_usd_30d": sum(s.cents for s, h in hours if h is not None and h <= RAPID_HOURS) / 100,
                "new_parties_30d": len(new_parties),
                "new_cash_places_30d": len(new_places),
                "dormant_returns_30d": len({s.day for s, q in quiet if q is not None and q >= DORMANT_DAYS}),
                "high_risk_out_usd_30d": sum(s.cents for s in outs if s.other_country in self.high_risk) / 100,
                "circles_2step_30d": round_trips(2),
                "circles_3step_30d": round_trips(3),
                "top_party_out_usd_30d": max(by_party.values()) / 100 if by_party else None,
            }
        )
        if own is not None:
            found["active_account_count"] = len({s.account for s in month})
            found["own_transfer_usd_30d"] = sum(s.cents for s in outs if s.other_account in own) / 100
        return found

    def complete(self, day: date, window: int) -> bool:
        """Output: whether the data covers the whole window ending on the day."""
        return day - timedelta(days=window - 1) >= self.first_day

    def behaviour(self, totals: dict, kind: str | None, day: date, peers: dict) -> dict:
        """Input: a subject-day's totals, its customer type and the peer averages. Output: its behaviour row."""
        ratio = lambda top, bottom: None if top is None or not bottom else top / bottom
        today = totals["in_usd_1d"] + totals["out_usd_1d"]
        earlier = totals["in_usd_90d"] + totals["out_usd_90d"] - today
        months = [m for m in self.month_ends if m <= day and (m, kind) in peers]
        found = {name: totals[name] for name in totals if name.startswith(("tx_count_", "in_usd_", "out_usd_"))}
        found.update(
            {
                "customer_type": kind,
                "velocity_ratio_1d": ratio(totals["tx_count_1d"], totals["tx_count_30d"] / 30),
                "amount_deviation_1d": ratio(today, round(earlier, 2) / (LONGEST_WINDOW - 1)),
                "peer_out_ratio_30d": ratio(totals["out_usd_30d"], peers[(months[-1], kind)] if kind and months else None),
                "cash_share_30d": ratio(totals["cash_usd_30d"], totals["in_usd_30d"] + totals["out_usd_30d"]),
                "rapid_out_share_30d": ratio(totals["rapid_out_usd_30d"], totals["out_usd_30d"]),
                "out_in_ratio_30d": ratio(totals["out_usd_30d"], totals["in_usd_30d"]),
                "top_recipient_share_30d": ratio(totals["top_party_out_usd_30d"], totals["out_usd_30d"]),
                "complete_30d": self.complete(day, 30),
                "complete_90d": self.complete(day, LONGEST_WINDOW),
            }
        )
        for name in (
            "cash_in_usd_7d", "rapid_out_usd_30d", "senders_7d", "recipients_7d", "new_parties_30d",
            "dormant_returns_30d", "high_risk_out_usd_30d", "new_cash_places_30d", "circles_2step_30d",
            "circles_3step_30d",
        ):
            found[name] = totals[name]
        return found

    def account_rows(self, account: str, day: date, peers: dict) -> dict[str, dict]:
        """Output: Gold table -> the values it should hold for this account and day."""
        kind = self.account_type(account, day)
        totals = self.totals([account], day, None)
        primary = self.holders(account, day, ("PRIMARY",))
        expected = [
            float(k["expected_monthly_volume_usd"])
            for k in (self.kyc.get(max(primary), ()) if primary else ())
            if in_force(k, day) and k["expected_monthly_volume_usd"] is not None
        ]
        features = {
            "cash_in_count_7d": totals["cash_in_count_7d"],
            "cash_in_usd_30d": totals["cash_in_usd_30d"],
            "near_threshold_cash_count_90d": totals["near_cash_count_90d"],
            "distinct_cash_locations_30d": totals["cash_places_30d"],
            "distinct_cash_conductors_30d": totals["cash_conductors_30d"],
            "inflow_usd_30d": totals["in_usd_30d"],
            "outflow_usd_30d": totals["out_usd_30d"],
            "distinct_senders_30d": totals["senders_30d"],
            "distinct_recipients_30d": totals["recipients_30d"],
            "median_pass_through_hours_30d": totals["median_dwell_hours_30d"],
            "cross_border_out_usd_30d": totals["cross_border_out_usd_30d"],
            "inflow_vs_expected_ratio": totals["in_usd_30d"] / max(expected) if expected and max(expected) else None,
            "window_complete": self.complete(day, LONGEST_WINDOW),
        }
        return {
            "account_window": {**totals, "customer_type": kind},
            "account_features_daily": features,
            "account_behaviour_daily": self.behaviour(totals, kind, day, peers),
        }

    def shared_device_customers(self, customer: str, day: date) -> int:
        """Output: other customers who used one of this customer's devices, both uses recent."""
        recent = lambda s: day - timedelta(days=SHARED_WINDOW_DAYS) < as_day(s["session_date"]) <= day
        others = set()
        for mine in filter(recent, self.sessions_of.get(customer, ())):
            for theirs in filter(recent, self.on_device.get(mine["device_id"], ())):
                apart = abs((as_day(theirs["session_date"]) - as_day(mine["session_date"])).days)
                if theirs["customer_id"] != customer and apart < SHARED_WINDOW_DAYS:
                    others.add(theirs["customer_id"])
        return len(others)

    def customer_rows(self, customer: str, day: date, peers: dict) -> dict[str, dict]:
        """Output: Gold table -> the values it should hold for this customer and day."""
        row = self.customers[customer]
        own = self.owned(customer, day)
        totals = self.totals(sorted(own), day, own)
        cash_expected = self.business.get(row["business_id"])
        features = {
            "active_account_count": totals["active_account_count"],
            "near_threshold_cash_count_90d": totals["near_cash_count_90d"],
            "inflow_usd_30d": totals["in_usd_30d"],
            "outflow_usd_30d": totals["out_usd_30d"],
            "own_account_transfer_usd_30d": totals["own_transfer_usd_30d"],
            "shared_device_customer_count_30d": self.shared_device_customers(customer, day),
            "cash_vs_business_expected_ratio": (
                totals["cash_in_usd_30d"] / float(cash_expected) if cash_expected and float(cash_expected) else None
            ),
            "window_complete": self.complete(day, LONGEST_WINDOW),
        }
        foreign = {
            s["session_id"]
            for s in self.sessions_of.get(customer, ())
            if day - timedelta(days=30) < as_day(s["session_date"]) <= day
            and self.ip_country.get(s["ip_id"])
            and row["residence_country_code"]
            and self.ip_country[s["ip_id"]] != row["residence_country_code"]
        }
        joined = lambda r: as_day(r["onboarding_date"]) <= day
        neighbours = (
            [r for r in self.at_address.get(row["address_token"], ()) if r["customer_id"] != customer and joined(r)]
            if joined(row)
            else []
        )
        behaviour = self.behaviour(totals, row["customer_type"], day, peers)
        behaviour.update({"foreign_sessions_30d": len(foreign), "shared_address_customers": len(neighbours)})
        return {
            "customer_window": {**totals, "customer_type": row["customer_type"]},
            "customer_features_daily": features,
            "customer_behaviour_daily": behaviour,
        }

    def peer_averages(self, subject_days: dict, kind_of, accounts_of) -> dict:
        """Input: subject -> days, and how to find a subject's type and accounts on a day.

        Output: (month end, type) -> average money out in 30 days of the subjects with a row then.
        """
        found = defaultdict(list)
        for subject, days in subject_days.items():
            for month in self.month_ends:
                if month in days and (kind := kind_of(subject, month)):
                    found[(month, kind)].append(self.money_out(accounts_of(subject, month), month))
        return {key: sum(values) / len(values) for key, values in found.items()}


def sample(run_sql, places: Places, build: int, subject: str, held: dict, size: int) -> list[str]:
    """Output: the subjects to recalculate: a fixed scramble of all, plus some with rare facts."""
    scrambled = sorted(held, key=lambda s: hashlib.sha256(s.encode()).hexdigest())[:size]
    for column in RARE:
        rows = run_sql(
            f"SELECT DISTINCT `{subject}_id` AS `s` FROM {places.table(f'{subject}_window')} "
            f"WHERE `_gold_build` = {int(build)} AND `{column}` > 0 ORDER BY `s` LIMIT {EXTRA}"
        )
        scrambled += [r["s"] for r in rows]
    return sorted(set(scrambled) & set(held))


def listed(ids: list[str]) -> str:
    """Input: ids. Output: them as a SQL list. Raises ValueError for anything that is not a plain id."""
    for value in ids:
        if not SAFE_ID.fullmatch(value):
            raise ValueError("an id holds characters that may not go into a command")
    return ", ".join(f"'{value}'" for value in ids)


def same(stored, expected) -> bool:
    """Output: whether a stored value and a recalculated one agree."""
    if stored is None or expected is None:
        return stored is None and expected is None
    if isinstance(expected, str):
        return str(stored) == expected
    return math.isclose(float(stored), float(expected), rel_tol=1e-9, abs_tol=1e-6)


def compare(table: str, stored: dict, expected: dict, examples: list) -> Result:
    """Input: (subject, day) -> values, as stored and as recalculated. Output: the table's result.

    A missing row, an invented row, a differing value and a column this calculator does not work out
    each count as a failed row.
    """
    skip = {"as_of_date", "feature_set_version", *LINEAGE_NAMES, *schema.table(table).key}
    columns = [c.name for c in schema.table(table).columns if c.name not in skip]
    failed = 0
    for key in sorted(set(stored) | set(expected)):
        held, wanted = stored.get(key), expected.get(key)
        wrong = (
            ["a missing or invented row"]
            if held is None or wanted is None
            else [
                f"{c}: stored {held[c]!r}, recalculated {wanted.get(c, 'not worked out')!r}"
                for c in columns
                if c not in wanted or not same(held[c], wanted[c])
            ]
        )
        if wrong:
            failed += 1
            if len(examples) < EXAMPLES:
                examples.append(f"{table} {key[0]} {key[1]}: {wrong[0]}")
    return Result(f"gold.{table}", "second_calculator", len(set(stored) | set(expected)), failed)


def _stored(run_sql, places: Places, build: int, table: str, ids: list[str]) -> dict:
    """Output: (subject, day) -> this build's stored row, for the sampled subjects."""
    key = schema.table(table).key[0]
    rows = run_sql(
        f"SELECT * FROM {places.table(table)} WHERE `_gold_build` = {int(build)} AND `{key}` IN ({listed(ids)})"
    )
    found = {(r[key], as_day(r["as_of_date"])): r for r in rows}
    if len(found) != len(rows):
        raise RuntimeError(f"{table}: a subject has two rows for one day")
    return found


def check_subjects(run_sql, places: Places, build: int, world: World, size: int, examples: list) -> list[Result]:
    """Output: the results for the sampled accounts and customers, on all their days."""
    account_days = world.account_days()
    customer_days = world.customer_days(account_days)
    subjects = (
        ("account", account_days, world.account_type, lambda a, _: [a], world.account_rows),
        ("customer", customer_days, lambda c, _: world.customers[c]["customer_type"], world.owned, world.customer_rows),
    )
    results = []
    for subject, held, kind_of, accounts_of, rows_of in subjects:
        peers = world.peer_averages(held, kind_of, accounts_of)
        chosen = sample(run_sql, places, build, subject, held, size)
        expected = defaultdict(dict)
        for one in chosen:
            for day in held[one]:
                for table, values in rows_of(one, day, peers).items():
                    expected[table][(one, day)] = values
        for table, values in expected.items():
            results.append(compare(table, _stored(run_sql, places, build, table, chosen), values, examples))
    return results


def expected_edges(run_sql, places: Places, world: World) -> dict[tuple, tuple]:
    """Output: (day, kind, source type, source, target type, target) -> (events, cents or None)."""
    counts: dict[tuple, list] = defaultdict(lambda: [0, 0])

    def add(key: tuple, amount: int | None) -> None:
        """Adds one event to a link."""
        counts[key][0] += 1
        counts[key][1] = None if amount is None else counts[key][1] + amount

    for p in read_payments(run_sql, places):
        ends = []
        for side in ("originator", "beneficiary"):
            account = p[f"{side}_account_id"]
            ends += ["ACCOUNT" if account else "COUNTERPARTY", account or p[f"{side}_counterparty_id"]]
        if p["recorded"] and p["transaction_status"] != "REJECTED" and not p["reversal_of_transaction_id"] and ends[1] and ends[3]:
            add((as_day(p["recorded"]), "PAYMENT", *ends), cents(p["amount_usd"]))
    for device in world.on_device.values():
        seen = defaultdict(set)
        for s in device:
            for o in device:
                gap = (as_day(s["session_date"]) - as_day(o["session_date"])).days
                if o["customer_id"] != s["customer_id"] and 0 <= gap < SHARED_WINDOW_DAYS:
                    seen[(as_day(s["session_date"]), s["customer_id"], o["customer_id"])].add(s["session_id"])
        for (day, mine, theirs), sessions in seen.items():
            key = (day, "SHARED_DEVICE", "CUSTOMER", mine, "CUSTOMER", theirs)
            counts[key] = [counts[key][0] + len(sessions), None] if key in counts else [len(sessions), None]
    for together in world.at_address.values():
        for a in together:
            for b in together:
                if b["customer_id"] > a["customer_id"]:
                    day = max(as_day(a["onboarding_date"]), as_day(b["onboarding_date"]))
                    add((day, "SHARED_ADDRESS", "CUSTOMER", a["customer_id"], "CUSTOMER", b["customer_id"]), None)
    owners = _read(run_sql, places, "business_ownership", "`owner_customer_id`, `owner_business_id`, `business_id`, `valid_from`")
    for o in owners:
        kind = "CUSTOMER" if o["owner_customer_id"] else "BUSINESS"
        source = o["owner_customer_id"] or o["owner_business_id"]
        add((as_day(o["valid_from"]), "OWNERSHIP", kind, source, "BUSINESS", o["business_id"]), None)
    moves = _read(run_sql, places, "crypto_event", "`event_type`, `event_date`, `from_wallet_id`, `to_wallet_id`, `value_usd`")
    for m in moves:
        if m["event_type"] == "TRANSFER" and m["from_wallet_id"] and m["to_wallet_id"]:
            key = (as_day(m["event_date"]), "WALLET_TRANSFER", "WALLET", m["from_wallet_id"], "WALLET", m["to_wallet_id"])
            add(key, cents(m["value_usd"]))
    return {key: tuple(value) for key, value in counts.items()}


def check_network(run_sql, places: Places, build: int, world: World, examples: list) -> Result:
    """Output: the result of comparing the whole network table with links worked out again."""
    expected = expected_edges(run_sql, places, world)
    rows = run_sql(f"SELECT * FROM {places.table('network_edge_daily')} WHERE `_gold_build` = {int(build)}")
    stored = {}
    for r in rows:
        key = (
            as_day(r["edge_date"]), r["edge_type"], r["source_node_type"], r["source_node_id"],
            r["target_node_type"], r["target_node_id"],
        )
        amount = None if r["total_amount_usd"] is None else cents(r["total_amount_usd"])
        stored[key] = (int(r["event_count"]), amount)
    wrong = [k for k in set(stored) | set(expected) if stored.get(k) != expected.get(k)]
    for key in sorted(wrong)[: max(0, EXAMPLES - len(examples))]:
        examples.append(f"network_edge_daily {key}: stored {stored.get(key)}, recalculated {expected.get(key)}")
    failed = len(wrong) + (len(rows) - len(stored))
    return Result("gold.network_edge_daily", "second_calculator", max(len(set(stored) | set(expected)), failed), failed)


def run(run_sql, places: Places, build: int, size: int = SAMPLE) -> tuple[list[Result], list[str]]:
    """Input: a SQL runner, the places, a build and the sample size.

    Output: (a result for each table recalculated, examples of any differences). Writes nothing.
    """
    if FEATURE_SET_VERSION != "F1":
        raise RuntimeError("this calculator works out the F1 definitions only")
    world = World(run_sql, places)
    examples: list[str] = []
    results = check_subjects(run_sql, places, build, world, size, examples)
    results.append(check_network(run_sql, places, build, world, examples))
    return results, examples
