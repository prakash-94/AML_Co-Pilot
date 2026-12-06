"""The facts of accounts and customers, from payments taken in one by one.

It follows the same definitions as Gold (windows, reversals, "money out soon after money in",
first dealings, quiet spells, loops), so that at the end of any day its facts equal Gold's for that
day; replay.py checks that. Payments must be given in the order the bank recorded them. A fact for
a day uses only what has been given by then.
"""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from aml_platform.detection.rules import derive
from aml_platform.gold import (
    CIRCLE_DAYS,
    DORMANT_DAYS,
    DWELL_LIMIT_HOURS,
    NEAR_THRESHOLD_LOW,
    RAPID_HOURS,
    REPORTING_THRESHOLD,
    SHARED_WINDOW_DAYS,
)

CASH = ("CASH_DEPOSIT", "CASH_WITHDRAWAL")
HOUR = 3600.0
DWELL_DAYS = DWELL_LIMIT_HOURS // 24 + 1
KEEP_DAYS = 100  # more than the longest window plus the longest look-back behind it
# The most later transfers looked at while searching for loops in one set of facts. When it is
# reached the loop facts are left out, and a rule needing them cannot be judged (D-006, D-038).
WORK_LIMIT = 5_000


@dataclass(frozen=True)
class Payment:
    """One payment as it arrives. Times are whole seconds since 1970; money is whole cents."""

    transaction_id: str
    second: int
    day: date
    recorded_second: int | None
    recorded: date | None
    kind: str
    cents: int
    originator: str | None
    beneficiary: str | None
    originator_party: str | None
    beneficiary_party: str | None
    originator_country: str | None
    beneficiary_country: str | None
    location: str | None
    conductor: str | None
    status: str
    reversal_of: str | None

    @property
    def counts(self) -> bool:
        """Output: whether it went through and moves money forward (not rejected, not a reversal)."""
        return self.recorded is not None and self.status != "REJECTED" and self.reversal_of is None


class Side:
    """One payment seen from one of our accounts."""

    __slots__ = (
        "account", "direction", "first", "hours", "other_account", "other_country", "own_country",
        "party", "payment", "quiet", "reversed_on",
    )

    def __init__(self, payment: Payment, direction: str):
        """Input: the payment and which side, IN or OUT."""
        mine, other = ("originator", "beneficiary") if direction == "OUT" else ("beneficiary", "originator")
        self.payment, self.direction = payment, direction
        self.account = getattr(payment, mine)
        self.other_account = getattr(payment, other)
        self.party = self.other_account or getattr(payment, f"{other}_party")
        self.own_country = getattr(payment, f"{mine}_country")
        self.other_country = getattr(payment, f"{other}_country")
        self.reversed_on: date | None = None
        # Worked out when first asked for, and kept once the day it was recorded is over.
        self.hours: float | None | str = "unknown"
        self.first: date | str = "unknown"
        self.quiet: int | None | str = "unknown"

    def usable(self, day: date) -> bool:
        """Output: whether a fact for a day may use it."""
        return self.payment.recorded <= day and (self.reversed_on is None or self.reversed_on > day)

    def is_near_limit(self) -> bool:
        """Output: whether it is a cash deposit just under the reporting limit."""
        return self.payment.kind == "CASH_DEPOSIT" and NEAR_THRESHOLD_LOW * 100 <= self.payment.cents < REPORTING_THRESHOLD * 100


def _second(side: Side) -> int:
    """Output: when the payment of a side happened."""
    return side.payment.second


