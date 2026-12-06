"""Replays recorded payments through the fast path and checks it against Gold.

At the end of every recorded day, the facts the fast path holds for the accounts and customers that
moved money that day must equal Gold's row for that day. Each payment's decision is timed. The times
are those of this computer, in memory, with no network: a real system adds both.
"""

from collections import Counter
from datetime import date

from aml_platform.detection.batch import (
    ACCOUNT_FACTS,
    CUSTOMER_FACTS,
    Reference,
    day_of,
    gold,
    silver,
)
from aml_platform.detection.blocking import BlockList
from aml_platform.detection.stream.engine import ALLOW, Engine
from aml_platform.detection.stream.state import Book, Payment
from aml_platform.gold import Places

EXAMPLES = 10


def cents(value) -> int:
    """Input: dollars. Output: whole cents."""
    return round(float(value) * 100)


def read_payments(run_sql, places: Places) -> list[Payment]:
    """Output: every Silver payment, in the order the bank recorded them."""
    columns = (
        "`transaction_id`, unix_timestamp(`event_ts`) AS `second`, `event_date`, "
        "unix_timestamp(`posted_ts`) AS `recorded_second`, to_date(`posted_ts`) AS `recorded`, `transaction_type`, "
        "`amount_usd`, `originator_account_id`, `beneficiary_account_id`, `originator_counterparty_id`, "
        "`beneficiary_counterparty_id`, `originator_country_code`, `beneficiary_country_code`, `location_id`, "
        "`conductor_token`, `transaction_status`, `reversal_of_transaction_id`"
    )
    found = [
        Payment(
            r["transaction_id"], int(r["second"]), day_of(r["event_date"]),
            None if r["recorded_second"] is None else int(r["recorded_second"]),
            None if r["recorded"] is None else day_of(r["recorded"]),
            r["transaction_type"], cents(r["amount_usd"]), r["originator_account_id"], r["beneficiary_account_id"],
            r["originator_counterparty_id"], r["beneficiary_counterparty_id"], r["originator_country_code"],
            r["beneficiary_country_code"], r["location_id"], r["conductor_token"], r["transaction_status"],
            r["reversal_of_transaction_id"],
        )
        for r in silver(run_sql, places, "payment_transaction", columns)
    ]
    posted = [p for p in found if p.recorded is not None]
    return sorted(posted, key=lambda p: (p.recorded_second, p.second, p.transaction_id))


def read_sessions(run_sql, places: Places) -> list[tuple]:
    """Output: (second, day, customer, device) of each online session, oldest first."""
    columns = "unix_timestamp(`session_ts`) AS `second`, `session_date`, `customer_id`, `device_id`"
    return sorted(
        (int(r["second"]), day_of(r["session_date"]), r["customer_id"], r["device_id"])
        for r in silver(run_sql, places, "digital_session", columns)
    )


def feed(book: Book, sessions: list[tuple], position: int, due) -> int:
    """Gives the memory every next session for which due(session) holds. Output: the new position.

    A payment must not be judged with a session that happened after the bank recorded it.
    """
    while position < len(sessions) and due(sessions[position]):
        _, day, customer, device = sessions[position]
        book.session(customer, device, day)
        position += 1
    return position


def _gold_days(run_sql, places: Places, build: int, table: str, key: str, columns: tuple) -> dict:
    """Output: (subject, day) -> Gold's values."""
    listed = ", ".join(f"`{c}`" for c in (key, "as_of_date", *columns))
    return {(r[key], day_of(r["as_of_date"])): r for r in gold(run_sql, places, table, build, listed)}


def same(held, stored) -> bool:
    """Output: whether a fact in memory equals Gold's (money to the cent)."""
    if held is None or stored is None:
        return held is None and stored is None
    return abs(float(held) - float(stored)) < 0.005


