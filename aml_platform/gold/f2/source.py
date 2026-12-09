"""What the F2 builder reads: F1's account_activity and the day lists of F1's window tables, and allowed Silver.

Everything is brought into memory once as plain tuples, by account or customer, so the daily values can be worked
out with ordinary loops. Nothing here is written anywhere. Money is whole cents and days are day numbers.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime
from typing import NamedTuple

from aml_platform.gold import OWNING_ROLES, Places


class Event(NamedTuple):
    """One payment side of one account, as F1's account_activity holds it."""

    account: str
    txn: str
    out: bool
    ts: int  # seconds since 1970-01-01 of the event
    day: int  # day number of the event date
    kind: str
    cents: int
    other_account: str | None
    other_party: str | None  # outside party
    location: str | None
    cash: bool
    rec: int | None  # day number the bank recorded it, if ever
    rev: int | None  # day number a reversal of it was recorded
    status: str
    reversal: bool
    quiet: int | None
    party_first: int | None  # day number this account first dealt with the other party


def day_number(value) -> int | None:
    """Input: a date or ISO text or nothing. Output: its day number, or None."""
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value.toordinal()
    return date.fromisoformat(str(value)[:10]).toordinal()


def seconds(value) -> int:
    """Input: a timestamp as text. Output: seconds since 1970-01-01, the text taken as UTC."""
    moment = datetime.fromisoformat(str(value).replace("Z", "").replace("T", " "))
    return int(moment.replace(tzinfo=UTC).timestamp())


def cents_of(value) -> int:
    """Input: a dollar amount. Output: whole cents."""
    return round(float(value) * 100)


def flag(value) -> bool:
    """Input: a stored true/false. Output: a bool."""
    return str(value).lower() in ("1", "true", "t")


def usable(e: Event, day: int) -> bool:
    """Output: whether the payment side may be used for a day: recorded by then, not rejected, not itself a reversal,
    and not reversed by anything recorded by then (the F1 rule, D-106).
    """
    return e.rec is not None and e.rec <= day and e.status != "REJECTED" and not e.reversal and (e.rev is None or e.rev > day)


def window(events: list[Event], days: list[int], day: int, length: int) -> list[Event]:
    """Input: one account's events by time, their event days, a day and a window length. Output: the events that
    happened in the last `length` days up to and including the day (the caller still checks `usable`).
    """
    low, high = bisect_right(days, day - length), bisect_right(days, day)
    return events[low:high]


class Activity:
    """One build's payment sides grouped by account, with the first day anything happened."""

    def __init__(self, rows: Iterable[dict]):
        """Input: the rows of account_activity for one build."""
        self.by_account: dict[str, list[Event]] = defaultdict(list)
        for r in rows:
            self.by_account[r["account_id"]].append(
                Event(
                    r["account_id"], r["transaction_id"], r["direction"] == "OUT", seconds(r["event_ts"]),
                    day_number(r["event_date"]), r["transaction_type"], cents_of(r["amount_usd"]),
                    r["other_account_id"], r["other_counterparty_id"], r["location_id"], flag(r["is_cash"]),
                    day_number(r["recorded_date"]), day_number(r["reversed_recorded_date"]), r["transaction_status"],
                    flag(r["is_reversal"]), None if r["quiet_days_before"] is None else int(r["quiet_days_before"]),
                    day_number(r["party_first_date"]),
                )
            )
        for events in self.by_account.values():
            events.sort(key=lambda e: (e.ts, e.txn, e.out))
        self.days = {a: [e.day for e in events] for a, events in self.by_account.items()}
        self.first_day = min((e.day for events in self.by_account.values() for e in events), default=0)

    def events(self, account: str) -> tuple[list[Event], list[int]]:
        """Output: (an account's events by time, their event days); empty when it has none."""
        return self.by_account.get(account, []), self.days.get(account, [])