class Book:
    """Everything the fast path remembers.

    An account's facts are worked out from its remembered payments each time they are asked for,
    so the time a decision takes grows with how busy the account is (D-129).
    """

    def __init__(self, reference):
        """Input: who holds which account (batch.Reference)."""
        self.reference = reference
        self.sides: dict[str, list[Side]] = defaultdict(list)
        self.of_payment: dict[str, list[Side]] = {}
        self.undone: dict[str, date] = {}  # reversals that arrived before their payment
        self.firsts: dict[tuple, list[tuple]] = defaultdict(list)  # (account, party) -> (recorded, day)
        self.active: dict[str, dict[date, date]] = defaultdict(dict)  # account -> day -> first recorded
        self.sessions: dict[str, list[tuple]] = defaultdict(list)  # customer -> (day, device)
        self.devices: dict[str, list[tuple]] = defaultdict(list)  # device -> (day, customer)

    # Taking things in.

    def session(self, customer: str, device: str, day: date) -> None:
        """Remembers one online session."""
        self.sessions[customer].append((day, device))
        self.devices[device].append((day, customer))

    def add(self, payment: Payment):
        """Takes a payment in. Output: a function that takes it out again.

        A rejected payment leaves no mark; a reversal marks the payment it undoes.
        """
        if payment.recorded is None or payment.status == "REJECTED":
            return lambda: None
        if payment.reversal_of:
            return self._reverse(payment.reversal_of, payment.recorded)
        taken, remembered = [], []
        for direction, account in (("OUT", payment.originator), ("IN", payment.beneficiary)):
            if account is None:
                continue
            side = Side(payment, direction)
            side.reversed_on = self.undone.get(payment.transaction_id)
            self._forget_old(account, payment.recorded)
            self.sides[account].append(side)
            taken.append((self.sides[account], side))
            if side.party:
                entry = (payment.recorded, payment.day)
                self.firsts[(account, side.party)].append(entry)
                taken.append((self.firsts[(account, side.party)], entry))
            before = self.active[account].get(payment.day)
            self.active[account][payment.day] = min(before or payment.recorded, payment.recorded)
            remembered.append((account, payment.day, before))
        self.of_payment[payment.transaction_id] = [s for _, s in taken if isinstance(s, Side)]

        def remove() -> None:
            """Takes the payment out again, as if it had never arrived."""
            for where, what in taken:
                where.remove(what)
            for account, day, before in remembered:
                if before is None:
                    del self.active[account][day]
                else:
                    self.active[account][day] = before
            self.of_payment.pop(payment.transaction_id, None)

        return remove

    def _reverse(self, original: str, day: date):
        """Marks a payment as undone from a day. Output: a function that removes the mark."""
        before = self.undone.get(original)
        marked = [(s, s.reversed_on) for s in self.of_payment.get(original, ())]
        self.undone[original] = min(before or day, day)
        for side, held in marked:
            side.reversed_on = min(held or day, day)

        def remove() -> None:
            """Removes the mark."""
            if before is None:
                del self.undone[original]
            else:
                self.undone[original] = before
            for side, held in marked:
                side.reversed_on = held

        return remove

    def _forget_old(self, account: str, day: date) -> None:
        """Drops payments too old to matter to any window."""
        held = self.sides.get(account)
        if held and (day - held[0].payment.day).days > KEEP_DAYS:
            held[:] = [s for s in held if (day - s.payment.day).days <= KEEP_DAYS]

    # Facts about one side.

    def inflows(self, account: str) -> list[Side]:
        """Output: the money into an account, oldest first."""
        return sorted((s for s in self.sides[account] if s.direction == "IN"), key=_second)

    def hours_since_inflow(self, out: Side, today: date, inflows: list[Side] | None = None) -> float | None:
        """Output: hours since the latest money in that was known on the day this payment out was
        recorded. Remembered once that day is over, since nothing recorded later can change it.
        inflows: self.inflows(account), when the caller asks about many payments of one account.
        """
        if out.hours != "unknown":
            return out.hours
        if inflows is None:
            inflows = self.inflows(out.account)
        earliest = out.payment.day - timedelta(days=DWELL_DAYS)
        found = None
        # Searched backwards from the payment's own moment: looking at every earlier payment for
        # each one took seconds on a busy account.
        for position in range(bisect_right(inflows, out.payment.second, key=_second) - 1, -1, -1):
            came = inflows[position]
            if came.payment.day < earliest:
                break
            if came.usable(out.payment.recorded):
                hours = (out.payment.second - came.payment.second) / HOUR
                found = hours if hours <= DWELL_LIMIT_HOURS else None
                break
        if out.payment.recorded < today:
            out.hours = found
        return found

    def first_dealing(self, side: Side, today: date) -> date:
        """Output: the earliest day of dealing with the other party known when this was recorded."""
        if side.first != "unknown":
            return side.first
        found = min(day for recorded, day in self.firsts[(side.account, side.party)] if recorded <= side.payment.recorded)
        if side.payment.recorded < today:
            side.first = found
        return found

    def quiet_before(self, side: Side, today: date) -> int | None:
        """Output: quiet days before this payment's day, going by what was recorded with it."""
        if side.quiet != "unknown":
            return side.quiet
        latest = max(
            (d for d, known in self.active[side.account].items() if d < side.payment.day and known <= side.payment.recorded),
            default=None,
        )
        found = None if latest is None else (side.payment.day - latest).days - 1
        if side.payment.recorded < today:
            side.quiet = found
        return found

    def _onward(self, before: Side, limit: date, work: list[int]):
        """Yields later transfers out of the account that the money went to."""
        for s in self.sides.get(before.other_account, ()):
            work[0] += 1
            if work[0] > WORK_LIMIT:
                return
            if s.direction == "OUT" and s.other_account and s.payment.second > before.payment.second and s.payment.day <= limit:
                yield s

    def loops(self, out: Side, day: date, work: list[int]) -> tuple[bool, bool]:
        """Input: a transfer out, the day and a shared work count. Output: whether it was known by
        the day to have come back in two, and in three, transfers.
        """
        limit = out.payment.day + timedelta(days=CIRCLE_DAYS)

        def known(path) -> bool:
            """Output: whether this path was complete and standing on some day up to the day."""
            when = max(s.payment.recorded for s in path)
            return when <= day and all(s.usable(when) for s in path)

        two = any(back.other_account == out.account and known((out, back)) for back in self._onward(out, limit, work))
        three = any(
            back.other_account == out.account and known((out, middle, back))
            for middle in self._onward(out, limit, work)
            if middle.other_account not in (out.account, out.other_account)
            for back in self._onward(middle, limit, work)
        )
        return two, three

    # Facts about an account or a customer.

    def usable_sides(self, account: str, day: date, window: int) -> list[Side]:
        """Output: an account's sides a fact for this day and window may use."""
        start = day - timedelta(days=window)
        return [s for s in self.sides.get(account, ()) if start < s.payment.day <= day and s.usable(day)]

    def shared_device_customers(self, customer: str, day: date) -> int:
        """Output: other customers who used one of this customer's devices, both uses recent."""
        start = day - timedelta(days=SHARED_WINDOW_DAYS)
        others = set()
        for mine, device in self.sessions.get(customer, ()):
            if start < mine <= day:
                others |= {
                    who for theirs, who in self.devices[device]
                    if who != customer and start < theirs <= day and abs((theirs - mine).days) < SHARED_WINDOW_DAYS
                }
        return len(others)

    @staticmethod
    def _cash_facts(sides: list[Side], day: date) -> dict:
        """Output: the facts about cash that accounts and customers share. Input: 90 days of sides."""
        month = [s for s in sides if s.payment.day > day - timedelta(days=30)]
        conductors = {s.payment.conductor for s in month if s.payment.kind == "CASH_DEPOSIT" and s.payment.conductor}
        return {
            "near_cash_count_90d": sum(s.is_near_limit() for s in sides),
            "cash_places_30d": len({s.payment.location for s in month if s.payment.kind in CASH and s.payment.location}),
            "cash_conductors_30d": len(conductors) or None,
        }

    def account_facts(self, account: str, day: date) -> dict:
        """Output: the facts of an account at the end of what has been given for a day."""
        every = self.usable_sides(account, day, 90)
        month = [s for s in every if s.payment.day > day - timedelta(days=30)]
        outs = [s for s in month if s.direction == "OUT"]
        unknown = any(s.hours == "unknown" for s in outs)
        inflows = self.inflows(account) if unknown else []
        hours = [(s, self.hours_since_inflow(s, day, inflows)) for s in outs]
        work, loops = [0], []
        for s in outs:
            if s.other_account:
                loops.append(self.loops(s, day, work))
        recent = day - timedelta(days=30)
        facts = {
            **self._cash_facts(every, day),
            "in_usd_30d": sum(s.payment.cents for s in month if s.direction == "IN") / 100,
            "out_usd_30d": sum(s.payment.cents for s in outs) / 100,
            "rapid_out_usd_30d": sum(s.payment.cents for s, h in hours if h is not None and h <= RAPID_HOURS) / 100,
            "cross_border_out_usd_30d": sum(
                s.payment.cents for s in outs if s.other_country and s.own_country and s.other_country != s.own_country
            ) / 100,
            "senders_30d": len({s.party for s in month if s.direction == "IN" and s.payment.kind not in CASH and s.party}),
            "new_parties_30d": len({s.party for s in month if s.party and self.first_dealing(s, day) > recent}),
            "dormant_returns_30d": len(
                {s.payment.day for s in month if (q := self.quiet_before(s, day)) is not None and q >= DORMANT_DAYS}
            ),
            "recipients_30d": len({s.party for s in outs if s.payment.kind not in CASH and s.party}),
        }
        by_party: dict[str, int] = defaultdict(int)
        for s in outs:
            if s.party:
                by_party[s.party] += s.payment.cents
        facts["top_party_out_usd_30d"] = max(by_party.values()) / 100 if by_party else None
        if work[0] <= WORK_LIMIT:
            facts["circles_2step_30d"] = sum(two for two, _ in loops)
            facts["circles_3step_30d"] = sum(three for _, three in loops)
        if account in self.reference.opened:
            facts["account_age_days"] = (day - self.reference.opened[account]).days
        customer = self.reference.primary(account, day)
        if customer:
            facts["shared_device_customers_30d"] = self.shared_device_customers(customer, day)
        if customer in self.reference.kind:
            facts["customer_type"] = self.reference.kind[customer]
        return derive(facts)

    def customer_facts(self, customer: str, day: date) -> dict:
        """Output: the facts of a customer across their own accounts at the end of a day's input."""
        owned = self.reference.owned(customer, day)
        every = [s for a in owned for s in self.usable_sides(a, day, 90)]
        month = day - timedelta(days=30)
        facts = {
            **self._cash_facts(every, day),
            "active_account_count": len({s.account for s in every if s.payment.day > month}),
        }
        if customer in self.reference.kind:
            facts["customer_type"] = self.reference.kind[customer]
        return facts