class Parity:
    """Counts what was compared and what differed."""

    def __init__(self, run_sql, places: Places, build: int):
        """Reads the Gold rows to compare with."""
        self.accounts = _gold_days(run_sql, places, build, "account_window", "account_id", ACCOUNT_FACTS)
        self.customers = _gold_days(run_sql, places, build, "customer_window", "customer_id", CUSTOMER_FACTS)
        self.devices = _gold_days(run_sql, places, build, "customer_features_daily", "customer_id", ("shared_device_customer_count_30d",))
        self.compared, self.different, self.examples = 0, 0, []

    def _check(self, label: str, held: dict, stored: dict | None, names: dict) -> None:
        """Compares named facts; names maps a fact to Gold's column."""
        for fact, column in names.items():
            self.compared += 1
            found = held.get(fact, "not worked out")
            if stored is None or found == "not worked out" or not same(found, stored[column]):
                self.different += 1
                if len(self.examples) < EXAMPLES:
                    self.examples.append(f"{label} {fact}: memory {found!r}, Gold {None if stored is None else stored[column]!r}")

    def day(self, book: Book, day: date, accounts: set[str]) -> None:
        """Compares every account that moved money on a day, and their owners."""
        owners = set()
        for account in sorted(accounts):
            facts = book.account_facts(account, day)
            self._check(f"{account} {day}", facts, self.accounts.get((account, day)), {n: n for n in ACCOUNT_FACTS})
            owners |= set(book.reference.owners(account, day))
        for customer in sorted(owners):
            facts = book.customer_facts(customer, day)
            self._check(f"{customer} {day}", facts, self.customers.get((customer, day)), {n: n for n in CUSTOMER_FACTS})
            shared = {"shared_device_customers_30d": book.shared_device_customers(customer, day)}
            self._check(f"{customer} {day}", shared, self.devices.get((customer, day)),
                        {"shared_device_customers_30d": "shared_device_customer_count_30d"})


def percentile(ordered: list[float], share: float) -> float:
    """Input: values in order and a share from 0 to 1. Output: the value at that share."""
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))] if ordered else 0.0


def timing(microseconds: list[float]) -> dict:
    """Output: how long the decisions took, in milliseconds."""
    ordered = sorted(m / 1000 for m in microseconds)
    return {
        "decisions": len(ordered),
        "median_ms": round(percentile(ordered, 0.50), 3),
        "95th_ms": round(percentile(ordered, 0.95), 3),
        "99th_ms": round(percentile(ordered, 0.99), 3),
        "999th_ms": round(percentile(ordered, 0.999), 3),
        "slowest_ms": round(ordered[-1], 3) if ordered else 0.0,
    }


def replay(run_sql, places: Places, build: int, blocked: BlockList | None = None, parity: bool = True) -> dict:
    """Input: a SQL runner, the places and the Gold build to compare with.

    Output: the decisions counted, their times, and what the comparison with Gold found.
    """
    reference = Reference(run_sql, places)
    book = Book(reference)
    engine = Engine(book, blocked)
    payments, sessions = read_payments(run_sql, places), read_sessions(run_sql, places)
    checked = Parity(run_sql, places, build) if parity else None
    verdicts: Counter = Counter()
    times, incomplete, moved, position = [], 0, set(), 0
    stopped, judged = {}, []
    for number, payment in enumerate(payments):
        position = feed(book, sessions, position, lambda s, at=payment.recorded_second: s[0] <= at)
        decision = engine.decide(payment)
        if payment.status != "REJECTED":
            verdicts[decision.verdict] += 1
            times.append(decision.microseconds)
            incomplete += not decision.complete
            if payment.counts:
                judged.append(payment.transaction_id)
            if decision.verdict != ALLOW:
                stopped[payment.transaction_id] = decision.verdict
            moved |= {a for a in (payment.originator, payment.beneficiary) if a}
        last = number + 1 == len(payments) or payments[number + 1].recorded != payment.recorded
        if last:
            # Gold's row for a day holds all of that day's sessions, so the comparison needs them.
            position = feed(book, sessions, position, lambda s, on=payment.recorded: s[1] <= on)
            if checked:
                checked.day(book, payment.recorded, moved)
            moved = set()
    found = {"verdicts": dict(verdicts), "not_fully_judged": incomplete, "timing": timing(times)}
    found["stopped"], found["judged"] = stopped, judged
    if checked:
        found["parity"] = {"facts_compared": checked.compared, "different": checked.different, "examples": checked.examples}
    return found