class Ownership:
    """Which accounts a customer owned on a day, from Silver's account holders (primary and joint holders)."""

    def __init__(self, holders: Iterable[dict]):
        """Input: Silver account_holder rows."""
        self.by_customer: dict[str, list[tuple[str, int, int | None]]] = defaultdict(list)
        self.by_account: dict[str, list[tuple[str, str, int, int | None]]] = defaultdict(list)
        for h in holders:
            valid = (day_number(h["valid_from"]), day_number(h["valid_to"]))
            self.by_account[h["account_id"]].append((h["customer_id"], h["holder_role"], *valid))
            if h["holder_role"] in OWNING_ROLES:
                self.by_customer[h["customer_id"]].append((h["account_id"], *valid))

    def accounts_of(self, customer: str, day: int) -> list[str]:
        """Output: the accounts the customer owned (primary or joint) on a day, in order."""
        return sorted({a for a, start, end in self.by_customer.get(customer, ()) if start <= day and (end is None or end > day)})

    def owners_of(self, account: str, day: int) -> set[str]:
        """Output: the customers owning an account (primary or joint) on a day."""
        return {c for c, role, start, end in self.by_account.get(account, ())
                if role in OWNING_ROLES and start <= day and (end is None or end > day)}


class Silver(NamedTuple):
    """The small Silver facts the signals need."""

    opened: dict[str, int | None]  # account -> day opened
    customer_type: dict[str, str]
    onboarded: dict[str, int | None]
    industry: dict[str, str | None]  # customer -> industry code of their business
    party_first_seen: dict[str, int | None]  # outside party -> day the bank first saw it
    token: dict[str, str]  # cash deposit transaction -> the person's token
    sessions: dict[str, list[tuple[int, str]]]  # device -> (day, customer) sessions
    devices_of: dict[str, set[str]]  # customer -> devices they used


def read_silver(run_sql, places: Places) -> Silver:
    """Input: a SQL runner and the places. Output: the Silver facts, read once."""
    t = places.silver_table
    accounts = run_sql(f"SELECT account_id, opened_date FROM {t('account')}")
    customers = run_sql(f"SELECT customer_id, customer_type, business_id, onboarding_date FROM {t('customer')}")
    business = {r["business_id"]: r["industry_code"] for r in run_sql(f"SELECT business_id, industry_code FROM {t('business')}")}
    parties = run_sql(f"SELECT counterparty_id, first_seen_date FROM {t('counterparty')}")
    tokens = run_sql(
        f"SELECT transaction_id, conductor_token FROM {t('payment_transaction')} "
        "WHERE conductor_token IS NOT NULL AND transaction_type = 'CASH_DEPOSIT'"
    )
    sessions, devices_of = defaultdict(list), defaultdict(set)
    for r in run_sql(f"SELECT device_id, customer_id, session_date FROM {t('digital_session')} WHERE device_id IS NOT NULL"):
        sessions[r["device_id"]].append((day_number(r["session_date"]), r["customer_id"]))
        devices_of[r["customer_id"]].add(r["device_id"])
    return Silver(
        {r["account_id"]: day_number(r["opened_date"]) for r in accounts},
        {r["customer_id"]: r["customer_type"] for r in customers},
        {r["customer_id"]: day_number(r["onboarding_date"]) for r in customers},
        {r["customer_id"]: business.get(r["business_id"]) for r in customers},
        {r["counterparty_id"]: day_number(r["first_seen_date"]) for r in parties},
        {r["transaction_id"]: r["conductor_token"] for r in tokens},
        {d: sorted(v) for d, v in sessions.items()},
        devices_of,
    )


def read_activity(run_sql, places: Places, build: int) -> Activity:
    """Input: a SQL runner, the places and an F1 build. Output: that build's payment sides."""
    return Activity(
        run_sql(
            "SELECT transaction_id, account_id, direction, event_ts, event_date, transaction_type, amount_usd, "
            "other_account_id, other_counterparty_id, location_id, is_cash, is_reversal, transaction_status, "
            f"recorded_date, reversed_recorded_date, quiet_days_before, party_first_date "
            f"FROM {places.table('account_activity')} WHERE `_gold_build` = {int(build)}"
        )
    )


def read_days(run_sql, places: Places, table: str, subject: str, build: int) -> list[tuple[str, int]]:
    """Input: an F1 window table, its subject column and a build. Output: (subject, day number) for each of its rows,
    in order: these are the subject-days F2's daily tables follow.
    """
    rows = run_sql(f"SELECT `{subject}` AS s, `as_of_date` AS d FROM {places.table(table)} WHERE `_gold_build` = {int(build)}")
    return sorted((r["s"], day_number(r["d"])) for r in rows)


def read_holders(run_sql, places: Places) -> Ownership:
    """Output: who owned which account, from Silver."""
    return Ownership(run_sql(f"SELECT account_id, customer_id, holder_role, valid_from, valid_to FROM {places.silver_table('account_holder')}"))
